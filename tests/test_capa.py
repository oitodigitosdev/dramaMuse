import glob
import json
import os
import subprocess

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageStat

from dramamuse import capa
from dramamuse.modelado import ADJETIVOS_CULTURA


def _quadro(caminho, tipo):
    im = Image.new("RGB", (720, 1280), (20, 20, 24))
    d = ImageDraw.Draw(im)
    if tipo == "contraste":
        for i in range(0, 720, 60):
            d.rectangle((i, 400, i + 30, 900), fill=(230, 220, 200))
    elif tipo == "claro":
        d.rectangle((0, 0, 720, 1280), fill=(250, 250, 250))
    im.save(caminho)


def _episodio(tmp_path, ep="s01e13", titulo="Who Inherits the Whistle", com_recibo=True):
    p = tmp_path / ep
    p.mkdir()
    _quadro(p / "imagem-01.png", "escuro")
    _quadro(p / "imagem-02.png", "contraste")
    _quadro(p / "imagem-03.png", "claro")
    numero = ep.upper()
    (p / "roteiro.json").write_text(json.dumps({
        "titulo": titulo,
        "metadados": {"titulo_post": f"{titulo} | The Night Road Tapes {numero}"}}))
    if com_recibo:
        (p / "temporada.json").write_text(json.dumps({"id": ep}))
    return p


def test_dados_do_episodio_numero_titulo_e_imagem_mais_forte(tmp_path):
    d = capa.dados_do_episodio(str(_episodio(tmp_path)))
    assert (d["temporada"], d["episodio"], d["n_temporada"], d["n_episodio"]) == ("S01", "E13", 1, 13)
    assert d["titulo"] == "Who Inherits the Whistle"
    assert d["serie"] == capa.SERIE_PADRAO
    assert d["imagem"].endswith("imagem-02.png")


def test_numero_cai_para_o_titulo_post_e_serie_vem_do_readme(tmp_path, monkeypatch):
    p = _episodio(tmp_path, ep="s02e04", com_recibo=False)
    temporada = tmp_path / "temporada"
    temporada.mkdir()
    (temporada / "README.md").write_text('---\nnome: "Outra Serie"\n---\n# x\n')
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(temporada))
    d = capa.dados_do_episodio(str(p))
    assert (d["temporada"], d["episodio"], d["serie"]) == ("S02", "E04", "Outra Serie")


def test_sem_numero_recusa(tmp_path):
    p = _episodio(tmp_path, com_recibo=False)
    (p / "roteiro.json").write_text(json.dumps({"titulo": "X", "metadados": {"titulo_post": "X"}}))
    with pytest.raises(ValueError, match="sem numero"):
        capa.dados_do_episodio(str(p))


def test_imagem_explicita_vence_a_escolha(tmp_path):
    p = _episodio(tmp_path)
    d = capa.dados_do_episodio(str(p), imagem=str(p / "imagem-01.png"))
    assert d["imagem"].endswith("imagem-01.png")


def _ambar(px):
    return all(abs(a - b) <= 12 for a, b in zip(px, capa.AMBAR))


def test_capa_1080x1920_com_selo_sempre_no_mesmo_lugar(tmp_path):
    a = capa.gerar_capa(str(_episodio(tmp_path, "s01e13", "Who Inherits the Whistle")))
    b = capa.gerar_capa(str(_episodio(tmp_path, "s01e02", "A Much Longer Title That Still Has To Fit")))
    for caminho in (a, b):
        im = Image.open(caminho)
        assert im.format == "JPEG" and im.size == (1080, 1920)
        rgb = im.convert("RGB")
        # cantos internos do selo (fixos) sao ambar nos dois episodios
        for xy in ((240, 590), (850, 590), (240, 735), (850, 735)):
            assert _ambar(rgb.getpixel(xy)), (caminho, xy, rgb.getpixel(xy))


def test_saida_png_e_recortes(tmp_path):
    p = _episodio(tmp_path)
    destino = capa.gerar_capa(str(p), str(tmp_path / "prev" / "e13.png"))
    assert Image.open(destino).format == "PNG"
    assert Image.open(capa.recorte(destino, (1, 1), str(tmp_path / "q.jpg"))).size == (1080, 1080)


