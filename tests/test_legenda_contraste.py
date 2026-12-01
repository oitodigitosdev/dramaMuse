import subprocess

from PIL import Image, ImageChops

from dramamuse import subs

ESCUROS_MINIMOS, CLAROS_MINIMOS = 0.16, 0.25


def _legenda(tmp_path):
    frases = [{"inicio": 0.0, "fim": 2.0, "palavras": [
        {"word": w, "start_ms": i * 400, "end_ms": (i + 1) * 400}
        for i, w in enumerate(["the", "wound", "closed."])]}]
    return subs.escrever_ass(frases, str(tmp_path / "legenda.ass"))


def _luminancia_e_caixa(ass, cor, tmp_path):
    bruto = tmp_path / f"quadro-{cor}.rgb"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"color=c=0x{cor}:s=1080x1920:d=2:r=30", "-vf", subs.filtro_ass(ass),
         "-ss", "1.5", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
         str(bruto)], check=True)
    L = Image.frombytes("RGB", (1080, 1920), bruto.read_bytes()).convert("L")
    fundo = L.getpixel((0, 0))
    mascara = ImageChops.difference(L, Image.new("L", L.size, fundo)).point(lambda v: 255 if v > 30 else 0)
    return L, mascara.getbbox()


def _fracao(L, caixa, minimo, maximo):
    hist = L.crop(caixa).histogram()
    return sum(hist[minimo:maximo]) / sum(hist)


def test_contorno_escuro_separa_a_legenda_do_fundo_creme(tmp_path):
    L, caixa = _luminancia_e_caixa(_legenda(tmp_path), "F0E8D8", tmp_path)
    escuros = _fracao(L, caixa, 0, 60)
    assert escuros >= ESCUROS_MINIMOS, (
        f"fracao de pixels escuros medida {escuros:.3f} < {ESCUROS_MINIMOS}: "
        "contorno da legenda: veja subs.escrever_ass")


def test_legenda_continua_visivel_no_fundo_escuro(tmp_path):
    L, caixa = _luminancia_e_caixa(_legenda(tmp_path), "101010", tmp_path)
    claros = _fracao(L, caixa, 171, 256)
    assert claros >= CLAROS_MINIMOS, (
        f"fracao de pixels claros medida {claros:.3f} < {CLAROS_MINIMOS}: "
        "contorno da legenda: veja subs.escrever_ass")
