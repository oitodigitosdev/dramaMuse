#!/bin/sh
# Job diario do DramaMuse: 1 episodio por rodada (fila em temas.txt) e
# publicacao simultanea no Buffer (YouTube/Instagram/TikTok) agendada para as
# 21h de America/Sao_Paulo. Cron (20h30 BRT, UTC-3 fixo), ver DEPLOY.md:
#   30 23 * * * DRAMAMUSE_DADOS=/projetos/dramaMuse-dados /projetos/dramaMuse-prod/scripts/job_diario.sh >> /projetos/dramaMuse-dados/out/job.log 2>&1
# O codigo vem do checkout onde este script esta; fila, historico, musica/,
# out/, .env e chaves vem de DRAMAMUSE_DADOS (padrao: o proprio checkout).
set -e
APP=$(cd "$(dirname "$0")/.." && pwd)
DRAMAMUSE="$APP/.venv/bin/dramamuse"
cd "${DRAMAMUSE_DADOS:-$APP}"

exec 9>/tmp/dramamuse.lock
if ! flock -w 900 9; then
    echo "$(date -Is) FALHA: deploy segurou o lock por 15 min; job nao rodou"
    exit 1
fi

if [ ! -s temas.txt ]; then
    echo "$(date -Is) fila de temas vazia — nada a fazer"
    exit 0
fi

if [ "$(wc -l < temas.txt)" -lt 2 ]; then
    "$DRAMAMUSE" --abastecer-temas 5
fi

TEMA=$(head -1 temas.txt)
AGUARDAR=$(TZ=America/Sao_Paulo date -d 'today 21:00' --iso-8601=seconds)
echo "$(date -Is) gerando episodio sem publicar"

if ! "$DRAMAMUSE" --temas temas.txt --out out --limite 1; then
    echo "$(date -Is) FALHA: episodio nao gerado; tema mantido na fila"
    exit 1
fi

EP=$(find out -name short.mp4 -printf '%T@ %h\n' | sort -n | tail -1 | cut -d' ' -f2-)
if [ -z "$EP" ]; then
    echo "$(date -Is) FALHA: geracao nao deixou short.mp4; tema mantido na fila"
    exit 1
fi

echo "$(date -Is) publicando episodio ja gerado em $EP para $AGUARDAR"
if ! "$DRAMAMUSE" --publicar --episodio "$EP" --agendar "$AGUARDAR"; then
    echo "$(date -Is) FALHA: episodio nao publicado; tema mantido na fila"
    exit 1
fi

printf '%s\n' "$TEMA" >> temas_historico.txt
sed -i '1d' temas.txt
echo "$(date -Is) tema consumido; temas na fila: $(wc -l < temas.txt)"