def test_titulo_cabe_em_ate_3_linhas_dentro_da_margem():
    tam, linhas = capa.layout_titulo("The Woman Who Waited At Kilometer Forty Two")
    assert 1 <= len(linhas) <= 3 and tam >= 80
    tam_curto, linhas_curto = capa.layout_titulo("Lobisomem")
    assert linhas_curto == ["LOBISOMEM"] and tam_curto >= tam


def test_titulo_impossivel_recusa():
    with pytest.raises(ValueError, match="nao cabe"):
        capa.layout_titulo("Supercalifragilisticexpialidociousssssssssss")


def test_capa_do_gancho_mantem_o_titulo(tmp_path):
    caminho = capa.capa_do_gancho(str(tmp_path / "capa.jpg"), "IT SPELLED THE NAME")
    with Image.open(caminho) as im:
        assert im.format == "JPEG" and im.size == (1080, 1920)
        rgb = im.convert("RGB")
        # texto creme grande na faixa do titulo (a capa continua com o gancho)
        claros = sum(1 for y in range(1050, 1480, 4) for x in range(130, 950, 4)
                     if min(rgb.getpixel((x, y))) > 200)
    assert claros > 50


def test_offset_da_capa_so_vale_para_o_mesmo_video(tmp_path):
    (tmp_path / "capa.json").write_text(json.dumps({"offset_ms": 77250, "short_sha256": "abc"}))
    assert capa.offset_da_capa(str(tmp_path), "abc") == 77250
    assert capa.offset_da_capa(str(tmp_path), "outro") is None
    assert capa.offset_da_capa(str(tmp_path / "nada"), "abc") is None


def test_cartela_fica_na_area_segura_acima_da_legenda(tmp_path):
    caminho = tmp_path / "cartela.png"
    capa.desenhar_cartela(str(caminho), "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT")
    with Image.open(caminho) as imagem:
        caixa = imagem.convert("L").point(
            lambda pixel: 255 if pixel > 200 else 0).getbbox()
    assert caixa is not None
    x0, y0, x1, y1 = caixa
    assert x0 >= 0.12 * capa.CARTELA_LARGURA, caixa
    assert x1 <= 0.88 * capa.CARTELA_LARGURA, caixa
    assert y0 >= 0.12 * capa.CARTELA_ALTURA, caixa
    assert y1 <= 0.45 * capa.CARTELA_ALTURA, caixa


def test_cartela_quebra_em_no_maximo_cinco_linhas():
    desenho = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    largura = capa.CARTELA_LARGURA * (1 - 2 * capa.CARTELA_MARGEM_X)
    altura = capa.CARTELA_ALTURA * (capa.CARTELA_TEXTO_BASE - capa.CARTELA_TEXTO_TOPO)
    _fonte, linhas, _tamanho = capa._layout_da_cartela(
        desenho, "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT", largura, altura)
    assert len(linhas) <= 5


def test_cartela_recusa_episodio_ja_publicado(tmp_path):
    p = _episodio(tmp_path)
    (p / "publicacao.json").write_text("{}")
    with pytest.raises(RuntimeError, match="publicacao incerto ou pendente"):
        capa.cartela_final(str(p))


def test_texto_do_selo_do_avulso_nunca_mostra_o_id_interno():
    assert capa.texto_do_selo(
        {"avulso": True, "id": "avulso-2026-11-19-manha"},
        "avulso-2026-11-19-manha") == ""
    assert capa.texto_do_selo({"cultura": None}, "avulso-2026-11-18") == ""


def test_texto_do_selo_do_avulso_com_cultura_usa_o_adjetivo():
    assert capa.texto_do_selo({"avulso": True, "cultura": "chilena"},
                              "avulso-2026-11-19-manha") == "CHILEAN FOLKLORE"


def test_texto_do_selo_da_serie_e_o_sxxeyy():
    assert capa.texto_do_selo({}, "s01e13") == "S01 · E13"
    assert capa.texto_do_selo({"id": "S02E04"}) == "S02 · E04"


@pytest.mark.parametrize("cultura", sorted(
    c for c, adjetivo in ADJETIVOS_CULTURA.items() if adjetivo))
