#!/bin/sh
# PROPOSTA (nao instalada nesta leva): o job ja usa temporada.preparar_geracao.
# Se o arquivo do episodio nao tiver `## Roteiro EN` mas tiver
# `## Roteiro dos gates`, a instalacao futura deve travar as falas de
# fabrica.roteiro_dos_gates como narracao (aprovado_pelos_gates, NAO aprovado
# pelo Jarvis) e so cair no LLM se essa secao nao existir. Nao implementado em
# temporada.py aqui, para nao confundir aprovacao do Jarvis.
# Job das 20:30 BRT (30 23 UTC).
# Gera o unico episodio que o segundo cerebro marca como proximo, no perfil
# en_folclore (voz Gemini quando GEMINI_API_KEY existe) e confere o video com
# dramamuse --verificar. SO GERA: nao chama --publicar, nao toca Buffer, nao cria
# publicacao.json. Publicar e passo separado e manual: o primeiro "pode ir para o
# ar" de cada episodio e do Jarvis, depois da auditoria em PT do video EN.
# (Ate 2026-10-06 este job publicava com --publicar --agendar 21:00 BRT.)
# Nao le temas.txt. Nao gera nao-produzido, avaliacao ou na fila (E10/E11).
# Nao regera um id com historico de publicacao (estado PUBLICACAO_*) nem um id ja gerado
# e com recibo integral atual (JA_GERADO): nao gasta de
# novo nem sobrescreve o short.mp4 em auditoria. Para regerar, mova a pasta.
# Exit != 0 do dramamuse ou do --verificar sai com o mesmo codigo e linha FALHA.
# DRAMAMUSE_EN_DRY=1 imprime o seletor e sai: sem LLM, imagem, TTS ou Buffer.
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
from dramamuse import tts_gemini

ct = perfil_ativo()
if ct.nome != "en_folclore" or not ct.tomadas:
    sys.stderr.write(f"perfil ativo {ct.nome!r} nao e en_folclore\n")
    sys.exit(1)
try:
    prep = preparar_geracao()
except Recusa as exc:
    texto = str(exc)
    # Nada proximo e episodio no ar: nao mexe. Ilegivel e pulo bloqueado
    # continuam recusa (exit 1). Nao gera, nao publica.
    if "nenhum arquivo com status proximo" in texto:
        from dramamuse.temporada import ler_temporada
        no_ar = [e for e in ler_temporada() if e.classe in ("no_ar", "agendado")]
        if no_ar:
            partes = " ".join(f"{e.id}=no_ar" for e in no_ar)
            sys.stdout.write(
                f"PULADO {partes} NADA_A_GERAR no ar nao e escolhido, nao gera, nao publica\n"
            )
            sys.exit(0)
    sys.stderr.write(f"recusa: {exc}\n")
    sys.exit(1)
ep = prep.episodio
if ep.id == "s01e11" or ep.classe != "proximo":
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
    SELECIONADO\ *)
        ;;
    *)
        echo "$(date -Is) FALHA: seletor nao devolveu episodio"
        exit 1
        ;;
esac

if [ "${DRAMAMUSE_EN_DRY:-}" = "1" ]; then
    echo "$(date -Is) dry-run: sem geracao, sem imagem, sem TTS, sem Buffer"
    # OIT-28: gate da capa em shadow sobre uma pasta ja gerada (prova; nunca reprova)
    if [ -n "${DRAMAMUSE_GATE_CAPA_PASTA:-}" ]; then
        timeout 300 "$PY" -m dramamuse.gate_capa "$DRAMAMUSE_GATE_CAPA_PASTA" || true
    fi
    exit 0
fi

EP=$(echo "$SEL" | cut -d' ' -f2)
echo "$(date -Is) gerando episodio EN $EP (so gera: sem --publicar, sem Buffer)"
# Arquivo inexistente de proposito: o perfil EN nao le a fila. Se o perfil
# cair para PT, o open falha em vez de consumir temas.txt.
set +e
"$DRAMAMUSE" --temas "$DADOS/temas-en-nao-usar.txt" --out out --limite 1
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: geracao EN $EP saiu com codigo $rc (motivo nas linhas acima); nada publicado"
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
    exit 1
fi

set +e
"$DRAMAMUSE" --verificar "$PASTA"
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
    echo "$(date -Is) FALHA: --verificar reprovou $DADOS/$PASTA (codigo $rc); nao vai ao ar"
    exit "$rc"
fi
if [ -e "$PASTA/publicacao.json" ]; then
    echo "$(date -Is) FALHA: $DADOS/$PASTA/publicacao.json existe; este job so gera"
    exit 1
fi
# OIT-28: gate da capa/frame0 em SHADOW: so registra em out/gate-capa.jsonl
# e no job.log; nunca reprova nem muda o exit. Desligar: DRAMAMUSE_GATE_CAPA=0.
timeout 300 "$PY" -m dramamuse.gate_capa "$PASTA" "$EP" || true
echo "$(date -Is) episodio EN $EP gerado e verificado em $DADOS/$PASTA/short.mp4; publicacao aguarda pode ir do Jarvis (auditoria PT antes)"
