"""Palavra inteira no karaoke, medido no libass.

O ``\\kf`` pintava a palavra aos poucos, da esquerda para a direita: no meio da
fala ela aparecia metade amarela e metade branca, o que parece defeito. Com
``\\k`` a palavra troca de cor de uma vez. O pop do comeco da palavra e um
contorno que pulsa em um evento da camada de cima: ele nao pode mover as
palavras vizinhas (escala no mesmo evento move, medido no libass), entao as
posicoes sao conferidas entre um quadro dentro do pop e outro depois dele.
"""
import subprocess

from PIL import Image

from dramamuse import subs

FUNDO = (16, 16, 16)
BRANCO = lambda r, g, b: r > 200 and g > 200 and b > 200  # noqa: E731
AMARELO = lambda r, g, b: r > 200 and g > 200 and b < 80  # noqa: E731


def _legenda(tmp_path):
    """'the wound still' com a palavra do meio falada de 0,30 s a 0,90 s."""
    frases = subs.agrupar_frases([
        {"word": "the", "start_ms": 0, "end_ms": 300},
        {"word": "wound", "start_ms": 300, "end_ms": 900},
        {"word": "still", "start_ms": 900, "end_ms": 1300},
    ])
    return subs.escrever_ass(frases, str(tmp_path / "legenda.ass"))


def _quadro(ass, tempo, tmp_path):
    bruto = tmp_path / "quadro.rgb"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "color=c=0x101010:s=1080x1920:d=2:r=30", "-vf", subs.filtro_ass(ass),
         "-ss", f"{tempo}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
         str(bruto)], check=True)
    return Image.frombytes("RGB", (1080, 1920), bruto.read_bytes())


def _faixa(im):
    px = im.load()
    ys = [y for y in range(1200, 1750)
          if any(px[x, y] != FUNDO for x in range(0, 1080, 2))]
    assert ys, "legenda nao apareceu no quadro"
    return min(ys), max(ys)


def _caixas(im, y0, y1):
    """x de cada palavra da linha, separando colunas sem tinta."""
    px = im.load()
    colunas = [any(px[x, y] != FUNDO for y in range(y0, y1 + 1)) for x in range(1080)]
    caixas, inicio = [], None
    for x, tinta in enumerate(colunas):
        if tinta and inicio is None:
            inicio = x
        elif not tinta and inicio is not None:
            caixas.append((inicio, x - 1))
            inicio = None
    if inicio is not None:
        caixas.append((inicio, 1079))
    return caixas


def _pixels(im, x0, x1, y0, y1, cor):
    px = im.load()
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1) if cor(*px[x, y])]


def _caixa(pontos):
    xs = [p[0] for p in pontos]
    ys = [p[1] for p in pontos]
    return min(xs), max(xs), min(ys), max(ys)


def test_palavra_falada_fica_inteira_na_cor_de_destaque(tmp_path):
    """No meio da palavra ela ja esta inteira amarela: nenhum pixel branco no corpo."""
    ass = _legenda(tmp_path)
    im = _quadro(ass, 0.60, tmp_path)  # meio de "wound" (0,30 s a 0,90 s)
    y0, y1 = _faixa(im)
    caixas = _caixas(im, y0, y1)
    assert len(caixas) == 3, f"esperava 3 palavras na linha, achei {caixas}"
    x0, x1 = caixas[1]

    amarelos = _pixels(im, x0, x1, y0, y1, AMARELO)
    assert amarelos, "a palavra falada nao esta na cor de destaque"
    ax0, ax1, _, _ = _caixa(amarelos)
    borda = subs.BORDA_LEGENDA
    # O preenchimento vai de ponta a ponta do glifo; com \kf ele pararia no meio.
    assert ax0 <= x0 + borda + 3, f"sobrou branco a esquerda: amarelo {ax0} vs tinta {x0}"
    assert ax1 >= x1 - borda - 3, f"sobrou branco a direita: amarelo {ax1} vs tinta {x1}"

    brancos = _pixels(im, x0, x1, y0, y1, BRANCO)
    assert not brancos, f"{len(brancos)} pixels brancos no corpo da palavra falada"


def test_pop_nao_move_as_palavras_vizinhas(tmp_path):
    """O pop do contorno nao empurra ninguem: as posicoes sao iguais dentro e fora do pop."""
    ass = _legenda(tmp_path)
    dentro = _quadro(ass, 0.35, tmp_path)  # dentro do pop de "wound"
    depois = _quadro(ass, 0.60, tmp_path)
    y0, y1 = _faixa(depois)
    windows = _caixas(depois, y0, y1)
    assert len(windows) == 3

    def preenchimento(im, x0, x1):
        # corpo do glifo: amarelo (ja cantado) ou branco (ainda nao cantado); o
        # contorno que pulsa fica de fora e nao muda o preenchimento.
        pontos = _pixels(im, x0, x1, y0, y1, lambda r, g, b: AMARELO(r, g, b) or BRANCO(r, g, b))
        assert pontos, "palavra sem preenchimento no quadro"
        return _caixa(pontos)

    for x0, x1 in windows:
        assert preenchimento(dentro, x0, x1) == preenchimento(depois, x0, x1), (
            "o pop moveu a palavra: veja subs._ass_pop")

    # E o pop existe: o contorno de "wound" fica mais alto dentro dele.
    x0, x1 = windows[1]
    tinta_dentro = _caixa(_pixels(dentro, x0, x1, y0 - 40, y1, lambda r, g, b: (r, g, b) != FUNDO))
    tinta_depois = _caixa(_pixels(depois, x0, x1, y0 - 40, y1, lambda r, g, b: (r, g, b) != FUNDO))
    assert tinta_dentro[2] <= tinta_depois[2] - 3, (
        f"contorno do pop nao pulsou: topo {tinta_dentro[2]} vs {tinta_depois[2]}")
