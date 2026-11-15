"""Evidencia pos-merge: roda scripts/evidencia_pr.sh de verdade, sem rede.

O mp4 e sintetico (drawtext em 9:16 pequeno, aac 48 kHz) e o script e chamado
como o operador chama: ele mesmo roda os controles do control-dramamuse.
"""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/evidencia_pr.sh"
FONTES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
TEXTO = "DRAMAMUSE 4417"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(t) for t in ("ffmpeg", "ffprobe")),
    reason="ffmpeg/ffprobe ausentes",
)


def _fonte():
    for caminho in FONTES:
        if Path(caminho).is_file():
            return caminho
    pytest.skip("nenhuma fonte TrueType para o drawtext")


def _mp4_com_texto(destino: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "color=c=black:s=640x360:d=2:r=10",
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-vf", (f"drawtext=fontfile={_fonte()}:text='{TEXTO}':fontcolor=white:"
                 "fontsize=72:x=(w-text_w)/2:y=(h-text_h)/2"),
         "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", "-movflags", "+faststart",
         str(destino)],
        check=True, capture_output=True, text=True,
    )


def _rodar(saida: Path, video: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(SCRIPT), "0", str(saida), str(video)],
        cwd=ROOT, capture_output=True, text=True, timeout=180, env=env,
    )


def test_evidencia_pr_empacota_pecas_e_index_sem_duplicar(tmp_path):
    assert os.access(SCRIPT, os.X_OK)
    video = tmp_path / "curto.mp4"
    _mp4_com_texto(video)
    sha = hashlib.sha256(video.read_bytes()).hexdigest()
    saida = tmp_path / "evid"
    binario = tmp_path / "bin"
    binario.mkdir()
    marcador = tmp_path / "tesseract-chamado"
    falso = binario / "tesseract"
    falso.write_text(f"#!/bin/sh\ntouch {marcador}\nexit 99\n", encoding="utf-8")
    falso.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{binario}{os.pathsep}{env['PATH']}"

    primeira = _rodar(saida, video, env)
    assert primeira.returncode == 0, primeira.stderr
    assert not marcador.exists()

    out = saida / "pr-0"
    for nome in ("frame.png", "control-doctor.json",
                 "control-season.json", "control-verificar.json", "resumo.txt"):
        assert (out / nome).is_file(), nome
    assert not (out / "frame-ocr.txt").exists()
    assert (out / "frame.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    resumo = (out / "resumo.txt").read_text(encoding="utf-8")
    assert f"mp4 sha256: {sha}" in resumo
    assert str(video) in resumo
    assert "exit codes:" in resumo
    assert "OCR removido por decisão do usuário" in resumo
    assert "tesseract" not in resumo.casefold()

    doctor = json.loads((out / "control-doctor.json").read_text(encoding="utf-8"))
    assert doctor["command"] == "doctor" and doctor["ok"] is True
    season = json.loads((out / "control-season.json").read_text(encoding="utf-8"))
    assert season["command"] == "season"
    assert season["ok"] is True and season["harness_exit_code"] == 0
    assert season["published"] is False
    verificar = json.loads((out / "control-verificar.json").read_text(encoding="utf-8"))
    assert verificar["command"] == "verificar"
    assert verificar["ok"] is True and verificar["audio_aac_48k_faststart"] is True
    assert verificar["published"] is False

    indice = (saida / "index.md").read_text(encoding="utf-8")
    assert indice.count("pr-0/") == 1
    assert sha[:12] in indice
    linhas = len(indice.splitlines())

    segunda = _rodar(saida, video, env)
    assert segunda.returncode == 0, segunda.stderr
    indice2 = (saida / "index.md").read_text(encoding="utf-8")
    assert indice2.count("pr-0/") == 1
    assert len(indice2.splitlines()) == linhas
