#!/bin/sh
# PROPOSTA (nao instalada nesta leva): o job ja usa temporada.preparar_geracao.
# Se o arquivo do episodio nao tiver `## Roteiro EN` mas tiver
# `## Roteiro dos gates`, a instalacao futura deve travar as falas de
# fabrica.roteiro_dos_gates como narracao (aprovado_pelos_gates, NAO aprovado
# pelo Jarvis) e so cair no LLM se essa secao nao existir. Nao implementado em
# temporada.py aqui, para nao confundir aprovacao do Jarvis.
# Job das 18:00 BRT (0 21 UTC). O nome do arquivo e o horario antigo ficam por historico; o cron vivo e 0 21 UTC.
# Gera o unico episodio que o segundo cerebro marca como proximo, no perfil
# en_folclore (voz Gemini quando GEMINI_API_KEY existe), confere o video com
# dramamuse --verificar e, SE PASSAR, agenda esse episodio no proximo dia livre
# da agenda (slot padrao 21:00 BRT) por `dramamuse.auto_agendar`, que chama
# `publicar.publicar_episodio(pasta, agendar=<ISO>)`: journal `publicacao.json`,
# Cloudinary e Buffer de sempre. Um episodio por dia: os dias ocupados saem dos
# journals em out/*/publicacao.json, nunca dois no mesmo dia.
# Falha de gate depois das reescritas, --verificar reprovado, journal ilegivel ou
# publicacao com historico NAO agenda: avisa no canal dramamuse-avisos
# (/root/hermes-work/rotinas-vps/avisar.sh) e sai != 0 com linha FALHA.
# DRAMAMUSE_AUTO_AGENDAR=0 desliga o agendamento (volta a so gerar e verificar).
# Nao le temas.txt. Nao gera nao-produzido, avaliacao ou na fila (E10/E11).
# Sem `Status: proximo`, o auto proximo (`dramamuse.auto_proximo`) escolhe o menor
# nao-produzido depois do ultimo produzido/no ar que tenha roteiro, julga com os
# tres juizes (deterministico + ligacao + LLM) e, so se passar, grava o roteiro
# aprovado na secao `## Roteiro dos gates`, marca `Status: proximo` e commita o
# arquivo no segundo cerebro. Depois a geracao normal roda neste mesmo run.
# Reprovar sai `FALHA_AUTO_PROXIMO <id> ...` com os scores e nao altera arquivo
# nenhum. E11-E16 (no ar) e id com historico de publicacao nunca sao escolhidos.
# DRAMAMUSE_AUTO_PROXIMO=0 desliga: volta ao PULADO NADA_A_GERAR.
# Nao regera um id com historico de publicacao (estado PUBLICACAO_*) nem um id ja gerado
# e com recibo integral atual (JA_GERADO): nao gasta de
# novo nem sobrescreve o short.mp4 em auditoria. Para regerar, mova a pasta.
# Exit != 0 do dramamuse ou do --verificar sai com o mesmo codigo e linha FALHA.
# DRAMAMUSE_EN_DRY=1 imprime o seletor e sai: sem LLM, imagem, TTS ou Buffer
# (com `AUTO_PROXIMO_DRY` quando o episodio viria do auto proximo) e imprime a
# data que o agendamento usaria (`AGENDARIA <id> <ISO>`).

set -eu
APP=/projetos/dramaMuse-prod
DADOS="${DRAMAMUSE_DADOS:-/projetos/dramaMuse-dados}"
export DRAMAMUSE_DADOS="$DADOS"
export DRAMAMUSE_PERFIL="${DRAMAMUSE_PERFIL:-en_folclore}"
export DRAMAMUSE_TEMPORADA="${DRAMAMUSE_TEMPORADA:-/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01}"
# Capa automatica (PR #51, aprovada pelo Jarvis 2026-10-08 13:57 BRT): a geracao emenda a capa
# nos ultimos 0,4 s do short.mp4 e grava capa.json; vale a partir do E14 (E13 ja agendado, intocado).
export DRAMAMUSE_CAPA="${DRAMAMUSE_CAPA:-1}"

