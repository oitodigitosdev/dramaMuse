#!/usr/bin/env bash
# Instala ffmpeg/ffprobe na CI sem deixar o job refém do espelho apt.
#
# O passo antigo era `apt-get install -y ffmpeg` numa tacada só: num run o
# espelho da Azure ficou lento e o job esperou 25 min até ser cancelado, e os
# recomendados baixavam pocketsphinx (27 MB) e drivers VA-API/VDPAU que nenhum
# teste usa. Aqui: --no-install-recommends, timeout por comando apt (45s update,
# 95s install, com --kill-after=15), recuperação do dpkg antes de cada nova
# tentativa e até 3 tentativas, com `apt-get update` antes de cada uma (o índice
# também pode ter vindo truncado da tentativa anterior). O passo da CI tem
# timeout-minutes: 8, que comporta com folga as 3 tentativas mais a recuperação.
#
# O runner do GitHub traz fontes apt de terceiros pré-configuradas (no ubuntu
# 24.04, packages.microsoft.com). ffmpeg/ffprobe vêm do Ubuntu e não usam esses
# repositórios, mas um deles respondendo 403/410 reprova o `apt-get update`
# inteiro. Antes do update, toda fonte que só aponta host que não é do Ubuntu
# sai do caminho para um backup e volta no fim (trap EXIT), então máquina de
# quem roda fora da CI continua com as fontes dela. Arquivo que mistura Ubuntu
# e terceiro fica como está: mover tiraria o Ubuntu junto. Para testar, dá para
# apontar o diretório com DRAMAMUSE_APT_DIR (padrão /etc/apt).
set -euo pipefail

TENTATIVAS=3
TEMPO_UPDATE=45   # segundos para apt-get update
TEMPO_INSTALL=95  # segundos para apt-get install
PACOTES=(ffmpeg fonts-dejavu-core)
# Retries cobre falha pontual de conexão; Timeout=20 corta download pendurado.
OPCOES_APT=(-o Acquire::Retries=3 -o Acquire::http::Timeout=20)
APT_DIR="${DRAMAMUSE_APT_DIR:-/etc/apt}"
export DEBIAN_FRONTEND=noninteractive

# ffmpeg e ffprobe juntos: os testes usam os dois e uma imagem de runner pode
# trazer só um deles.
tem_ffmpeg() {
  command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1
}

if tem_ffmpeg; then
  echo "ffmpeg e ffprobe já no PATH; nada a instalar"
  exit 0
fi

SUDO=()
if [ "$(id -u)" -ne 0 ]; then
  SUDO=(sudo)
fi

# Hosts citados num arquivo de fonte apt, sem comentários e em minúsculas.
hosts_da_fonte() {
  sed -E 's/#.*$//' "$1" \
    | grep -Eio 'https?://[^/[:space:]]+' \
    | sed -E 's#^https?://##I' \
    | tr '[:upper:]' '[:lower:]' || true
}

# Verdadeiro quando o arquivo tem URL e todas apontam para fora do Ubuntu.
so_fonte_de_terceiro() {
  local host algum=0 todas=1
  while IFS= read -r host; do
    [ -n "$host" ] || continue
    algum=1
    case "$host" in
      ubuntu.com|*.ubuntu.com|canonical.com|*.canonical.com) todas=0 ;;
    esac
  done < <(hosts_da_fonte "$1")
  [ "$algum" -eq 1 ] && [ "$todas" -eq 1 ]
}

FONTES_MOVIDAS=()
BACKUP_FONTES=

desativar_fontes_de_terceiro() {
  local arquivo lista
  local -a arquivos=()
  for lista in "$APT_DIR"/sources.list.d/*.list "$APT_DIR"/sources.list.d/*.sources; do
    [ -f "$lista" ] && arquivos+=("$lista")
  done
  [ "${#arquivos[@]}" -gt 0 ] || return 0
  for arquivo in "${arquivos[@]}"; do
    so_fonte_de_terceiro "$arquivo" || continue
    if [ -z "$BACKUP_FONTES" ]; then
      BACKUP_FONTES=$(mktemp -d "${TMPDIR:-/tmp}/ci-fontes-apt.XXXXXX")
    fi
    echo "fonte apt de terceiro sai do caminho: $arquivo -> $BACKUP_FONTES/"
    "${SUDO[@]}" mv -- "$arquivo" "$BACKUP_FONTES/"
    FONTES_MOVIDAS+=("$arquivo")
  done
}

restaurar_fontes_de_terceiro() {
  local arquivo
  [ "${#FONTES_MOVIDAS[@]}" -gt 0 ] || return 0
  for arquivo in "${FONTES_MOVIDAS[@]}"; do
    "${SUDO[@]}" mv -- "$BACKUP_FONTES/$(basename "$arquivo")" "$arquivo" || true
  done
}

trap restaurar_fontes_de_terceiro EXIT
desativar_fontes_de_terceiro

for tentativa in $(seq 1 "$TENTATIVAS"); do
  echo "::group::ffmpeg: tentativa ${tentativa}/${TENTATIVAS}"
  if [ "$tentativa" -gt 1 ]; then
    timeout --kill-after=10 30 "${SUDO[@]}" dpkg --configure -a || true
  fi
  # `set -e` não derruba o script dentro do if: a falha cai no aviso e na próxima volta.
  if timeout --kill-after=15 "$TEMPO_UPDATE" "${SUDO[@]}" apt-get update "${OPCOES_APT[@]}" \
    && timeout --kill-after=15 "$TEMPO_INSTALL" "${SUDO[@]}" apt-get install -y --no-install-recommends \
      "${OPCOES_APT[@]}" "${PACOTES[@]}" \
    && tem_ffmpeg; then
    echo "ffmpeg e ffprobe instalados na tentativa ${tentativa}/${TENTATIVAS}"
    echo "::endgroup::"
    exit 0
  fi
  echo "::endgroup::"
  echo "tentativa ${tentativa}/${TENTATIVAS} falhou (timeout de ${TEMPO_UPDATE}s/${TEMPO_INSTALL}s ou erro do apt); repito com apt-get update" >&2
done

echo "ERRO: ffmpeg/ffprobe não ficaram disponíveis em ${TENTATIVAS} tentativas;" \
  "o espelho apt provavelmente está instável — veja os grupos ::group:: acima" >&2
exit 1
