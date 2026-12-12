"""Robustez de `dramamuse.medir_render` com processos ffmpeg (offline).

Cobre o que nao depende de video real: stderr volumoso sem deadlock, timeout
com subprocesso recolhido e falha explicita, e dicas de dimensoes sem ffprobe.
"""
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from dramamuse import medir_render as MODULO


def _ffmpeg_falso(tmp_path: Path, corpo: str) -> Path:
    caminho = tmp_path / "ffmpeg_falso.py"
    caminho.write_text(f"#!{sys.executable}\n{corpo}")
    caminho.chmod(0o755)
    return caminho


def test_quadros_drena_stderr_volumoso_e_entrega_os_quadros(tmp_path, monkeypatch):
    falso = _ffmpeg_falso(
        tmp_path,
        "import sys\n"
        "sys.stderr.write('erro repetido\\n' * 100000)\n"
        "sys.stderr.flush()\n"
        "quadro = bytes([128]) * (16 * 16)\n"
        "sys.stdout.buffer.write(quadro * 2)\n"
        "sys.stdout.buffer.flush()\n",
    )
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))

    quadros = list(MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray"))

    assert len(quadros) == 2
    assert all(quadro.size == (16, 16) and quadro.mode == "L" for quadro in quadros)


def test_quadros_erro_com_stderr_volumoso_falha_explicito(tmp_path, monkeypatch):
    falso = _ffmpeg_falso(
        tmp_path,
        "import sys\n"
        "sys.stderr.write('falha no decode\\n' * 100000)\n"
        "sys.stderr.write('ULTIMA LINHA\\n')\n"
        "sys.stderr.flush()\n"
        "sys.exit(3)\n",
    )
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))

    with pytest.raises(subprocess.CalledProcessError) as erro:
        list(MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray"))

    assert erro.value.returncode == 3
    # guarda so a cauda limitada, mas preserva a mensagem final
    assert len(erro.value.stderr) <= MODULO.MAX_STDERR_BYTES
    assert "ULTIMA LINHA" in erro.value.stderr


def test_quadros_erro_no_ffmpeg_nao_mascarado_dentro_de_except(tmp_path, monkeypatch):
    falso = _ffmpeg_falso(
        tmp_path,
        "import sys\n"
        "sys.stderr.write('falha dentro de except\\n')\n"
        "sys.stderr.flush()\n"
        "sys.exit(7)\n",
    )
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))

    try:
        raise RuntimeError("excecao ja tratada")
    except RuntimeError:
        with pytest.raises(subprocess.CalledProcessError) as erro:
            list(MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray"))

    assert erro.value.returncode == 7
    assert "falha dentro de except" in erro.value.stderr


def test_quadros_timeout_encerra_e_recolhe_subprocesso(tmp_path, monkeypatch):
    falso = _ffmpeg_falso(tmp_path, "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))
    monkeypatch.setattr(MODULO, "TIMEOUT_S", 0.3)

    original_popen = MODULO.subprocess.Popen
    processos = []

    def popen_registrado(*args, **kwargs):
        processo = original_popen(*args, **kwargs)
        processos.append(processo)
        return processo

    monkeypatch.setattr(MODULO.subprocess, "Popen", popen_registrado)

    with pytest.raises(subprocess.TimeoutExpired):
        list(MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray"))

    assert len(processos) == 1
    assert processos[0].poll() is not None


def test_congelados_timeout_levanta_timeout_expired(tmp_path, monkeypatch):
    falso = _ffmpeg_falso(tmp_path, "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))
    monkeypatch.setattr(MODULO, "TIMEOUT_S", 0.3)

    with pytest.raises(subprocess.TimeoutExpired):
        MODULO.congelados(tmp_path / "video.mp4", duracao=1.0)


def test_card_e_fundo_usam_hint_de_dimensoes_sem_ffprobe(tmp_path, monkeypatch):
    quadro = Image.new("RGB", (270, 480), (40, 40, 40))
    monkeypatch.setattr(MODULO, "_quadros", lambda *a, **k: iter([quadro]))

    def ffprobe_proibido(*_a, **_k):
        raise AssertionError("ffprobe nao deveria ser chamado com dica valida")

    monkeypatch.setattr(MODULO, "_ffprobe", ffprobe_proibido)

    fracao, area, ocupacao = MODULO.card_e_ocupacao(
        tmp_path / "video.mp4", dimensoes_hint=(270, 480),
    )
    assert (fracao, area) == (0.0, 0.0)
    assert ocupacao == pytest.approx(0.0, abs=0.02)
    assert MODULO.fundo_repetido(tmp_path / "video.mp4", dimensoes_hint=(270, 480)) == 1.0
