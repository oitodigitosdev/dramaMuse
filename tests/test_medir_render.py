"""Comportamento de `dramamuse.medir_render` (offline, videos sinteticos)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from dramamuse import medir_render as MODULO

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "medir_render.py"

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe ausentes",
)


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _video_estatico(caminho: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=270x480:r=10:d=3",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(caminho))


def _video_movimento(caminho: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=270x480:r=10:d=3",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(caminho))


def _video_card(caminho: Path) -> None:
    largura, altura = 270, 480
    imagem = Image.new("RGB", (largura, altura), (40, 40, 40))
    # retangulo claro com borda branca, ~48% da area util centralizado
    cx, cy, rw, rh = 135, 175, 190, 195
    x0, y0 = cx - rw // 2, cy - rh // 2
    ImageDraw.Draw(imagem).rectangle(
        [x0, y0, x0 + rw - 1, y0 + rh - 1],
        fill=(150, 150, 150),
        outline=(255, 255, 255),
        width=4,
    )
    png = caminho.with_suffix(".png")
    imagem.save(png)
    _ffmpeg("-loop", "1", "-i", str(png), "-t", "3", "-r", "8",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(caminho))


def _video_cortes(caminho: Path) -> None:
    # 4s com 2 cortes conhecidos em t=1s e t=3s (maior intervalo = 2s)
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=black:s=270x480:r=10:d=1",
        "-f", "lavfi", "-i", "color=c=white:s=270x480:r=10:d=2",
        "-f", "lavfi", "-i", "color=c=red:s=270x480:r=10:d=1",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map", "[v]",
        "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(caminho),
    )


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("videos")
    estatico = pasta / "estatico.mp4"
    movimento = pasta / "movimento.mp4"
    card = pasta / "card.mp4"
    cortes = pasta / "cortes.mp4"
    _video_estatico(estatico)
    _video_movimento(movimento)
    _video_card(card)
    _video_cortes(cortes)
    return {
        "estatico": estatico,
        "movimento": movimento,
        "card": card,
        "cortes": cortes,
    }


@pytest.fixture(scope="module")
def medidas(videos):
    return {nome: MODULO.medir(caminho) for nome, caminho in videos.items()}


def test_estatico_tem_congelamento_alto(medidas):
    medida = medidas["estatico"]
    assert medida["congelado_fracao"] > 0.8
    assert medida["congelado_fracao"] <= 1.0
    assert medida["fracao_quase_parado"] > 0.8
    assert medida["duracao_s"] == pytest.approx(3.0, abs=0.3)
    assert medida["ocupacao_mediana"] == pytest.approx(0.0, abs=0.02)


def test_movimento_nao_congela(medidas):
    medida = medidas["movimento"]
    assert medida["congelado_fracao"] < 0.2
    assert medida["fracao_quase_parado"] < 0.5


def test_card_detectado_no_sintetico_e_nao_no_movimento(medidas):
    com_card = medidas["card"]
    assert com_card["fracao_quadros_com_card"] >= 0.5
    assert 0.15 <= com_card["area_card_mediana"] <= 0.70
    assert 0.35 <= com_card["ocupacao_mediana"] <= 0.65
    sem_card = medidas["movimento"]
    assert sem_card["fracao_quadros_com_card"] < 0.5


def test_cortes_conhecidos_e_ocupacao(medidas):
    medida = medidas["cortes"]
    assert medida["cortes_total"] == 2
    assert medida["cortes_por_min"] == pytest.approx(30.0, abs=3.0)
    assert medida["maior_intervalo_sem_corte_s"] == pytest.approx(2.0, abs=0.25)
    assert medida["ocupacao_mediana"] == pytest.approx(0.0, abs=0.02)


def test_cli_imprime_json(videos):
    estatico = videos["estatico"]
    saida = subprocess.run(
        [sys.executable, str(SCRIPT), str(estatico)],
        capture_output=True, text=True, check=True,
    )
    dados = json.loads(saida.stdout)
    assert isinstance(dados, list) and len(dados) == 1
    assert dados[0]["video"] == str(estatico)


def test_ffmpeg_erro_levanta_excecao(tmp_path):
    inexistente = tmp_path / "nao-existe.mp4"
    with pytest.raises(subprocess.CalledProcessError):
        MODULO.congelados(inexistente, duracao=1.0)
    with pytest.raises(subprocess.CalledProcessError):
        MODULO.cortes(inexistente, duracao=1.0)
    with pytest.raises(subprocess.CalledProcessError):
        list(MODULO._quadros(inexistente, "fps=1,scale=16:16", 16, 16))


def test_congelados_aceita_freeze_end_sem_duration_e_notacao_cientifica(monkeypatch, tmp_path):
    stderr = "\n".join([
        "lavfi.freezedetect.freeze_start: -1e-05",
        "lavfi.freezedetect.freeze_end: 1.5e+00",
        "lavfi.freezedetect.freeze_start: 2.0",
        "lavfi.freezedetect.freeze_duration: 1.25e0",
        "lavfi.freezedetect.freeze_end: 3.25",
    ])
    monkeypatch.setattr(
        MODULO.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, "", stderr),
    )
    maior, total = MODULO.congelados(tmp_path / "ficticio.mp4", duracao=4.0)
    assert maior == pytest.approx(1.50001, abs=1e-4)
    assert total == pytest.approx(2.75001, abs=1e-4)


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
    falsos_aprovado = [
        nome for nome, tem in rotulos["aprovado"].items()
        if not tem and MODULO.tem_card(Image.open(FIXTURES_CARD / "aprovado" / f"{nome}.jpg"))
    ]
    assert falsos_aprovado == [], f"falsos positivos no aprovado: {falsos_aprovado}"
    falsos_recusado = [
        nome for nome, tem in rotulos["recusado"].items()
        if not tem and MODULO.tem_card(Image.open(FIXTURES_CARD / "recusado" / f"{nome}.jpg"))
    ]
    assert falsos_recusado == [], f"falsos positivos no recusado: {falsos_recusado}"


def test_estagnacao_e_picos_na_faixa_central(medidas):
    estatico = medidas["estatico"]
    assert estatico["estagnacao_max_s"] > 2.0
    assert estatico["fracao_segundos_com_pico"] == 0.0
    movimento = medidas["movimento"]
    assert movimento["estagnacao_max_s"] < estatico["estagnacao_max_s"]
    assert movimento["fracao_segundos_com_pico"] > 0.5


def test_fundo_repetido(medidas):
    assert medidas["estatico"]["fundo_repetido_fracao"] == pytest.approx(1.0)
    assert medidas["card"]["fundo_repetido_fracao"] == pytest.approx(1.0)
    assert medidas["cortes"]["fundo_repetido_fracao"] < 1.0


def test_metricas_do_portao_traz_as_chaves_do_portao(videos):
    metricas = MODULO.metricas_do_portao(videos["card"])
    for chave in (
        "duracao_s", "cortes_por_min", "maior_intervalo_sem_corte_s",
        "fracao_quadros_com_card", "ocupacao_mediana", "estagnacao_max_s",
        "fracao_segundos_com_pico",
    ):
        assert chave in metricas
    assert "fundo_repetido_fracao" not in metricas
    assert metricas["fracao_quadros_com_card"] >= 0.5


def test_dimensoes_zero_levantam_value_error(monkeypatch, tmp_path):
    video = tmp_path / "zero.mp4"
    monkeypatch.setattr(MODULO, "dimensoes", lambda _v: (0, 480))
    with pytest.raises(ValueError, match="dimensoes invalidas"):
        MODULO.card_e_ocupacao(video)
    with pytest.raises(ValueError, match="dimensoes invalidas"):
        MODULO.fundo_repetido(video)


def test_sem_ffmpeg_levanta_file_not_found(monkeypatch, tmp_path):
    monkeypatch.setattr(MODULO, "FFMPEG", None)
    with pytest.raises(FileNotFoundError):
        MODULO.metricas_do_portao(tmp_path / "inexistente.mp4")


def test_metricas_do_portao_usa_hints_sem_ffprobe_e_decodifica_uma_vez(videos, medidas, monkeypatch):
    video = videos["card"]
    sem_hints = MODULO.metricas_do_portao(video)
    chamadas, quadros_real = [], MODULO._quadros
    monkeypatch.setattr(MODULO, "_ffprobe", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("ffprobe")))
    monkeypatch.setattr(MODULO, "_quadros", lambda *a, **k: (chamadas.append(a), quadros_real(*a, **k))[1])
    com_hints = MODULO.metricas_do_portao(video, duracao_s_hint=sem_hints["duracao_s"], dimensoes_hint=(270, 480))
    assert len(chamadas) == 1 and com_hints == sem_hints
    for chave in ("duracao_s", "cortes_por_min", "maior_intervalo_sem_corte_s"):
        assert com_hints[chave] == medidas["card"][chave]
    assert com_hints["fracao_quadros_com_card"] == pytest.approx(medidas["card"]["fracao_quadros_com_card"], abs=0.05)
    assert com_hints["ocupacao_mediana"] == pytest.approx(medidas["card"]["ocupacao_mediana"], abs=0.05)
    assert com_hints["estagnacao_max_s"] == pytest.approx(medidas["card"]["estagnacao_max_s"], abs=0.25)
    assert com_hints["fracao_segundos_com_pico"] == pytest.approx(medidas["card"]["fracao_segundos_com_pico"], abs=0.05)
    with pytest.raises(ValueError, match="dimensoes invalidas"):
        MODULO.metricas_do_portao(video, duracao_s_hint=3.0, dimensoes_hint=(0, 480))

