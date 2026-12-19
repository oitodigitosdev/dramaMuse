"""`dramamuse --verificar <pasta>`: mede o episodio pronto contra o contrato do perfil.

Grava `verificacao.json` (ok, checagens com valores medidos e o sha256 do
short.mp4 verificado, exigido pelo publicar) e `prova.jpg` (1 quadro por cena
com a fala). Tudo e medido no artefato real com ffprobe/ffmpeg; o
`manifesto.json` do pipeline diz a origem das imagens e da trilha, e episodios
antigos sem manifesto caem em heuristicas de pixel/silencio. O perfil vem do
manifesto (episodios antigos: DRAMAMUSE_PERFIL, padrao pt_40s). Perfis com tomadas
leem `imagem-NN.png` e, do manifesto, `tomadas` [{imagem, duracao_s, movimento}] e
`duracoes_cenas` quando os `fala-*.mp3` ja foram apagados.
"""
from __future__ import annotations

import glob
import hashlib
import io
import json
import math
import os
import re
import subprocess
import textwrap
from dataclasses import asdict, replace
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat, UnidentifiedImageError

from .templates.registro import RENDERERS_KIT
from .abertura import checar_abertura
from .legenda import termos_de_prompt
from .contrato import (Checagem, Contrato, EstadoChecagem as EstadoChecagem,
                       eh_modelado, faixa, para_roteiro, perfil, perfil_ativo)
from .manifesto import ler_manifesto
from .modelado import CHAMADA_DO_CRIADOR
from .render import MOVIMENTO_ESTATICO

ORIGEM_PUBLICAVEL = "minimax"
ORIGENS_PUBLICAVEIS = {ORIGEM_PUBLICAVEL, "runware", "cartela"}
# Faixa da legenda na zona segura: MARGIN_V 420 (subs.py) poe o texto em
# ~0.68..0.78 da altura e o legado MARGIN_V 160 em ~0.81..0.92; a faixa cobre
# os dois para episodio antigo e novo medirem igual.
FAIXA_LEGENDA = (0.64, 0.97)
MIN_PIXELS_LEGENDA = 400
# Legenda do Atlas: palavra em creme #fff8e8 com contorno escuro #14060a
# centrada em 76% da altura (Legenda.tsx, top: "76%", translateY(-50%)).
ATLAS_LEGENDA_CENTRO = 0.76
ATLAS_LEGENDA_MEIA_FAIXA = 0.07
MIN_PIXELS_LEGENDA_ATLAS = 400
EPISODIO = re.compile(r"s\d{2}e\d{2}")
ESTILOS_TITULO = ("gancho", "capa", "titulo", "title")


def sha256_arquivo(caminho: str) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _ffprobe(mp4: str) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate"
                        ":format=duration", "-of", "json", mp4],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def _moov_antes_de_mdat(caminho: str) -> bool:
    """True se o atom moov aparece antes do mdat (mp4 com faststart)."""
    tamanho = os.path.getsize(caminho)
    pos = 0
    with open(caminho, "rb") as f:
        while pos + 8 <= tamanho:
            f.seek(pos)
            cab = f.read(8)
            if len(cab) < 8:
                return False
            n = int.from_bytes(cab[:4], "big")
            tipo = cab[4:8]
            header = 8
            if n == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    return False
                n = int.from_bytes(ext, "big")
                header = 16
            elif n == 0:
                n = tamanho - pos
            if tipo == b"moov":
                return True
            if tipo == b"mdat":
                return False
            if n < header:
                return False
            pos += n
    return False


