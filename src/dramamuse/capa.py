"""Capa (thumbnail) do episodio: `capa.jpg` 1080x1920, mesmo layout em todo episodio.

Gerada so com Pillow a partir do que o episodio ja tem (sem LLM, sem gerador de imagem):

- serie: `nome:` do README.md da temporada (pasta do `temporada.json` ou DRAMAMUSE_TEMPORADA);
  sem README, SERIE_PADRAO;
- temporada e numero: `id` do `temporada.json` (s01e13), ou `SxxEyy` do `titulo_post`;
- titulo: `titulo` do roteiro, ou o `titulo_post` antes do " | ";
- imagem: o quadro mais forte entre as `imagem-NN.png` do episodio (contraste no miolo,
  sem ser escuro demais); `--imagem` escolhe outra.

Layout fixo (o publico reconhece a sequencia pela posicao, nao so pelo texto):
- y 440: nome da serie em ambar, espacado, com fio embaixo;
- y 560-760: selo ambar com "S01 · E13" em preto, sempre no mesmo lugar e tamanho;
- y 782: "SEASON 1 · EPISODE 13" em creme;
- miolo: o quadro do episodio, vivo;
- base do quadrado (ate y 1480): titulo grande em creme com contorno preto.
Todo texto fica no quadrado central y 420-1500 (recorte 1:1 do grid do Instagram e 3:4 do
perfil) e em x 130-950 (longe da coluna de botoes do TikTok/Reels).

Cartela final (manual/legado): `cartela_final` emenda a capa nos ultimos 0,4 s do short.mp4,
registra `cartela_final_s` no manifesto (o `--verificar` desconta) e grava `capa.json` com o
offset e o sha256 do video. O pipeline nao chama mais a cartela: o Buffer nao aceita imagem de
capa separada para video, entao a capa vai no inicio do video.

Cartela de texto do roteiro modelado: `desenhar_cartela` grava um PNG 768x1344 com o texto em
caixa alta, fundo quase preto e o acento vermelho do canal; o pipeline a usa no lugar de uma
imagem do Runware quando a tomada do viral e uma cartela.

Capa no inicio do video (fluxo do pipeline): `capa_do_gancho` desenha a capa so
com Pillow (fundo sintetico + serie + selo + texto do gancho) e o render a
entrega como `capa=` na MESMA passada final do `ass` (`render.montar`/
`montar_tomadas`), cobrindo os primeiros `CAPA_INICIO_S` s sem re-encodar o
video. `queimar_no_frame0` faz a mesma cobertura numa passada separada e fica
para `--amostra-frame0` e reparo manual. Depois da capa a cena fica limpa.
`extrair_frame0` tira o PNG da comparacao. `desenhar`/`gerar_capa` nao mudaram.

Fontes livres em `fontes/` (Bebas Neue OFL, Permanent Marker e Special Elite Apache 2.0).

    python -m dramamuse.capa PASTA [--saida ARQ] [--imagem PNG] [--id s01e13] [--titulo T] [--recortes]
    python -m dramamuse.capa PASTA --cartela      # emenda no short.mp4 (so com o sim do Marcos)
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import random
import re
import subprocess

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

from .render import ARGS_COR_BT709, FILTRO_COR_BT709

LARGURA, ALTURA = 1080, 1920
QUADRADO = (420, 1500)          # recorte 1:1 central (grid do Instagram)
TEXTO_X = (130, 950)            # fora da coluna de botoes a direita
SERIE_PADRAO = "Legends in Ink"
NOME_ARQUIVO = "capa.jpg"
FONTES = os.path.join(os.path.dirname(__file__), "fontes")
CARTELA_S = 0.4
CAPA_INICIO_S = 0.5             # a capa cobre os primeiros quadros do video

# posicoes fixas (mesmas em todo episodio)
Y_SERIE = 440
SELO = (560, 760)               # topo e base do selo SxxEyy
Y_SELO_EXTENSO = 782
TITULO_BASE = QUADRADO[1] - 20  # base do titulo
TITULO_TOPO = 1120              # o titulo cresce para cima ate aqui

AMBAR = (244, 182, 52)
CREME = (247, 242, 232)
PRETO = (10, 10, 12)
VERMELHO = (205, 40, 32)
CARTELA_LARGURA, CARTELA_ALTURA = 768, 1344
# A legenda karaoke ocupa o meio e a base: o texto da cartela fica no terco superior.
CARTELA_TEXTO_TOPO, CARTELA_TEXTO_BASE = 0.12, 0.45
CARTELA_MARGEM_X = 0.12
CARTELA_MAX_LINHAS = 5


def _fonte(nome: str, tamanho: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(os.path.join(FONTES, nome), tamanho)


def _ler_json(caminho: str) -> dict:
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _nome_da_serie(pasta_temporada: str | None) -> str:
    if pasta_temporada:
        try:
            with open(os.path.join(pasta_temporada, "README.md"), encoding="utf-8") as f:
                texto = f.read()
        except OSError:
            texto = ""
        frente = re.match(r"---\n(.*?)\n---", texto, re.S)
        if frente:
            m = re.search(r'^nome:\s*"?([^"\n]+?)"?\s*$', frente.group(1), re.M)
            if m:
                return m.group(1).strip()
    return SERIE_PADRAO


def nota_imagem(caminho: str) -> float:
    """Quanto o quadro funciona como capa: contraste no miolo visivel (entre o selo e o
    titulo), penalizando quadro escuro ou estourado."""
    im = Image.open(caminho).convert("L").resize((108, 192))
    miolo = im.crop((10, 70, 98, 125))
    st = ImageStat.Stat(miolo)
    media, desvio = st.mean[0], st.stddev[0]
    escuro = min(1.0, media / 70.0)
    estouro = 1.0 - max(0.0, (media - 170.0) / 85.0)
    return round(desvio * escuro * max(estouro, 0.0), 3)


def escolher_imagem(pasta: str) -> str | None:
    """O quadro mais forte do episodio; empate fica com o primeiro (imagem-01, o frame 0)."""
    candidatas = sorted(glob.glob(os.path.join(pasta, "imagem-*.png"))) or \
        sorted(glob.glob(os.path.join(pasta, "cena-*.png")))
    if not candidatas:
        return None
    return max(candidatas, key=lambda c: (nota_imagem(c), -candidatas.index(c)))


def dados_do_episodio(pasta: str, ep_id: str | None = None, titulo: str | None = None,
                      imagem: str | None = None, serie: str | None = None) -> dict:
    """{serie, temporada: 'S01', episodio: 'E13', n_temporada, n_episodio, titulo, imagem}.
    Levanta ValueError se faltar numero, titulo ou imagem."""
    roteiro = _ler_json(os.path.join(pasta, "roteiro.json"))
    recibo = _ler_json(os.path.join(pasta, "temporada.json"))
    meta = roteiro.get("metadados") or {}
    titulo_post = str(meta.get("titulo_post") or "")
    numero = None
    for c in (ep_id, recibo.get("id"), roteiro.get("episodio"), titulo_post):
        m = re.search(r"s(\d{1,2})\s*e(\d{1,3})", str(c or ""), re.I)
        if m:
            numero = (int(m.group(1)), int(m.group(2)))
            break
    if numero is None:
        raise ValueError(f"{pasta}: sem numero do episodio (temporada.json id ou SxxEyy no titulo_post)")
    titulo = (titulo or roteiro.get("titulo") or titulo_post.split(" | ")[0]).strip()
    if not titulo:
        raise ValueError(f"{pasta}: sem titulo do episodio (roteiro.json titulo/titulo_post)")
    imagem = imagem or escolher_imagem(pasta)
    if not imagem or not os.path.exists(imagem):
        raise ValueError(f"{pasta}: sem imagem do episodio (imagem-NN.png)")
    pasta_temporada = recibo.get("pasta") or os.environ.get("DRAMAMUSE_TEMPORADA")
    return {"serie": serie or _nome_da_serie(pasta_temporada),
            "temporada": f"S{numero[0]:02d}", "episodio": f"E{numero[1]:02d}",
            "n_temporada": numero[0], "n_episodio": numero[1],
            "titulo": titulo, "imagem": imagem}


# --- desenho -----------------------------------------------------------------

def _fundo(imagem: str, semente: int) -> Image.Image:
    src = Image.open(imagem).convert("RGB")
    escala = max(LARGURA / src.width, ALTURA / src.height)
    src = src.resize((round(src.width * escala), round(src.height * escala)), Image.LANCZOS)
    x0, y0 = (src.width - LARGURA) // 2, (src.height - ALTURA) // 2
    fundo = src.crop((x0, y0, x0 + LARGURA, y0 + ALTURA))
    # contraste e brilho moderados: a miniatura e vista pequena
    media = ImageStat.Stat(fundo.convert("L")).mean[0]
    if media < 80:
        fundo = ImageEnhance.Brightness(fundo).enhance(min(1.45, 80 / max(media, 1)))
    fundo = ImageEnhance.Contrast(fundo).enhance(1.15)
    fundo = ImageEnhance.Color(fundo).enhance(1.08)
    # escurece topo (serie/selo) e base (titulo); miolo vivo
    sombra = Image.new("L", (1, ALTURA))
    for y in range(ALTURA):
        if y < 860:
            a = 215 - int(165 * y / 860)
        elif y < 1060:
            a = 50
        elif y < 1260:
            a = 50 + int(150 * (y - 1060) / 200)
        else:
            a = min(240, 200 + int(40 * (y - 1260) / 400))
        sombra.putpixel((0, y), a)
    sombra = sombra.resize((LARGURA, ALTURA))
    fundo = Image.composite(Image.new("RGB", fundo.size, (5, 5, 8)), fundo, sombra)
    vinheta = Image.new("L", (LARGURA, ALTURA), 0)
    ImageDraw.Draw(vinheta).ellipse((-300, -160, LARGURA + 300, ALTURA + 160), fill=255)
    fundo = Image.composite(fundo, Image.new("RGB", fundo.size, (0, 0, 0)),
                            vinheta.filter(ImageFilter.GaussianBlur(170)))
    random.seed(semente)
    grao = Image.effect_noise((LARGURA // 2, ALTURA // 2), 36).resize((LARGURA, ALTURA))
    return Image.blend(fundo, Image.merge("RGB", (grao, grao, grao)), 0.04)


def _espacado(d: ImageDraw.ImageDraw, centro_x: float, y: float, texto: str, fonte, cor,
              espaco: int, sombra: bool = True) -> float:
    larguras = [d.textlength(c, font=fonte) for c in texto]
    total = sum(larguras) + espaco * (len(texto) - 1)
    x = centro_x - total / 2
    for c, w in zip(texto, larguras):
        if sombra:
            d.text((x + 3, y + 4), c, font=fonte, fill=(0, 0, 0, 190))
        d.text((x, y), c, font=fonte, fill=cor)
        x += w + espaco
    return total


def _caber(d, texto: str, nome_fonte: str, maximo: int, minimo: int, largura: float, espaco: int = 0):
    for tam in range(maximo, minimo - 1, -2):
        f = _fonte(nome_fonte, tam)
        w = sum(d.textlength(c, font=f) for c in texto) + espaco * (len(texto) - 1)
        if w <= largura:
            return f, tam
    return _fonte(nome_fonte, minimo), minimo


def _quebrar(d: ImageDraw.ImageDraw, palavras: list[str], fonte, n: int) -> tuple[list[str], float]:
    """Melhor quebra em n linhas (menor linha mais larga)."""
    if n == 1:
        linha = " ".join(palavras)
        return [linha], d.textlength(linha, font=fonte)
    melhor = None
    for corte in range(1, len(palavras) - n + 2):
        cabeca = " ".join(palavras[:corte])
        resto, larg = _quebrar(d, palavras[corte:], fonte, n - 1)
        m = max(d.textlength(cabeca, font=fonte), larg)
        if melhor is None or m < melhor[1]:
            melhor = ([cabeca] + resto, m)
    return melhor


def layout_titulo(titulo: str) -> tuple[int, list[str]]:
    """(tamanho da fonte, linhas) do titulo: ate 3 linhas, o maior que cabe."""
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    palavras = titulo.upper().split()
    largura_max = TEXTO_X[1] - TEXTO_X[0]
    for tam in range(200, 79, -4):
        fonte = _fonte("BebasNeue-Regular.ttf", tam)
        for n in range(1, min(3, len(palavras)) + 1):
            linhas, larg = _quebrar(d, palavras, fonte, n)
            if larg <= largura_max and n * tam * 0.9 <= TITULO_BASE - TITULO_TOPO:
                return tam, linhas
    raise ValueError(f"titulo nao cabe na capa: {titulo!r}")


def desenhar(dados: dict) -> Image.Image:
    semente = sum(map(ord, dados["temporada"] + dados["episodio"] + dados["titulo"]))
    capa = _fundo(dados["imagem"], semente)
    d = ImageDraw.Draw(capa, "RGBA")
    centro = LARGURA / 2

    # 1) serie
    serie = dados["serie"].upper()
    f_serie, _ = _caber(d, serie, "BebasNeue-Regular.ttf", 92, 60, TEXTO_X[1] - TEXTO_X[0], 8)
    w = _espacado(d, centro, Y_SERIE, serie, f_serie, AMBAR, 8)
    d.line((centro - w / 2, Y_SERIE + 102, centro + w / 2, Y_SERIE + 102), fill=AMBAR + (220,), width=4)

    # 2) selo SxxEyy: retangulo ambar fixo, texto preto no maior tamanho que cabe
    selo_txt = f"{dados['temporada']} · {dados['episodio']}"
    sx0, sx1 = centro - 330, centro + 330
    d.rounded_rectangle((sx0 + 8, SELO[0] + 12, sx1 + 8, SELO[1] + 12), radius=26, fill=(0, 0, 0, 150))
    d.rounded_rectangle((sx0, SELO[0], sx1, SELO[1]), radius=26, fill=AMBAR)
    d.ellipse((sx0 + 34, (SELO[0] + SELO[1]) / 2 - 16, sx0 + 66, (SELO[0] + SELO[1]) / 2 + 16), fill=VERMELHO)
    f_selo, tam = _caber(d, selo_txt, "BebasNeue-Regular.ttf", 210, 60, sx1 - sx0 - 150)
    x0, y0, x1, y1 = d.textbbox((0, 0), selo_txt, font=f_selo)
    d.text((centro + 22 - (x1 - x0) / 2 - x0, (SELO[0] + SELO[1]) / 2 - (y1 - y0) / 2 - y0),
           selo_txt, font=f_selo, fill=PRETO)

    # 3) extenso
    extenso = f"SEASON {dados['n_temporada']} · EPISODE {dados['n_episodio']}"
    _espacado(d, centro, Y_SELO_EXTENSO, extenso, _fonte("BebasNeue-Regular.ttf", 56), CREME, 6)

    # 4) titulo
    tam, linhas = layout_titulo(dados["titulo"])
    fonte = _fonte("BebasNeue-Regular.ttf", tam)
    passo = tam * 0.9
    y = TITULO_BASE - passo * len(linhas)
    for linha in linhas:
        lw = d.textlength(linha, font=fonte)
        x = centro - lw / 2
        d.text((x + 6, y + 9), linha, font=fonte, fill=(0, 0, 0, 210))
        d.text((x, y), linha, font=fonte, fill=CREME, stroke_width=5, stroke_fill=PRETO)
        y += passo
    return capa


def _salvar_capa(destino: str, img: Image.Image) -> str:
    """Grava a imagem do episodio (troca atomica). Dono unico de `capa.jpg`."""
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    tmp = destino + ".tmp"
    fmt = "PNG" if destino.lower().endswith(".png") else "JPEG"
    img.save(tmp, fmt, **({"quality": 92, "optimize": True} if fmt == "JPEG" else {}))
    os.replace(tmp, destino)
    return destino


def _gerar_capa(pasta: str, saida: str | None = None, **kw) -> str:
    """Grava a capa (JPEG 1080x1920) e devolve o caminho. Padrao: PASTA/capa.jpg."""
    dados = dados_do_episodio(pasta, **kw)
    return _salvar_capa(saida or os.path.join(pasta, NOME_ARQUIVO), desenhar(dados))


def gerar_capa(pasta: str, saida: str | None = None, **kw) -> str:
    from . import artifacts
    with artifacts.slot(pasta):
        from .journal_publicacao import exigir_sem_publicacao_pendente
        exigir_sem_publicacao_pendente(pasta)
        if os.path.exists(os.path.join(pasta, "publicacao.json")):
            raise RuntimeError("existing publication history protects verified media from cover edits")
        artifacts.invalidate(pasta)
        return _gerar_capa(pasta, saida, **kw)


def recorte(caminho: str, proporcao: tuple[int, int], saida: str) -> str:
    """Recorte central (ex.: 1:1 do grid do Instagram, 3:4 do perfil)."""
    im = Image.open(caminho).convert("RGB")
    altura = round(im.width * proporcao[1] / proporcao[0])
    y0 = (im.height - altura) // 2
    im.crop((0, y0, im.width, y0 + altura)).save(saida, "JPEG", quality=90)
    return saida


# --- cartela final + offset para o Buffer --------------------------------------

def _sha256(caminho: str) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _duracao(mp4: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", mp4], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def _cartela_final(pasta: str, segundos: float = CARTELA_S) -> dict:
    """Emenda a capa nos ultimos `segundos` do short.mp4 (troca atomica), registra
    `cartela_final_s` no manifesto e grava `capa.json` {offset_ms, sha256, segundos}.
    Rode ANTES do --verificar; nunca num video ja verificado/publicado."""
    mp4 = os.path.join(pasta, "short.mp4")
    if os.path.exists(os.path.join(pasta, "publicacao.json")):
        raise RuntimeError(f"{pasta}: ja tem publicacao.json; nao mexo no video publicado")
    manifesto_p = os.path.join(pasta, "manifesto.json")
    manifesto = _ler_json(manifesto_p)
    if manifesto.get("cartela_final_s"):
        raise RuntimeError(f"{pasta}: short.mp4 ja tem cartela final")
    from .artifacts import rights
    no_background = rights(pasta, manifesto) is None
    capa = _gerar_capa(pasta)
    dur = _duracao(mp4)
    tmp = mp4 + ".cartela.mp4"
    filtro = (f"[1:v]scale={LARGURA}:{ALTURA},setsar=1,fps=30,format=yuv420p[c];"
              f"[0:v]fps=30,format=yuv420p,setsar=1[v];"
              f"[v][c]concat=n=2:v=1:a=0,{FILTRO_COR_BT709}[vo];"
              f"[0:a]apad=pad_dur={segundos}[ao]")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp4, "-loop", "1", "-t", f"{segundos}",
                    "-i", capa, "-filter_complex", filtro, "-map", "[vo]", "-map", "[ao]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                    # Este re-encode e o video final: repete as etiquetas BT.709 do render.
                    *ARGS_COR_BT709,
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
                    "-t", f"{dur + segundos:.3f}", tmp], check=True)
    os.replace(tmp, mp4)
    from .artifacts import record_render_rights
    if no_background:
        record_render_rights(pasta, None)
    from . import manifesto as manifesto_mod
    manifesto = manifesto_mod.atualizar(pasta, cartela_final_s=segundos)
    return gravar_capa_json(
        pasta, mp4, offset_ms=int(round((dur + segundos / 2) * 1000)),
        segundos=segundos, arquivo=os.path.basename(capa))


def cartela_final(pasta: str, segundos: float = CARTELA_S) -> dict:
    from . import artifacts
    with artifacts.slot(pasta):
        from .journal_publicacao import exigir_sem_publicacao_pendente
        exigir_sem_publicacao_pendente(pasta)
        if os.path.exists(os.path.join(pasta, "publicacao.json")):
            raise RuntimeError("existing publication history protects verified media from cover edits")
        artifacts.invalidate(pasta)
        return _cartela_final(pasta, segundos)


def gravar_capa_json(pasta: str, mp4: str, offset_ms: int, segundos: float,
                     *, arquivo: str | None = None) -> dict:
    """Grava `capa.json` do video final (dono unico)."""
    sha = _sha256(mp4)
    if arquivo is not None:
        info: dict = {
            "arquivo": arquivo,
            "segundos": segundos,
            "offset_ms": offset_ms,
            "short_sha256": sha,
        }
    else:
        info = {
            "offset_ms": offset_ms,
            "short_sha256": sha,
            "segundos": segundos,
        }
    with open(os.path.join(pasta, "capa.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    return info


def offset_da_capa(pasta: str, sha_video: str) -> int | None:
    """offset_ms da cartela se `capa.json` e do mesmo short.mp4; senao None."""
    info = _ler_json(os.path.join(pasta, "capa.json"))
    if info.get("short_sha256") == sha_video and isinstance(info.get("offset_ms"), int):
        return info["offset_ms"]
    return None


# --- capa no inicio do video (opt-in) -----------------------------------------
#
# O Buffer recusa `thumbnailUrl` em video e nao tem capa para YouTube Shorts
# (`publicar._asset_video`; so `metadata.thumbnailOffset` no Instagram/TikTok).
# Por isso a capa vai QUEIMADA nos primeiros `CAPA_INICIO_S` s. O pipeline
# entrega a capa ao render (`capa=` em `render.montar`/`montar_tomadas`), que a
# sobrepoe na mesma passada final do `ass`: um encode, sem re-encodar o
# short.mp4. `queimar_no_frame0` faz a mesma cobertura numa passada separada e
# continua atendendo `--amostra-frame0` e reparo manual.

def _fundo_sintetico(semente: int = 7) -> Image.Image:
    """Fundo noturno 1080x1920 sem quadro do episodio: gradiente, grao e vinheta."""
    base = Image.new("RGB", (LARGURA, ALTURA), (7, 8, 12))
    d = ImageDraw.Draw(base)
    for y in range(ALTURA):
        t = y / (ALTURA - 1)
        r = 6 + int(12 * max(0.0, 1 - abs(t - 0.45) * 2.2))
        g = 8 + int(14 * max(0.0, 1 - abs(t - 0.50) * 2.2))
        b = 14 + int(26 * max(0.0, 1 - abs(t - 0.55) * 2.2))
        d.line((0, y, LARGURA, y), fill=(r, g, b))
    random.seed(semente)
    grao = Image.effect_noise((LARGURA // 2, ALTURA // 2), 24).resize((LARGURA, ALTURA))
    base = Image.blend(base, Image.merge("RGB", (grao, grao, grao)), 0.05)
    vinheta = Image.new("L", (LARGURA, ALTURA), 0)
    ImageDraw.Draw(vinheta).ellipse((-300, -160, LARGURA + 300, ALTURA + 160), fill=255)
    return Image.composite(base, Image.new("RGB", base.size, (0, 0, 0)),
                           vinheta.filter(ImageFilter.GaussianBlur(170)))


def texto_do_selo(roteiro: dict, id: str = "") -> str:
    """Texto do selo da capa: SxxEyy da serie, cultura do avulso ou vazio.

    Avulso (id `avulso-...` ou `avulso: true`) nunca mostra o id interno; com
    `cultura`, usa o adjetivo de `modelado.ADJETIVOS_CULTURA` em caixa alta +
    FOLKLORE; sem cultura, devolve vazio e a capa fica so com serie e titulo.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}
    identificador = str(id or dados.get("id") or "").strip()
    avulso = dados.get("avulso") is True or identificador.casefold().startswith("avulso-")
    if avulso:
        from .modelado import ADJETIVOS_CULTURA
        adjetivo = ADJETIVOS_CULTURA.get(str(dados.get("cultura") or "").casefold())
        # So o primeiro adjetivo: "JAVANESE INDONESIAN FOLKLORE" nao cabe na faixa.
        return f"{adjetivo.split()[0].upper()} FOLKLORE" if adjetivo else ""
    achado = re.search(r"s(\d{1,2})e(\d{1,3})", identificador, re.I)
    if achado:
        return f"S{int(achado.group(1)):02d} · E{int(achado.group(2)):02d}"
    return ""


