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
set -euo pipefail

TENTATIVAS=3
TEMPO_UPDATE=45   # segundos para apt-get update
TEMPO_INSTALL=95  # segundos para apt-get install
PACOTES=(ffmpeg fonts-dejavu-core)
# Retries cobre falha pontual de conexão; Timeout=20 corta download pendurado.
OPCOES_APT=(-o Acquire::Retries=3 -o Acquire::http::Timeout=20)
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
