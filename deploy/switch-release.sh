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
[[ $target != "$previous" ]] || { echo 'Release já está ativa.' >&2; exit 1; }
[[ -f $backup/.backup.lock && ! -L $backup/.backup.lock ]] || { echo 'Lock de backup inválido.' >&2; exit 1; }
[[ ! -L $root/.release.lock ]] || { echo 'Lock de release inválido.' >&2; exit 1; }
exec 9>"$root/.release.lock"
flock -n 9 || { echo 'Outra implantação em andamento.' >&2; exit 1; }
timer_stopped=0; switched=0; app_stopped=0
cleanup() {
    result=$?
    trap - EXIT
    if (( result != 0 && switched )); then
        echo 'Falha na ativação; restaurando release anterior.' >&2
        if compatible "$previous" && swap_link "$previous"; then
            systemctl restart villaz-knowledge.service || echo 'Falha ao reiniciar release anterior.' >&2
        else
            echo 'Rollback recusado: verifique schema e link manualmente.' >&2
        fi
    elif (( result != 0 && app_stopped )); then
        systemctl start villaz-knowledge.service || echo 'Falha ao reiniciar aplicação.' >&2
    fi
    flock -u 8 2>/dev/null || true
    if (( timer_stopped )); then
        systemctl start villaz-backup.timer || { echo 'Falha ao reativar timer de backup.' >&2; result=1; }
    fi
    exit "$result"
}
compatible() {
    python3.12 - "$1" "$database" <<'PY'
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
    ln -s -- "$1" "$temporary"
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
swap_link "$target"
switched=1
systemctl start villaz-knowledge.service
healthy=0
for ((i=0; i<30; i++)); do
    if curl -fsS --max-time 2 http://127.0.0.1:8503/_stcore/health | grep -qx 'ok'; then healthy=1; break; fi
    sleep 1
done
(( healthy )) || { echo 'Health check falhou.' >&2; exit 1; }
echo "Release ativa: $target"
