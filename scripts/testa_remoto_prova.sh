#!/usr/bin/env bash
# Prova de ponta a ponta do executor remoto de teste (.github/workflows/testa-remoto.yml).
# Monta uma arvore minima, cifra, sobe numa release rascunho, dispara o workflow,
# baixa/decifra a saida, confere e limpa release e tag.
# O workflow precisa existir na branch padrão main antes do primeiro dispatch.
# --ref ou TESTA_REF seleciona a versão a executar (padrão: main).
# --rc-255 comprova que a saída do comando é devolvida mesmo com esse status.
# Gere o par localmente com TESTA_CHAVE_PRIVADA=/caminho/chave.pem e
# --gerar-chaves /caminho/certificado.pem. Configure só o certificado PEM
# em TESTA_CHAVE_PUBLICA (variável ou secret do repositório).
set -euo pipefail
umask 077

: "${TESTA_CHAVE_PRIVADA:?defina o caminho local da chave privada em TESTA_CHAVE_PRIVADA}"
if [[ ${1:-} == --gerar-chaves && $# == 2 ]]; then
  if [[ $TESTA_CHAVE_PRIVADA == "$2" || -e $TESTA_CHAVE_PRIVADA || -L $TESTA_CHAVE_PRIVADA || -e $2 || -L $2 ]]; then
    echo 'Use dois caminhos novos para gerar o par.' >&2
    exit 1
  fi
  set -o noclobber
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 > "$TESTA_CHAVE_PRIVADA"
  openssl req -new -x509 -key "$TESTA_CHAVE_PRIVADA" -sha256 \
    -days 365 -subj /CN=testa > "$2"
  exit 0
fi

REF=${TESTA_REF:-main}
RC_ESPERADO=0
while (( $# )); do
  case $1 in
    --ref)
      if [[ -n ${2:-} ]]; then
        REF=$2
        shift 2
        continue
      fi
      ;;
    --rc-255)
      RC_ESPERADO=255
      shift
      continue
      ;;
  esac
  echo "Uso: $0 [--ref BRANCH] [--rc-255] ou $0 --gerar-chaves CERTIFICADO" >&2
  exit 2
done

: "${TESTA_CHAVE:?defina TESTA_CHAVE no ambiente}"
for cmd in gh openssl zstd tar; do
  command -v "$cmd" >/dev/null || { echo "falta o comando: $cmd" >&2; exit 1; }
done

if [[ ! -s $TESTA_CHAVE_PRIVADA ]] ||
   ! openssl pkey -in "$TESTA_CHAVE_PRIVADA" -check -noout >/dev/null 2>&1; then
  echo 'Chave privada local ausente ou inválida.' >&2
  exit 1
fi

REPO=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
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
printf 'echo ok > ./-out.txt\nexit %s\n' "$RC_ESPERADO" > "$ARVORE/.testa/comando.sh"
printf '%s\n' '.' > "$ARVORE/.testa/cwd"
printf '%s\n' '-out.txt' > "$ARVORE/.testa/traz"

tar -C "$ARVORE" -cf "$TRAB/entrada.tar" .
zstd -q -f "$TRAB/entrada.tar" -o "$TRAB/entrada.tar.zst"
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -pass env:TESTA_CHAVE \
  -in "$TRAB/entrada.tar.zst" -out "$TRAB/entrada.tar.zst.enc"

gh release create "$TAG" "$TRAB/entrada.tar.zst.enc" \
  --draft --title "testa $ID" --notes "executor remoto testa"

RUN_ID="$(gh api --method POST "repos/$REPO/actions/workflows/testa-remoto.yml/dispatches" \
  -f ref="$REF" -F return_run_details=true -f "inputs[id]=$ID" \
  -f 'inputs[timeout_min]=30' --jq .workflow_run_id)"
[[ $RUN_ID =~ ^[0-9]+$ ]] || { echo 'O dispatch não retornou o ID do run.' >&2; exit 1; }

RUN_RC=0
gh run watch "$RUN_ID" --exit-status || RUN_RC=$?

SAIDA="$TRAB/saida"
mkdir -p "$SAIDA"
if ! gh release download "$TAG" -p saida.tar.zst.enc -D "$SAIDA"; then
  printf 'Saída cifrada indisponível (run %s, status %s).\n' "$RUN_ID" "$RUN_RC" >&2
  exit 1
fi
openssl cms -decrypt -binary -inform DER -inkey "$TESTA_CHAVE_PRIVADA" \
  -in "$SAIDA/saida.tar.zst.enc" -out "$SAIDA/saida.tar.zst"
zstd -d -q -f "$SAIDA/saida.tar.zst" -o "$SAIDA/saida.tar"
EXTRACAO="$SAIDA/extraido"
mkdir -p "$EXTRACAO"
tar -xf "$SAIDA/saida.tar" -C "$EXTRACAO"

RC="$(cat "$EXTRACAO/rc.txt")"
if [[ -f $EXTRACAO/infra_falhou ]]; then
  echo "Erro de infraestrutura (rc=$RC)." >&2
  cat "$EXTRACAO/infra.log" >&2
  exit 1
fi
if [[ $RC != "$RC_ESPERADO" ]]; then
  echo "rc=$RC, esperado $RC_ESPERADO" >&2
  cat "$EXTRACAO/saida.log" >&2
  exit 1
fi
if (( RUN_RC != 0 )); then
  printf 'O run %s falhou com status %s.\n' "$RUN_ID" "$RUN_RC" >&2
  exit 1
fi
CONTEUDO="$(cat "$EXTRACAO/-out.txt")"
if [ "$CONTEUDO" != "ok" ]; then
  echo "-out.txt inesperado: $CONTEUDO" >&2
  exit 1
fi

echo "prova ok: rc=$RC -out.txt=$CONTEUDO"
