#!/usr/bin/env bash
# Evidencia pos-merge de um PR do dramaMuse: extrai um frame do short.mp4, roda
# OCR (tesseract eng) nele e roda os controles do harness (doctor, season em
# dry-run e verificar), guardando tudo em <saida_dir>/pr-<PR>/. Nunca publica e
# nunca chama Buffer, Cloudinary, OpenAI, Gemini ou TypeSafe; o mp4 padrao sai
# de /projetos/dramaMuse-dados (somente leitura). Idempotente: reexecutar
# sobrescreve as pecas e substitui a linha do mesmo PR em <saida_dir>/index.md.
#
# Uso: scripts/evidencia_pr.sh <PR> <saida_dir> [mp4]
#   [mp4] opcional; padrao: short.mp4 mais novo em $DRAMAMUSE_DADOS/out
#
# Saida em <saida_dir>/pr-<PR>/: frame.png, frame-ocr.txt, control-doctor.json,
# control-season.json, control-verificar.json e resumo.txt; mais uma linha em
# <saida_dir>/index.md. Exit != 0 se qualquer peca faltar.
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
HARNESS="$ROOT/.cursor/skills/verify-dramamuse/control-dramamuse"
VENV_PY="$ROOT/.venv/bin/python"
DADOS=${DRAMAMUSE_DADOS:-/projetos/dramaMuse-dados}

fail() { printf 'evidencia_pr: %s\n' "$*" >&2; exit 1; }
anota_falta() { FALTANDO="${FALTANDO}${FALTANDO:+, }$1"; }

[ "$#" -ge 2 ] && [ "$#" -le 3 ] \
    || fail 'uso: evidencia_pr.sh <PR> <saida_dir> [mp4]'
PR=$1
SAIDA=$2
MP4_ARG=${3:-}
printf '%s' "$PR" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9_-]{0,61}$' \
    || fail "PR invalido: use [A-Za-z0-9_-] (ate 62) comecando por letra ou digito"
[ -n "$SAIDA" ] || fail 'saida_dir vazio'
RUN_ID="pr$PR"

[ -x "$HARNESS" ] || fail "harness ausente ou sem permissao: $HARNESS"