def desenhar_gancho(dados: dict) -> Image.Image:
    """Layout fixo de `desenhar` sem quadro: serie, selo e o gancho como titulo.

    `dados` = {serie, temporada: 'S01', episodio: 'E17', n_temporada,
    n_episodio, gancho, selo}. `selo` None desenha `S01 · E17`; `selo` vazio
    omite o selo e a linha extensa; outro texto (ex.: 'CHILEAN FOLKLORE') e
    usado no lugar do SxxEyy. Texto dentro da zona segura de `desenhar`.
    """
    semente = sum(map(ord, dados["temporada"] + dados["episodio"] + dados["gancho"]))
    imagem = dados.get("imagem")
    capa = _fundo(imagem, semente) if imagem else _fundo_sintetico(semente)
    d = ImageDraw.Draw(capa, "RGBA")
    centro = LARGURA / 2

    serie = str(dados["serie"]).upper()
    f_serie, _ = _caber(d, serie, "BebasNeue-Regular.ttf", 92, 60, TEXTO_X[1] - TEXTO_X[0], 8)
    w = _espacado(d, centro, Y_SERIE, serie, f_serie, AMBAR, 8)
    d.line((centro - w / 2, Y_SERIE + 102, centro + w / 2, Y_SERIE + 102),
           fill=AMBAR + (220,), width=4)

    selo_txt = dados.get("selo")
    if selo_txt is None:
        selo_txt = f"{dados['temporada']} · {dados['episodio']}"
    if selo_txt:
        sx0, sx1 = centro - 330, centro + 330
        d.rounded_rectangle((sx0 + 8, SELO[0] + 12, sx1 + 8, SELO[1] + 12), radius=26,
                            fill=(0, 0, 0, 150))
        d.rounded_rectangle((sx0, SELO[0], sx1, SELO[1]), radius=26, fill=AMBAR)
        d.ellipse((sx0 + 34, (SELO[0] + SELO[1]) / 2 - 16, sx0 + 66, (SELO[0] + SELO[1]) / 2 + 16),
                  fill=VERMELHO)
        f_selo, _ = _caber(d, selo_txt, "BebasNeue-Regular.ttf", 210, 60, sx1 - sx0 - 150)
        x0, y0, x1, y1 = d.textbbox((0, 0), selo_txt, font=f_selo)
        d.text((centro + 22 - (x1 - x0) / 2 - x0, (SELO[0] + SELO[1]) / 2 - (y1 - y0) / 2 - y0),
               selo_txt, font=f_selo, fill=PRETO)

    if dados.get("selo") is None:
        extenso = f"SEASON {dados['n_temporada']} · EPISODE {dados['n_episodio']}"
        _espacado(d, centro, Y_SELO_EXTENSO, extenso, _fonte("BebasNeue-Regular.ttf", 56),
                  CREME, 6)

    tam, linhas = layout_titulo(str(dados["gancho"]))
    fonte = _fonte("BebasNeue-Regular.ttf", tam)
    passo = tam * 0.9
    y = TITULO_BASE - passo * len(linhas)
    for linha in linhas:
        lw = d.textlength(linha, font=fonte)
        x = centro - lw / 2
        d.text((x + 6, y + 9), linha, font=fonte, fill=(0, 0, 0, 210))
        d.text((x, y), linha, font=fonte, fill=CREME, stroke_width=5, stroke_fill=PRETO)
        y += passo
    return capa