if [ "$DRAMAMUSE_PERFIL" != "en_folclore" ]; then
    echo "$(date -Is) FALHA: DRAMAMUSE_PERFIL=$DRAMAMUSE_PERFIL; este job so roda en_folclore e nao usa temas.txt"
    exit 1
fi

PY="$APP/.venv/bin/python"
DRAMAMUSE="$APP/.venv/bin/dramamuse"
# Aviso externo (avisa.sh do rotinas-vps): Slack #dramamuse-avisos com queda para
# o Telegram. Best-effort de proposito: entrega falhando nao muda o resultado do
# job. DRAMAMUSE_AVISO=0 cala e DRAMAMUSE_AVISAR aponta outro script (teste).
# Fica aqui, e nao no venv do app, para o aviso sair mesmo com o app quebrado.
AVISAR="${DRAMAMUSE_AVISAR:-/root/hermes-work/rotinas-vps/avisar.sh}"
AVISO_CANAL="${DRAMAMUSE_AVISO_CANAL:-dramamuse-avisos}"
aviso() {
    if [ "${DRAMAMUSE_AVISO:-1}" = "0" ]; then return 0; fi
    if [ ! -x "$AVISAR" ]; then return 0; fi
    if printf '%s\n' "$*" | "$AVISAR" "$AVISO_CANAL" >/dev/null 2>&1; then
        return 0
    fi
    echo "$(date -Is) aviso nao entregue (o job segue)"
    return 0
}
cd "$DADOS"

exec 9>/tmp/dramamuse.lock
if ! flock -w 900 9; then
    echo "$(date -Is) FALHA: deploy segurou o lock por 15 min; job nao rodou"
    exit 1
fi
echo "$(date -Is) capa automatica: DRAMAMUSE_CAPA=$DRAMAMUSE_CAPA"

