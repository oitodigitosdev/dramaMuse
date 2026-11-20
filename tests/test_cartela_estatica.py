"""Cartela do modelado: plano estatico e quadros iguais no ffmpeg de verdade."""
import subprocess

import pytest
from PIL import Image, ImageChops, ImageDraw

from dramamuse import audiovisual, render

LARGURA, ALTURA = 540, 960
QUADROS = 45
CAMERAS = ("neutra", "gancho", "tensao", "revelacao")


def _imagens(pasta, quantidade):
    caminhos = []
    for indice in range(1, quantidade + 1):
        caminho = pasta / f"imagem-{indice:02d}.png"
        Image.new("RGB", (72, 128), (20, 20, 24)).save(caminho)
        caminhos.append(str(caminho))
    return caminhos


def test_plano_modelado_marca_a_cartela_como_estatica(tmp_path):
    imagens = _imagens(tmp_path, 6)
    tomadas = render.planejar_tomadas(
        [10.0, 10.0], imagens,
        ancoras=[[0.0, 0.25, 0.55], [0.0, 0.25, 0.55]],
        imagens_por_cena=[3, 3], tomadas_teto=20,
        cartelas=[[False, True, False], [False, False, False]])
    cartelas = [t for t in tomadas if t["imagem"] == "imagem-02.png"]
    assert cartelas
    assert all(t["movimento"] == render.MOVIMENTO_ESTATICO for t in cartelas)
    outras = [t for t in tomadas if t["movimento"] != render.MOVIMENTO_ESTATICO]
    assert outras
    assert all(t["movimento"] in render.MOVIMENTOS + render.MOVIMENTOS_CONTINUACAO
               for t in outras)
    movs = [t["movimento"] for t in outras]
    assert len(set(movs)) >= 4
    assert all(a != b for a, b in zip(movs, movs[1:], strict=False))


def test_plano_le_a_cartela_do_roteiro_em_memoria(tmp_path):
    imagens = _imagens(tmp_path, 3)
    cenas = [{"imagens": [{"ancora": 0.0, "tipo": "ilustracao"},
                          {"ancora": 0.3, "tipo": "cartela"},
                          {"ancora": 0.6, "tipo": "ilustracao"}]}]
    tomadas = render.planejar_tomadas(
        [10.0], imagens, cenas=cenas, ancoras=[[0.0, 0.3, 0.6]],
        imagens_por_cena=[3], tomadas_teto=10)
    assert [t["movimento"] for t in tomadas][1] == render.MOVIMENTO_ESTATICO


def test_cartela_longa_continua_estatica_em_cada_tomada(tmp_path):
    imagens = _imagens(tmp_path, 1)
    tomadas = render.planejar_tomadas(
        [9.0], imagens, ancoras=[[0.0]], imagens_por_cena=[1],
        tomadas_teto=9, cartelas=[[True]])
    assert len(tomadas) == 2
    assert all(t["movimento"] == render.MOVIMENTO_ESTATICO for t in tomadas)


@pytest.fixture(scope="module")
def origem(tmp_path_factory):
    caminho = tmp_path_factory.mktemp("cartela") / "texto.png"
    imagem = Image.new("RGB", (768, 1344), (12, 12, 16))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle((92, 161, 676, 604), fill=(90, 80, 70))
    desenho.rectangle((92, 161, 676, 220), fill=(247, 242, 232))
    imagem.save(caminho)
    return caminho


def test_filtro_estatico_sai_no_tamanho_do_video(origem):
    filtro = render._filtro_tomada(render.MOVIMENTO_ESTATICO, 1)
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", filtro, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True).stdout
    assert len(bruto) == render.W * render.H


@pytest.mark.parametrize("camera", CAMERAS)
def test_quadros_da_cartela_sao_iguais_do_inicio_ao_fim(origem, camera):
    filtro = render._filtro_tomada(render.MOVIMENTO_ESTATICO, QUADROS, camera=camera)
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", f"{filtro},scale={LARGURA}:{ALTURA}",
         "-frames:v", str(QUADROS), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True).stdout
    tamanho = LARGURA * ALTURA
    assert len(bruto) == tamanho * QUADROS
    primeiro = Image.frombytes("L", (LARGURA, ALTURA), bruto[:tamanho])
    for indice in range(1, QUADROS):
        quadro = Image.frombytes(
            "L", (LARGURA, ALTURA), bruto[indice * tamanho:(indice + 1) * tamanho])
        assert ImageChops.difference(primeiro, quadro).getbbox() is None, (
            f"camera={camera}: quadro {indice} mudou; cartela tem de ficar parada")


def _renderizar(origem, pasta, movimento, duracao=1.8):
    frames = round(duracao * render.FPS)
    saida = pasta / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", render._filtro_tomada(movimento, frames),
         "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(saida)], check=True)
    return {"tomadas": [{"duracao_s": duracao,
                         "movimento": render.MOVIMENTO_ESTATICO}]}


@pytest.mark.slow
def test_cartela_renderizada_fica_parada_no_mp4(origem, tmp_path):
    manifesto = _renderizar(origem, tmp_path, render.MOVIMENTO_ESTATICO)
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "PASS", parada.motivo
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["parada_observada"] is True
    assert max(amostra["mudanca_pixel_media"]) <= audiovisual.MUDANCA_PIXEL_ESTATICO_MAX


@pytest.mark.slow
def test_cartela_com_movimento_forcado_reprova_no_mp4(origem, tmp_path):
    """Simula a regressao: o filtro aplica zoompan, mas o manifesto diz estatico."""
    manifesto = _renderizar(origem, tmp_path, "zoom_in")
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "FAIL", parada.motivo
    assert parada.ok is False
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["estatico"] is True
    assert amostra["parada_observada"] is False
    assert max(amostra["mudanca_pixel_media"]) > audiovisual.MUDANCA_PIXEL_ESTATICO_MAX
