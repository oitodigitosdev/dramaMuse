#!/bin/sh
# Job diario do DramaMuse: 1 episodio por rodada (fila em temas.txt) e
# publicacao simultanea no Buffer (YouTube/Instagram/TikTok) agendada para as
# 21h de America/Sao_Paulo. Cron sugerido: 30 23 * * * (20h30 BRT, UTC-3 fixo).
set -e
cd /projetos/dramaMuse

if [ ! -s temas.txt ]; then
    echo "$(date -Is) fila de temas vazia — nada a fazer"
    exit 0
fi

AGUARDAR=$(TZ=America/Sao_Paulo date -d 'today 21:00' --iso-8601=seconds)
echo "$(date -Is) gerando episodio e agendando publicacao para $AGUARDAR"

./.venv/bin/dramamuse --temas temas.txt --out out --limite 1 \
    --publicar --canais youtube,instagram,tiktok --agendar "$AGUARDAR"

sed -i '1d' temas.txt
echo "$(date -Is) tema consumido; temas na fila: $(wc -l < temas.txt)"
