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
SEL=$("$PY" -m dramamuse.turno "$EP")
echo "$SEL"
ACAO=$(printf '%s' "$SEL" | cut -d' ' -f1)
agendar() {
    # 3 = espera pelo Marcos (auto_agendar.CODIGO_ESPERA): nao e erro do turno.
    rc=0
    "$PY" -m dramamuse.auto_agendar "out/$1" || rc=$?
    if [ "$rc" -eq 3 ]; then
        rc=0
    fi
    return "$rc"
}
pendentes() {
    # Depois do episodio do turno, no maximo um avulso aprovado pendente.
    # O shell so chama: a decisao e o rc moram em dramamuse.pendentes, e uma
    # falha dele nunca muda o rc do turno.
    "$PY" -m dramamuse.pendentes out --exceto "$EP" || true
}
se_dry() {
    if [ "${DRAMAMUSE_EN_DRY:-0}" = "1" ]; then
        echo "dry-run: sem geracao nem publicação"
        exit 0
    fi
}
case "$ACAO" in
    AGENDAR)
        se_dry
        rc=0
        agendar "$EP" || rc=$?
        pendentes
        exit "$rc" ;;
    NADA)
        pendentes
        exit 0 ;;
    FALHA)
        pendentes
        exit 1 ;;
    REVERIFICAR)
        se_dry
        if "$DRAMAMUSE" --verificar "out/$EP"; then
            echo "REVERIFICADO: $DADOS/out/$EP/short.mp4"
            rc=0
            agendar "$EP" || rc=$?
            pendentes
            exit "$rc"
        fi ;;
    GERAR) se_dry ;;
    *) echo "FALHA: seleção inválida"; exit 1 ;;
esac
set +e
"$DRAMAMUSE" --modelar --tema "$EP" --out out
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "FALHA: geracao avulsa $EP saiu com codigo $rc"
    pendentes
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
    pendentes
    exit "$rc"
fi
echo "APROVADO: $DADOS/$PASTA/short.mp4"
rc=0
agendar "$EP" || rc=$?
pendentes
exit "$rc"