def capa_do_gancho(saida: str, gancho: str, serie: str = SERIE_PADRAO,
                   temporada: int = 1, episodio: int = 17,
                   selo: str | None = None, imagem: str = "") -> str:
    """Grava uma capa 1080x1920 com Pillow (sem rede) e devolve o caminho.

    `selo` None usa `S01 · E17`; vazio omite o selo; outro texto e literal.
    Com `imagem`, o fundo e essa imagem do episodio; sem ela, o fundo sintetico."""
    dados = {"serie": serie, "temporada": f"S{temporada:02d}",
             "episodio": f"E{episodio:02d}", "n_temporada": temporada,
             "n_episodio": episodio, "gancho": gancho,
             "selo": selo, "imagem": imagem}
    return _salvar_capa(saida, desenhar_gancho(dados))


def _linhas_da_cartela(d: ImageDraw.ImageDraw, texto: str, fonte,
                       largura: float) -> list[str]:
    linhas: list[str] = []
    for paragrafo in texto.split("\n"):
        palavras = paragrafo.split()
        if not palavras:
            continue
        atual = palavras[0]
        for palavra in palavras[1:]:
            teste = f"{atual} {palavra}"
            if d.textlength(teste, font=fonte) <= largura:
                atual = teste
            else:
                linhas.append(atual)
                atual = palavra
        linhas.append(atual)
    return linhas