def test_selo_de_cultura_cabe_na_faixa(tmp_path, cultura):
    """O selo de toda cultura (ex.: JAVANESE FOLKLORE) não vaza da faixa âmbar."""
    selo = capa.texto_do_selo({"cultura": cultura}, "avulso-2026-11-20-manha")
    assert selo.endswith(" FOLKLORE")
    # _caber devolve o tamanho mínimo mesmo sem caber: no mínimo, o texto
    # precisa caber na largura útil (660 - 150), senão cobre o ponto vermelho.
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    fonte = capa._fonte("BebasNeue-Regular.ttf", 60)
    assert sum(d.textlength(c, font=fonte) for c in selo) <= 510
    branco = tmp_path / "branco.png"
    Image.new("RGB", (1080, 1920), (255, 255, 255)).save(branco)
    caminho = capa.capa_do_gancho(str(tmp_path / "capa.jpg"), "IT SPELLED THE NAME",
                                  selo=selo, imagem=str(branco))
    centro = capa.LARGURA // 2
    with Image.open(caminho) as im:
        cinza = im.convert("L")
        fora = [cinza.getpixel((x, y))
                for y in range(capa.SELO[0], capa.SELO[1], 3)
                for x in [*range(centro - 420, centro - 350, 3), *range(centro + 350, centro + 420, 3)]]
    assert min(fora) > 60


def test_avulso_sem_cultura_sai_sem_selo(tmp_path):
    branco = tmp_path / "branco.png"
    Image.new("RGB", (1080, 1920), (255, 255, 255)).save(branco)
    caminho = capa.capa_do_gancho(str(tmp_path / "capa.jpg"), "IT SPELLED THE NAME",
                                  selo="", imagem=str(branco))
    centro = capa.LARGURA // 2
    with Image.open(caminho) as im:
        rgb = im.convert("RGB")
        faixa = [rgb.getpixel((x, y))
                 for y in range(580, 740, 10) for x in range(centro - 300, centro + 300, 10)]
    assert not any(_ambar(pixel) for pixel in faixa)


def _videoclip(caminho):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0x101014:s=1080x1920:d=0.2:r=30",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                    "-t", "0.2", "-shortest", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", caminho],
                   check=True, timeout=600)
    return caminho


def _videoclip_de_um_segundo(caminho):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0xE0E0E0:s=1080x1920:d=1:r=30",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                    "-t", "1", "-shortest", "-c:v", "libx264", "-preset",
                    "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", caminho],
                   check=True, timeout=600)
    return caminho


def _quadros(video, pasta, ate=16):
    os.makedirs(pasta, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf",
                    f"select='between(n\\,0\\,{ate})'", "-fps_mode", "passthrough",
                    os.path.join(pasta, "q-%03d.png")], check=True, timeout=600)
    return sorted(glob.glob(os.path.join(pasta, "q-*.png")))


def _diferenca_media(a, b):
    with Image.open(a) as ia, Image.open(b) as ib:
        dif = ImageChops.difference(ia.convert("RGB"), ib.convert("RGB"))
    return sum(ImageStat.Stat(dif).mean) / 3