SEL=$("$PY" - << 'PY'
import glob
import json
import os
import sys

from dramamuse.utils import carregar_dotenv

carregar_dotenv()
from dramamuse.contrato import perfil_ativo
from dramamuse.temporada import Recusa, preparar_geracao, avaliar_saida
from dramamuse import congelados, tts_gemini

ct = perfil_ativo()
if ct.nome != "en_folclore" or not ct.tomadas:
    sys.stderr.write(f"perfil ativo {ct.nome!r} nao e en_folclore\n")
    sys.exit(1)


def nada_a_gerar():
    """Sem proximo e sem candidato: nada a gerar, exit 0 (comportamento de antes)."""
    from dramamuse.temporada import ler_temporada
    no_ar = [e for e in ler_temporada() if e.classe in ("no_ar", "agendado")]
    if no_ar:
        partes = " ".join(f"{e.id}=no_ar" for e in no_ar)
        sys.stdout.write(
            f"PULADO {partes} NADA_A_GERAR no ar nao e escolhido, nao gera, nao publica\n"
        )
        sys.exit(0)
    sys.stderr.write("recusa: nenhum episodio geravel e nenhum no ar\n")
    sys.exit(1)


try:
    prep = preparar_geracao()
except Recusa as exc:
    # Nada proximo: o auto proximo tenta alimentar a fila (sem publicar). Sem
    # candidato, ou com DRAMAMUSE_AUTO_PROXIMO=0, cai no comportamento de antes:
    # episodio no ar nao e escolhido, nao gera e nao publica.
    if "nenhum arquivo com status proximo" not in str(exc):
        sys.stderr.write(f"recusa: {exc}\n")
        sys.exit(1)
    from dramamuse import auto_proximo
    from dramamuse import aviso as aviso_externo
    if not auto_proximo.ligado():
        nada_a_gerar()
    try:
        auto = auto_proximo.rodar(
            dry_run=os.environ.get("DRAMAMUSE_EN_DRY", "") == "1")
    except auto_proximo.FalhaAuto as falha:
        sys.stderr.write(f"{falha.linha()}\n")
        aviso_externo.enviar(f"dramamuse 18:00: {falha.linha()}; "
                             "nada gerado, nada agendado")
        sys.exit(1)
    except auto_proximo.RecusaAuto as recusa_auto:
        sys.stderr.write(f"FALHA_AUTO_PROXIMO recusa: {recusa_auto}\n")
        aviso_externo.enviar(f"dramamuse 18:00: FALHA_AUTO_PROXIMO recusa: "
                             f"{recusa_auto}; nada gerado, nada agendado")
        sys.exit(1)
    if auto.get("dry_run"):
        sys.stdout.write(
            f"AUTO_PROXIMO_DRY {auto['id']} fonte={auto['fonte']} "
            "dry-run: sem LLM, sem escrita, sem geracao\n")
        sys.exit(0)
    if not auto.get("ok"):
        nada_a_gerar()
    try:
        prep = preparar_geracao()
    except Recusa as exc:
        sys.stderr.write(
            f"FALHA_AUTO_PROXIMO {auto['id']}: arquivo marcado proximo mas a "
            f"temporada recusou: {exc}\n")
        sys.exit(1)
ep = prep.episodio
if congelados.eh_congelado(ep) or ep.classe != "proximo":
    sys.stderr.write(f"recuso {ep.id} classe {ep.classe}\n")
    sys.exit(1)
if prep.anterior.classe == "nao_produzido":
    sys.stderr.write(f"recuso {ep.id}: anterior {prep.anterior.id} e lacuna\n")
    sys.exit(1)
gemini = "gemini" if tts_gemini.disponivel() else "edge-fallback"
gerado = None
for recibo in glob.glob(os.path.join("out", "*", "temporada.json")):
    pasta = os.path.dirname(recibo)
    try:
        data = json.load(open(recibo, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        continue
    if data.get("id") != ep.id:
        continue
    from dramamuse.publicar import estado_publicacao
    try:
        status = estado_publicacao(pasta)
    except (OSError, RuntimeError, ValueError) as exc:
        sys.stderr.write(f"recusa: journal invalido em {pasta}: {exc}\n")
        sys.exit(1)
    if status is not None:
        sys.stdout.write(f"PUBLICACAO_{status.upper()} {ep.id} {pasta}\n")
        sys.exit(0)
    validity = avaliar_saida(pasta, ep.id)
    if validity["terminou"]:
        gerado = pasta
if gerado:
    sys.stdout.write(f"JA_GERADO {ep.id} {gerado}\n")
    sys.exit(0)
sys.stdout.write(
    f"SELECIONADO {ep.id} {ep.classe} "
    f"anterior={prep.anterior.id}:{prep.anterior.classe} "
    f"perfil={ct.nome} voz={gemini}\n"
)
PY
)

echo "$(date -Is) $SEL"
case "$SEL" in
    PUBLICACAO_INCERTO\ *|PUBLICACAO_PARCIAL\ *|PUBLICACAO_PREPARADO\ *)
        echo "$(date -Is) FALHA: publicacao pendente exige reconciliacao; geracao bloqueada"
        aviso "dramamuse 18:00: publicacao pendente exige reconciliacao ($SEL); nada gerado, nada agendado"
        exit 1
        ;;
    PUBLICACAO_*|JA_PUBLICADO\ *)
        echo "$(date -Is) nada a publicar; esse episodio tem historico de publicacao; veja o estado observado acima"
        exit 0
        ;;
    JA_GERADO\ *)
        echo "$(date -Is) nada a gerar: ja gerado e verificado; publicacao aguarda o pode ir do Jarvis"
        exit 0
        ;;
    PULADO\ *)
        echo "$(date -Is) nada a gerar: no ar foi pulado; sem geracao, sem imagem, sem TTS, sem Buffer"
        exit 0
        ;;
    AUTO_PROXIMO_DRY\ *)
        echo "$(date -Is) dry-run do auto proximo: sem LLM, sem escrita, sem geracao"
        "$PY" -m dramamuse.auto_agendar --dry-run \
            --episodio "$(printf '%s' "$SEL" | cut -d' ' -f2)" || exit 1
        exit 0
        ;;
    SELECIONADO\ *)
        ;;
    *)
        echo "$(date -Is) FALHA: seletor nao devolveu episodio"
        exit 1
        ;;
esac

EP=$(printf '%s' "$SEL" | cut -d' ' -f2)

