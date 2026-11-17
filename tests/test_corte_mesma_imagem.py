"""Corte na mesma imagem: a continuação abre em punch-in, medido no quadro real."""
from itertools import pairwise
import subprocess

import pytest
from PIL import Image

from dramamuse import render

LARGURA, ALTURA = 540, 960
QUADROS = 45
CAMERAS = ("neutra", "gancho", "tensao", "revelacao")
QUADRADOS = ((380, 960), (700, 960))
LADO = 24
# Antes deste recurso o plano continuava escolhendo do catálogo comum. O fallback
# deixa a mesma prova medir a escolha antiga e falhar com o comportamento velho.
CONTINUACOES = getattr(render, "MOVIMENTOS_CONTINUACAO", render.MOVIMENTOS)


@pytest.fixture(scope="module")
def origem(tmp_path_factory):
    caminho = tmp_path_factory.mktemp("corte") / "quadrados.png"
    imagem = Image.new("L", (1080, 1920), 0)
    for x, y in QUADRADOS:
        imagem.paste(255, (x - LADO // 2, y - LADO // 2,
                           x + LADO // 2, y + LADO // 2))
    imagem.save(caminho)
    return caminho


@pytest.fixture(scope="module")
def quadros(origem):
    cache = {}

    def bruto(movimento, camera, quantos):
        chave = (movimento, camera, quantos)
        if chave not in cache:
            filtro = render._filtro_tomada(movimento, QUADROS, camera=camera)
            cache[chave] = subprocess.run(
                ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(origem),
                 "-vf", f"{filtro},scale={LARGURA}:{ALTURA}",
                 "-frames:v", str(quantos), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                capture_output=True, check=True).stdout
        return cache[chave]

    return bruto


def _centroides(data):
    """Centroides x dos dois quadrados, separados pelo maior vão entre colunas."""
    quadro = Image.frombytes("L", (LARGURA, ALTURA), data)
    mascara = quadro.point(lambda p: p if p > 128 else 0)
    caixa = mascara.getbbox()
    assert caixa, "quadro sem os quadrados brancos"
    recorte = mascara.crop(caixa)
    largura = recorte.width
    dados = recorte.tobytes()
    ocupadas = sorted({i % largura for i, valor in enumerate(dados) if valor})
    vao = max(pairwise(ocupadas), key=lambda par: par[1] - par[0])
    divisa = (vao[0] + vao[1]) / 2
    somas = [0, 0]
    xs = [0, 0]
    for i, valor in enumerate(dados):
        if valor:
            lado = 0 if i % largura < divisa else 1
            somas[lado] += valor
            xs[lado] += valor * (i % largura)
    return [caixa[0] + xs[0] / somas[0], caixa[0] + xs[1] / somas[1]]


def _distancia(data):
    esquerda, direita = _centroides(data)
    return direita - esquerda


def _ultimo_quadro(data):
    tamanho = LARGURA * ALTURA
    return data[-tamanho:]


@pytest.mark.parametrize("camera", CAMERAS)
@pytest.mark.parametrize("anterior", render.MOVIMENTOS)
@pytest.mark.parametrize("punch", CONTINUACOES)
def test_corte_na_mesma_imagem_e_punch_in(quadros, anterior, camera, punch):
    antes = _distancia(_ultimo_quadro(quadros(anterior, camera, QUADROS)))
    depois = _distancia(quadros(punch, "neutra", 1))
    razao = depois / antes
    assert razao >= 1.15, (
        f"anterior={anterior}/{camera} punch={punch}: razao {razao:.3f} "
        f"(ultimo {antes:.1f} px -> primeiro {depois:.1f} px), esperado >= 1.15; "
        "corte na mesma imagem: veja render.MOVIMENTOS_CONTINUACAO")


def test_plano_marca_punch_so_quando_repete_a_imagem(tmp_path):
    for i in range(14):
        (tmp_path / f"imagem-{i + 1:02d}.png").write_bytes(b"png")
    imagens = [str(tmp_path / f"imagem-{i + 1:02d}.png") for i in range(14)]
    tomadas = render.planejar_tomadas([15.0] * 7, imagens,
                                      ancoras=[[0.0, 0.75]] * 7)
    anterior = None
    continuacoes = 0
    for tomada in tomadas:
        if tomada["imagem"] == anterior:
            continuacoes += 1
            assert tomada["movimento"] in render.MOVIMENTOS_CONTINUACAO, tomada
        else:
            assert tomada["movimento"] in render.MOVIMENTOS, tomada
        anterior = tomada["imagem"]
    assert continuacoes >= 2, tomadas
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4
    assert all(a != b for a, b in pairwise(movs))
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas)