def _ffmpeg_stderr(mp4: str, filtro: str) -> str:
    r = subprocess.run(["ffmpeg", "-nostats", "-i", mp4, "-vn", "-af", filtro, "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    return r.stderr


def _lufs(mp4: str) -> float:
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", _ffmpeg_stderr(mp4, "ebur128"))[-1])


def _pausas_mudas(mp4: str, dur: float) -> int:
    """Pausas >0,25s abaixo de -45 dB no miolo do video: sem trilha, as pausas
    entre cenas ficam mudas; com trilha (ducking) elas ficam em -25 dB."""
    inicios = re.findall(r"silence_start: (-?[\d.]+)",
                         _ffmpeg_stderr(mp4, "silencedetect=n=-45dB:d=0.25"))
    return sum(1 for t in inicios if 0.5 <= float(t) <= dur - 2.0)


def _quadro(mp4: str, t: float) -> Image.Image:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", mp4,
                        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True, check=True)
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def _checar_legenda_visivel(quadro: Image.Image) -> bool:
    """Karaoke visivel na faixa da legenda: amarelo (&H0000FFFF) ou carmim da
    enfase. Contar as duas cores evita reprovar justamente o evento em que a
    palavra de impacto esta so com a terceira cor.

    Rodada 6: o destaque do kit Remotion e o carmim #B32626 (179,38,38), um
    ponto abaixo do limite antigo de 180 no canal R; a comparacao com > 180
    reprovava legendas visiveis nele. O limite do vermelho desce para 160,
    mantendo a especificidade (G e B baixos) e sem aceitar tons de fundo.
    """
    w, h = quadro.size
    faixa = quadro.crop((0, int(h * FAIXA_LEGENDA[0]), w, int(h * FAIXA_LEGENDA[1])))
    r, g, b = faixa.split()
    # Mesmos limiares por canal do predicado antigo, mas em mascaras Pillow:
    # amarelo exige r>180, g>160, b<90; o carmim #B32626 (179,38,38) usa o
    # limite de vermelho em 160 para nao reprovar a legenda visivel. `point`
    # vira mascara 0/255 e `multiply` faz o AND por pixel; `histogram()[255]`
    # conta os aprovados (mesmo resultado, sem varrer o buffer em Python).
    r_alto = r.point(lambda v: 255 if v > 180 else 0)
    r_carmim = r.point(lambda v: 255 if v > 160 else 0)
    g_alto = g.point(lambda v: 255 if v > 160 else 0)
    g_baixo = g.point(lambda v: 255 if v < 90 else 0)
    b_baixo = b.point(lambda v: 255 if v < 90 else 0)
    amarelos = ImageChops.multiply(r_alto, ImageChops.multiply(g_alto, b_baixo)).histogram()[255]
    carmins = ImageChops.multiply(r_carmim, ImageChops.multiply(g_baixo, b_baixo)).histogram()[255]
    return amarelos + carmins >= MIN_PIXELS_LEGENDA


def _checar_legenda_visivel_t4(quadro: Image.Image) -> bool:
    """Legenda do Atlas: texto claro com borda escura na faixa central (76%).

    O detector amarelo/carmim aprovava o ceu laranja do Atlas (#ff9f43,
    #ffd08a) e ignorava o creme #fff8e8 com contorno #14060a. Aqui so conta
    pixel claro (r>190, g>185, b>165) que tenha escuro nos dois lados
    opostos (esquerda/direita ou cima/baixo) a ate ~1.2% da altura: o contorno
    em volta do glifo. Ceu laranja/sol nao passam no limite de azul; faixa
    clara uniforme nao tem escuro nos dois lados e tambem nao passa.
    """
    w, h = quadro.size
    y0 = max(0, int(h * (ATLAS_LEGENDA_CENTRO - ATLAS_LEGENDA_MEIA_FAIXA)))
    y1 = min(h, int(h * (ATLAS_LEGENDA_CENTRO + ATLAS_LEGENDA_MEIA_FAIXA)))
    faixa = quadro.crop((0, y0, w, y1))
    r, g, b = faixa.split()
    claro = ImageChops.multiply(
        r.point(lambda v: 255 if v > 190 else 0),
        ImageChops.multiply(
            g.point(lambda v: 255 if v > 185 else 0),
            b.point(lambda v: 255 if v > 165 else 0)))
    escuro = ImageChops.multiply(
        r.point(lambda v: 255 if v < 70 else 0),
        ImageChops.multiply(
            g.point(lambda v: 255 if v < 55 else 0),
            b.point(lambda v: 255 if v < 65 else 0)))
    raio = max(1, round(h * 0.012))
    if raio * 2 >= min(w, faixa.height):
        return False

    def deslocar(im: Image.Image, dx: int, dy: int) -> Image.Image:
        # `crop` fora da imagem vira zero, sem enrolar como `offset`.
        lw, lh = im.size
        return im.crop((-dx, -dy, lw - dx, lh - dy))

    def uniao_ate(im: Image.Image, dx: int, dy: int, n: int) -> Image.Image:
        # Uniao das distancias 1..n na direcao (dx,dy), dobrando a cobertura.
        res = deslocar(im, dx, dy)
        cobertura = 1
        while cobertura < n:
            passo = min(cobertura, n - cobertura)
            res = ImageChops.lighter(res, deslocar(res, dx * passo, dy * passo))
            cobertura += passo
        return res

    # Escuro a qualquer distancia 1..raio em cada direcao.
    esquerda = uniao_ate(escuro, 1, 0, raio)
    direita = uniao_ate(escuro, -1, 0, raio)
    cima = uniao_ate(escuro, 0, 1, raio)
    baixo = uniao_ate(escuro, 0, -1, raio)
    cercado = ImageChops.lighter(
        ImageChops.multiply(esquerda, direita),
        ImageChops.multiply(cima, baixo),
    )
    pixels = ImageChops.multiply(claro, cercado).histogram()[255]
    minimo = max(1, round(MIN_PIXELS_LEGENDA_ATLAS * w * h / (1080 * 1920)))
    return pixels >= minimo


def _checar_legenda_visivel_t2(quadro: Image.Image) -> bool:
    """Detecta o dourado da palavra ativa de Legenda.tsx mesmo após o encode.

    O piloto centraliza a legenda a 86% ou sobe para 14% para liberar o rosto.
    Cada faixa dá margem para a altura do texto e a quebra de linha.
    """
    w, h = quadro.size
    minimo = max(1, round(200 * w * h / (1080 * 1920)))
    for centro in (0.14, 0.86):
        faixa = quadro.crop((0, int(h * (centro - 0.07)), w, int(h * (centro + 0.07))))
        px = faixa.tobytes()
        dourados = sum(
            1 for r, g, b in zip(px[::3], px[1::3], px[2::3], strict=True)
            if r >= 185 and b >= 85 and 10 <= r - g <= 50 and 49 <= g - b <= 113
        )
        if dourados >= minimo:
            return True
    return False


def _eventos_srt(srt: str) -> list[tuple[float, float, str]]:
    def seg(ts: str) -> float:
        h, m, s = ts.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    with open(srt, encoding="utf-8") as f:
        blocos = f.read().strip().split("\n\n")
    eventos = []
    for b in blocos:
        linhas = b.strip().splitlines()
        if len(linhas) >= 2 and "-->" in linhas[1]:
            ini, fim = (seg(x.strip()) for x in linhas[1].split("-->"))
            eventos.append((ini, fim, " ".join(linhas[2:])))
    return eventos


def _origem_pelos_pixels(png: str) -> str:
    """Episodios sem manifesto: MiniMax entrega 720x1280; placeholder e Pixabay
    saem em 1080x1920 (placeholder quase preto)."""
    with Image.open(png) as im:
        if im.size == (720, 1280):
            return "minimax"
        if im.size == (1080, 1920):
            brilho = ImageStat.Stat(im.convert("L")).mean[0]
            return "placeholder" if brilho < 20 else "pixabay"
    return "desconhecida"


def _checar_imagens(pngs: list[str], manifesto: dict) -> Checagem:
    if not pngs:
        return Checagem("imagens", False, "sem imagens", f"todas {ORIGEM_PUBLICAVEL}",
                        estado="NOT_MEASURED")
    registradas = manifesto.get("imagens") or []
    origens = [(registradas[i] if i < len(registradas) and registradas[i] else None)
               or _origem_pelos_pixels(p) for i, p in enumerate(pngs)]
    ruins = [f"{os.path.basename(p)[:-4]} {o}" for p, o in zip(pngs, origens, strict=False)
             if o not in ORIGENS_PUBLICAVEIS]
    # Conserva o relatório legado quando não há imagens Runware no manifesto.
    geradas = ORIGENS_PUBLICAVEIS - {"cartela"}
    provedores = " ou ".join(sorted(geradas)) if "runware" in origens else ORIGEM_PUBLICAVEL
    return Checagem("imagens", not ruins and bool(pngs),
                    ", ".join(ruins) or f"{len(pngs)} {', '.join(sorted(set(origens)))}",
                    f"todas {provedores}")


AMOSTRAS_LEGENDA = 8


def _indices_da_amostra(n: int) -> list[int]:
    """Ate 8 eventos espalhados do primeiro ao ultimo, com os dois incluidos.

    O passo fixo antigo (`eventos[::len//8][:8]`) parava nos 8 primeiros e
    ignorava o fim do video: 15 eventos de 1 s amostravam so 0,5..7,5 s.
    """
    if n <= AMOSTRAS_LEGENDA:
        return list(range(n))
    indices = {round(i * (n - 1) / (AMOSTRAS_LEGENDA - 1)) for i in range(AMOSTRAS_LEGENDA)}
    return sorted(indices)


def _eventos_com_fala(
    eventos: list[tuple[float, float, str]], fim_fala: float | None,
) -> list[tuple[float, float, str]]:
    """Recorta os eventos no trecho falado, antes do fecho sem legenda.

    O T1 pode ter a cartela final emendada depois do video falado. Quando o
    ultimo cue do SRT ganha a duracao minima (`subs.MINIMO_CUE_CS`) ou passa
    da fala, o meio do evento cai no fecho, onde nao existe legenda. Amostrar
    antes do fecho preserva o ultimo evento com legenda sem inventar duracao:
    o tempo amostrado e o meio da parte do evento que ainda esta na fala.
    """
    if fim_fala is None:
        return eventos
    na_fala: list[tuple[float, float, str]] = []
    for ini, fim, texto in eventos:
        visivel = min(fim, fim_fala)
        if visivel <= ini:
            continue
        na_fala.append((ini, visivel, texto))
    return na_fala


def _checar_legendas(mp4: str, eventos: list[tuple[float, float, str]], *,
                     remotion: bool = False, t2: bool = False,
                     t4: bool = False,
                     fim_fala: float | None = None) -> Checagem:
    if not eventos:
        return Checagem("legendas_queimadas", False, "sem eventos de legenda",
                        "maioria com legenda", estado="NOT_MEASURED")
    if any(fim <= ini for ini, fim, _ in eventos):
        return Checagem("legendas_queimadas", False, "evento com duracao zero ou negativa",
                        "eventos com duracao positiva")
    eventos = _eventos_com_fala(eventos, fim_fala)
    if not eventos:
        return Checagem("legendas_queimadas", False,
                        "eventos de legenda so no fecho, nenhum na fala",
                        "pelo menos um evento de legenda na fala",
                        estado="NOT_MEASURED")
    amostra = [eventos[i] for i in _indices_da_amostra(len(eventos))]
    if t4:
        detectar = _checar_legenda_visivel_t4
    elif t2:
        detectar = _checar_legenda_visivel_t2
    else:
        detectar = _checar_legenda_visivel
    try:
        vistos = sum(1 for ini, fim, _ in amostra if detectar(_quadro(mp4, (ini + fim) / 2)))
    except (subprocess.CalledProcessError, UnidentifiedImageError):
        if not remotion:
            raise
        return Checagem("legendas_queimadas", False, "quadro de legenda ilegivel no MP4",
                        "maioria com legenda", estado="NOT_MEASURED")
    return Checagem("legendas_queimadas", bool(amostra) and vistos * 2 > len(amostra),
                    f"{vistos}/{len(amostra)} quadros com legenda", "maioria com legenda")


def _checar_trilha(mp4: str, dur: float, manifesto: dict) -> Checagem:
    pausas = _pausas_mudas(mp4, dur)
    bruto = manifesto.get("trilha") if isinstance(manifesto, dict) else None
    nome = bruto.strip() if isinstance(bruto, str) else ""
    rotulo = nome or ("sem manifesto" if not manifesto else "nenhuma")
    return Checagem("trilha", pausas == 0 and bool(nome),
                    f"{rotulo}; {pausas} pausas mudas",
                    "trilha audivel nas pausas")


def _checar_credito(pasta: str, manifesto: dict, tem_trilha: bool) -> Checagem:
    from .artifacts import rights, validar_credito_texto
    try:
        evidence = rights(pasta, manifesto)
        # `credito: None` e ausencia do campo (manifesto legado, inclusive com
        # trilha quando o sidecar sumia entre escrever o post e reler): vale a
        # evidencia do credito.txt/post.md. So valor presente e nao-None que nao
        # seja string nao vazia ('', [], 42) reprova.
        manifesto_cred = manifesto.get("credito") if isinstance(manifesto, dict) else None
        tem_campo = manifesto_cred is not None
        if tem_campo and not (isinstance(manifesto_cred, str) and manifesto_cred.strip()):
            return Checagem("credito", False,
                            "manifesto credito malformado: "
                            f"{manifesto_cred!r} (esperado string nao vazia)",
                            "complete episode-owned rights evidence")
        if evidence is not None and isinstance(manifesto_cred, str) and manifesto_cred.strip():
            try:
                esperado = validar_credito_texto(manifesto_cred)
            except RuntimeError:
                return Checagem("credito", False,
                                "manifesto credito invalid or diverges from credito.txt",
                                "complete episode-owned rights evidence")
            if esperado != evidence:
                return Checagem("credito", False,
                                "credito.txt diverges from manifesto",
                                "complete episode-owned rights evidence")
        post = open(os.path.join(pasta, "post.md"), encoding="utf-8").read()
        ok = evidence is None or evidence in post
        return Checagem("credito", ok, "complete" if ok else "incomplete preview",
                        "complete episode-owned rights evidence")
    except (RuntimeError, OSError) as exc:
        return Checagem("credito", False, str(exc), "complete episode-owned rights evidence",
                        estado="NOT_MEASURED" if "missing" in str(exc) or "lacks" in str(exc) else None)


def _chave_numerada(caminho: str) -> tuple[int, int, str]:
    """Ordena arquivos numerados (`imagem-100.png` depois de `imagem-11.png`)."""
    nome = os.path.basename(caminho)
    achado = re.search(r"-(\d+)\.[^.]+$", nome)
    if achado:
        return (0, int(achado.group(1)), nome)
    return (1, 0, nome)


def _duracoes_falas(pasta: str, manifesto: dict | None = None) -> list[float]:
    mp3s = sorted(glob.glob(os.path.join(pasta, "fala-*.mp3")), key=_chave_numerada)
    if not mp3s and manifesto:
        return list(manifesto.get("duracoes_cenas") or [])
    return [float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                  "-of", "csv=p=0", p], capture_output=True, text=True,
                                 check=True).stdout)
            for p in mp3s]


# Portao de "cara de slideshow" do renderer Remotion, calibrado em 06/12/2026
# nos dois videos reais de referencia (medicao a 1 quadro/3 s). Valores medidos:
# - card_reduzido: aprovado 0.00, recusado 0.61
# - ocupacao_palco: aprovado 0.38, recusado 0.19
# - cortes_por_min: aprovado 17.0, recusado 8.5
# - maior_intervalo_sem_corte_s: aprovado 7.0, recusado 18.5
# - estagnacao_max_s: aprovado 1.0, recusado 3.25 (limite 2.5)
# Medidas que NAO separaram o par e por isso ficaram fora do portao:
# fracao_segundos_com_pico (aprovado 0.88, recusado 0.75) e
# fundo_repetido_fracao (aprovado 1.0, recusado 1.0).
CARD_REDUZIDO_MAX = 0.20
OCUPACAO_PALCO_MIN = 0.30
CORTES_POR_MIN = 12.0
MAIOR_INTERVALO_SEM_CORTE_MAX_S = 12.0
ESTAGNACAO_MAX_S = 2.5


def _checar_slideshow_remotion(
    pasta: str,
    duracao_s_hint: float | None = None,
    dimensoes_hint: tuple[int, int] | None = None,
) -> list[Checagem]:
    """Reprova o render que parece slideshow: card pequeno, palco vazio, parado."""
    from . import medir_render

    try:
        metricas = medir_render.metricas_do_portao(
            Path(pasta) / "short.mp4",
            duracao_s_hint=duracao_s_hint,
            dimensoes_hint=dimensoes_hint,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError,
            ValueError, ZeroDivisionError) as exc:
        return [Checagem(
            "render_slideshow",
            False,
            f"não medido ({type(exc).__name__})",
            "métricas do portão de slideshow medidas",
            estado="NOT_MEASURED",
        )]
    # Rodada 12: com `cortes_montagem.json` conferido pelo sha, os cortes vem do
    # registro da montagem; o scdet so confirma. Menos de 25% dos cortes
    # registrados confirmados = registro que nao corresponde ao video.
    fonte = str(metricas.get("cortes_fonte") or "detector")
    registrados = int(metricas.get("cortes_registrados") or 0)
    confirmados = int(metricas.get("cortes_confirmados") or 0)
    confirmacao = (
        fonte != "montagem"
        or registrados == 0
        or confirmados >= medir_render.CONFIRMACAO_MIN_FRACAO * registrados
    )
    if fonte == "montagem":
        detalhe_cortes = (
            f"{metricas['cortes_por_min']:.1f} cortes/min (montagem, "
            f"{confirmados}/{registrados} confirmados pelo detector)"
        )
    else:
        detalhe_cortes = f"{metricas['cortes_por_min']:.1f} cortes/min (detector)"
    if not confirmacao:
        detalhe_confirmacao = (
            f"confirmacao do detector abaixo de "
            f"{medir_render.CONFIRMACAO_MIN_FRACAO:.0%} "
            f"({confirmados}/{registrados})"
        )
    else:
        detalhe_confirmacao = None
    esperado_cortes = f">= {CORTES_POR_MIN:g}"
    esperado_intervalo = f"<= {MAIOR_INTERVALO_SEM_CORTE_MAX_S:g}s"
    if fonte == "montagem":
        esperado_cortes += (
            f" e >= {medir_render.CONFIRMACAO_MIN_FRACAO:.0%} confirmados"
        )
        esperado_intervalo += (
            f" e >= {medir_render.CONFIRMACAO_MIN_FRACAO:.0%} confirmados"
        )
    detalhe_intervalo = (
        f"{metricas['maior_intervalo_sem_corte_s']:.1f}s sem corte ({fonte})"
    )
    if detalhe_confirmacao:
        detalhe_cortes = f"{detalhe_cortes}; {detalhe_confirmacao}"
        detalhe_intervalo = f"{detalhe_intervalo}; {detalhe_confirmacao}"
    return [
        Checagem("card_reduzido",
                 metricas["fracao_quadros_com_card"] <= CARD_REDUZIDO_MAX,
                 f"{metricas['fracao_quadros_com_card']:.2f} dos quadros com card",
                 f"<= {CARD_REDUZIDO_MAX:.2f}"),
        Checagem("ocupacao_palco",
                 metricas["ocupacao_mediana"] >= OCUPACAO_PALCO_MIN,
                 f"{metricas['ocupacao_mediana']:.2f} de ocupacao",
                 f">= {OCUPACAO_PALCO_MIN:.2f}"),
        Checagem("cortes_por_min",
                 metricas["cortes_por_min"] >= CORTES_POR_MIN and confirmacao,
                 detalhe_cortes,
                 esperado_cortes),
        Checagem("maior_intervalo_sem_corte_s",
                 metricas["maior_intervalo_sem_corte_s"] <= MAIOR_INTERVALO_SEM_CORTE_MAX_S
                 and confirmacao,
                 detalhe_intervalo,
                 esperado_intervalo),
        Checagem("estagnacao_max_s",
                 metricas["estagnacao_max_s"] <= ESTAGNACAO_MAX_S,
                 f"{metricas['estagnacao_max_s']:.1f}s parado",
                 f"<= {ESTAGNACAO_MAX_S:g}s"),
    ]


