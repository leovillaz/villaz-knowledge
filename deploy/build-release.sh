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
trap 'rm -rf -- "$stage"' EXIT
# git archive ignora alterações locais e só exporta arquivos do commit especificado.
git -C "$repo" archive "$commit" | tar -x -C "$stage"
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
