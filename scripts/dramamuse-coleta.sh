#!/bin/sh
# Coleta diaria dos virais para o acervo do canal; nao publica e nao gera video.
set -eu
APP=/projetos/dramaMuse-prod
DADOS="${DRAMAMUSE_DADOS:-/projetos/dramaMuse-dados}"
export DRAMAMUSE_DADOS="$DADOS"
DRAMAMUSE="$APP/.venv/bin/dramamuse"
exec 8>/tmp/dramamuse-coleta.lock
if ! flock -n 8; then
    echo "AVISO: coleta ja em andamento; nada a fazer"
    exit 0
fi
cd "$DADOS"
"$DRAMAMUSE" --coletar-virais --limite 6 "$@"