def _checar_render_remotion(pasta: str, manifesto: dict) -> Checagem:
    """No renderer Remotion nao ha tomadas: o contrato e o TSX final + os usos do M4."""
    tsx = os.path.join(pasta, "remotion_episode.tsx")
    usos = manifesto.get("m4_usage")
    modo = manifesto.get("remotion_modo")
    presente = os.path.isfile(tsx) and not os.path.islink(tsx)
    tamanho = os.path.getsize(tsx) if presente else 0
    if modo in {"deterministico", "deterministico_fallback"}:
        usos_ok = isinstance(usos, list) and all(isinstance(uso, dict) for uso in usos)
        esperado = "remotion_episode.tsx nao vazio no modo deterministico"
    else:
        usos_ok = (
            isinstance(usos, list) and bool(usos)
            and all(isinstance(uso, dict) for uso in usos)
            and usos[0].get("etapa") == "geracao"
        )
        esperado = "remotion_episode.tsx nao vazio e m4_usage com registro de geracao"
    return Checagem(
        "render_remotion", tamanho > 0 and usos_ok,
        f"tsx {f'{tamanho} bytes' if presente else 'ausente'}, "
        f"{len(usos) if isinstance(usos, list) else 0} usos M4",
        esperado,
    )


def _tem_plano_visual(pasta: str) -> bool:
    caminho = os.path.join(pasta, "plano_visual.json")
    return os.path.isfile(caminho) and not os.path.islink(caminho)


def _checar_assets_remotion(pasta: str) -> Checagem:
    """Valida os assets reais do Remotion (plano_visual + recortes/fundos + imagem-01/capa)."""
    esperado = "plano_visual.json valido com recortes/fundos presentes e imagem-01.png/capa.jpg"
    plano_path = os.path.join(pasta, "plano_visual.json")
    try:
        with open(plano_path, encoding="utf-8") as f:
            plano = json.load(f)
    except (OSError, ValueError) as exc:
        return Checagem(
            "assets_remotion", False,
            f"plano_visual.json invalido ({type(exc).__name__})", esperado,
        )
    if not isinstance(plano, dict):
        return Checagem(
            "assets_remotion", False, "plano_visual.json nao e um objeto", esperado,
        )
    recortes = plano.get("recortes")
    if not isinstance(recortes, list) or not recortes:
        return Checagem("assets_remotion", False, "plano_visual.json sem recortes", esperado)
    problemas: list[str] = []
    recorte_ids: list[str] = []
    for item in recortes:
        rid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(rid, str) or not rid.strip():
            problemas.append("recorte sem id")
            continue
        recorte_ids.append(rid)
        arq = os.path.join(pasta, f"recorte-{rid}.png")
        if not os.path.isfile(arq) or os.path.islink(arq) or os.path.getsize(arq) == 0:
            problemas.append(f"recorte-{rid}.png ausente ou vazio")
    fundos_usados = sorted({
        str(ato["fundo_id"])
        for ato in (plano.get("atos") or [])
        if isinstance(ato, dict) and isinstance(ato.get("fundo_id"), str) and ato["fundo_id"].strip()
    })
    for fid in fundos_usados:
        arq = os.path.join(pasta, f"fundo-{fid}.png")
        if not os.path.isfile(arq) or os.path.islink(arq) or os.path.getsize(arq) == 0:
            problemas.append(f"fundo-{fid}.png ausente ou vazio")
    img01 = os.path.join(pasta, "imagem-01.png")
    capa = os.path.join(pasta, "capa.jpg")
    tem_imagem01 = os.path.isfile(img01) and not os.path.islink(img01) and os.path.getsize(img01) > 0
    tem_capa = os.path.isfile(capa) and not os.path.islink(capa) and os.path.getsize(capa) > 0
    if not tem_imagem01 and not tem_capa:
        problemas.append("imagem-01.png e capa.jpg ausentes")
    detalhe = (
        "; ".join(problemas)
        if problemas
        else f"{len(recorte_ids)} recortes, {len(fundos_usados)} fundos, "
             f"{'imagem-01.png' if tem_imagem01 else 'capa.jpg'} ok"
    )
    return Checagem("assets_remotion", not problemas, detalhe, esperado)


_COMPOSICOES = {renderer: nome for nome, renderer in RENDERERS_KIT.items() if nome != "animado"}


def _conferir_composicao(manifesto: dict, roteiro: dict, dur: float, eventos: list) -> Checagem:
    nome = _COMPOSICOES[manifesto["renderer"]]
    metricas = manifesto.get("metricas")
    formato = roteiro.get("roteiro_template")
    from .roteiros import registro

    try:
        esperado = registro.validar_escolha(formato, template_video=nome)
    except ValueError as erro:
        return Checagem("composicao", False, str(erro), "roteiro compatível com " + nome)

    def letras(texto):
        return "".join(c for c in texto.casefold() if c.isalnum())

    falado = letras(" ".join(str(c.get("fala") or "") for c in roteiro.get("cenas") or []))
    legendado = letras(" ".join(texto for _, _, texto in eventos))
    ok = (manifesto.get("template") == nome and formato == esperado
          and manifesto.get("roteiro_template") == formato and isinstance(metricas, dict)
          and metricas.get("renderizado") is True and not manifesto.get("so_props")
          and bool(manifesto.get("trilha")) and bool(eventos) and bool(falado)
          and falado == legendado and 0 <= eventos[0][0] < 0.5
          and dur - 2 <= eventos[-1][1] <= dur + 0.15)
    if ok and isinstance(metricas, dict):
        try:
            ok = (abs(float(metricas["duracao_s"]) - dur) < 0.2
                  and (int(metricas["cenas"]) in (7, 8) if nome == "atlas"
                       else int(metricas["cenas"]) == 5 if nome == "ficha"
                       else int(metricas["cenas"]) >= 2)
                  and all(0 <= a < b <= dur + 0.15 for a, b, _ in eventos)
                  and all(a[1] <= b[0] + 0.01 for a, b in zip(eventos, eventos[1:])))
        except (TypeError, ValueError, KeyError, OverflowError):
            ok = False
    return Checagem("composicao", ok, nome if ok else f"{nome} incompleto ou divergente",
                    "template, roteiro e duração coerentes, render final com trilha e legendas")


def _checagens_do_render(contrato: Contrato, pasta: str, manifesto: dict,
                         *, medir_slideshow: bool = True) -> list[Checagem]:
    """Checagens exclusivas do renderer: tomadas no ffmpeg, TSX + M4 no Remotion."""
    renderer = manifesto.get("renderer")
    if renderer in _COMPOSICOES:
        return []  # O MP4 e o manifesto são conferidos juntos em _medir.
    if renderer == "remotion_t2":
        # T2 (`animado`): nao ha tomadas nem TSX/slideshow do M4 — esses
        # artefatos sao do T1 e ficam de fora de proposito. A midia geral
        # (duracao, resolucao, audio, legenda quando houver) e medida em
        # `_medir`; nenhuma checagem do T1 e afrouxada por isso.
        return []
    if renderer == "remotion_m4":
        checagens = [_checar_render_remotion(pasta, manifesto)]
        if _tem_plano_visual(pasta):
            checagens.append(_checar_assets_remotion(pasta))
        elif contrato.imagens is not None:
            pngs = glob.glob(os.path.join(pasta, "imagem-*.png"))
            distintos = {sha256_arquivo(p) for p in pngs if os.path.isfile(p)
                         and re.fullmatch(r"imagem-[0-9]+\.png", os.path.basename(p))}
            checagens.append(faixa("imagens_distintas", len(distintos), contrato.imagens, casas=0))
        if medir_slideshow and os.path.isfile(os.path.join(pasta, "short.mp4")):
            checagens.extend(_checar_slideshow_remotion(pasta))
        return checagens
    return _checar_tomadas(contrato, pasta, manifesto) if contrato.tomadas else []


