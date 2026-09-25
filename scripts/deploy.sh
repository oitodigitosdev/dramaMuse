#!/bin/sh
# Leva o checkout de producao para origin/main so se o pytest passar nele;
# se falhar, volta para a versao anterior. Sem commit novo, nao faz nada.
# Espera o job diario terminar (mesmo lock do scripts/job_diario.sh).
set -eu
PROD=${DRAMAMUSE_PROD:-/projetos/dramaMuse-prod}
REPO=${DRAMAMUSE_REPO:-https://github.com/marcoscoelhov/dramaMuse.git}
UV=$(command -v uv || echo "$HOME/.local/bin/uv")

exec 9>/tmp/dramamuse.lock
if ! flock -n 9; then
    echo "job diario em andamento; rode o deploy depois"
    exit 1
fi

[ -d "$PROD/.git" ] || git clone -q "$REPO" "$PROD"
cd "$PROD"
git fetch -q origin main
ATUAL=$(git rev-parse HEAD)
ALVO=$(git rev-parse origin/main)

instalar() {
    [ -x .venv/bin/python ] || "$UV" venv -q .venv
    "$UV" pip install -q --python .venv/bin/python -e ".[test]"
}

if [ "$ATUAL" = "$ALVO" ] && [ -x .venv/bin/dramamuse ]; then
    echo "producao ja em $(git log -1 --format='%h %s')"
    exit 0
fi

git checkout -q --detach "$ALVO"
instalar
if ! .venv/bin/pytest -q; then
    echo "pytest falhou em $(git rev-parse --short "$ALVO"); producao volta para $(git rev-parse --short "$ATUAL")"
    git checkout -q --detach "$ATUAL"
    instalar
    exit 1
fi
echo "producao em $(git log -1 --format='%h %s')"
