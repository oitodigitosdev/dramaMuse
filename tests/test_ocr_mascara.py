"""Regression for E14: burned subtitles over busy backgrounds were OCR false negatives."""
import random
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from dramamuse import audiovisual as av

pytestmark = pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract ausente")
FONTE = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def _ruido(w=1080, h=768, seed=14):
    rnd = random.Random(seed)
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for _ in range(4000):
        x, y = rnd.randrange(w), rnd.randrange(h)
        c = tuple(rnd.randrange(40, 170) for _ in range(3))
        d.line((x, y, x + rnd.randrange(-40, 40), y + rnd.randrange(-40, 40)), fill=c, width=3)
    return im


def _com_legenda(texto):
    im = _ruido()
    d = ImageDraw.Draw(im)
    fonte = ImageFont.truetype(FONTE, 84)
    d.text((140, 500), texto, font=fonte, fill=(255, 255, 0), stroke_width=2, stroke_fill=(0, 0, 0))
    return im


def _rodar(monkeypatch, imagem, esperado):
    quadro = Image.new("RGB", (1080, 1920))
    quadro.paste(imagem, (0, 1152))
    monkeypatch.setattr(av, "_quadro", lambda mp4, t: quadro)
    return av._texto("x.mp4", 1.0, esperado, False, av.PoliticaAV())


def test_legenda_sobre_fundo_ruidoso_e_encontrada(monkeypatch):
    r = _rodar(monkeypatch, _com_legenda("cheese farm."), "cheese farm.")
    assert r["texto_presente"] and r["legibilidade_geometrica"], r


def test_mascara_nao_inventa_legenda_ausente(monkeypatch):
    r = _rodar(monkeypatch, _ruido(), "cheese farm.")
    assert not r["texto_presente"] and not r["legibilidade_geometrica"]


@pytest.mark.parametrize("visto,alvo", [
    (["a", "lobisomem", "1s"], ["a", "lobisomem", "is"]),
    (["a", "loloisomem", "is"], ["a", "lobisomem", "is"]),
    (["a", "lebisomem", "is"], ["a", "lobisomem", "is"]),
    (["a", "tobisomem", "is"], ["a", "lobisomem", "is"]),
])
def test_ocr_confusable_aceita_leituras_do_e21(visto, alvo):
    """Regressao E21: tesseract lia 'is'/'lobisomem' com glifos vizinhos."""
    assert len(visto) == len(alvo)
    assert all(av._token_compativel(v, a) for v, a in zip(visto, alvo, strict=True))
    palavras = [{"texto": t, "altura": 56, "linha": (1, 1, 1)} for t in visto]
    medido = av._medir_texto(
        palavras, 19.675, " ".join(alvo), False, 1920, av.PoliticaAV())
    assert medido["texto_presente"] and medido["legibilidade_geometrica"]


def test_ocr_confusable_nao_aprova_texto_ausente():
    palavras = [{"texto": t, "altura": 56, "linha": (1, 1, 1)}
                for t in ("noise", "blob", "xyz")]
    medido = av._medir_texto(
        palavras, 1.0, "a lobisomem is", False, 1920, av.PoliticaAV())
    assert not medido["texto_presente"]


def test_ocr_fold_antes_do_tokenize_nao_parte_barra():
    """Bugbot #142: `|` virava split; fold antes junta `lob|somem` → lobisomem."""
    palavras = [{"texto": t, "altura": 56, "linha": (1, 1, 1)}
                for t in ("A", "lob|somem", "is")]
    medido = av._medir_texto(
        palavras, 19.675, "A lobisomem is", False, 1920, av.PoliticaAV())
    assert medido["texto_presente"] and medido["legibilidade_geometrica"], medido


def test_ocr_nao_engole_exclamacao_real():
    """Shipping FAIL: fold de `!`→`i` fazia Wait! virar waiti e reprovar."""
    palavras = [{"texto": "Wait!", "altura": 56, "linha": (1, 1, 1)}]
    medido = av._medir_texto(
        palavras, 1.0, "Wait!", False, 1920, av.PoliticaAV())
    assert medido["texto_presente"] and medido["legibilidade_geometrica"], medido
    assert av._tokens(av._fold_ocr_pre_token("Wait!")) == av._tokens("Wait!")


def test_luz_carmim_nao_apaga_legenda_amarela(monkeypatch):
    """LED na cor da enfase cola um glifo em 'The'; a mascara amarela ainda le."""
    rnd = random.Random(3)
    im = Image.new("RGB", (1080, 768), (12, 20, 18))
    d = ImageDraw.Draw(im)
    for _ in range(2500):
        x, y = rnd.randrange(1080), rnd.randrange(768)
        c = tuple(rnd.randrange(20, 90) for _ in range(3))
        d.ellipse((x, y, x + rnd.randrange(8, 40), y + rnd.randrange(8, 40)), fill=c)
    fonte = ImageFont.truetype(FONTE, 84)
    d.text((200, 430), "The wet page", font=fonte, fill=(255, 255, 0),
           stroke_width=2, stroke_fill=(0, 0, 0))
    d.ellipse((170, 455, 205, 492), fill=(250, 62, 58))
    r = _rodar(monkeypatch, im, "The wet page")
    assert r["texto_presente"] and r["legibilidade_geometrica"], r
