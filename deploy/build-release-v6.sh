#!/usr/bin/env bash
# Constrói release Web v6 a partir de commit completo, sem ativá-la.
set -Eeuo pipefail
umask 077
[[ $# == 2 ]] || { echo 'Uso: build-release-v6.sh COMMIT_COMPLETO DIRETORIO_RELEASES' >&2; exit 2; }
commit=$1
releases=$2
[[ $commit =~ ^[0-9a-f]{40}$ ]] || { echo 'Commit deve ser SHA-1 completo.' >&2; exit 1; }
[[ -d $releases && ! -L $releases ]] || { echo 'Diretório de releases inválido.' >&2; exit 1; }
releases=$(realpath -e -- "$releases")
repo=$(git rev-parse --show-toplevel)
[[ $(git -C "$repo" rev-parse --verify "$commit^{commit}") == "$commit" ]] || exit 1
target=$releases/$commit
[[ ! -e $target && ! -L $target ]] || { echo 'Release já existe.' >&2; exit 1; }
mkdir -- "$target"
stage=$target
tree=
trap '[[ -z $tree ]] || rm -f -- "$tree"; rm -rf -- "$stage"' EXIT
tree=$(mktemp "$releases/.git-tree.XXXXXXXX")
# git archive ignora alterações locais e só exporta arquivos do commit especificado.
git -C "$repo" archive "$commit" | tar -x -C "$stage"
# Não aceitar export-ignore, export-subst, submódulos ou arquivos diferentes do commit.
git -C "$repo" ls-tree -r -z --full-tree "$commit" > "$tree"
while IFS= read -r -d '' entry; do
    metadata=${entry%%$'\t'*}; path=${entry#*$'\t'}
    read -r mode kind expected <<< "$metadata"
    case $mode in
        100644|100755)
            [[ -f $stage/$path && ! -L $stage/$path ]] || { echo 'Arquivo versionado ausente.' >&2; exit 1; }
            [[ $mode == 100755 && -x $stage/$path || $mode == 100644 && ! -x $stage/$path ]] || { echo 'Permissões divergentes.' >&2; exit 1; }
            actual=$(git hash-object --no-filters -- "$stage/$path") ;;
        120000)
            [[ -L $stage/$path ]] || { echo 'Link versionado ausente.' >&2; exit 1; }
            actual=$(readlink -n -- "$stage/$path" | git hash-object --stdin) ;;
        *) echo 'Tipo de arquivo versionado não suportado.' >&2; exit 1 ;;
    esac
    [[ $kind == blob && $actual == "$expected" ]] || { echo 'Conteúdo versionado divergente.' >&2; exit 1; }
done < "$tree"
rm -f -- "$tree"
[[ -f $stage/pyproject.toml && -f $stage/deploy/requirements-lock.txt && -f $stage/app.py && -f $stage/tests/test_database.py ]] || { echo 'Conteúdo versionado incompleto.' >&2; exit 1; }
python3.12 -m venv "$stage/.venv"
py=$stage/.venv/bin/python
# Confere pinos e consistência entre locks (duplicatas idênticas entre locks são válidas).
locks=("$stage/deploy/requirements-lock.txt" "$stage/deploy/requirements-api-lock.txt" "$stage/deploy/requirements-test-lock.txt")
"$py" - "${locks[@]}" <<'PY'
import pathlib, re, sys
merged = {}
for file in sys.argv[1:]:
    local = set()
    for line in pathlib.Path(file).read_text().splitlines():
        if not re.fullmatch(r'[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+', line):
            raise SystemExit('Lock contém requisito sem versão fixa')
        name, version = line.split('==')
        name = re.sub(r'[-_.]+', '-', name).lower()
        if name in local or (name in merged and merged[name] != version):
            raise SystemExit('Dependência duplicada/conflitante no lock')
        local.add(name)
        merged[name] = version
    if not local:
        raise SystemExit('Lock vazio')
PY
"$py" -m pip install --only-binary=:all: --no-deps -r "${locks[0]}" -r "${locks[1]}" -r "${locks[2]}"
(cd "$stage" && "$py" -m pip install --no-index --no-build-isolation '.[web,api,test]')
name=$("$py" -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["name"])' "$stage/pyproject.toml")
"$py" -m pip show "$name" >/dev/null
"$py" -m pip check
# Nenhuma configuração de bancos operacionais deve chegar às fixtures.
for key in VILLAZ_DATABASE VILLAZ_PRD_DATABASE VILLAZ_AUTH_DATABASE VILLAZ_DEV_ROOT VILLAZ_ENV VILLAZ_API_V2_PRD VILLAZ_AUTH_ORIGIN VILLAZ_AUTH_ALLOW_HTTP VILLAZ_WEB_DIST; do unset "$key"; done
(cd "$stage" && "$py" -m unittest discover -s tests -p 'test_cp07*.py')
expected_node=$(<"$stage/frontend/.nvmrc")
[[ $(node -p 'process.versions.node') == "$expected_node" ]] || { echo 'Versão Node divergente do lock.' >&2; exit 1; }
(cd "$stage/frontend" && npm ci && VITE_VILLAZ_API_VERSION=2 npm run build -- --outDir "$stage/web-dist")
[[ -f $stage/web-dist/index.html && -d $stage/web-dist/assets && -f $stage/web-dist/branding/villaz-logo.png ]] || { echo 'Build web incompleto.' >&2; exit 1; }
rm -rf -- "$stage/frontend/node_modules"
printf '%s\n' "$commit" > "$stage/.release-commit"
printf '%s\n' 'web-v6' > "$stage/.release-profile"
trap - EXIT
printf 'Release pronta: %s\n' "$target"
