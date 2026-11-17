"""Tremor de camera: mede o tranco quadro a quadro no video renderizado de verdade."""
import subprocess
from itertools import pairwise

import pytest
from PIL import Image

from dramamuse import render

CAMERAS = ('neutra', 'gancho', 'tensao', 'revelacao')
LARGURA, ALTURA = 540, 960
QUADROS = 45


@pytest.fixture(scope='module')
def origem(tmp_path_factory):
    caminho = tmp_path_factory.mktemp('tremor') / 'quadrado.png'
    imagem = Image.new('L', (1080, 1920), 0)
    imagem.paste(255, (628, 1048, 652, 1072))
    imagem.save(caminho)
    return caminho


def _centroide(data):
    quadro = Image.frombytes('L', (LARGURA, ALTURA), data)
    mascara = quadro.point(lambda p: p if p > 128 else 0)
    esquerda, topo, direita, baixo = mascara.getbbox()
    recorte = mascara.crop((esquerda, topo, direita, baixo))
    dados, largura = recorte.tobytes(), recorte.width
    soma = x = y = 0
    for i, valor in enumerate(dados):
        if valor:
            soma += valor
            x += valor * (i % largura)
            y += valor * (i // largura)
    return esquerda + x / soma, topo + y / soma


@pytest.mark.parametrize('camera', CAMERAS)
@pytest.mark.parametrize('movimento', render.MOVIMENTOS + render.MOVIMENTOS_CONTINUACAO)
def test_camera_nao_treme(origem, camera, movimento):
    filtro = render._filtro_tomada(movimento, QUADROS, camera=camera)
    bruto = subprocess.run(
        ['ffmpeg', '-v', 'error', '-loop', '1', '-i', str(origem),
         '-vf', f'{filtro},scale={LARGURA}:{ALTURA}', '-frames:v', str(QUADROS),
         '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
        capture_output=True, check=True).stdout
    tamanho = LARGURA * ALTURA
    centros = [_centroide(bruto[i * tamanho:(i + 1) * tamanho])
               for i in range(QUADROS)][2:]
    velocidades = [(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(centros)]
    trancos = [(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(velocidades)]
    maior = 2 * max(max(abs(tx), abs(ty)) for tx, ty in trancos)
    assert maior <= 3.0, (
        f'{camera}/{movimento}: tranco {maior:.2f} px quadro a quadro; '
        'tremor: veja render._filtro_tomada')