def _duracao(video):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", video],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def _cor_do_video(video):
    """Etiquetas de cor do primeiro stream de video, como o ffprobe as le."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=color_space,color_primaries,color_transfer",
                        "-of", "default=nw=1", video],
                       capture_output=True, text=True, check=True)
    return dict(linha.split("=", 1) for linha in r.stdout.splitlines() if "=" in linha)


def _md5_audio(video):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-map", "0:a",
                        "-c", "copy", "-f", "md5", "-"],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def test_queimar_no_frame0_cobre_os_primeiros_meio_segundo(tmp_path):
    """Quadros 0-14 sao a capa; o 15 ja e o original, com mesma duracao e audio."""
    video = _videoclip_de_um_segundo(str(tmp_path / "curto.mp4"))
    capa_png = tmp_path / "capa.png"
    im = Image.new("RGB", (1080, 1920), (25, 25, 35))
    ImageDraw.Draw(im).rectangle((460, 900, 740, 1120), fill=(230, 180, 40))
    im.save(capa_png)
    saida = str(tmp_path / "queimado.mp4")
    capa.queimar_no_frame0(video, str(capa_png), saida)
    queimados = _quadros(saida, str(tmp_path / "queimado"))
    originais = _quadros(video, str(tmp_path / "original"))
    assert len(queimados) == len(originais) == 17
    assert round(capa.CAPA_INICIO_S * 30) == 15
    for k in range(15):
        assert _diferenca_media(queimados[k], queimados[0]) < 0.5
        assert _diferenca_media(queimados[k], originais[k]) > 50
    assert _diferenca_media(queimados[15], queimados[0]) > 50
    assert _diferenca_media(queimados[15], originais[15]) < 0.5
    assert _duracao(saida) == pytest.approx(_duracao(video), abs=0.01)
    assert _md5_audio(saida) == _md5_audio(video)


@pytest.mark.slow
def test_queimar_no_frame0_mantem_bt709_no_short_final(tmp_path):
    """O re-encode da capa nao pode apagar as etiquetas BT.709 do render."""
    video = _videoclip(str(tmp_path / "curto.mp4"))
    capa_png = tmp_path / "capa.png"
    Image.new("RGB", (1080, 1920), (25, 25, 35)).save(capa_png)
    saida = str(tmp_path / "queimado.mp4")
    capa.queimar_no_frame0(video, str(capa_png), saida)
    assert _cor_do_video(saida) == {"color_space": "bt709", "color_primaries": "bt709",
                                    "color_transfer": "bt709"}


def test_queimar_no_frame0_marca_bt709_nos_quadros(tmp_path, monkeypatch):
    """No ffmpeg 9 so com o setparams o arquivo final sai com primaries/transfer."""
    assert capa.FILTRO_COR_BT709 == (
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709")
    chamadas = []

    def falso_run(cmd, **kw):
        chamadas.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(capa.subprocess, "run", falso_run)
    video = tmp_path / "curto.mp4"
    video.write_bytes(b"x")
    capa.queimar_no_frame0(str(video), str(video), str(tmp_path / "sai.mp4"))
    filtro = chamadas[-1][chamadas[-1].index("-filter_complex") + 1]
    assert f"format=auto,{capa.FILTRO_COR_BT709}[v]" in filtro
    assert chamadas[-1][-1] == str(tmp_path / "sai.mp4")


@pytest.mark.slow
def test_cartela_final_mantem_bt709_no_short_final(tmp_path):
    """A cartela legada tambem re-encoda o video final; as etiquetas continuam."""
    p = _episodio(tmp_path)
    _videoclip(str(p / "short.mp4"))
    (p / "credito.txt").write_text(
        "Song — Author\nhttps://source.test/song\nCC-BY 4.0", encoding="utf-8")
    capa.cartela_final(str(p))
    assert _cor_do_video(str(p / "short.mp4")) == {
        "color_space": "bt709", "color_primaries": "bt709", "color_transfer": "bt709"}


def test_teto_de_bitrate_mantem_video_longo_abaixo_do_limite_do_cloudinary():
    for duracao in (60.0, 206.0, 240.0):
        kbps = int(capa.teto_de_bitrate(duracao)[1].rstrip("k"))
        megabytes = duracao * (kbps + capa.BITRATE_AUDIO_KBPS) / 8000
        assert megabytes <= capa.TAMANHO_MAX_PUBLICACAO_MB
    assert capa.teto_de_bitrate(0.0) == []


def test_gravar_capa_json_preserva_bytes_da_cartela_final_e_frame0(tmp_path):
    import hashlib
    import json

    mp4 = tmp_path / "short.mp4"
    mp4.write_bytes(b"video-bytes")
    sha = hashlib.sha256(b"video-bytes").hexdigest()

    capa.gravar_capa_json(
        str(tmp_path), str(mp4), offset_ms=1234, segundos=2.5, arquivo="capa.jpg",
    )
    esperado_cartela = json.dumps(
        {"arquivo": "capa.jpg", "segundos": 2.5, "offset_ms": 1234, "short_sha256": sha},
        ensure_ascii=False, indent=2,
    ).encode("utf-8")
    assert (tmp_path / "capa.json").read_bytes() == esperado_cartela

    capa.gravar_capa_json(str(tmp_path), str(mp4), offset_ms=0, segundos=0.5)
    esperado_frame0 = json.dumps(
        {"offset_ms": 0, "short_sha256": sha, "segundos": 0.5},
        ensure_ascii=False, indent=2,
    ).encode("utf-8")
    assert (tmp_path / "capa.json").read_bytes() == esperado_frame0
