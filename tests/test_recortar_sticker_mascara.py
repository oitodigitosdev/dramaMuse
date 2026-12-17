from PIL import Image
import pytest

from dramamuse import remotion_m4


def _claro(rgba):
    r, g, b, _ = rgba
    return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30


def _salvar_alfa_rgba(caminho, alfa_l):
    """Grava a mascara como PNG RGBA com o alfa no canal A (formato BiRefNet)."""
    rgba = Image.new("RGBA", alfa_l.size, (0, 0, 0, 0))
    rgba.putalpha(alfa_l)
    rgba.save(caminho)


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
    _salvar_alfa_rgba(caminho_alfa, alfa)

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


def test_mascara_preserva_roupa_offwhite_e_cinza_sem_contorno(tmp_path):
    w, h = 100, 100
    fundo = (250, 249, 247, 255)
    offwhite = (235, 232, 224, 255)
    cinza = (220, 220, 220, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    # roupas encostadas no fundo, sem contorno escuro fechado
    for y in range(20, 80):
        for x in range(10, 42):
            pix[x, y] = offwhite
            ap[x, y] = 255
    for y in range(20, 80):
        for x in range(58, 90):
            pix[x, y] = cinza
            ap[x, y] = 255
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    largura, altura = remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    assert rgba.size == (largura, altura)
    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    assert sum(1 for p in opacos if p[:3] == offwhite[:3]) >= 500, (
        "roupa off-white 235,232,224 deveria ser preservada"
    )
    assert sum(1 for p in opacos if p[:3] == cinza[:3]) >= 500, (
        "roupa cinza 220 deveria ser preservada"
    )


def test_mascara_preserva_vestido_branco_na_borda_inferior_entre_tracos(tmp_path):
    w, h = 120, 120
    fundo = (253, 253, 253, 255)
    escuro = (35, 35, 35, 255)
    vestido = (252, 252, 251, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    for y in range(10, 30):
        for x in range(35, 86):
            pix[x, y] = escuro
            ap[x, y] = 255
    for y in range(30, h):
        for x in range(35, 45):
            pix[x, y] = escuro
            ap[x, y] = 255
        for x in range(45, 76):
            pix[x, y] = vestido
            ap[x, y] = 255
        for x in range(76, 86):
            pix[x, y] = escuro
            ap[x, y] = 255
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    largura, altura = rgba.size
    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    assert sum(1 for p in opacos if p[:3] == vestido[:3]) >= 800, (
        "vestido branco cortado pela borda entre tracos escuros deveria ficar opaco"
    )


def test_mascara_restaura_vestido_com_buraco_aberto_e_preserva_vaos(tmp_path):
    w, h = 180, 180
    fundo = (253, 253, 253, 255)
    escuro = (35, 35, 35, 255)
    vestido = (252, 255, 241, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()

    # Bracos laterais com apoio de alfa, separados do vestido por vao de fundo.
    for x0, x1 in ((12, 21), (159, 168)):
        for y in range(20, 171):
            for x in range(x0, x1):
                pix[x, y] = escuro
                ap[x, y] = 255
    # Contornos quase verticais do vestido, persistentes e com alfa.
    for x0, x1 in ((45, 54), (126, 135)):
        for y in range(20, h):
            for x in range(x0, x1):
                pix[x, y] = escuro
                ap[x, y] = 255
    for y in range(20, h):
        for x in range(54, 126):
            pix[x, y] = vestido
            ap[x, y] = 255
    # Buraco de alfa no vestido aberto para o exterior pela borda de baixo.
    for y in range(70, h):
        for x in range(70, 111):
            ap[x, y] = 0

    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    largura, altura = rgba.size
    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    assert sum(1 for p in opacos if p[:3] == vestido[:3]) >= 1500, (
        "vestido off-white perdido pelo alfa deveria voltar entre os contornos"
    )
    assert sum(1 for p in opacos if p[:3] == fundo[:3]) == 0, (
        "fundo puro e vaos entre bracos nao podem ser recuperados"
    )
    assert sum(1 for p in opacos if p[:3] == escuro[:3]) >= 500


def test_mascara_nao_restaura_fundo_creme_em_vao_fechado(tmp_path):
    w, h = 160, 160
    fundo = (248, 245, 236, 255)
    escuro = (35, 35, 35, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    # Moldura escura fechada com contornos verticais persistentes e apoio de
    # alfa, isolando um vao fechado de fundo creme sem alfa.
    for y in range(30, 131):
        for x in range(40, 50):
            pix[x, y] = escuro
            ap[x, y] = 255
        for x in range(111, 121):
            pix[x, y] = escuro
            ap[x, y] = 255
    for y in range(30, 40):
        for x in range(40, 121):
            pix[x, y] = escuro
            ap[x, y] = 255
    for y in range(121, 131):
        for x in range(40, 121):
            pix[x, y] = escuro
            ap[x, y] = 255
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    largura, altura = rgba.size
    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    assert sum(1 for p in opacos if p[:3] == fundo[:3]) == 0, (
        "fundo creme medido nas bordas nao pode voltar opaco em vao fechado"
    )
    assert sum(1 for p in opacos if p[:3] == escuro[:3]) >= 500


def test_mascara_nao_fecha_vao_alheio_de_1_2px(tmp_path):
    w, h = 160, 160
    fundo = (253, 253, 253, 255)
    escuro = (35, 35, 35, 255)
    alheio = (200, 120, 120, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    for y in range(20, 70):
        for x in range(30, 130):
            pix[x, y] = escuro
            ap[x, y] = 255
    # Vao vertical de 2 px na metade de cima, longe de qualquer restauracao.
    for y in range(20, 70):
        for x in range(80, 82):
            pix[x, y] = alheio
            ap[x, y] = 0
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    largura, altura = rgba.size
    opacos = [
        rgba.getpixel((x, y))
        for y in range(altura)
        for x in range(largura)
        if rgba.getpixel((x, y))[3] >= 128
    ]
    assert sum(1 for p in opacos if p[:3] == alheio[:3]) == 0, (
        "vao de 1-2 px sem restauracao ao lado nao pode ser fechado"
    )


def test_mascara_preserva_vestido_real_claro_entre_contornos(tmp_path):
    w, h = 180, 180
    fundo = (253, 253, 253, 255)
    escuro = (35, 35, 35, 255)
    vestido_claro = (252, 255, 241, 255)
    vestido_quase_branco = (253, 253, 241, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    for x0, x1 in ((45, 54), (126, 135)):
        for y in range(20, h):
            for x in range(x0, x1):
                pix[x, y] = escuro
                ap[x, y] = 255
    for y in range(20, h):
        for x in range(54, 126):
            pix[x, y] = vestido_claro if y < 90 else vestido_quase_branco
            ap[x, y] = 255
    for y in range(60, h):
        for x in range(70, 111):
            ap[x, y] = 0
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    # O recorte comeca em (bbox - 8): bbox da mascara limpa e (43,18,137,180),
    # entao o recorte e (35,10,145,180).
    ox, oy = 35, 10
    assert rgba.size == (145 - ox, 180 - oy)
    # Regiao que era transparente no alfa original: x70..110, y60..179.
    for y in range(60, 180):
        esperado = vestido_claro[:3] if y < 90 else vestido_quase_branco[:3]
        for x in range(70, 111):
            p = rgba.getpixel((x - ox, y - oy))
            assert p[3] >= 128 and p[:3] == esperado, (
                f"vestido restaurado em ({x},{y}) deveria ser {esperado}, veio {p}"
            )


def test_mascara_micro_vao_de_fundo_adjacente_a_restaurado_fica_aberto(tmp_path):
    w, h = 180, 180
    fundo = (248, 245, 236, 255)
    escuro = (35, 35, 35, 255)
    vestido = (252, 255, 241, 255)
    img = Image.new("RGBA", (w, h), fundo)
    pix = img.load()
    alfa = Image.new("L", (w, h), 0)
    ap = alfa.load()
    for x0, x1 in ((45, 54), (126, 135)):
        for y in range(20, h):
            for x in range(x0, x1):
                pix[x, y] = escuro
                ap[x, y] = 255
    for y in range(20, h):
        for x in range(54, 126):
            pix[x, y] = vestido
            ap[x, y] = 255
    # Buraco de alfa no vestido (topo) e fresta de 2 px com cor do fundo
    # no meio do tecido restaurado: a fresta e cor de fundo, nao fecha.
    for y in range(25, 60):
        for x in range(70, 111):
            ap[x, y] = 0
        for x in range(90, 92):
            ap[x, y] = 0
    for y in range(25, 60):
        for x in range(90, 92):
            pix[x, y] = fundo
    origem = tmp_path / "bruto.png"
    img.save(origem)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)

    destino = tmp_path / "sticker.png"
    remotion_m4.recortar_sticker(
        origem, destino, borda_px=0, mascara=caminho_alfa,
    )
    with Image.open(destino) as out:
        rgba = out.convert("RGBA")
    # O recorte comeca em (bbox - 8): bbox da mascara limpa e (43,18,137,180),
    # entao o recorte e (35,10,145,180).
    ox, oy = 35, 10
    assert rgba.size == (145 - ox, 180 - oy)
    # Regiao que era transparente no alfa original: x70..110, y25..59, com a
    # fresta de fundo em x90..91. O tecido restaurado dos dois lados tem que
    # ficar opaco, e a fresta tem que continuar transparente mesmo encostada.
    for y in range(25, 60):
        for x in range(70, 111):
            p = rgba.getpixel((x - ox, y - oy))
            if x in (90, 91):
                assert p[3] < 128, (
                    f"micro-vao de fundo em ({x},{y}) nao pode ser fechado, veio {p}"
                )
            elif x in (89, 92):
                # A erosao e o desfoque da limpeza suavizam a borda da fresta.
                continue
            else:
                assert p[3] >= 128 and p[:3] == vestido[:3], (
                    f"tecido restaurado em ({x},{y}) deveria ser {vestido}, veio {p}"
                )
    # Tecido restaurado imediatamente vizinho a fresta nos dois lados,
    # dentro da area que era transparente no alfa original.
    for x in (88, 93):
        for y in range(25, 60):
            p = rgba.getpixel((x - ox, y - oy))
            assert p[3] >= 128 and p[:3] == vestido[:3], (
                f"tecido restaurado vizinho a fresta em ({x},{y}) veio {p}"
            )


def test_mascara_so_com_fundo_externo_levanta_value_error(tmp_path):
    origem = tmp_path / "bruto.png"
    Image.new("RGBA", (40, 40), (250, 250, 250, 255)).save(origem)
    alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(alfa, Image.new("L", (40, 40), 255))
    destino = tmp_path / "sticker.png"

    with pytest.raises(ValueError, match="mascara de alfa vazia"):
        remotion_m4.recortar_sticker(origem, destino, borda_px=0, mascara=alfa)
    assert not destino.exists()


def test_mascara_que_some_na_limpeza_nao_grava_png_transparente(tmp_path):
    origem = tmp_path / "bruto.png"
    img = Image.new("RGBA", (40, 40), (253, 253, 253, 255))
    for y in range(19, 21):
        for x in range(19, 21):
            img.putpixel((x, y), (35, 35, 35, 255))
    img.save(origem)
    alfa = Image.new("L", (40, 40), 0)
    for y in range(19, 21):
        for x in range(19, 21):
            alfa.putpixel((x, y), 255)
    caminho_alfa = tmp_path / "alfa.png"
    _salvar_alfa_rgba(caminho_alfa, alfa)
    destino = tmp_path / "sticker.png"

    with pytest.raises(ValueError, match="mascara de alfa vazia"):
        remotion_m4.recortar_sticker(
            origem, destino, borda_px=0, mascara=caminho_alfa,
        )
    assert not destino.exists()


def test_fallback_sem_sujeito_nao_grava_png_transparente(tmp_path):
    origem = tmp_path / "bruto.png"
    Image.new("RGBA", (40, 40), (250, 250, 250, 255)).save(origem)
    destino = tmp_path / "sticker.png"

    with pytest.raises(ValueError, match="mascara de alfa vazia"):
        remotion_m4.recortar_sticker(origem, destino, borda_px=0)
    assert not destino.exists()
