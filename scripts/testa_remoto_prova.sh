#!/usr/bin/env bash
# Prova de ponta a ponta do executor remoto de teste (.github/workflows/testa-remoto.yml).
# Monta uma arvore minima, cifra, sobe numa release rascunho, dispara o workflow,
# baixa/decifra a saida, confere e limpa release e tag.
set -euo pipefail

: "${TESTA_CHAVE:?defina TESTA_CHAVE no ambiente}"
for cmd in gh openssl zstd tar; do
  command -v "$cmd" >/dev/null || { echo "falta o comando: $cmd" >&2; exit 1; }
done

ID="prova-$(date +%s)-$$"
TAG="testa-$ID"
TRAB="$(mktemp -d)"

limpar() {
  gh release delete "$TAG" --cleanup-tag -y >/dev/null 2>&1 || true
  rm -rf "$TRAB"
}
trap limpar EXIT

ARVORE="$TRAB/arvore"
mkdir -p "$ARVORE/.testa"
printf '%s\n' 'echo ok > out.txt' > "$ARVORE/.testa/comando.sh"
printf '%s\n' '.' > "$ARVORE/.testa/cwd"
printf '%s\n' 'out.txt' > "$ARVORE/.testa/traz"

tar -C "$ARVORE" -cf "$TRAB/entrada.tar" .
zstd -q -f "$TRAB/entrada.tar" -o "$TRAB/entrada.tar.zst"
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -pass env:TESTA_CHAVE \
  -in "$TRAB/entrada.tar.zst" -out "$TRAB/entrada.tar.zst.enc"

gh release create "$TAG" "$TRAB/entrada.tar.zst.enc" \
  --draft --title "testa $ID" --notes "executor remoto testa"

gh workflow run testa-remoto.yml -f id="$ID" -f timeout_min=30

RUN_ID=""
for _ in $(seq 1 30); do
  RUN_ID="$(gh run list --workflow testa-remoto.yml --event workflow_dispatch \
    --limit 30 --json databaseId,displayTitle \
    --jq ".[] | select(.displayTitle == \"testa $ID\") | .databaseId" | head -n1)"
  [ -n "$RUN_ID" ] && break
  sleep 5
done
[ -n "$RUN_ID" ] || { echo "run nao encontrado" >&2; exit 1; }

gh run watch "$RUN_ID" --exit-status

SAIDA="$TRAB/saida"
mkdir -p "$SAIDA"
gh release download "$TAG" -p saida.tar.zst.enc -D "$SAIDA"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -pass env:TESTA_CHAVE \
  -in "$SAIDA/saida.tar.zst.enc" -out "$SAIDA/saida.tar.zst"
zstd -d -q -f "$SAIDA/saida.tar.zst" -o "$SAIDA/saida.tar"
EXTRACAO="$SAIDA/extraido"
mkdir -p "$EXTRACAO"
tar -xf "$SAIDA/saida.tar" -C "$EXTRACAO"

RC="$(cat "$EXTRACAO/rc.txt")"
if [ "$RC" != "0" ]; then
  echo "rc=$RC" >&2
  cat "$EXTRACAO/saida.log" >&2
  exit 1
fi
CONTEUDO="$(cat "$EXTRACAO/out.txt")"
if [ "$CONTEUDO" != "ok" ]; then
  echo "out.txt inesperado: $CONTEUDO" >&2
  exit 1
fi

echo "prova ok: rc=$RC out.txt=$CONTEUDO"
