#!/usr/bin/env bash
# Ativa ou reativa uma release já preparada, sem alterar o banco.
set -Eeuo pipefail
umask 077
[[ $# == 4 ]] || { echo 'Uso: switch-release.sh RAIZ_APLICACAO RELEASE BANCO DIRETORIO_BACKUP' >&2; exit 2; }
root=$1; target=$2; database=$3; backup=$4
[[ -d $root && ! -L $root && -d $root/releases && ! -L $root/releases && -L $root/current ]] || { echo 'Raiz inválida.' >&2; exit 1; }
root=$(realpath -e -- "$root")
releases=$(realpath -e -- "$root/releases")
[[ -d $target && ! -L $target && -f $database && ! -L $database && -d $backup && ! -L $backup ]] || { echo 'Caminho inválido.' >&2; exit 1; }
target=$(realpath -e -- "$target"); database=$(realpath -e -- "$database"); backup=$(realpath -e -- "$backup")
previous=$(realpath -e -- "$root/current")
for release in "$target" "$previous"; do
    [[ $(dirname -- "$release") == "$releases" && -x $release/.venv/bin/python && -f $release/src/villaz_knowledge/database.py && -f $release/app.py ]] || { echo 'Release inválida.' >&2; exit 1; }
done
[[ -f $target/.release-commit && ! -L $target/.release-commit ]] || { echo 'Release incompleta.' >&2; exit 1; }
commit=$(<"$target/.release-commit")
[[ $commit =~ ^[0-9a-f]{40}$ && $(basename -- "$target") == "$commit" ]] || { echo 'Identificação da release inválida.' >&2; exit 1; }
[[ $target != "$previous" ]] || { echo 'Release já está ativa.' >&2; exit 1; }
[[ -f $backup/.backup.lock && ! -L $backup/.backup.lock ]] || { echo 'Lock de backup inválido.' >&2; exit 1; }
[[ ! -L $root/.release.lock ]] || { echo 'Lock de release inválido.' >&2; exit 1; }
# Recusa configurações que não correspondam exatamente às unidades em execução.
python3.12 -I - "$root" "$database" "$backup" <<'PY'
import shlex, subprocess, sys
root, database, backup = sys.argv[1:]
def prop(unit, name):
    return subprocess.check_output(['systemctl', 'show', unit, '-p', name, '--value'], text=True).strip()
def argv(unit, executable):
    value = prop(unit, 'ExecStart')
    if not value.startswith('{ path=' + executable + ' ; argv[]=') or value.count('argv[]=') != 1:
        raise ValueError('ExecStart não reconhecido')
    return shlex.split(value.split('argv[]=', 1)[1].split(' ;', 1)[0])
app, service = 'villaz-knowledge.service', 'villaz-backup.service'
current = root + '/current'
if prop(app, 'WorkingDirectory') != current or prop(service, 'WorkingDirectory') != current:
    raise SystemExit('WorkingDirectory divergente')
for unit in (app, service):
    if prop(unit, 'User') in ('', 'root'):
        raise SystemExit('Usuário do serviço inválido')
    if [x for x in shlex.split(prop(unit, 'Environment')) if x.startswith('PYTHONPATH=')] != ['PYTHONPATH=' + current + '/src']:
        raise SystemExit('PYTHONPATH divergente')
if prop(app, 'EnvironmentFiles'):
    raise SystemExit('EnvironmentFile da aplicação não suportado')
env = shlex.split(prop(app, 'Environment'))
if [x for x in env if x.startswith('VILLAZ_DATABASE=')] != ['VILLAZ_DATABASE=' + database]:
    raise SystemExit('Banco da aplicação divergente')
app_args = argv(app, current + '/.venv/bin/streamlit')
if app_args != [current + '/.venv/bin/streamlit', 'run', current + '/app.py', '--server.address=127.0.0.1', '--server.port=8503', '--server.headless=true', '--browser.gatherUsageStats=false']:
    raise SystemExit('ExecStart da aplicação divergente')
args = argv(service, current + '/.venv/bin/python')
if args[:3] != [current + '/.venv/bin/python', '-m', 'villaz_knowledge.backup']:
    raise SystemExit('ExecStart do backup divergente')
options = args[3:]
if len(options) % 2 or len(set(options[::2])) != len(options[::2]):
    raise SystemExit('Opções do backup inválidas')
options = dict(zip(options[::2], options[1::2]))
if set(options) != {'--database', '--directory', '--fingerprint', '--identity', '--mount'} or options['--database'] != database or options['--directory'] != backup:
    raise SystemExit('Banco ou lock do backup divergente')
if prop('villaz-backup.timer', 'Unit') != service:
    raise SystemExit('Timer de backup divergente')
PY
exec 9>>"$root/.release.lock"
flock -n 9 || { echo 'Outra implantação em andamento.' >&2; exit 1; }
[[ $(realpath -e -- "$root/current") == "$previous" ]] || { echo 'Release ativa mudou durante a validação.' >&2; exit 1; }
timer_stopped=0; switched=0; app_stopped=0
cleanup() {
    result=$?
    trap - EXIT
    if (( result != 0 && switched )); then
        echo 'Falha na ativação; restaurando release anterior.' >&2
        if compatible "$previous" && { [[ $(realpath -e -- "$root/current") == "$previous" ]] || swap_link "$previous"; }; then
            if ! systemctl restart villaz-knowledge.service || ! health_check; then
                echo 'Falha de saúde da release anterior; intervenção necessária.' >&2
            fi
        else
            echo 'Rollback recusado: verifique schema e link manualmente.' >&2
        fi
    elif (( result != 0 && app_stopped )); then
        if ! systemctl start villaz-knowledge.service || ! health_check; then
            echo 'Falha de saúde da aplicação anterior; intervenção necessária.' >&2
        fi
    fi
    flock -u 8 2>/dev/null || true
    if (( timer_stopped )); then
        systemctl start villaz-backup.timer || { echo 'Falha ao reativar timer de backup.' >&2; result=1; }
    fi
    exit "$result"
}
health_check() {
    for ((i=0; i<30; i++)); do
        if curl -fsS --max-time 2 http://127.0.0.1:8503/_stcore/health | grep -qx 'ok'; then return 0; fi
        sleep 1
    done
    return 1
}
compatible() {
    python3.12 -I - "$1" "$database" <<'PY'
import ast, pathlib, sqlite3, sys
source = (pathlib.Path(sys.argv[1]) / 'src/villaz_knowledge/database.py').read_text()
tree = ast.parse(source)
versions = [ast.literal_eval(node.value) for node in tree.body
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == 'SCHEMA_VERSION'
                for target in node.targets)]
if len(versions) != 1 or type(versions[0]) is not int or versions[0] < 1:
    raise SystemExit('Versão do schema inválida')
uri = pathlib.Path(sys.argv[2]).as_uri() + '?mode=ro'
with sqlite3.connect(uri, uri=True) as db:
    if db.execute('PRAGMA user_version').fetchone()[0] != versions[0]:
        raise SystemExit('Schema incompatível')
PY
}
swap_link() {
    local temporary="$root/.current.$$"
    [[ ! -e $temporary && ! -L $temporary ]] || return 1
    ln -s -- "$1" "$temporary" || return 1
    mv -Tf -- "$temporary" "$root/current" || { rm -f -- "$temporary"; return 1; }
}
trap cleanup EXIT
# O timer é sempre restaurado, inclusive se o comando de parada falhar parcialmente.
timer_stopped=1
systemctl stop villaz-backup.timer
# Não interromper backup em curso e não manter o lock enquanto ele termina.
for ((i=0; i<300; i++)); do
    state=$(systemctl show -p ActiveState --value villaz-backup.service)
    [[ $state == inactive ]] && break
    [[ $state == active || $state == activating || $state == deactivating ]] || { echo 'Estado do backup desconhecido ou falhou.' >&2; exit 1; }
    sleep 1
done
[[ $state == inactive ]] || { echo 'Backup ainda está em execução.' >&2; exit 1; }
# O backup usa LOCK_NB: uma execução manual concorrente falhará, sem deadlock.
exec 8<>"$backup/.backup.lock"
flock -n 8 || { echo 'Backup em execução; tente novamente.' >&2; exit 1; }
compatible "$previous"
compatible "$target"
app_stopped=1
systemctl stop villaz-knowledge.service
switched=1
swap_link "$target"
systemctl start villaz-knowledge.service
health_check || { echo 'Health check falhou.' >&2; exit 1; }
echo "Release ativa: $target"