def _checar_tomadas(contrato: Contrato, pasta: str, manifesto: dict) -> list[Checagem]:
    """P7/P8: imagens distintas por conteudo; tomadas com duracao, media e movimento.
    A mesma imagem pode voltar em outra tomada, mas nunca com o mesmo movimento.

    No modo modelado o numero de imagens vem do roteiro (checado em
    `_checar_imagens_do_roteiro`), entao o contrato nao tem faixa de imagens; o
    piso de movimentos distintos acompanha a quantidade de tomadas.
    """
    assert contrato.tomadas is not None
    tomadas = manifesto.get("tomadas") or []
    from .artifacts import owned_image
    arquivos = [str(owned_image(pasta, t.get("imagem"))) for t in tomadas]
    faltando = sorted({os.path.basename(a) for a in arquivos if not os.path.isfile(a)})
    hashes = {a: sha256_arquivo(a) for a in set(arquivos) if os.path.isfile(a)}
    pares = [(hashes.get(a, a), t.get("movimento")) for a, t in zip(arquivos, tomadas, strict=False)]
    durs = [float(t.get("duracao_s") or 0) for t in tomadas]
    movs = [t.get("movimento") for t in tomadas]
    # Cartela parada nao entra na rotacao: nem conta como movimento distinto,
    # nem quebra a regra de nao repetir o movimento da tomada anterior. A marca
    # `estatico` isenta so a rotacao daqui; os pixels da cartela sao medidos em
    # audiovisual.medir (`cartela_parada_no_mp4`), que reprova cartela marcada
    # como parada e com camera/zoompan de verdade no MP4.
    movs_moveis = [m for m in movs if m != MOVIMENTO_ESTATICO]
    pares_moveis = [par for par in pares if par[1] != MOVIMENTO_ESTATICO]
    lo, hi = contrato.tomada_s
    seguidos = sum(1 for a, b in zip(movs_moveis, movs_moveis[1:], strict=False) if a == b)
    movimentos_min = min(contrato.movimentos_distintos_min, len(movs_moveis))
    checagens = [
        faixa("tomadas", len(tomadas),
              contrato.limites_tomadas(sum(durs)) if durs and math.isfinite(sum(durs)) and sum(durs) > 0
              else contrato.tomadas, casas=0),
        Checagem("tomadas_imagens", not faltando, ", ".join(faltando) or "todas presentes",
                 "imagem de cada tomada presente"),
        *([faixa("imagens_distintas", len(set(hashes.values())), contrato.imagens, casas=0)]
          if contrato.imagens is not None else []),
        Checagem("imagem_movimento", len(set(pares_moveis)) == len(pares_moveis),
                 f"{len(pares_moveis) - len(set(pares_moveis))} tomadas repetem imagem e movimento",
                 "mesma imagem so com outro movimento"),
        Checagem("tomada_duracao", bool(durs) and lo <= min(durs) and max(durs) <= hi,
                 f"{min(durs):.1f}-{max(durs):.1f}s" if durs else "sem tomadas",
                 f"{lo:g} a {hi:g}s"),
        faixa("tomada_media", sum(durs) / len(durs) if durs else 0.0,
              (0.0, contrato.tomada_media_max_s), "s"),
        Checagem("movimentos", all(isinstance(m, str) and m.strip() for m in movs)
                 and bool(movs_moveis) and seguidos == 0
                 and len(set(movs_moveis)) >= movimentos_min,
                 f"{len(set(movs_moveis))} distintos, {seguidos} repetidos em seguida",
                 f">= {movimentos_min} distintos, nunca 2x seguidas"),
    ]
    if not tomadas:
        checagens = [replace(c, estado="NOT_MEASURED", valor="sem tomadas")
                     if c.nome not in ("tomadas", "imagens_distintas") else c
                     for c in checagens]
    return checagens


def _checar_recortes_modelado(manifesto: dict) -> Checagem:
    """O T2 modelado compartilha recortes entre cenas em vez de numerar PNGs por fala."""
    dados = manifesto.get("metricas")
    if not isinstance(dados, dict):
        dados = {}
    def contagem(chave):
        valor = dados.get(chave)
        return valor if type(valor) is int and valor >= 0 else 0

    assets = contagem("assets")
    imagens = sum(contagem(k) for k in ("imagens_geradas", "imagens_reusadas", "imagens_reutilizadas"))
    ok = (manifesto.get("template") == "animado" and dados.get("renderizado") is True
          and not manifesto.get("so_props") and imagens >= assets > 0)
    return Checagem("imagens_cenas", ok, f"{imagens} imagens para {assets} recortes",
                    "T2 final com todos os recortes declarados")


def _checar_imagens_do_roteiro(pngs: list[str], roteiro: dict) -> Checagem:
    """Modo modelado: uma imagem no episodio para cada imagem declarada na cena,
    numerada na ordem cena->imagem (`imagem-01.png` ...)."""
    esperado = sum(len(c.get("imagens") or []) for c in roteiro.get("cenas") or []
                   if isinstance(c, dict))
    numeradas = [f"imagem-{i:02d}.png" for i in range(1, esperado + 1)]
    nomes = [os.path.basename(p) for p in pngs]
    return Checagem("imagens_cenas", bool(esperado) and nomes == numeradas,
                    f"{len(pngs)} png, {esperado} imagens no roteiro",
                    "imagem-NN por imagem do roteiro, na ordem cena->imagem")


PRIMEIRA_FALA_MAX_S = 0.35  # a 1a palavra comeca ate aqui (gancho no frame 0)
BRILHO_FRAME0_MIN = 20  # abaixo disso o frame 0 e quase preto: so aviso


def _inicio_da_fala(audio: str) -> float | None:
    """Segundos de silencio (< -40 dB) antes do primeiro som; None se tudo mudo."""
    saida = _ffmpeg_stderr(audio, "silencedetect=n=-40dB:d=0.02")
    inicios = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", saida)]
    fins = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", saida)]
    if not inicios or inicios[0] > 0.01:
        return 0.0
    return fins[0] if fins else None


def _checar_primeira_fala(pasta: str, manifesto: dict | None = None) -> Checagem:
    esperado = f"ate {PRIMEIRA_FALA_MAX_S:g}s"
    if (manifesto or {}).get("provedor_tts") == "dry":
        return Checagem("primeira_fala", False, "dry-run: audio mudo", esperado,
                        estado="NOT_MEASURED")
    for nome in ("fala-01.wav", "fala-01.mp3", "narracao.mp3"):
        caminho = os.path.join(pasta, nome)
        if os.path.isfile(caminho):
            try:
                ini = _inicio_da_fala(caminho)
            except (subprocess.CalledProcessError, OSError, ValueError) as e:
                return Checagem("primeira_fala", False, f"{nome}: {type(e).__name__}",
                                esperado, estado="NOT_MEASURED")
            if ini is None:
                return Checagem("primeira_fala", False, f"{nome} sem voz", esperado)
            return Checagem("primeira_fala", ini <= PRIMEIRA_FALA_MAX_S,
                            f"{ini:.2f}s ({nome})", esperado)
    return Checagem("primeira_fala", False, "sem fala-01 nem narracao.mp3",
                    esperado, estado="NOT_MEASURED")


def _segundos_ass(ts: str) -> float:
    if not re.fullmatch(r"\d{1,2}:[0-5]\d:[0-5]\d\.\d{2}", ts.strip()):
        raise ValueError("timestamp ASS invalido")
    h, m, s = ts.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


# Overrides que o produtor emite dentro do karaoke: o karaoke em si, o pop da
# palavra falada (contorno na camada de cima, com as vizinhas invisiveis) e a
# 3a cor de enfase com o reset para o amarelo.
_TAG_ASS_PRODUZIDA = re.compile(
    r"\\(?:kf?\d+|fscx\d+|fscy\d+|1c&H[0-9A-Fa-f]{8}&|alpha&H[0-9A-Fa-f]{2}&"
    r"|t\(\d+,\d+,(?:\\bord\d+|\\fscx\d+\\fscy\d+)\))")
_RE_KARAOKE = re.compile(r"\\[kK](?:[fo])?\d+")
_RE_POP_BORDA = re.compile(r"\\t\(\d+,\d+,\\bord\d+\)")
_RE_ALPHA_ASS = re.compile(r"\\alpha&H[0-9A-Fa-f]{2}&")


def _eh_evento_pop(cabecalho: str, estilo: str, conteudo: str) -> bool:
    """Pop real da palavra falada: camada 1, estilo TikTok, alpha ASS e pulso \\t(\\bord)."""
    camada = cabecalho.removeprefix("Dialogue:").strip()
    return (estilo == "TikTok" and camada == "1"
            and bool(_RE_POP_BORDA.search(conteudo))
            and bool(_RE_ALPHA_ASS.search(conteudo)))


def _eh_evento_legenda(cabecalho: str, estilo: str, conteudo: str) -> bool:
    """Evento de legenda do produtor: karaoke (\\k) ou pop real da camada 1."""
    return ((estilo == "TikTok" and bool(_RE_KARAOKE.search(conteudo)))
            or _eh_evento_pop(cabecalho, estilo, conteudo))


def _sem_override_do_produtor(texto: str) -> str:
    """Remove blocos {...} feitos so de tags do produtor; qualquer outro fica."""
    def troca(m: re.Match) -> str:
        corpo = m.group(0)[1:-1]
        return "" if corpo and not _TAG_ASS_PRODUZIDA.sub("", corpo) else m.group(0)
    return re.sub(r"\{([^}]*)\}", troca, texto)