def _layout_da_cartela(d: ImageDraw.ImageDraw, texto: str,
                       largura: float, altura: float):
    for tamanho in range(150, 27, -4):
        fonte = _fonte("BebasNeue-Regular.ttf", tamanho)
        linhas = _linhas_da_cartela(d, texto, fonte, largura)
        if (len(linhas) <= CARTELA_MAX_LINHAS
                and len(linhas) * tamanho * 0.92 <= altura
                and all(d.textlength(linha, font=fonte) <= largura for linha in linhas)):
            return fonte, linhas, tamanho
    fonte = _fonte("BebasNeue-Regular.ttf", 28)
    linhas = _linhas_da_cartela(d, texto, fonte, largura)
    if (len(linhas) <= CARTELA_MAX_LINHAS
            and all(d.textlength(linha, font=fonte) <= largura for linha in linhas)):
        return fonte, linhas, 28
    raise ValueError(f"texto nao cabe na cartela: {texto!r}")


def desenhar_cartela(saida: str, texto: str) -> str:
    """PNG 768x1344 de cartela: texto em caixa alta, fundo quase preto, acento vermelho.

    O texto fica na area segura do terco superior: entre 12% e 45% da altura e com
    margem lateral de 12%. O meio e a base ficam livres para a legenda karaoke.
    """
    conteudo = " ".join(str(texto or "").split()).upper()
    imagem = Image.new("RGB", (CARTELA_LARGURA, CARTELA_ALTURA), PRETO)
    d = ImageDraw.Draw(imagem, "RGBA")
    margem = 34
    d.rectangle((margem, margem, CARTELA_LARGURA - margem, CARTELA_ALTURA - margem),
                outline=(72, 54, 50), width=3)
    d.rectangle((CARTELA_LARGURA / 2 - 90, margem + 58,
                 CARTELA_LARGURA / 2 + 90, margem + 66), fill=VERMELHO)
    d.ellipse((CARTELA_LARGURA / 2 - 7, CARTELA_ALTURA - margem - 72,
               CARTELA_LARGURA / 2 + 7, CARTELA_ALTURA - margem - 58), fill=VERMELHO)
    x0 = round(CARTELA_LARGURA * CARTELA_MARGEM_X)
    x1 = round(CARTELA_LARGURA * (1 - CARTELA_MARGEM_X))
    topo = round(CARTELA_ALTURA * CARTELA_TEXTO_TOPO)
    base = round(CARTELA_ALTURA * CARTELA_TEXTO_BASE)
    fonte, linhas, tamanho = _layout_da_cartela(d, conteudo, x1 - x0, base - topo)
    passo = tamanho * 0.92
    y = topo + (base - topo - passo * len(linhas)) / 2
    for linha in linhas:
        largura = d.textlength(linha, font=fonte)
        x = (CARTELA_LARGURA - largura) / 2
        d.text((x + 3, y + 5), linha, font=fonte, fill=(0, 0, 0, 200))
        d.text((x, y), linha, font=fonte, fill=CREME)
        y += passo
    os.makedirs(os.path.dirname(os.path.abspath(saida)) or ".", exist_ok=True)
    tmp = saida + ".tmp"
    imagem.save(tmp, "PNG")
    os.replace(tmp, saida)
    return saida


