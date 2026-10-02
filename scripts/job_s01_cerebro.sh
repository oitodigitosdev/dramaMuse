#!/bin/sh
# Job de check da S01 a partir do segundo cerebro.
# Nao publica. Nao gera S01E11 de novo. Nao gera arquivo nao-produzido.
# Nao substitui o cron de producao (30 23 * * * .../dramaMuse-prod/scripts/job_diario.sh).
#
# Cron pretendido, SO depois deste branch estar no main e o check ser o codigo
# que a VPS realmente roda. Nao instalar antes disso:
#   15 2 * * * DRAMAMUSE_DIARIO=/root/hermes-work/segundo-cerebro/diario/$(date +\%F).md /root/hermes-work/dramaMuse-pstack/scripts/job_s01_cerebro.sh >> /root/hermes-work/dramamuse-s01-check.log 2>&1
# Horario 15 2 UTC = 23:15 BRT, depois do job das 20:30, sem substituir a linha dele.
set -eu
APP=$(cd "$(dirname "$0")/.." && pwd)
PY="$APP/.venv/bin/python"
if [ ! -x "$PY" ]; then
    PY=python3
fi
PASTA="${DRAMAMUSE_TEMPORADA:-/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01}"
DIARIO="${DRAMAMUSE_DIARIO:-}"
OUT="${DRAMAMUSE_S01_OUT:-$APP/out-s01-check}"

# Geracao real fica desligada de proposito: o CLI do main recusa EN sem
# --dry-run enquanto o TTS do PR 12 nao estiver mergeado, e este job nunca
# passa publicacao no Buffer. DRAMAMUSE_S01_GERAR=dry-run liga so o dry-run offline.
EXTRA=""
if [ "${DRAMAMUSE_S01_GERAR:-}" = "dry-run" ]; then
    EXTRA="--gerar --out $OUT"
fi

if [ -n "$DIARIO" ]; then
    exec "$PY" "$APP/scripts/checar_s01.py" --pasta "$PASTA" --diario "$DIARIO" $EXTRA
fi
exec "$PY" "$APP/scripts/checar_s01.py" --pasta "$PASTA" $EXTRA
