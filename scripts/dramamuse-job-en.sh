#!/bin/sh
# Dois turnos por dia (manha/noite): gera, verifica e agenda no proximo horario livre.
# Uso: dramamuse-job-en.sh manha|noite
# DRAMAMUSE_AUTO_AGENDAR=0 no ambiente so gera e verifica.
set -eu
TURNO="${1:-}"
case "$TURNO" in
    manha|noite) ;;
    *) echo "FALHA: turno invalido (use manha ou noite)"; exit 1 ;;
esac
APP=/projetos/dramaMuse-prod
DADOS="${DRAMAMUSE_DADOS:-/projetos/dramaMuse-dados}"
export DRAMAMUSE_DADOS="$DADOS"
export DRAMAMUSE_PERFIL="${DRAMAMUSE_PERFIL:-en_folclore}"
export DRAMAMUSE_CAPA="${DRAMAMUSE_CAPA:-1}"
export DRAMAMUSE_AUTO_AGENDAR="${DRAMAMUSE_AUTO_AGENDAR:-1}"
# O modelado segue o viral: ~20 cenas de voz e ~35 imagens com retentativas passam de 100.
export DRAMAMUSE_MAX_REQUESTS="${DRAMAMUSE_MAX_REQUESTS:-300}"
if [ "$DRAMAMUSE_PERFIL" != "en_folclore" ]; then
    echo "FALHA: este job so roda en_folclore"
    exit 1
fi
PY="$APP/.venv/bin/python"
DRAMAMUSE="$APP/.venv/bin/dramamuse"
# O identificador fica fixo mesmo se a execucao cruzar meia-noite.
EP="avulso-$(TZ=America/Sao_Paulo date +%F)-$TURNO"
cd "$DADOS"
exec 9>/tmp/dramamuse.lock
if ! flock -w 900 9; then
    echo "FALHA: lock de job/deploy ocupado"
    exit 1
fi
SEL=$("$PY" - "$EP" <<'PY'
import sys
from pathlib import Path
from dramamuse import artifacts
from dramamuse.publicar import estado_publicacao
ident = sys.argv[1]
pasta = Path('out') / ident
estado = estado_publicacao(str(pasta))
if estado is not None:
    print('PUBLICACAO_' + estado.upper(), ident)
else:
    try:
        pronto = artifacts.verified(str(pasta)) is not None
    except RuntimeError:
        pronto = False
    print('JA_GERADO' if pronto else 'SELECIONADO', ident)
PY
)
echo "$SEL"
agendar() {
    "$PY" -m dramamuse.auto_agendar "out/$1"
}
case "$SEL" in
    JA_GERADO\ *) agendar "$(printf '%s' "$SEL" | cut -d' ' -f2)"; exit 0 ;;
    PUBLICACAO_PREPARADO\ *) agendar "$(printf '%s' "$SEL" | cut -d' ' -f2)"; exit $? ;;
    PUBLICACAO_AGENDADO\ *|PUBLICACAO_NO_AR\ *|PUBLICACAO_PUBLICADO\ *) echo "JA_AGENDADO: nada a fazer"; exit 0 ;;
    PUBLICACAO_RETIRADO\ *) echo "JA_RETIRADO: nada a fazer"; exit 0 ;;
    PUBLICACAO_*) echo "FALHA: histórico de publicação; não regero"; exit 1 ;;
    SELECIONADO\ *) ;;
    *) echo "FALHA: seleção inválida"; exit 1 ;;
esac
EP=$(printf '%s' "$SEL" | cut -d' ' -f2)
if [ "${DRAMAMUSE_EN_DRY:-0}" = "1" ]; then
    echo "dry-run: sem geracao, temporada ou publicação"
    exit 0
fi
# Video ja renderizado com verificacao vencida (deploy muda a politica): reverifica, nao regera.
if [ -f "out/$EP/short.mp4" ] && "$DRAMAMUSE" --verificar "out/$EP"; then
    echo "REVERIFICADO: $DADOS/out/$EP/short.mp4"
    agendar "$EP"
    exit 0
fi
set +e
"$DRAMAMUSE" --modelar --tema "$EP" --out out
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "FALHA: geracao avulsa $EP saiu com codigo $rc"
    exit "$rc"
fi
PASTA="out/$EP"
set +e
"$DRAMAMUSE" --verificar "$PASTA"
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "FALHA: --verificar reprovou $EP"
    "$PY" -c 'import sys; from dramamuse import aviso; aviso.enviar("dramamuse job: --verificar reprovou " + sys.argv[1] + "; nada agendado")' "$EP" || true
    exit "$rc"
fi
echo "APROVADO: $DADOS/$PASTA/short.mp4"
agendar "$EP"
