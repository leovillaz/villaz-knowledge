#!/usr/bin/env bash
# Constrói uma release imutável a partir de um commit completo, sem ativá-la.
set -Eeuo pipefail
umask 077
[[ $# == 2 ]] || { echo 'Uso: build-release.sh COMMIT_COMPLETO DIRETORIO_RELEASES' >&2; exit 2; }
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
"$py" - "$stage/deploy/requirements-lock.txt" <<'PY'
import pathlib, re, sys
lines = pathlib.Path(sys.argv[1]).read_text().splitlines()
names = []
for line in lines:
    if not re.fullmatch(r'[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+', line):
        raise SystemExit('Lock contém requisito sem versão fixa')
    names.append(re.sub(r'[-_.]+', '-', line.split('==')[0]).lower())
if not names or len(names) != len(set(names)):
    raise SystemExit('Lock vazio ou com dependência duplicada')
PY
"$py" -m pip install --only-binary=:all: --no-deps -r "$stage/deploy/requirements-lock.txt"
# Sem resolução externa nesta etapa: todas as dependências do extra devem estar no lock.
(cd "$stage" && "$py" -m pip install --no-index --no-build-isolation '.[web]')
name=$("$py" -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["name"])' "$stage/pyproject.toml")
"$py" -m pip show "$name" >/dev/null
"$py" -m pip check
(cd "$stage" && "$py" -m unittest discover -s tests)
printf '%s\n' "$commit" > "$stage/.release-commit"
trap - EXIT
printf 'Release pronta: %s\n' "$target"