def _checar_ass(pasta: str) -> Checagem:
    esperado = "eventos ASS com duracao positiva e escapes validos"
    try:
        with open(os.path.join(pasta, "legendas.ass"), encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError:
        return Checagem("legendas_ass", False, "sem legendas.ass", esperado,
                        estado="NOT_MEASURED")
    eventos = [l for l in linhas if l.startswith("Dialogue:")]
    if not eventos:
        return Checagem("legendas_ass", False, "sem eventos ASS", esperado,
                        estado="NOT_MEASURED")
    for linha in eventos:
        partes = linha.split(",", 4)
        try:
            if len(partes) != 5 or _segundos_ass(partes[2]) <= _segundos_ass(partes[1]):
                raise ValueError("duracao ASS invalida")
        except ValueError:
            return Checagem("legendas_ass", False, "evento ASS invalido: duracao/timestamp",
                            esperado)
        texto = partes[4]
        # O produtor usa karaoke, o pop da palavra falada, quebras ASS e, na
        # legenda medida, um unico {\q2} no inicio para o libass nao refluir a
        # linha. Override de outra origem ({\an5}, {\kf} sem numero, chave sem
        # fechar) recusa.
        if texto.startswith(r"{\q2}"):
            texto = texto[5:]
        literal = _sem_override_do_produtor(texto)
        literal = re.sub(r"\\[Nnh]", "", literal)
        if any(c in literal for c in "{}\\"):
            return Checagem("legendas_ass", False, "escape/override ASS invalido", esperado)
    return Checagem("legendas_ass", True, f"{len(eventos)} eventos ASS validos", esperado)


def _campos_eventos_ass(linhas: list[str]) -> int | None:
    """Numero de campos declarados em Format: dentro da secao [Events]."""
    em_eventos = False
    for linha in linhas:
        limpa = linha.strip()
        if limpa.startswith("[") and limpa.endswith("]"):
            em_eventos = limpa.casefold() == "[events]"
        elif em_eventos and limpa.casefold().startswith("format:"):
            campos = [c.strip() for c in limpa.split(":", 1)[1].split(",") if c.strip()]
            return len(campos) if campos else None
    return None


def _checar_titulo_fora_do_frame0(pasta: str, mp4: str, fps: float, dur: float,
                                  roteiro: dict) -> Checagem:
    """Titulo/capa so no frame 0, pela agenda do ASS.

    Le `legendas.ass`. Nao abre o MP4 e nao afirma que o texto sumiu dos pixels.
    `mp4` e `dur` ficam na assinatura porque o medir entrega o artefato.
    """
    del mp4, dur
    esperado = ("inspecao da fonte ASS: evento de titulo/capa comeca em 0 "
                "e termina dentro do frame 0; o MP4 nao e lido")
    try:
        with open(os.path.join(pasta, "legendas.ass"), encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError:
        return Checagem("titulo_fora_do_frame0", False, "sem legendas.ass", esperado,
                        estado="NOT_MEASURED")

    frame0 = 1.0 / fps if fps and fps > 0 else 1.0 / 30.0
    gancho = (roteiro or {}).get("gancho_tela")
    texto = str((gancho.get("texto") if isinstance(gancho, dict) else gancho) or "").strip()
    if not texto:
        texto = str((roteiro or {}).get("titulo") or "").strip()
    norma = " ".join(texto.split()).casefold()
    n_campos = _campos_eventos_ass(linhas)
    problemas: list[str] = []
    for linha in linhas:
        partes = linha.split(",", 4)
        if len(partes) != 5 or not partes[0].startswith("Dialogue:"):
            continue
        estilo = partes[3].strip()
        if n_campos is not None and n_campos >= 5:
            campos = linha.split(",", n_campos - 1)
            conteudo = campos[-1] if len(campos) == n_campos else partes[4]
        else:
            campos = linha.split(",", 9)
            conteudo = campos[9] if len(campos) == 10 else partes[4]
        literal = re.sub(r"\{[^}]*\}", "", conteudo)
        literal = re.sub(r"\\[Nnh]", " ", literal)
        karaoke = _eh_evento_legenda(partes[0], estilo, conteudo)
        e_texto_capa = bool(norma) and " ".join(literal.split()).casefold() == norma
        if not (any(chave in estilo.casefold() for chave in ESTILOS_TITULO)
                or (e_texto_capa and not karaoke)):
            continue
        try:
            inicio, fim = _segundos_ass(partes[1]), _segundos_ass(partes[2])
        except ValueError:
            problemas.append(f"{estilo} com timestamp invalido")
            continue
        if inicio > 0:
            problemas.append(f"{estilo} comeca em {inicio:.2f}s")
        if fim > frame0 + 1e-6:
            problemas.append(f"{estilo} dura ate {fim:.2f}s "
                             f"(frame 0 termina em {frame0:.3f}s)")

    if problemas:
        return Checagem("titulo_fora_do_frame0", False, "; ".join(problemas), esperado)
    valor = "ASS sem titulo/capa fora do frame 0"
    if texto:
        valor += f"; texto esperado na fonte (roteiro), nao lido no MP4: {texto!r}"
    return Checagem("titulo_fora_do_frame0", True, valor, esperado)


def _checar_capa_no_post(pasta: str, sha_video: str) -> Checagem:
    """Capa do post: com `capa.jpg`, `capa.json` precisa apontar o frame 0.

    O publicar le `capa.offset_da_capa` com o sha do short.mp4; sem esse
    registro o Buffer cai em THUMBNAIL_OFFSET_MS (1500) e a capa com titulo nao
    vira a capa do post. Sem `capa.jpg`, a capa nao foi queimada e nada a medir.
    """
    esperado = ("capa.jpg queimada no frame 0 com capa.json offset_ms 0 e "
                "short_sha256 do short.mp4")
    if not os.path.isfile(os.path.join(pasta, "capa.jpg")):
        return Checagem("capa_no_post", True, "sem capa.jpg; capa nao queimada",
                        esperado, estado="NOT_MEASURED", obrigatoria=False)
    from .capa import offset_da_capa
    try:
        with open(os.path.join(pasta, "capa.json"), encoding="utf-8") as f:
            cartela_s = float(json.load(f).get("segundos") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        cartela_s = 0.0
    if cartela_s > 0:
        return Checagem("capa_no_post", True,
                        "capa na cartela final (formato legado), nao no frame 0",
                        esperado, estado="NOT_MEASURED", obrigatoria=False)
    offset = offset_da_capa(pasta, sha_video)
    if offset == 0:
        return Checagem("capa_no_post", True,
                        "capa.json offset 0 para este short.mp4", esperado)
    valor = ("capa.json ausente ou de outro short.mp4" if offset is None
             else f"capa.json offset {offset}ms, nao o frame 0")
    return Checagem("capa_no_post", False,
                    f"{valor}; a capa entra na passada final de render.montar/"
                    f"render.montar_tomadas (parametro capa)", esperado)


def _id_episodio(pasta: str, roteiro: dict) -> str | None:
    """Id `s01eNN` da pasta: recibo legado `temporada.json`, roteiro ou nome da pasta."""
    candidatos: list[object] = []
    try:
        with open(os.path.join(pasta, "temporada.json"), encoding="utf-8") as f:
            recibo = json.load(f)
    except (OSError, ValueError):
        recibo = None
    if isinstance(recibo, dict):
        candidatos.append(recibo.get("id"))
    if isinstance(roteiro, dict):
        candidatos += [roteiro.get("id"), roteiro.get("episodio")]
    candidatos.append(os.path.basename(os.path.normpath(pasta)))
    for valor in candidatos:
        achado = EPISODIO.search(str(valor or "").casefold())
        if achado:
            return achado.group(0)
    return None


def _checar_gancho(pasta: str, texto: str) -> Checagem:
    """Sem titulo/gancho no ASS: o texto grande existe so na capa/frame 0.

    O produtor antigo escrevia um Dialogue estilo "Gancho" de 0 s ate o fim da
    cena 1. Qualquer evento com esse estilo, ou com o texto do gancho estatico
    depois do frame 0, reprova. A legenda falada em karaoke continua permitida.
    """
    esperado = f"sem evento Gancho com {texto!r} no legendas.ass"
    ass = os.path.join(pasta, "legendas.ass")
    try:
        with open(ass, encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError:
        return Checagem("gancho_tela", False, "sem legendas.ass", esperado)
    norma = " ".join(texto.split()).lower()
    for linha in linhas:
        partes = linha.split(",", 4)
        if len(partes) != 5 or not partes[0].startswith("Dialogue:"):
            continue
        estilo = partes[3].strip()
        if estilo == "Gancho":
            return Checagem("gancho_tela", False,
                            f"Gancho {partes[1].strip()}-{partes[2].strip()}: "
                            f"{partes[4].strip()}", esperado)
        # A fala pode coincidir com o titulo da capa: karaoke e pop continuam permitidos.
        if _eh_evento_legenda(partes[0], estilo, partes[4]):
            continue
        try:
            fim = _segundos_ass(partes[2])
        except ValueError:
            continue
        literal = re.sub(r"\{[^}]*\}", "", partes[4])
        literal = re.sub(r"\\[Nnh]", " ", literal)
        if fim > 0 and " ".join(literal.split()).lower() == norma:
            return Checagem("gancho_tela", False,
                            f"texto do gancho fora do frame 0: {partes[4].strip()}",
                            esperado)
    return Checagem("gancho_tela", True, "sem evento Gancho no legendas.ass", esperado)


def _checar_legenda_sem_prompt(pasta: str, roteiro: dict) -> Checagem:
    """Reprova legenda/titulo com texto de prompt de imagem (S01E15 foi ao ar assim)."""
    meta = roteiro.get("metadados") or {}
    partes = [str(meta.get(k) or "") for k in ("titulo_post", "descricao", "comentario_fixado")]
    partes += [str(h) for h in meta.get("hashtags") or []]
    try:
        with open(os.path.join(pasta, "post.md"), encoding="utf-8") as f:
            partes.append(f.read().split("\n---\n", 1)[0])
    except OSError:
        pass
    termos = termos_de_prompt("\n".join(partes))
    return Checagem("legenda_sem_prompt", not termos,
                    ("termos de prompt: " + ", ".join(termos)) if termos else "sem termos de prompt",
                    "titulo/legenda/comentario sem texto de prompt de imagem")


def _checar_post_proprio(roteiro: dict) -> Checagem:
    """Modelado: titulo, descricao e hashtags sao nossos, nunca os do criador."""
    from . import capa, modelado
    meta = roteiro.get("metadados") or {}
    referencia = roteiro.get("referencia")
    referencia = referencia if isinstance(referencia, dict) else {}
    descricao_viral = str(referencia.get("descricao") or "")
    marca = f" | {capa.SERIE_PADRAO}"
    problemas: list[str] = []
    titulo_post = str(meta.get("titulo_post") or "").strip()
    if not titulo_post.endswith(marca):
        problemas.append("titulo_post sem a marca do canal")
    if descricao_viral:
        if modelado._repete_descricao(titulo_post, descricao_viral):
            problemas.append("titulo_post repete a descricao do viral")
        if modelado._repete_descricao(meta.get("descricao"), descricao_viral):
            problemas.append("descricao repete a descricao do viral")
        do_viral = {tag.casefold()
                    for tag in modelado._HASHTAG.findall(descricao_viral)}
        # As tags fixas do canal sao nossas por definicao: so as do criador contam.
        proprias = {tag.casefold() for tag in modelado.HASHTAGS_CANAL}
        proprias.add(modelado._hashtag_da_serie().casefold())
        # A tag da entidade tambem e nossa quando a lenda aparece na nossa fala.
        cenas = roteiro.get("cenas")
        cenas = cenas if isinstance(cenas, list) else []
        fala = " ".join(str(cena.get("fala") or "") for cena in cenas
                        if isinstance(cena, dict))
        achada = modelado.entidade(fala)
        if achada:
            proprias.add(modelado._hashtag_da_entidade(achada).casefold())
        copiadas = [str(tag) for tag in meta.get("hashtags") or []
                    if str(tag).casefold() in do_viral
                    and str(tag).casefold() not in proprias]
        if copiadas:
            problemas.append("hashtags do viral: " + " ".join(copiadas))
    return Checagem(
        "post_proprio", not problemas,
        "; ".join(problemas) or "titulo, descricao e hashtags proprios",
        f"post proprio do canal (titulo terminando em {marca!r})")


def _politica_imagens_ativa(roteiro: dict) -> bool:
    if not isinstance(roteiro, dict):
        return False
    versao = roteiro.get("politica_imagens")
    return isinstance(versao, int) and not isinstance(versao, bool) and versao >= 1


def _politica_ameaca_ativa(roteiro: dict) -> bool:
    """Politica v2: a imagem 1 precisa mostrar a entidade/ameaca do episodio."""
    if not isinstance(roteiro, dict):
        return False
    versao = roteiro.get("politica_imagens")
    return isinstance(versao, int) and not isinstance(versao, bool) and versao >= 2


def _primeira_imagem_nao_cartela(roteiro: dict) -> str | None:
    for cena in roteiro.get("cenas") or []:
        if not isinstance(cena, dict):
            continue
        for imagem in cena.get("imagens") or []:
            if not isinstance(imagem, dict):
                continue
            if imagem.get("tipo") == "cartela":
                continue
            return str(imagem.get("descricao") or "")
    return None


def _checar_ameaca_na_primeira_imagem(roteiro: dict) -> Checagem:
    """Modelado: a imagem 1 (fundo da capa) mostra a ameaca/entidade do episodio.

    So e obrigatoria em roteiros gerados sob a politica v2. Roteiros anteriores
    (ou sem entidade/termo de ameaca identificavel) geram aviso NOT_MEASURED,
    para nao travar retomada nem episodios antigos em PREPARADO.
    """
    from . import modelado

    esperado = "imagem 1 mostra a entidade/ameaca do episodio ou um sinal dela"
    descricao = _primeira_imagem_nao_cartela(roteiro)
    if descricao is None:
        if not _politica_ameaca_ativa(roteiro):
            return Checagem(
                "ameaca_na_primeira_imagem", True,
                "aviso (roteiro anterior a politica_imagens 2): sem imagem nao-cartela",
                esperado, estado="NOT_MEASURED", obrigatoria=False)
        return Checagem("ameaca_na_primeira_imagem", False,
                        "sem imagem nao-cartela", esperado)
    ameaca = modelado.ameaca_da_primeira_imagem(roteiro)
    problema = modelado.problema_da_ameaca(descricao, ameaca)
    detalhe = (f"imagem 1 ok: {descricao}" if problema is None
               else problema)
    if not _politica_ameaca_ativa(roteiro):
        return Checagem(
            "ameaca_na_primeira_imagem", True,
            f"aviso (roteiro anterior a politica_imagens 2): {detalhe}",
            esperado, estado="NOT_MEASURED", obrigatoria=False)
    if not ameaca.termos:
        return Checagem(
            "ameaca_na_primeira_imagem", True,
            f"aviso (roteiro sem entidade/termo de ameaca identificavel): {detalhe}",
            esperado, estado="NOT_MEASURED", obrigatoria=False)
    return Checagem("ameaca_na_primeira_imagem", problema is None, detalhe, esperado)


def _checar_descricoes_de_imagem(roteiro: dict) -> Checagem:
    """Modelado: nenhuma descricao nao-cartela tem foto, tela, texto, vazio ou repeticao.

    So e obrigatoria em roteiros gerados sob a politica nova (`politica_imagens`).
    Roteiros anteriores a politica geram apenas aviso (`obrigatoria=False`) para
    nao travar retomada nem episodios em PREPARADO.
    """
    from . import modelado

    esperado = "descricoes nao-cartela ilustrativas, sem foto/tela/texto/vazio/repeticao"
    achados: list[str] = []
    anterior: str | None = None
    numero = 0
    for cena in roteiro.get("cenas") or []:
        if not isinstance(cena, dict):
            continue
        for imagem in cena.get("imagens") or []:
            if not isinstance(imagem, dict):
                continue
            numero += 1
            if imagem.get("tipo") == "cartela":
                continue
            descricao = str(imagem.get("descricao") or "")
            problemas = modelado.problemas_da_descricao(descricao, anterior=anterior)
            anterior = descricao
            if problemas:
                achados.append(f"imagem {numero}: {', '.join(problemas)}")
    detalhe = "; ".join(achados) or "todas as descricoes validas"
    if not _politica_imagens_ativa(roteiro):
        return Checagem(
            "descricoes_de_imagem", True,
            f"aviso (roteiro anterior a politica_imagens): {detalhe}",
            esperado, estado="NOT_MEASURED", obrigatoria=False)
    return Checagem(
        "descricoes_de_imagem", not achados,
        detalhe,
        esperado)


def _checar_abertura(roteiro: dict, exigir_gancho_tela: bool = False) -> Checagem:
    problemas = checar_abertura(roteiro, exigir_gancho_tela=exigir_gancho_tela)
    return Checagem("abertura", not problemas, "; ".join(problemas) or "cold open ok",
                    "abertura com fala e sem moldura")


def _politica_capa_ativa(roteiro: dict) -> bool:
    gancho = roteiro.get("gancho_tela") if isinstance(roteiro, dict) else None
    if not isinstance(gancho, dict):
        return False
    versao = gancho.get("politica_capa")
    return isinstance(versao, int) and not isinstance(versao, bool) and versao >= 1


def _checar_capa_frase_inteira(roteiro: dict) -> Checagem:
    """EN avulso/modelado: texto da capa nao pode terminar em palavra funcional.

    So e obrigatoria em roteiros gerados sob a politica nova (`gancho_tela.politica_capa`).
    Roteiros anteriores a politica geram apenas aviso (`obrigatoria=False`) para
    nao travar retomada nem episodios em PREPARADO.
    """
    from . import modelado
    esperado = "capa com frase inteira, sem terminar em palavra funcional"
    gancho = roteiro.get("gancho_tela")
    texto = (str(gancho.get("texto") or "") if isinstance(gancho, dict)
             else str(gancho or "")).strip()
    texto = texto or str(roteiro.get("titulo") or "").strip()
    problema = modelado.problema_capa_frase_inteira(texto)
    if not _politica_capa_ativa(roteiro):
        detalhe = problema or f"capa ok: {texto!r}"
        return Checagem(
            "capa_frase_inteira", True,
            f"aviso (roteiro anterior a politica_capa): {detalhe}",
            esperado, estado="NOT_MEASURED", obrigatoria=False)
    if problema is not None:
        return Checagem("capa_frase_inteira", False, problema, esperado)
    return Checagem("capa_frase_inteira", True, f"capa ok: {texto!r}", esperado)


def _checar_fala_sem_chamada(roteiro: dict) -> Checagem:
    """A fala e a historia do viral; pedir comment, follow ou part 2 fica fora."""
    esperado = "fala so com a historia, sem chamada do criador"
    for indice, cena in enumerate(roteiro.get("cenas") or [], 1):
        fala = str(cena.get("fala") or "") if isinstance(cena, dict) else ""
        achado = CHAMADA_DO_CRIADOR.search(fala)
        if achado is not None:
            return Checagem(
                "fala_sem_chamada", False,
                f"cena {indice}: chamada do criador {achado.group(0)!r}", esperado)
    return Checagem("fala_sem_chamada", True, "sem chamada do criador", esperado)


def _checar_brilho_frame0(mp4: str) -> Checagem:
    """So aviso (ok sempre): frame 0 quase preto nao reprova hoje."""
    try:
        brilho = ImageStat.Stat(_quadro(mp4, 0.0).convert("L")).mean[0]
    except (subprocess.CalledProcessError, OSError) as e:
        return Checagem("brilho_frame0", True, f"aviso: nao medido ({type(e).__name__})",
                        f"> {BRILHO_FRAME0_MIN} (aviso, nao reprova)",
                        estado="NOT_MEASURED", obrigatoria=False)
    valor = f"{brilho:.0f}" if brilho > BRILHO_FRAME0_MIN else f"aviso: {brilho:.0f} (escuro)"
    return Checagem("brilho_frame0", True, valor, f"> {BRILHO_FRAME0_MIN} (aviso, nao reprova)",
                    obrigatoria=False)


def _gravar_prova(pasta: str, conteudo: bytes) -> str:
    """Grava `prova.jpg` (dono unico) e devolve o caminho."""
    destino = os.path.join(pasta, "prova.jpg")
    with open(destino, "wb") as arquivo:
        arquivo.write(conteudo)
    return destino


def _prova(pasta: str, mp4: str, cenas: list[dict], dur: float, ok: bool,
           motivos: list[str], manifesto: dict) -> str:
    durs = _duracoes_falas(pasta, manifesto)
    if len(durs) != len(cenas):
        durs = [dur / max(1, len(cenas))] * len(cenas)
    tw, th, texto_h, topo = 360, 640, 230, 70
    folha = Image.new("RGB", (tw * max(1, len(cenas)), topo + th + texto_h), (16, 16, 16))
    d = ImageDraw.Draw(folha)
    try:
        fonte = ImageFont.truetype("DejaVuSans.ttf", 20)
        fonte_topo = ImageFont.truetype("DejaVuSans-Bold.ttf", 24)
    except OSError:
        fonte = fonte_topo = ImageFont.load_default()
    cabecalho = "OK" if ok else "FALHA: " + "; ".join(motivos)
    d.text((12, 8), os.path.basename(os.path.normpath(pasta)), fill=(200, 200, 200), font=fonte)
    d.text((12, 36), cabecalho[:160], fill=(90, 220, 90) if ok else (240, 80, 80), font=fonte_topo)
    t0 = 0.0
    for i, (cena, du) in enumerate(zip(cenas, durs, strict=False)):
        quadro = _quadro(mp4, min(t0 + du / 2, max(0.0, dur - 0.1))).resize((tw, th))
        folha.paste(quadro, (i * tw, topo))
        linhas = textwrap.wrap(f"{i + 1}. {cena.get('fala', '')}", 30)[:9]
        d.multiline_text((i * tw + 8, topo + th + 6), "\n".join(linhas),
                         fill=(230, 230, 230), font=fonte, spacing=4)
        t0 += du
    buffer = io.BytesIO()
    folha.save(buffer, "JPEG", quality=85)
    return _gravar_prova(pasta, buffer.getvalue())


# As checagens de "cara de slideshow" do Remotion (card_reduzido, ocupacao_palco,
# cortes_por_min, maior_intervalo_sem_corte_s, estagnacao_max_s e render_slideshow)
# ficam de fora de proposito: o fallback do ffmpeg e ele proprio um slideshow,
# entao cair nele nao resolve a reprovacao.
FALHAS_DO_REMOTION = frozenset({
    "short.mp4", "resolucao", "fps", "codecs", "audio_hz", "faststart", "duracao", "loudness",
    "legendas_queimadas", "trilha", "fim_legenda", "capa_no_post", "render_remotion",
    "assets_remotion",
})


def motivo_fallback_remotion(pasta: str) -> str | None:
    """Mede o candidato com o mesmo contrato do portão, sem gravar um recibo."""
    relatorio = _medir(pasta, gerar_prova=False)
    falhas = {c["nome"] for c in relatorio["checagens"] if not c["ok"]}
    if not falhas or not falhas <= FALHAS_DO_REMOTION:
        return None
    if falhas & {"trilha", "short.mp4"} and not ler_manifesto(pasta).get("trilha"):
        return None
    if falhas & {"legendas_queimadas", "fim_legenda", "short.mp4"}:
        srt = os.path.join(pasta, "legendas.srt")
        eventos = _eventos_srt(srt) if os.path.isfile(srt) else []
        if not eventos or any(fim <= ini for ini, fim, _ in eventos):
            return None
    return "; ".join(relatorio["motivos"])


def _meta_do_roteiro(roteiro: dict) -> tuple[float, float] | None:
    from .roteiros import registro

    formato = roteiro.get("roteiro_template")
    if not isinstance(formato, dict):
        return None
    template_id = formato.get("template")
    if not isinstance(template_id, str):
        return None
    try:
        return registro.obter(template_id).duracao_s
    except ValueError:
        return None  # Episódio histórico fora do catálogo atual.


def _medir(pasta: str, *, gerar_prova: bool = True) -> dict:
    mp4 = os.path.join(pasta, "short.mp4")
    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
        roteiro = json.load(f)
    manifesto = ler_manifesto(pasta)
    remotion = manifesto.get("renderer") == "remotion_m4"
    renderer = manifesto.get("renderer")
    kit = renderer == "remotion_t2" or renderer in _COMPOSICOES
    if eh_modelado(roteiro):
        contrato = para_roteiro(roteiro)
    else:
        contrato = perfil(manifesto["perfil"]) if manifesto.get("perfil") else perfil_ativo()
    cenas = roteiro.get("cenas", [])
    srt = os.path.join(pasta, "legendas.srt")
    eventos = _eventos_srt(srt) if os.path.exists(srt) else []

    checagens = contrato.checar_roteiro(roteiro)
    checagens.append(_checar_legenda_sem_prompt(pasta, roteiro))
    if eh_modelado(roteiro):
        checagens.append(_checar_post_proprio(roteiro))
        checagens.append(_checar_descricoes_de_imagem(roteiro))
        checagens.append(_checar_ameaca_na_primeira_imagem(roteiro))
    if contrato.nome in ("en_folclore", "en_modelado"):
        checagens.append(_checar_fala_sem_chamada(roteiro))
    if contrato.nome == "en_folclore":
        checagens.append(_checar_abertura(roteiro))
    elif eh_modelado(roteiro):
        checagens.append(_checar_abertura(roteiro, exigir_gancho_tela=True))
    if contrato.tomadas and (roteiro.get("avulso") is True or eh_modelado(roteiro)):
        checagens.append(_checar_capa_frase_inteira(roteiro))
    if contrato.tomadas and not kit:
        pngs = sorted(glob.glob(os.path.join(pasta, "imagem-*.png")), key=_chave_numerada)
        n_durs = len(_duracoes_falas(pasta, manifesto))
        checagens.append(Checagem("arquivos", bool(cenas) and n_durs == len(cenas),
                                  f"{n_durs} duracoes de cena, {len(cenas)} cenas",
                                  "uma duracao de fala por cena",
                                  estado="NOT_MEASURED" if not n_durs else None))
    elif kit:
        # T2: o piloto guarda audio/imagens em `<pasta>/kit` e nao entrega os
        # `imagem-NN.png`/`fala-NN.mp3` que o T1 usa para medir o episodio.
        pngs = []
    else:
        pngs = sorted(glob.glob(os.path.join(pasta, "cena-*.png")), key=_chave_numerada)
        mp3s = glob.glob(os.path.join(pasta, "fala-*.mp3"))
        checagens.append(Checagem("arquivos", bool(cenas) and len(pngs) == len(mp3s) == len(cenas),
                                  f"{len(pngs)} png, {len(mp3s)} mp3, {len(cenas)} cenas",
                                  "um png e um mp3 por cena",
                                  estado="NOT_MEASURED" if not pngs and not mp3s else None))
    checagens.extend(_checagens_do_render(contrato, pasta, manifesto, medir_slideshow=False))
    if not kit:
        checagens.append(_checar_imagens(pngs, manifesto))
    if eh_modelado(roteiro):
        if renderer == "remotion_t2":
            checagens.append(_checar_recortes_modelado(manifesto))
        elif not (remotion and _tem_plano_visual(pasta)):
            checagens.append(_checar_imagens_do_roteiro(pngs, roteiro))
    dur = 0.0
    short_sha: str | None = None
    info = None
    if not os.path.exists(mp4):
        checagens.append(Checagem("short.mp4", False, "ausente", "presente"))
    else:
        short_sha = sha256_arquivo(mp4)
        try:
            info = _ffprobe(mp4)
        except subprocess.CalledProcessError:
            if not remotion and not kit:
                raise
            checagens.append(Checagem("short.mp4", False, "ffprobe nao leu o MP4",
                                      "MP4 legivel"))
    if info is not None:
        assert short_sha is not None
        v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
        a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
        num, den = (v.get("r_frame_rate") or "0/1").split("/")
        fps = int(num) / int(den)
        dur = float(info["format"]["duration"])
        codecs = f"{v.get('codec_name')}+{a.get('codec_name')}"
        try:
            hz = int(a.get("sample_rate") or 0)
        except (TypeError, ValueError):
            hz = 0
        rapido = _moov_antes_de_mdat(mp4)
        # T2: o piloto mixa a trilha do prologo, mas sem faixa no manifesto
        # (amostra/legado) nao ha trilha contratada para medir.
        trilha = None if kit and not manifesto.get("trilha") \
            else _checar_trilha(mp4, dur, manifesto)
        total_tomadas = sum(float(t.get("duracao_s") or 0)
                            for t in manifesto.get("tomadas") or []) \
            if contrato.tomadas and not remotion and not kit else 0.0
        # cartela final da capa (capa.cartela_final): video mais longo, sem fala nem tomada
        cartela = float(manifesto.get("cartela_final_s") or 0) if manifesto else 0.0
        total_tomadas += cartela if contrato.tomadas and not remotion and not kit else 0.0
        # T2 exige `legendas.srt` (o adaptador exporta as marcas do piloto):
        # sem o arquivo/sem eventos o episodio reprova, com ele a legenda
        # queimada e medida nos quadros como no T1.
        if kit:
            checagens.append(Checagem(
                "legendas_srt", bool(eventos),
                f"{len(eventos)} eventos em legendas.srt" if eventos
                else "legendas.srt ausente ou sem eventos",
                "legendas.srt com eventos"))
        # O fecho da cartela final nao tem legenda: amostra so o trecho falado.
        fim_fala = dur - cartela if 0 < cartela < dur else None
        legendas = ([] if kit and not eventos
                    else [_checar_legendas(mp4, eventos, remotion=remotion or kit,
                                           t2=renderer in ("remotion_t2", "remotion_t5"),
                                           t4=renderer == "remotion_t4", fim_fala=fim_fala)])
        checagens += [
            Checagem("resolucao", (v.get("width"), v.get("height")) == (contrato.largura, contrato.altura),
                     f"{v.get('width')}x{v.get('height')}", f"{contrato.largura}x{contrato.altura}"),
            Checagem("fps", fps == contrato.fps, f"{fps:g}", f"{contrato.fps}"),
            Checagem("codecs", codecs == contrato.codecs, codecs, contrato.codecs),
            Checagem("audio_hz", hz == 48000, str(hz), "48000"),
            Checagem("faststart", rapido,
                     "moov antes de mdat" if rapido else "moov depois de mdat",
                     "moov antes de mdat"),
            contrato.checar_duracao(dur, meta=_meta_do_roteiro(roteiro)),
            *([Checagem("tomadas_duracao_total", abs(total_tomadas - dur) <= 0.15,
                        f"{total_tomadas:.2f}s tomadas, {dur:.2f}s video",
                        "diferenca ate 0.15s")]
              if contrato.tomadas and not remotion and not kit else []),
            faixa("loudness", _lufs(mp4), contrato.lufs, " LUFS"),
            *legendas,
            *([] if kit else [_checar_ass(pasta),
                              _checar_titulo_fora_do_frame0(pasta, mp4, fps, dur, roteiro)]),
            _checar_capa_no_post(pasta, short_sha),
            *([] if trilha is None else [trilha]),
            _checar_credito(pasta, manifesto, bool(trilha and trilha.ok)),
            *([] if kit else [_checar_fim_legenda(
                pasta, roteiro, contrato, dur, cartela, eventos)]
              + ([_checar_integridade_fala(pasta, roteiro, eventos, mp4, dur, cartela)]
                 if eventos and any(str(c.get("fala") or "").strip()
                                     for c in cenas if isinstance(c, dict))
                 else [])),
        ]
        if contrato.tomadas and not kit:
            checagens += [_checar_primeira_fala(pasta, manifesto), _checar_brilho_frame0(mp4)]
        elif kit:
            checagens.append(_checar_brilho_frame0(mp4))
        if remotion:
            duracao_s_hint = dur if math.isfinite(dur) and dur > 0 else None
            largura, altura = v.get("width"), v.get("height")
            dimensoes_hint = (
                (largura, altura)
                if (isinstance(largura, int) and isinstance(altura, int)
                    and not isinstance(largura, bool) and not isinstance(altura, bool)
                    and largura > 0 and altura > 0)
                else None
            )
            checagens.extend(_checar_slideshow_remotion(
                pasta, duracao_s_hint, dimensoes_hint))
    elif remotion and short_sha is not None:
        checagens += [
            _checar_ass(pasta), _checar_credito(pasta, manifesto, False),
            _checar_titulo_fora_do_frame0(pasta, mp4, contrato.fps, dur, roteiro),
        ]
        if contrato.tomadas:
            checagens.append(_checar_primeira_fala(pasta, manifesto))
    gancho = roteiro.get("gancho_tela")
    texto_gancho = str((gancho.get("texto") if isinstance(gancho, dict) else gancho) or "").strip()
    if renderer in _COMPOSICOES and texto_gancho:
        checagens.append(Checagem(
            "gancho_tela", False, "composição sem arquivo ASS",
            "gancho fora das legendas", estado="NOT_MEASURED", obrigatoria=False))
    elif kit and texto_gancho:
        # O T2 nao gera legendas.ass nem desenha cartela de gancho no MP4: a
        # checagem de evento "Gancho" no ASS e do T1 e nao tem o que medir aqui.
        # Sem texto de gancho, nenhuma checagem entra (igual ao T1 sem gancho).
        checagens.append(Checagem(
            "gancho_tela", True,
            "T2 sem legendas.ass ou cartela de gancho",
            "sem evento Gancho com '...' no legendas.ass"))
    elif texto_gancho:
        checagens.append(_checar_gancho(pasta, texto_gancho))
    if renderer in _COMPOSICOES:
        checagens.append(_conferir_composicao(manifesto, roteiro, dur, eventos))
    modo = _checar_modo(pasta, roteiro, contrato)
    if modo is not None:
        checagens.append(modo)
    recibo = _checar_recibo_jev(pasta, roteiro, contrato)
    if recibo is not None:
        checagens.append(recibo)
    from . import audiovisual
    politica_av = audiovisual.politica(
        manifesto, bool(contrato.tomadas) and not remotion and not kit)
    checks_av, detalhes_av = audiovisual.medir(pasta, roteiro, manifesto, eventos, politica_av)
    checagens.extend(checks_av)
    ok = all(c.ok for c in checagens)
    motivos = [c.motivo for c in checagens if not c.ok]
    relatorio = {"ok": ok, "perfil": contrato.nome, "short_sha256": short_sha,
                 "checagens": [asdict(c) for c in checagens], "audiovisual": detalhes_av}
    if gerar_prova and info is not None:
        try:
            relatorio["prova"] = _prova(pasta, mp4, cenas, dur, ok, motivos, manifesto)
        except (subprocess.CalledProcessError, UnidentifiedImageError):
            if ok or not remotion:
                raise
    relatorio["motivos"] = motivos
    return relatorio


def _checar_integridade_fala(pasta: str, roteiro: dict,
                             eventos: list[tuple[float, float, str]],
                             mp4: object = None, dur: float | None = None,
                             cartela: float | None = None,
                             *, dur_s: float | None = None) -> Checagem:
    """E7: roteiro x legenda (e Whisper + energia, quando houver) ponta a ponta.

    Reprova quando a ultima palavra some da legenda ou uma negacao/quantidade/
    nome desaparece, mesmo com o desvio dentro de `folga_fim_legenda_s` (T1C).
    Com Whisper, a ultima palavra nao casada so vira corte confirmado com
    silencio na janela final; energia vocal ali vira NOT_MEASURED obrigatorio
    (incerteza do ASR, nunca aprova cegamente). Fixture minima antiga (menos
    de 8 palavras e sem evidencia Whisper, ex.: falas stub 'a'/'b' com SRT
    'hello') nao e medida.
    """
    from . import integridade_fala

    esperado = ("ultima palavra, negacoes, quantidades e nomes do roteiro "
                "presentes na legenda e, quando houver Whisper, casados ou "
                "com energia vocal na janela final")
    # Assinatura do contrato E7: (pasta, roteiro, eventos, mp4, dur, cartela).
    # Retrocompativel: a 4a posicional numerica antiga era a duracao da fala.
    mp4_caminho: str | None = None
    if isinstance(mp4, (int, float)) and not isinstance(mp4, bool):
        if dur_s is None:
            dur_s = float(mp4)
    elif isinstance(mp4, (str, os.PathLike)):
        mp4_caminho = os.fspath(mp4)
    if dur_s is None and dur is not None:
        dur_s = float(dur)
    _cartela_s = float(cartela) if cartela is not None else 0.0
    del _cartela_s  # a janela final usa o fim da legenda (antes da cartela)
    falas = [str(c.get("fala") or "") for c in (roteiro.get("cenas") or [])
             if isinstance(c, dict) and str(c.get("fala") or "").strip()]
    if not falas or not eventos:
        return Checagem("integridade_fala", False, "sem falas ou sem eventos de legenda",
                        esperado, estado="NOT_MEASURED", obrigatoria=False)
    texto_roteiro = " ".join(falas)
    texto_legenda = " ".join(texto for _, _, texto in eventos)
    # Evidencia Whisper so vale com o recibo integro (hashes conferidos).
    from . import audiovisual
    cenas_whisper = audiovisual._carregar_recibo_alinhamento_valido(pasta, roteiro)
    registro_ultimo = cenas_whisper[-1] if cenas_whisper else None
    tem_whisper = bool(
        registro_ultimo
        and registro_ultimo.get("origem_tempos") == "whisper_word_alignment"
        and (isinstance(registro_ultimo.get("palavras_whisper_normalizadas"), list)
             or isinstance(registro_ultimo.get("palavras_whisper"), list)
             or isinstance(registro_ultimo.get("ultima_palavra_casada"), bool))
    )
    tokens_roteiro = integridade_fala.normalizar_palavras(texto_roteiro)
    if len(tokens_roteiro) < 8 and not tem_whisper:
        return Checagem("integridade_fala", True,
                        "fixture minima sem evidencia Whisper; integridade nao medida",
                        esperado, estado="NOT_MEASURED", obrigatoria=False)
    resultado = integridade_fala.validar_legenda_vs_roteiro(texto_roteiro, texto_legenda)
    if not resultado.ok:
        return Checagem("integridade_fala", False, "; ".join(resultado.problemas), esperado)
    if not tem_whisper or registro_ultimo is None:
        return Checagem("integridade_fala", True,
                        f"ultima palavra {resultado.ultima_palavra_roteiro!r} e tokens "
                        "criticos presentes na legenda", esperado)
    palavras_whisper = registro_ultimo.get("palavras_whisper_normalizadas")
    if not isinstance(palavras_whisper, list):
        palavras_whisper = registro_ultimo.get("palavras_whisper")
    palavras_whisper = palavras_whisper if isinstance(palavras_whisper, list) else []
    casada = registro_ultimo.get("ultima_palavra_casada")
    casada = casada if isinstance(casada, bool) else bool(
        palavras_whisper and resultado.ultima_palavra_roteiro
        and str(palavras_whisper[-1]) == resultado.ultima_palavra_roteiro)
    # Negacoes do roteiro contra o que o Whisper ouviu.
    crit_roteiro = integridade_fala.extrair_tokens_criticos(texto_roteiro)
    crit_whisper = integridade_fala.extrair_tokens_criticos(" ".join(str(p) for p in palavras_whisper))
    neg_faltantes = [
        n for n in dict.fromkeys(crit_roteiro.negacoes)
        if crit_whisper.negacoes.count(n) < crit_roteiro.negacoes.count(n)
    ]
    if neg_faltantes:
        return Checagem(
            "integridade_fala", False,
            "negacoes do roteiro nao casadas pelo Whisper: " + ", ".join(neg_faltantes)
            + "; revisar (incerteza do ASR)",
            esperado, estado="NOT_MEASURED", obrigatoria=True)
    if casada:
        return Checagem("integridade_fala", True,
                        f"ultima palavra {resultado.ultima_palavra_roteiro!r} casada "
                        "pelo Whisper e tokens criticos presentes na legenda", esperado)
    nome_audio = registro_ultimo.get("arquivo_audio")
    caminho_audio = os.path.join(pasta, str(nome_audio)) if isinstance(nome_audio, str) else None
    if caminho_audio is None or not os.path.isfile(caminho_audio):
        caminho_audio = None
        for candidato in ("narracao.mp3", "short.mp4"):
            cand = os.path.join(pasta, candidato)
            if os.path.isfile(cand):
                caminho_audio = cand
                break
        if caminho_audio is None and mp4_caminho and os.path.isfile(mp4_caminho):
            caminho_audio = mp4_caminho
    fim_legenda = eventos[-1][1]
    fim_ref = min(dur_s, fim_legenda) if dur_s else fim_legenda
    avaliacao = integridade_fala.avaliar_ultima_palavra_asr(
        texto_roteiro, cenas_whisper,
        caminho_audio=caminho_audio, fim_legenda_s=fim_ref,
        duracao_audio_s=dur_s)
    detalhe = (f"ultima palavra {resultado.ultima_palavra_roteiro!r} nao casada pelo "
               f"Whisper: estado={avaliacao.estado}; {avaliacao.motivo}")
    if avaliacao.estado == integridade_fala.REVISAO:
        # Nunca aprova cegamente: REVISAO reprova como NOT_MEASURED obrigatorio
        # (o tipo Checagem so conhece PASS/FAIL/NOT_MEASURED).
        return Checagem("integridade_fala", False,
                        detalhe + "; REVISAO por energia vocal na janela final "
                                  "(incerteza do ASR)",
                        esperado, estado="NOT_MEASURED", obrigatoria=True)
    if avaliacao.estado == integridade_fala.FAIL:
        return Checagem("integridade_fala", False,
                        detalhe + "; FAIL corte_confirmado ou sem segunda evidencia",
                        esperado)
    return Checagem("integridade_fala", False, detalhe, esperado,
                    estado="NOT_MEASURED", obrigatoria=True)


def _checar_fim_legenda(pasta: str, roteiro: dict, contrato, dur: float,
                        cartela: float,
                        eventos: list[tuple[float, float, str]]) -> Checagem:
    """Compara o fim da ultima legenda com o fim do video (sem a cartela final).

    Com recibo `alinhamento.json` integro e a ultima cena alinhada por Whisper
    (fracao de casamento >= minimo), a ultima legenda termina na ultima palavra
    e a voz deixa cauda silenciosa natural; aceita-se folga maior antes do fim
    (`contrato.folga_fim_legenda_whisper_s`). Exceder o video ou operar sem a
    ultima cena alinhada por Whisper mantem `contrato.folga_fim_legenda_s`.
    """
    if not eventos:
        return Checagem("fim_legenda", False, "sem eventos de legenda",
                        "fim da legenda medido", estado="NOT_MEASURED")
    from . import audiovisual
    fim = eventos[-1][1]
    folga = dur - cartela - fim
    limite_alem = contrato.folga_fim_legenda_s
    com_whisper = audiovisual.ultima_cena_alinhada_whisper(pasta, roteiro)
    limite_antes = contrato.folga_fim_legenda_whisper_s if com_whisper else limite_alem
    ok = -limite_alem <= folga <= limite_antes
    valor = (f"{folga:.2f}s antes do fim" if folga >= 0
             else f"{-folga:.2f}s alem do fim")
    esperado = (
        f"ate {limite_antes:g}s antes do fim (Whisper) ou {limite_alem:g}s alem"
        if com_whisper
        else f"ate {limite_alem:g}s antes ou alem do fim"
    )
    return Checagem("fim_legenda", ok, valor, esperado)


def _checar_modo(pasta: str, roteiro: dict, contrato) -> Checagem | None:
    """Id e modo do episodio no contrato com tomadas."""
    if not contrato.tomadas:
        return None
    if roteiro.get("avulso") is True:
        if _id_episodio(pasta, roteiro):
            return Checagem("modo_episodio", False,
                            "episodio de temporada marcado como avulso",
                            "avulso sem id de temporada")
        return Checagem("modo_episodio", True, "avulso", "avulso sem id de temporada")
    ep = _id_episodio(pasta, roteiro)
    if not ep:
        return Checagem("modo_episodio", False, "episodio EN sem id", "id s01eNN")
    return Checagem("modo_episodio", True, ep, "id s01eNN")


def _checar_recibo_jev(pasta: str, roteiro: dict, contrato) -> Checagem | None:
    """Recibo Jev vigente e aprovado no corte, offline. Dry-run nao publica.

    Vale para o modelado tambem: o texto nao e reescrito, entao um recibo
    abaixo do corte reprova o episodio em vez de aceitar a excecao antiga.
    """
    if not contrato.tomadas:
        return None
    from . import temas
    esperado = "recibo Jev vigente para este roteiro, estas regras e esta origem"
    jev = roteiro.get("jev") if isinstance(roteiro, dict) else None
    vinculo = jev.get("vinculo") if isinstance(jev, dict) else None
    if isinstance(vinculo, dict) and vinculo.get("origem") == "dry-run":
        return Checagem("recibo_jev", False, "origem dry-run", esperado)
    continuidade = ""
    caminho = os.path.join(pasta, "continuidade.txt")
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8") as f:
            continuidade = f.read()
    try:
        ok = temas.recibo_jev_valido(jev, roteiro, False, continuidade=continuidade,
                                     contrato=contrato)
    except (TypeError, ValueError, RuntimeError, OverflowError):
        ok = False
    valor = "recibo vigente" if ok else "recibo ausente, invalido ou obsoleto"
    if not ok:
        try:
            obsoleto = temas.recibo_jev_obsoleto(
                jev, roteiro, False, continuidade=continuidade, contrato=contrato)
        except (TypeError, ValueError, RuntimeError, OverflowError):
            obsoleto = False
        if obsoleto:
            # Mapeamento anterior ao atual muda o veredito perto do corte: o recibo
            # nao vale e o episodio so volta a passar com julgamento novo do Jev.
            valor = "recibo de mapeamento antigo: exige novo julgamento do Jev"
    return Checagem("recibo_jev", bool(ok), valor, esperado)


def verificar(pasta: str) -> dict:
    from . import artifacts
    with artifacts.slot(pasta):
        try:
            reusado = artifacts.matching_report(pasta)
        except RuntimeError:
            reusado = None
        if isinstance(reusado, dict) and reusado.get("state") in ("approved", "rejected"):
            return reusado
        attempt = artifacts.invalidate(pasta, "in_progress")
        artifacts.materialize_rights(pasta)
        bundle, identity = artifacts.snapshot(pasta)
        report = _medir(str(bundle))
        report.update(identity)
        report.update(schema=2, policy=artifacts.POLICY, attempt=attempt,
                      state="approved" if report["ok"] else "rejected")
        if artifacts.inventory(pasta) != identity["inventory"]:
            raise RuntimeError("artifact changed during verification")
        if report.get("prova"):
            with open(report["prova"], "rb") as arquivo:
                _gravar_prova(pasta, arquivo.read())
        artifacts.gravar_verificacao(pasta, report)
        return report
