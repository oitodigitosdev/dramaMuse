"""O script da CI tira do caminho a fonte apt de terceiro e mantém o Ubuntu.

Roda `scripts/ci_instala_ffmpeg.sh` offline: diretório de fontes falso
(`DRAMAMUSE_APT_DIR`) e `apt-get`/`sudo` falsos no PATH. Nada de rede.
"""
from pathlib import Path
import os
import shutil
import subprocess

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "ci_instala_ffmpeg.sh"

UBUNTU_SOURCES = """\
Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-security
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
"""

MICROSOFT_LIST = """\
deb [arch=amd64,arm64,armhf signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/ubuntu/24.04/prod noble main
"""

TERCEIRO_SOURCES = """\
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
"""

# Ferramentas reais que o script usa; o PATH do teste é só este diretório mais
# os fakes, para um ffmpeg do sistema não fazer o script sair cedo.
FERRAMENTAS = [
    "bash", "env", "timeout", "mktemp", "grep", "sed", "tr", "mv", "basename",
    "seq", "id", "cat", "ls", "chmod", "mkdir", "dirname", "rm", "head", "tail",
    "sort", "dpkg",
]

APT_FAKE = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "$FAKE_APT_LOG"
case "${1:-}" in
  update)
    { ls "$DRAMAMUSE_APT_DIR/sources.list.d" || true; } > "$FAKE_APT_VISTOS"
    ;;
  install)
    for pacote in ffmpeg ffprobe; do
      printf '#!/bin/sh\\nexit 0\\n' > "$FAKE_BIN/$pacote"
      chmod +x "$FAKE_BIN/$pacote"
    done
    ;;
esac
"""

SUDO_FAKE = """#!/usr/bin/env bash
exec "$@"
"""


def _sandbox(tmp_path: Path) -> Path:
    binario = tmp_path / "bin"
    binario.mkdir()
    for ferramenta in FERRAMENTAS:
        real = shutil.which(ferramenta)
        if real:
            (binario / ferramenta).symlink_to(real)
    for nome, corpo in (("apt-get", APT_FAKE), ("sudo", SUDO_FAKE)):
        alvo = binario / nome
        alvo.write_text(corpo, encoding="utf-8")
        alvo.chmod(0o755)
    return binario


def _rodar(tmp_path: Path, fontes: dict[str, str], arquivos_ja_presentes=()) -> dict:
    binario = _sandbox(tmp_path)
    for nome in arquivos_ja_presentes:
        alvo = binario / nome
        alvo.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        alvo.chmod(0o755)

    apt = tmp_path / "apt"
    apt_lista = apt / "sources.list.d"
    apt_lista.mkdir(parents=True)
    for nome, conteudo in fontes.items():
        (apt_lista / nome).write_text(conteudo, encoding="utf-8")

    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    log = tmp_path / "apt.log"
    vistos = tmp_path / "apt-vistos.txt"
    env = {
        "PATH": str(binario),
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(tmpdir),
        "DRAMAMUSE_APT_DIR": str(apt),
        "FAKE_BIN": str(binario),
        "FAKE_APT_LOG": str(log),
        "FAKE_APT_VISTOS": str(vistos),
    }
    (tmp_path / "home").mkdir()

    resultado = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True, text=True, env=env, timeout=120, check=False,
    )
    return {
        "resultado": resultado,
        "log": log.read_text(encoding="utf-8") if log.exists() else "",
        "vistos": vistos.read_text(encoding="utf-8") if vistos.exists() else "",
        "lista": apt_lista,
    }


@pytest.mark.parametrize(
    "nome,conteudo",
    [
        ("microsoft-prod.list", MICROSOFT_LIST),
        ("docker.list", "deb [arch=amd64] https://download.docker.com/linux/ubuntu noble stable\n"),
        ("docker.sources", TERCEIRO_SOURCES),
    ],
)
def test_fonte_de_terceiro_sai_do_caminho_e_ubuntu_fica(tmp_path, nome, conteudo):
    saida = _rodar(tmp_path, {"ubuntu.sources": UBUNTU_SOURCES, nome: conteudo})

    assert saida["resultado"].returncode == 0, saida["resultado"].stderr
    # No momento do update, o Ubuntu estava lá e o terceiro tinha saído.
    assert "ubuntu.sources" in saida["vistos"]
    assert nome not in saida["vistos"].split()
    # update e install rodaram de verdade (fakes).
    assert "update" in saida["log"].split()[0]
    assert "install" in saida["log"]
    # Fora da CI a máquina não fica alterada: a fonte volta ao sair.
    assert (saida["lista"] / nome).read_text(encoding="utf-8") == conteudo
    assert (saida["lista"] / "ubuntu.sources").is_file()


def test_sem_fonte_de_terceiro_nada_muda(tmp_path):
    saida = _rodar(tmp_path, {"ubuntu.sources": UBUNTU_SOURCES})

    assert saida["resultado"].returncode == 0, saida["resultado"].stderr
    assert "ubuntu.sources" in saida["vistos"]
    assert (saida["lista"] / "ubuntu.sources").is_file()
    # Um arquivo que mistura Ubuntu e terceiro fica como está: mover tiraria o Ubuntu junto.
    assert sorted(p.name for p in saida["lista"].iterdir()) == ["ubuntu.sources"]


def test_arquivo_misto_nao_e_movido(tmp_path):
    misto = "deb https://packages.microsoft.com/ubuntu/24.04/prod noble main\n" \
            "deb http://archive.ubuntu.com/ubuntu noble main\n"
    saida = _rodar(tmp_path, {"misto.list": misto})

    assert saida["resultado"].returncode == 0, saida["resultado"].stderr
    assert "misto.list" in saida["vistos"]
    assert (saida["lista"] / "misto.list").is_file()


def test_ffmpeg_presente_nao_toca_no_apt(tmp_path):
    saida = _rodar(tmp_path, {"microsoft-prod.list": MICROSOFT_LIST},
                   arquivos_ja_presentes=("ffmpeg", "ffprobe"))

    assert saida["resultado"].returncode == 0, saida["resultado"].stderr
    assert saida["log"] == ""
    assert os.path.exists(saida["lista"] / "microsoft-prod.list")