TAMANHO_MAX_PUBLICACAO_MB = 90  # o upload de video do Cloudinary recusa acima de 100 MB
BITRATE_AUDIO_KBPS = 192


def teto_de_bitrate(duracao_s: float) -> list[str]:
    """CRF 18 com teto de taxa: video de 3+ min em xilogravura passava de 100 MB."""
    if duracao_s <= 0:
        return []
    kbps = int(TAMANHO_MAX_PUBLICACAO_MB * 8000 / duracao_s) - BITRATE_AUDIO_KBPS
    kbps = max(800, min(kbps, 8000))
    return ["-maxrate", f"{kbps}k", "-bufsize", f"{2 * kbps}k"]


def _duracao_s(video: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", video], capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def _fps_do_video(video: str) -> float:
    """fps do primeiro fluxo de video; 30 quando o ffprobe falha."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=r_frame_rate",
                            "-of", "default=nw=1:nk=1", video],
                           capture_output=True, text=True, timeout=60)
        num, _, den = r.stdout.strip().partition("/")
        fps = float(num) / float(den or 1)
    except (OSError, subprocess.SubprocessError, ValueError, ZeroDivisionError):
        return 30.0
    return fps if fps > 0 else 30.0


def queimar_no_frame0(video_in: str, capa_jpg: str, video_out: str) -> str:
    """Cobre os primeiros `CAPA_INICIO_S` s do video com o still da capa.

    O overlay vale em `n < round(CAPA_INICIO_S * fps)` (15 quadros a 30 fps): nao
    insere frame, entao a duracao continua a do video de entrada. O fps vem do
    proprio video (30 se o ffprobe falhar); o audio sai copiado (`-c:a copy`).
    """
    if not os.path.isfile(video_in):
        raise ValueError(f"video inexistente: {video_in}")
    if not os.path.isfile(capa_jpg):
        raise ValueError(f"capa inexistente: {capa_jpg}")
    quadros = max(1, round(CAPA_INICIO_S * _fps_do_video(video_in)))
    filtro = (f"[1:v]scale={LARGURA}:{ALTURA}:force_original_aspect_ratio=decrease,"
              f"pad={LARGURA}:{ALTURA}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
              f"format=yuv420p[c];"
              f"[0:v][c]overlay=enable='lt(n,{quadros})':format=auto,"
              f"{FILTRO_COR_BT709}[v]")
    # A capa entra como UM frame (sem `-loop 1`): o overlay repete o quadro e o
    # grafo termina junto com o video de entrada, entao a duracao nao muda.
    comando = ["ffmpeg", "-y", "-v", "error", "-i", video_in,
               "-i", capa_jpg, "-filter_complex", filtro, "-map", "[v]",
               "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "18", *teto_de_bitrate(_duracao_s(video_in)),
               "-pix_fmt", "yuv420p", *ARGS_COR_BT709, "-c:a", "copy",
               "-movflags", "+faststart", video_out]
    subprocess.run(comando, check=True, timeout=600)
    return video_out


def extrair_frame0(video: str, png: str) -> str:
    """Extrai o frame 0 do video como PNG (comparacao da capa queimada)."""
    os.makedirs(os.path.dirname(os.path.abspath(png)) or ".", exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video,
                    "-vf", r"select=eq(n\,0)", "-frames:v", "1", "-fps_mode", "passthrough", png],
                   check=True)
    return png


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="gera capa.jpg 1080x1920 do episodio")
    ap.add_argument("pasta")
    ap.add_argument("--saida", default=None, help="arquivo de saida (padrao: PASTA/capa.jpg; .png vira PNG)")
    ap.add_argument("--imagem", default=None, help="quadro de fundo (padrao: o mais forte do episodio)")
    ap.add_argument("--id", dest="ep_id", default=None, help="ex.: s01e13")
    ap.add_argument("--titulo", default=None)
    ap.add_argument("--serie", default=None)
    ap.add_argument("--recortes", action="store_true", help="grava tambem -1x1.jpg e -3x4.jpg")
    ap.add_argument("--cartela", action="store_true",
                    help="emenda a capa no fim do short.mp4 e grava capa.json (antes do --verificar)")
    a = ap.parse_args(argv)
    if a.cartela:
        print(json.dumps(cartela_final(a.pasta), ensure_ascii=False))
        return
    destino = gerar_capa(a.pasta, a.saida, ep_id=a.ep_id, titulo=a.titulo, imagem=a.imagem, serie=a.serie)
    print(destino)
    if a.recortes:
        base = os.path.splitext(destino)[0]
        print(recorte(destino, (1, 1), base + "-1x1.jpg"))
        print(recorte(destino, (3, 4), base + "-3x4.jpg"))


if __name__ == "__main__":
    main()