if [ "${DRAMAMUSE_EN_DRY:-}" = "1" ]; then
    echo "$(date -Is) dry-run: sem geracao, sem imagem, sem TTS, sem Buffer"
    "$PY" -m dramamuse.auto_agendar --dry-run --episodio "$EP" || exit 1
    # OIT-28: gate da capa em shadow sobre uma pasta ja gerada (prova; nunca reprova)
    if [ -n "${DRAMAMUSE_GATE_CAPA_PASTA:-}" ]; then
        timeout 300 "$PY" -m dramamuse.gate_capa "$DRAMAMUSE_GATE_CAPA_PASTA" || true
    fi
    exit 0
fi

echo "$(date -Is) gerando episodio EN $EP (gera, verifica e agenda)"
# Arquivo inexistente de proposito: o perfil EN nao le a fila. Se o perfil
# cair para PT, o open falha em vez de consumir temas.txt.
set +e
"$DRAMAMUSE" --temas "$DADOS/temas-en-nao-usar.txt" --out out --limite 1
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: geracao EN $EP saiu com codigo $rc (motivo nas linhas acima); nada agendado"
    aviso "dramamuse 18:00: FALHA na geracao de $EP (codigo $rc); nada agendado"
    exit "$rc"
fi

PASTA=$("$PY" - "$EP" << 'PY'
import glob
import json
import os
import sys

melhor = None
for recibo in glob.glob(os.path.join("out", "*", "temporada.json")):
    try:
        data = json.load(open(recibo, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        continue
    pasta = os.path.dirname(recibo)
    if data.get("id") != sys.argv[1] or not os.path.isfile(os.path.join(pasta, "short.mp4")):
        continue
    if melhor is None or os.path.getmtime(recibo) > os.path.getmtime(melhor):
        melhor = recibo
print(os.path.dirname(melhor) if melhor else "")
PY
)
if [ -z "$PASTA" ]; then
    echo "$(date -Is) FALHA: geracao EN $EP terminou sem out/*/temporada.json + short.mp4"
    aviso "dramamuse 18:00: $EP terminou sem out/*/temporada.json + short.mp4; nada agendado"
    exit 1
fi

set +e
"$DRAMAMUSE" --verificar "$PASTA"
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: --verificar reprovou $DADOS/$PASTA (codigo $rc); nao vai ao ar"
    aviso "dramamuse 18:00: --verificar reprovou $EP ($DADOS/$PASTA, codigo $rc); nada agendado"
    exit "$rc"
fi
# Historico de publicacao nunca e reagendado nem republicado: para este job e
# erro critico (alguem publicou a mao?), nao motivo para nova agenda.
for marca in publicacao.json publicacao-tentativa.json; do
    if [ -e "$PASTA/$marca" ]; then
        echo "$(date -Is) FALHA: $DADOS/$PASTA/$marca existe; historico de publicacao, nao reagendo"
        aviso "dramamuse 18:00: $EP ja tem $marca em $DADOS/$PASTA; nada agendado (revisar a mao)"
        exit 1
    fi
done
# OIT-28: gate da capa/frame0 em SHADOW: so registra em out/gate-capa.jsonl
# e no job.log; nunca reprova nem muda o exit. Desligar: DRAMAMUSE_GATE_CAPA=0.
timeout 300 "$PY" -m dramamuse.gate_capa "$PASTA" "$EP" || true
# Agendamento no proximo dia livre (21:00 BRT): `dramamuse.auto_agendar` chama
# publicar_episodio(agendar=ISO). Falhou: nada vai ao ar sem agenda; avisa e sai.
set +e
AGENDA=$("$PY" -m dramamuse.auto_agendar "$PASTA" 2>&1)
rc=$?
set -e
echo "$(date -Is) $AGENDA"
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: agendamento automatico de $EP reprovou (codigo $rc); nada publicado"
    aviso "dramamuse 18:00: FALHA ao agendar $EP (codigo $rc): $AGENDA"
    exit "$rc"
fi
echo "$(date -Is) episodio EN $EP gerado, verificado e na agenda em $DADOS/$PASTA/short.mp4"
