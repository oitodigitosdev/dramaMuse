"""Comportamento de scripts/medir_render.py (offline, videos sinteticos)."""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "medir_render.py"

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe ausentes",
)


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("medir_render_teste", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


MODULO = _carregar_modulo()


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _video_estatico(caminho: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=540x960:d=6",
            "-pix_fmt", "yuv420p", str(caminho))


def _video_movimento(caminho: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=540x960:d=6",
            "-pix_fmt", "yuv420p", str(caminho))


def _video_card(caminho: Path) -> None:
    largura, altura = 540, 960
    imagem = Image.new("RGB", (largura, altura), (40, 40, 40))
    # retangulo claro com borda branca, ~50% da area util centralizado
    cx, cy, rw, rh = 270, 350, 380, 390
    x0, y0 = cx - rw // 2, cy - rh // 2
    for y in range(y0, y0 + rh):
        for x in range(x0, x0 + rw):
            borda = x < x0 + 8 or x >= x0 + rw - 8 or y < y0 + 8 or y >= y0 + rh - 8
            imagem.putpixel((x, y), (255, 255, 255) if borda else (150, 150, 150))
    png = caminho.with_suffix(".png")
    imagem.save(png)
    _ffmpeg("-loop", "1", "-i", str(png), "-t", "6", "-r", "30",
            "-pix_fmt", "yuv420p", str(caminho))


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("videos")
    estatico, movimento, card = pasta / "estatico.mp4", pasta / "movimento.mp4", pasta / "card.mp4"
    _video_estatico(estatico)
    _video_movimento(movimento)
    _video_card(card)
    return estatico, movimento, card


def test_estatico_tem_congelamento_alto(videos):
    estatico, _, _ = videos
    medida = MODULO.medir(estatico)
    assert medida["congelado_fracao"] > 0.8
    assert medida["fracao_quase_parado"] > 0.8
    assert medida["duracao_s"] == pytest.approx(6.0, abs=0.3)


def test_movimento_nao_congela(videos):
    _, movimento, _ = videos
    medida = MODULO.medir(movimento)
    assert medida["congelado_fracao"] < 0.2
    assert medida["fracao_quase_parado"] < 0.5


def test_card_detectado_no_sintetico_e_nao_no_movimento(videos):
    _, movimento, card = videos
    com_card = MODULO.medir(card)
    assert com_card["fracao_quadros_com_card"] >= 0.5
    assert 0.15 <= com_card["area_card_mediana"] <= 0.70
    sem_card = MODULO.medir(movimento)
    assert sem_card["fracao_quadros_com_card"] < 0.5


def test_cli_imprime_json(videos):
    estatico, _, _ = videos
    saida = subprocess.run(
        [sys.executable, str(SCRIPT), str(estatico)],
        capture_output=True, text=True, check=True,
    )
    dados = json.loads(saida.stdout)
    assert isinstance(dados, list) and len(dados) == 1
    assert dados[0]["video"] == str(estatico)


FIXTURES_CARD = ROOT / "tests" / "fixtures" / "render_ref"


def test_card_acerta_os_fixtures_rotulados():
    """Quadros reais rotulados a olho: recall >= 0.85 no recusado, zero falso positivo."""
    rotulos = json.loads((FIXTURES_CARD / "rotulos.json").read_text())
    verdadeiros = [nome for nome, tem in rotulos["recusado"].items() if tem]
    detectados = [
        nome for nome in verdadeiros
        if MODULO.tem_card(Image.open(FIXTURES_CARD / "recusado" / f"{nome}.jpg"))
    ]
    recall = len(detectados) / len(verdadeiros)
    assert recall >= 0.85, f"recall {recall:.2f}: detectou {detectados} de {verdadeiros}"
    falsos = [
        nome for nome, tem in rotulos["aprovado"].items()
        if not tem and MODULO.tem_card(Image.open(FIXTURES_CARD / "aprovado" / f"{nome}.jpg"))
    ]
    assert falsos == [], f"falsos positivos no aprovado: {falsos}"
