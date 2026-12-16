from PIL import Image
import pytest

from dramamuse import remotion_m4


def _claro(rgba):
    r, g, b, _ = rgba
    return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30


def test_mascara_remove_saia_de_fundo_branco_conectada_a_borda(tmp_path):
    w, h = 100, 100
    fundo = (250, 249, 247, 255)
    escuro = (35, 35, 35, 255)
    branco_interno = (250, 250, 250, 255)
    cor_clara = (238, 224, 176, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    # sujeito com contorno escuro
    for y in range(15, 55):
        for x in range(25, 75):
            pix[x, y] = escuro
    # branco interno da roupa/olho, cercado de escuro (nao alcancavel pela borda)
    for y in range(25, 45):
        for x in range(40, 60):
            pix[x, y] = branco_interno
    # cor clara de roupa encostada no fundo, mas fora do criterio quase branco
    for y in range(25, 36):
        for x in range(75, 89):
            pix[x, y] = cor_clara
    origem = tmp_path / "bruto.png"
    img.save(origem)

    # mascara do BiRefNet: sujeito + cor clara + "saia" de fundo branco ate a borda
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    for y in range(15, 55):
        for x in range(25, 75):
            ap[x, y] = 255
    for y in range(25, 36):
        for x in range(75, 89):
            ap[x, y] = 255
    for y in range(55, h):
        for x in range(30, 70):
            ap[x, y] = 255
    caminho_alfa = tmp_path / "alfa.png"
    alfa.save(caminho_alfa)

    destino = tmp_path / "sticker.png"
    largura, altura = remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )

    assert altura <= 60, "a saia de fundo branco deveria ter sido removida"
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    assert rgba.size == (largura, altura)

    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    brancos_opacos = [p for p in opacos if _claro(p)]
    assert len(brancos_opacos) >= 150, "branco interno deveria continuar opaco"
    assert any(p[:3] == cor_clara[:3] for p in opacos), "roupa clara deveria ser preservada"
    # nenhum pixel do fundo externo deve sobrar opaco abaixo do sujeito
    assert len(brancos_opacos) < 600


def test_mascara_so_com_fundo_externo_levanta_value_error(tmp_path):
    origem = tmp_path / "bruto.png"
    Image.new("RGBA", (40, 40), (250, 250, 250, 255)).save(origem)
    alfa = tmp_path / "alfa.png"
    Image.new("L", (40, 40), 255).save(alfa)
    destino = tmp_path / "sticker.png"

    with pytest.raises(ValueError, match="mascara de alfa vazia"):
        remotion_m4.recortar_sticker(origem, destino, borda_px=0, mascara=alfa)
    assert not destino.exists()
