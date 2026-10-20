#!/bin/sh
# Forma legada removida: a fila avulsa (temas.txt) nao existe mais. O app gera
# um capitulo por dia da serie The Night Road Tapes.
# O job diario vivo e /root/hermes-work/dramamuse-job-2030-en.sh
# (cron 30 23 * * * = 20:30 BRT); este script nao le temas.txt.
echo "forma legada removida: use /root/hermes-work/dramamuse-job-2030-en.sh (o job do proximo capitulo)." >&2
exit 1
