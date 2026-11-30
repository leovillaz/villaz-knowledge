param(
    [Parameter(Mandatory=$true)][ValidateSet('weekly','monthly')][string]$Tier,
    [Parameter(Mandatory=$true)][string]$SshIdentity,
    [Parameter(Mandatory=$true)][string]$Remote,
    [Parameter(Mandatory=$true)][string]$RemoteDirectory,
    [Parameter(Mandatory=$true)][string]$Destination,
    [ValidateRange(1,8760)][int]$MaxAgeHours = 48
)
$ErrorActionPreference = 'Stop'
if ($Remote -notmatch '^[a-zA-Z0-9._-]+@[a-zA-Z0-9.-]+$') { throw 'Destino SSH inválido.' }
if ($RemoteDirectory -cnotmatch '^/[a-zA-Z0-9._/-]+$' -or $RemoteDirectory -match '(^|/)\.\.(/|$)') { throw 'Diretório remoto inválido.' }
$remoteDir = $RemoteDirectory.TrimEnd('/')
if (-not $remoteDir) { throw 'Diretório remoto inválido.' }
$argsSsh = @('-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none',
             '-o','StrictHostKeyChecking=yes','-i',$SshIdentity)
New-Item -ItemType Directory -Path $Destination -Force | Out-Null
$lock = [IO.File]::Open((Join-Path $Destination '.backup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$temp = $null
try {
    $name = (& ssh @argsSsh $Remote "find $remoteDir -maxdepth 1 -type d -name 'backup-*' -printf '%f\n' | sort -r | head -n 1")
    if ($LASTEXITCODE -ne 0 -or $name -isnot [string]) { throw 'Backup remoto indisponível.' }
    $nameMatch = [regex]::Match($name, '^backup-([0-9]{8}T[0-9]{12}Z)-[0-9a-f]{32}$')
    if (-not $nameMatch.Success) { throw 'Backup remoto indisponível.' }
    try {
        $nameTime = [DateTimeOffset]::ParseExact($nameMatch.Groups[1].Value, "yyyyMMdd'T'HHmmssffffff'Z'",
            [Globalization.CultureInfo]::InvariantCulture,
            [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal)
    } catch { throw 'Data do backup remoto inválida.' }
    $nowUtc = [DateTimeOffset]::UtcNow
    $oldest = $nowUtc.AddHours(-$MaxAgeHours)
    if ($nameTime -lt $oldest -or $nameTime -gt $nowUtc) { throw 'Backup remoto fora da idade permitida.' }
    $temp = Join-Path $Destination ('.partial-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temp | Out-Null
    & scp @argsSsh "${Remote}:${remoteDir}/${name}/manifest.json" (Join-Path $temp 'manifest.json')
    if ($LASTEXITCODE -ne 0) { throw 'Transferência do manifesto incompleta.' }
    $manifest = Get-Content -LiteralPath (Join-Path $temp 'manifest.json') -Raw | ConvertFrom-Json
    if ($manifest.format -ne 1 -or $manifest.sha256 -cnotmatch '^[0-9a-f]{64}$' -or
        $manifest.created_utc -cnotmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|\+00:00)$') {
        throw 'Manifesto remoto inválido.'
    }
    $manifestTime = [DateTimeOffset]::MinValue
    if (-not [DateTimeOffset]::TryParse($manifest.created_utc, [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None, [ref]$manifestTime)) { throw 'Data do manifesto inválida.' }
    if ($manifestTime.Offset -ne [TimeSpan]::Zero -or $manifestTime -lt $oldest -or
        $manifestTime -gt $nowUtc -or $manifestTime -lt $nameTime) { throw 'Data do manifesto fora da idade permitida.' }
    $now = Get-Date
    $period = if ($Tier -eq 'weekly') { $now.AddDays(-((([int]$now.DayOfWeek) + 6) % 7)).ToString('yyyyMMdd') } else { $now.ToString('yyyyMM') }
    $existingPeriod = @(Get-ChildItem -LiteralPath $Destination -Directory | Where-Object {
        $_.Name -match "^$Tier-$period-backup-\d{8}T\d{12}Z-[0-9a-f]{32}$" -and
        -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
    })
    if ($existingPeriod.Count -gt 1) { throw 'Há mais de uma cópia para este período; revisão necessária.' }
    $target = if ($existingPeriod.Count -eq 1) { $existingPeriod[0].FullName } else { Join-Path $Destination "$Tier-$period-$name" }
    if (Test-Path -LiteralPath $target) {
        if ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Destino existente inválido.' }
        $existing = Get-Content -LiteralPath (Join-Path $target 'manifest.json') -Raw | ConvertFrom-Json
        $existingHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $target 'backup.sqlite3.gpg')).Hash.ToLowerInvariant()
        if ($existing.format -ne 1 -or $existing.sha256 -cne $existingHash) { throw 'Cópia existente inválida; não será sobrescrita.' }
        Write-Output 'Cópia já existente e íntegra.'
    } else {
        & scp @argsSsh "${Remote}:${remoteDir}/${name}/backup.sqlite3.gpg" (Join-Path $temp 'backup.sqlite3.gpg')
        if ($LASTEXITCODE -ne 0) { throw 'Transferência incompleta.' }
        $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $temp 'backup.sqlite3.gpg')).Hash.ToLowerInvariant()
        if ($manifest.format -ne 1 -or $manifest.sha256 -cne $hash) { throw 'Checksum divergente.' }
        Move-Item -LiteralPath $temp -Destination $target
        $temp = $null
    }
    $keep = if ($Tier -eq 'weekly') { 4 } else { 3 }
    $periodPattern = if ($Tier -eq 'weekly') { '[0-9]{8}' } else { '[0-9]{6}' }
    $valid = @(Get-ChildItem -LiteralPath $Destination -Directory | Where-Object {
        $_.Name -cmatch "^$Tier-$periodPattern-backup-[0-9]{8}T[0-9]{12}Z-[0-9a-f]{32}$" -and
        -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
    } | Sort-Object Name -Descending | Where-Object {
        try {
            $entries = @($_.GetFileSystemInfos())
            if ($entries.Count -ne 2 -or @($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count -ne 0) { return $false }
            $m = Get-Content -LiteralPath (Join-Path $_.FullName 'manifest.json') -Raw | ConvertFrom-Json
            $h = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $_.FullName 'backup.sqlite3.gpg')).Hash.ToLowerInvariant()
            $m.format -eq 1 -and $m.sha256 -ceq $h
        } catch { $false }
    })
    foreach ($old in ($valid | Select-Object -Skip $keep)) {
        Remove-Item -LiteralPath (Join-Path $old.FullName 'manifest.json')
        Remove-Item -LiteralPath (Join-Path $old.FullName 'backup.sqlite3.gpg')
        Remove-Item -LiteralPath $old.FullName
    }
    Write-Output 'Backup criptografado transferido e checksum conferido.'
} finally {
    if ($temp -and (Test-Path -LiteralPath $temp)) {
        foreach ($file in @('manifest.json','backup.sqlite3.gpg')) {
            $partial = Join-Path $temp $file
            if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial }
        }
        Remove-Item -LiteralPath $temp
    }
    $lock.Dispose()
}
