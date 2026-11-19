#!/bin/sh
# Um vídeo avulso por dia: gera, verifica e agenda no próximo dia livre (21:00 BRT).
# DRAMAMUSE_AUTO_AGENDAR=0 no ambiente só gera e verifica.
set -eu
APP=/projetos/dramaMuse-prod
DADOS="${DRAMAMUSE_DADOS:-/projetos/dramaMuse-dados}"
export DRAMAMUSE_DADOS="$DADOS"
export DRAMAMUSE_PERFIL="${DRAMAMUSE_PERFIL:-en_folclore}"
export DRAMAMUSE_CAPA="${DRAMAMUSE_CAPA:-1}"
export DRAMAMUSE_AUTO_AGENDAR="${DRAMAMUSE_AUTO_AGENDAR:-1}"
if [ "$DRAMAMUSE_PERFIL" != "en_folclore" ]; then
    echo "FALHA: este job so roda en_folclore"
    exit 1
fi
PY="$APP/.venv/bin/python"
DRAMAMUSE="$APP/.venv/bin/dramamuse"
cd "$DADOS"
exec 9>/tmp/dramamuse.lock
if ! flock -w 900 9; then
    echo "FALHA: lock de job/deploy ocupado"
    exit 1
fi
SEL=$("$PY" - <<'PY'
from pathlib import Path
from dramamuse.avulsos import tema_do_dia
from dramamuse import artifacts
from dramamuse.publicar import estado_publicacao
id = tema_do_dia()
pasta = Path('out') / id
estado = estado_publicacao(str(pasta))
if estado is not None:
    print('PUBLICACAO_' + estado.upper(), id)
else:
    try:
        pronto = artifacts.verified(str(pasta)) is not None
    except RuntimeError:
        pronto = False
    print('JA_GERADO' if pronto else 'SELECIONADO', id)
PY
)
echo "$SEL"
agendar() {
    "$PY" -m dramamuse.auto_agendar "out/$1"
}
case "$SEL" in
    JA_GERADO\ *) agendar "$(printf '%s' "$SEL" | cut -d' ' -f2)"; exit 0 ;;
    PUBLICACAO_AGENDADO\ *|PUBLICACAO_PUBLICADO\ *) echo "JA_AGENDADO: nada a fazer"; exit 0 ;;
    PUBLICACAO_*) echo "FALHA: histórico de publicação; não regero"; exit 1 ;;
    SELECIONADO\ *) ;;
    *) echo "FALHA: seleção inválida"; exit 1 ;;
esac
EP=$(printf '%s' "$SEL" | cut -d' ' -f2)
if [ "${DRAMAMUSE_EN_DRY:-0}" = "1" ]; then
    echo "dry-run: sem geracao, temporada ou publicação"
    exit 0
fi
# O identificador fica fixo mesmo se a execução cruzar meia-noite.
set +e
"$DRAMAMUSE" --tema "$EP" --out out
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "FALHA: geracao avulsa $EP saiu com codigo $rc"
    exit "$rc"
fi
PASTA="out/$EP"
"$DRAMAMUSE" --verificar "$PASTA"
echo "APROVADO: $DADOS/$PASTA/short.mp4"
agendar "$EP"
