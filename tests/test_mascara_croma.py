"""E15: brilho quente de lampiao passava no _mascara_legenda e colava glifo extra.

Amostra 23 do S01E15 (t=51.8675s, "The third grave already had my"): pixels do
lampiao atras do "al" (~R 240-255, G 190-230, B 80-160) passam em R>190 e G>190
e viram um glifo colado em "already" (OCR "valready"). Legenda real e amarela
(255,255,0) ou branca: R≈G. Teste puro de pixels, sem tesseract.
"""
from PIL import Image

from dramamuse import audiovisual as av

AMARELO = (255, 255, 0)
BRANCO = (255, 255, 255)
BRILHO_1 = (250, 205, 100)
BRILHO_2 = (245, 225, 150)
FUNDO = (30, 30, 30)
CARMIM = (255, 51, 51)  # 3a cor de enfase, &H003333FF& no ASS


def _faixas():
    faixas = [AMARELO, BRANCO, BRILHO_1, BRILHO_2, FUNDO]
    imagem = Image.new("RGB", (10 * len(faixas), 10))
    for i, cor in enumerate(faixas):
        for x in range(i * 10, (i + 1) * 10):
            for y in range(10):
                imagem.putpixel((x, y), cor)
    return imagem


def _saida(mascara, faixa):
    return mascara.getpixel((faixa * 10 + 5, 5))


def test_mascara_mantem_legenda_e_descarta_brilho_quente():
    mascara = av._mascara_legenda(_faixas())
    assert _saida(mascara, 0) == (0, 0, 0)  # amarelo mantido (preto)
    assert _saida(mascara, 1) == (0, 0, 0)  # branco mantido (preto)
    assert _saida(mascara, 2) == (255, 255, 255)  # brilho descartado (branco)
    assert _saida(mascara, 3) == (255, 255, 255)  # brilho descartado (branco)
    assert _saida(mascara, 4) == (255, 255, 255)  # fundo descartado (branco)


def test_mascara_mantem_carmim_da_enfase_e_segue_descartando_fundo():
    faixas = [CARMIM, BRILHO_1, BRILHO_2, FUNDO]
    imagem = Image.new("RGB", (10 * len(faixas), 10))
    for i, cor in enumerate(faixas):
        for x in range(i * 10, (i + 1) * 10):
            for y in range(10):
                imagem.putpixel((x, y), cor)
    mascara = av._mascara_legenda(imagem)
    assert _saida(mascara, 0) == (0, 0, 0)  # enfase (255,51,51) mantida
    assert _saida(mascara, 1) == (255, 255, 255)  # brilho quente descartado
    assert _saida(mascara, 2) == (255, 255, 255)  # brilho quente descartado
    assert _saida(mascara, 3) == (255, 255, 255)  # fundo escuro descartado


def test_mascara_bt709_amarelo_karaoke():
    """Amarelo do karaoke decodificado em BT.709 (~255,237,0) passa no fallback (210, 24)."""
    amarelo_bt709 = (255, 237, 0)
    imagem = Image.new("RGB", (20, 10), FUNDO)
    for x in range(10):
        for y in range(10):
            imagem.putpixel((x, y), amarelo_bt709)
    assert av._mascara_legenda(imagem, limiar=190, tolerancia_croma=16).getpixel((5, 5)) == (255, 255, 255)
    mascara_bt709 = av._mascara_legenda(imagem, limiar=210, tolerancia_croma=24, com_enfase=False)
    assert mascara_bt709.getpixel((5, 5)) == (0, 0, 0)
    assert mascara_bt709.getpixel((15, 5)) == (255, 255, 255)