# Resolve os caminhos antes de cd: caminhos relativos valem para o cwd do chamador.
SAIDA_ABS=$(readlink -m -- "$SAIDA")
case "$SAIDA_ABS" in
    /projetos/dramaMuse-prod|/projetos/dramaMuse-prod/*|\
    /projetos/dramaMuse-dados|/projetos/dramaMuse-dados/*)
        fail "recuso escrever em $SAIDA_ABS: producao e dados sao somente leitura" ;;
esac
if [ -n "$MP4_ARG" ]; then
    MP4=$(readlink -m -- "$MP4_ARG")
else
    MP4=$(find "$DADOS/out" -type f -name short.mp4 -printf '%T@ %p\n' 2>/dev/null \
          | sort -n | tail -n 1 | cut -d' ' -f2-) || true
    [ -n "$MP4" ] || fail "nenhum short.mp4 em $DADOS/out; passe [mp4]"
fi
[ -f "$MP4" ] || fail "mp4 nao encontrado: $MP4"

if [ -e "$SAIDA_ABS" ] && [ ! -d "$SAIDA_ABS" ]; then
    fail "$SAIDA_ABS existe e nao e uma pasta"
fi
mkdir -p -- "$SAIDA_ABS"
OUT="$SAIDA_ABS/pr-$PR"
if [ -e "$OUT" ] && [ ! -d "$OUT" ]; then
    fail "$OUT existe e nao e uma pasta"
fi
mkdir -p -- "$OUT"
# Pecas antigas saem antes: o pacote e sempre o desta execucao.
rm -f -- "$OUT/frame.png" "$OUT/frame-ocr.txt" "$OUT/control-doctor.json" \
        "$OUT/control-season.json" "$OUT/control-verificar.json" "$OUT/resumo.txt"

TMP=$(mktemp -d /tmp/evidencia-pr-XXXXXX)
trap 'rm -rf -- "$TMP"' EXIT
FALTANDO=""

# Copia para o scratch: o harness recusa mp4 sob /projetos/dramaMuse-*.
cp -- "$MP4" "$TMP/short.mp4"
SHA=$(sha256sum -- "$TMP/short.mp4" | cut -d' ' -f1)
BYTES=$(stat -c %s -- "$TMP/short.mp4")
GIT_SHA=$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo sem-git)

cd -- "$ROOT"

LAUNCH_LINE="control-dramamuse launch: nao precisou (venv presente)"
if [ ! -x "$ROOT/.venv/bin/dramamuse" ]; then
    set +e
    "$HARNESS" launch > "$TMP/launch.json" 2> "$TMP/launch.err"
    rc=$?
    set -e
    LAUNCH_LINE="control-dramamuse launch: exit $rc"
    if [ "$rc" -ne 0 ]; then
        if [ -s "$TMP/launch.err" ]; then cat -- "$TMP/launch.err" >&2; fi
        fail "control-dramamuse launch falhou (exit $rc)"
    fi
fi

set +e
FF_T=1.0
ffmpeg -hide_banner -loglevel error -nostdin -y -ss "$FF_T" -i "$TMP/short.mp4" \
    -frames:v 1 -an "$TMP/frame.png" 2> "$TMP/ffmpeg.err"
EC_FF=$?
if [ "$EC_FF" -ne 0 ] || [ ! -s "$TMP/frame.png" ]; then
    FF_T=0.0
    ffmpeg -hide_banner -loglevel error -nostdin -y -ss "$FF_T" -i "$TMP/short.mp4" \
        -frames:v 1 -an "$TMP/frame.png" 2>> "$TMP/ffmpeg.err"
    EC_FF=$?
fi
EC_OCR=NA
if [ "$EC_FF" -eq 0 ] && [ -s "$TMP/frame.png" ] \
    && cp -- "$TMP/frame.png" "$OUT/frame.png"; then
    tesseract "$TMP/frame.png" stdout -l eng > "$TMP/frame-ocr.txt" 2> "$TMP/tesseract.err"
    EC_OCR=$?
    if [ "$EC_OCR" -eq 0 ]; then
        cp -- "$TMP/frame-ocr.txt" "$OUT/frame-ocr.txt"
    fi
fi

"$HARNESS" doctor > "$TMP/control-doctor.json" 2> "$TMP/control-doctor.err"
EC_DOCTOR=$?
# Idempotencia: scratch de execucao anterior do mesmo run-id quebraria o season.
"$HARNESS" cleanup --run-id "$RUN_ID" > /dev/null 2>&1
"$HARNESS" season --dry-run --scaffold minimal --run-id "$RUN_ID" \
    > "$TMP/control-season.json" 2> "$TMP/control-season.err"
EC_SEASON=$?
"$HARNESS" cleanup --run-id "$RUN_ID" \
    > "$TMP/control-cleanup.json" 2> "$TMP/control-cleanup.err"
EC_CLEANUP=$?
"$HARNESS" verificar --mp4 "$TMP/short.mp4" \
    > "$TMP/control-verificar.json" 2> "$TMP/control-verificar.err"
EC_VERIFICAR=$?
set -e

# O harness so aceita --evidence dentro da pasta evidence/ do repo (e recusa
# mp4 sob /projetos); por isso nao passamos --evidence e o stdout capturado
# (JSON valido) e a prova versionada aqui.
copia_control() {
    if [ -s "$TMP/$1" ] \
        && "$VENV_PY" -c 'import json,sys;json.load(open(sys.argv[1]))' "$TMP/$1" 2>/dev/null; then
        cp -- "$TMP/$1" "$OUT/$1"
    else
        anota_falta "$1"
    fi
}
copia_control control-doctor.json
copia_control control-season.json
copia_control control-verificar.json
[ -s "$OUT/frame.png" ] || anota_falta frame.png
if [ "$EC_OCR" != 0 ] || [ ! -f "$OUT/frame-ocr.txt" ]; then
    anota_falta frame-ocr.txt
fi

ok_de() {
    if [ -s "$TMP/$1" ]; then
        "$VENV_PY" -c 'import json,sys;print(str(json.load(open(sys.argv[1])).get("ok")).lower())' \
            "$TMP/$1" 2>/dev/null || printf 'NA'
    else
        printf 'NA'
    fi
}

{
    printf 'evidencia do PR #%s\n' "$PR"
    printf 'gerado: %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S UTC')"
    printf 'repo: %s (git %s)\n' "$ROOT" "$GIT_SHA"
    printf 'mp4: %s\n' "$MP4"
    printf 'mp4 sha256: %s\n' "$SHA"
    printf 'mp4 bytes: %s\n' "$BYTES"
    printf '%s\n' "$LAUNCH_LINE"
    if [ -z "$FALTANDO" ]; then
        printf 'resultado: completo\n'
    else
        printf 'resultado: INCOMPLETO (faltando: %s)\n' "$FALTANDO"
    fi
    printf 'harness ok: doctor=%s season=%s verificar=%s\n' \
        "$(ok_de control-doctor.json)" "$(ok_de control-season.json)" \
        "$(ok_de control-verificar.json)"
    printf 'exit codes:\n'
    printf '  ffmpeg frame (t=%ss): %s\n' "$FF_T" "$EC_FF"
    printf '  tesseract eng: %s\n' "$EC_OCR"
    printf '  control-dramamuse doctor: %s\n' "$EC_DOCTOR"
    printf '  control-dramamuse season (run-id %s): %s\n' "$RUN_ID" "$EC_SEASON"
    printf '  control-dramamuse cleanup: %s\n' "$EC_CLEANUP"
    printf '  control-dramamuse verificar: %s\n' "$EC_VERIFICAR"
    printf 'primeiras linhas do OCR:\n'
    linhas=$({ grep -v '^[[:space:]]*$' "$TMP/frame-ocr.txt" 2>/dev/null || true; } \
             | head -n 5)
    if [ -n "$linhas" ]; then
        printf '%s\n' "$linhas" | sed 's/^/  /'
    else
        printf '  (sem texto)\n'
    fi
} > "$TMP/resumo.txt"
cp -- "$TMP/resumo.txt" "$OUT/resumo.txt"

STAMP=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
OCR_LINHA=$({ grep -v '^[[:space:]]*$' "$TMP/frame-ocr.txt" 2>/dev/null || true; } | head -n 1)
OCR_LINHA=$(printf '%s' "${OCR_LINHA:-}" | sed 's/^[[:space:]]*//')
LINHA="- pr-$PR/ · $STAMP · mp4 $(basename -- "$MP4") · sha256 ${SHA:0:12}"
LINHA="$LINHA · verificar exit $EC_VERIFICAR · OCR: ${OCR_LINHA:-vazio}"
if [ -n "$FALTANDO" ]; then
    LINHA="$LINHA · INCOMPLETO ($FALTANDO)"
fi
if [ -f "$SAIDA_ABS/index.md" ]; then
    grep -vF -- "- pr-$PR/ " "$SAIDA_ABS/index.md" > "$TMP/index.md" || true
    mv -- "$TMP/index.md" "$SAIDA_ABS/index.md"
fi
printf '%s\n' "$LINHA" >> "$SAIDA_ABS/index.md"

if [ -n "$FALTANDO" ]; then
    printf 'evidencia_pr: INCOMPLETO; faltando: %s\n' "$FALTANDO" >&2
    exit 1
fi
printf 'evidencia_pr: pronto em %s\n' "$OUT"
