#!/usr/bin/env python3
"""Mede o quanto um short vertical "parece slideshow" (exploratorio, offline).

Uso:

    .venv/bin/python scripts/medir_render.py <video.mp4> [<video2.mp4> ...]

Imprime no stdout um JSON (lista, um objeto por video). Tudo sai da midia via
ffmpeg/ffprobe: nao le TSX nem manifesto, nao usa rede nem API paga e nao grava
arquivo nenhum.

Metricas:
- duracao_s.
- Congelado: filtro `freezedetect` (n=0.003, d=0.5).
- Movimento: quadros a 4 fps em cinza 135x240; media da diferenca absoluta
  entre quadros consecutivos.
- Cortes: filtro `scdet` (threshold 10). Deteccoes vizinhas (<= 0.2 s) contam
  como o mesmo corte.
- Card: amostra 1 quadro a cada 2 s, ignora os 15% de cima (titulo) e os 25% de
  baixo (legenda), binariza por contraste local (top-hat claro: imagem menos
  blur gaussiano),
  acha o maior componente conexo e mede a retangularidade = area do componente
  (com buracos preenchidos) / area do retangulo minimo que o contem. Card =
  area entre 6% e 60% da area util e retangularidade alta; recorte de sujeito
  com contorno irregular (adesivo) tem retangularidade baixa. Ver `tem_card`.
- Ocupacao: fracao da area util cujo pixel difere da cor dominante da borda
  em mais de 30 (distancia = maior |dR|,|dG|,|dB|).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageFilter, ImageStat

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

FPS_MOVIMENTO = 4
MOV_LARGURA, MOV_ALTURA = 135, 240
FPS_CARD = 0.5  # 1 quadro a cada 2 s
CARD_LARGURA = 270
CARD_RECORTE_TOPO = 0.15  # ignora os 15% de cima (titulo)
CARD_RECORTE_BASE = 0.25  # ignora os 25% de baixo (legenda)
DISTANCIA_OCUPACAO = 30

# Limiares do detector de card, calibrados nos fixtures rotulados
# tests/fixtures/render_ref (28 quadros reais). Cada linha explica o limiar.
CARD_AREA_MIN = 0.06       # card menor que 6% da area util e ruido/texto miudo
CARD_AREA_MAX = 0.60       # card maior que 60% e a propria cena (nao ha "cena encolhida")
CARD_RETANG_MIN = 0.84     # retangulo cheio: area/ret_min acima disso ainda e retangulo
CARD_MOLDURA_RETANG_MIN = 0.78  # moldura fina pode ter falhas (titulo por cima) e baixar a razao
CARD_MOLDURA_ESPESSURA_MAX = 0.32  # componente/min_ret: acima disso e objeto solido (recorte)
CARD_LIMIARES = ((22, 9, 3), (30, 12, 3), (40, 15, 3), (16, 7, 3))  # (alto, baixo, fechamento) do top-hat
CARD_DILATACOES = (7, 11)  # fecha falhas da moldura antes de preencher buracos (px)
CARD_ANGULOS = range(-8, 9)  # tolera card levemente rotacionado (<= ~8 graus)
CARD_CONTRASTE_MIN = 10    # pixels realmente fortes que um candidato precisa ter

_NUM = r"-?[\d.]+(?:[eE][+-]?\d+)?"
_RE_START = re.compile(rf"freeze_start: ({_NUM})")
_RE_DUR = re.compile(rf"freeze_duration: ({_NUM})")
_RE_END = re.compile(rf"freeze_end: ({_NUM})")
_RE_SCD_TIME = re.compile(rf"lavfi\.scd\.time: ({_NUM})")


def _exigir_ferramentas() -> None:
    if FFMPEG is None or FFPROBE is None:
        raise SystemExit("ffmpeg/ffprobe nao encontrados no PATH")


def _ffprobe(args: list[str]) -> str:
    saida = subprocess.run(
        [FFPROBE, "-v", "error", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return saida.stdout.strip()


def duracao_s(video: Path) -> float:
    return float(_ffprobe(["-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)]))


def dimensoes(video: Path) -> tuple[int, int]:
    bruto = _ffprobe([
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=p=0",
        str(video),
    ])
    largura, altura = (int(parte) for parte in bruto.split(",")[:2])
    return largura, altura


def _quadros(
    video: Path,
    filtro: str,
    largura: int,
    altura: int,
    pix_fmt: str = "rgb24",
):
    """Decodifica quadros do ffmpeg e devolve PIL.Image (RGB ou L)."""
    if pix_fmt == "gray":
        modo, canais = "L", 1
    elif pix_fmt == "rgb24":
        modo, canais = "RGB", 3
    else:
        raise ValueError(f"pix_fmt nao suportado: {pix_fmt}")
    cmd = [
        FFMPEG, "-v", "error", "-i", str(video), "-an", "-vf", filtro,
        "-f", "rawvideo", "-pix_fmt", pix_fmt, "-",
    ]
    processo = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    tamanho = largura * altura * canais
    assert processo.stdout is not None and processo.stderr is not None
    concluido = False
    try:
        while True:
            dados = processo.stdout.read(tamanho)
            if len(dados) < tamanho:
                break
            yield Image.frombytes(modo, (largura, altura), dados)
        concluido = True
    finally:
        processo.stdout.close()
        if not concluido and processo.poll() is None:
            processo.terminate()
        stderr = processo.stderr.read().decode("utf-8", errors="replace")
        processo.stderr.close()
        codigo = processo.wait()
        if concluido and codigo != 0:
            raise subprocess.CalledProcessError(codigo, cmd, stderr=stderr)


def congelados(video: Path, duracao: float | None = None) -> tuple[float, float]:
    """Retorna (maior congelamento, total congelado) em segundos."""
    processo = subprocess.run(
        [FFMPEG, "-hide_banner", "-nostats", "-i", str(video),
         "-vf", "freezedetect=n=0.003:d=0.5", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    inicios: list[float] = []
    duracoes: list[float] = []
    for linha in processo.stderr.splitlines():
        if achado := _RE_START.search(linha):
            inicios.append(float(achado.group(1)))
        elif achado := _RE_DUR.search(linha):
            duracoes.append(float(achado.group(1)))
            inicios = inicios[1:]  # consumiu o inicio correspondente
        elif achado := _RE_END.search(linha):
            # freeze_end sem freeze_duration fecha o intervalo por end - inicio
            if inicios:
                inicio = inicios.pop(0)
                duracoes.append(max(0.0, float(achado.group(1)) - inicio))
    # congelamento que chega ao fim do video nao emite freeze_end
    if inicios:
        duracao_total = duracao_s(video) if duracao is None else duracao
        duracoes.extend(max(0.0, duracao_total - inicio) for inicio in inicios)
    return (max(duracoes, default=0.0), sum(duracoes))


def _percentil(valores: list[float], fracao: float) -> float:
    ordenado = sorted(valores)
    indice = min(len(ordenado) - 1, max(0, int(round(fracao * (len(ordenado) - 1)))))
    return ordenado[indice]


def movimento(video: Path) -> tuple[float, float, float]:
    """(mediana, p10, fracao_quase_parado) das diferencas entre quadros."""
    filtro = f"fps={FPS_MOVIMENTO},scale={MOV_LARGURA}:{MOV_ALTURA}"
    diferencas: list[float] = []
    anterior: Image.Image | None = None
    for cinza in _quadros(video, filtro, MOV_LARGURA, MOV_ALTURA, pix_fmt="gray"):
        if anterior is not None:
            diferencas.append(ImageStat.Stat(ImageChops.difference(cinza, anterior)).mean[0])
        anterior = cinza
    if not diferencas:
        return (0.0, 0.0, 1.0)
    quase_parado = sum(1 for valor in diferencas if valor < 1.0) / len(diferencas)
    return (_percentil(diferencas, 0.5), _percentil(diferencas, 0.1), quase_parado)


def cortes(video: Path, duracao: float) -> tuple[int, float, float]:
    """(total de cortes, cortes por minuto, maior intervalo sem corte)."""
    processo = subprocess.run(
        [FFMPEG, "-hide_banner", "-nostats", "-i", str(video),
         "-vf", "scdet=threshold=10", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    tempos = [float(m.group(1)) for m in _RE_SCD_TIME.finditer(processo.stderr)]
    # deteccoes em quadros vizinhos sao o mesmo corte
    unicos: list[float] = []
    for tempo in tempos:
        if not unicos or tempo - unicos[-1] > 0.2:
            unicos.append(tempo)
    pontos = [0.0, *unicos, duracao]
    maior_intervalo = max((b - a for a, b in pairwise(pontos)), default=duracao)
    por_min = len(unicos) / (duracao / 60.0) if duracao > 0 else 0.0
    return (len(unicos), por_min, maior_intervalo)


def _componentes(mascara: bytes, largura: int, altura: int, minimo: int) -> list[list[int]]:
    """Componentes 4-conexos de `mascara` (255 = pixel), só os com >= `minimo` pixels."""
    total = largura * altura
    visto = bytearray(total)
    componentes: list[list[int]] = []
    pos = mascara.find(255)
    while pos != -1:
        if not visto[pos]:
            pilha = [pos]
            visto[pos] = 1
            pixels: list[int] = []
            pop = pilha.pop
            push = pilha.append
            add = pixels.append
            while pilha:
                p = pop()
                add(p)
                x = p % largura
                if x > 0 and mascara[p - 1] and not visto[p - 1]:
                    visto[p - 1] = 1
                    push(p - 1)
                if x < largura - 1 and mascara[p + 1] and not visto[p + 1]:
                    visto[p + 1] = 1
                    push(p + 1)
                acima = p - largura
                if acima >= 0 and mascara[acima] and not visto[acima]:
                    visto[acima] = 1
                    push(acima)
                abaixo = p + largura
                if abaixo < total and mascara[abaixo] and not visto[abaixo]:
                    visto[abaixo] = 1
                    push(abaixo)
            if len(pixels) >= minimo:
                componentes.append(pixels)
        pos = mascara.find(255, pos + 1)
    return componentes


def _preencher_buracos(mascara: bytes, largura: int, altura: int) -> bytes:
    """Fecha os buracos internos de `mascara` (regiões vazias que não tocam a borda)."""
    total = largura * altura
    cheia = bytearray(b"\xff") * total
    pilha: list[int] = []
    push = pilha.append
    # semeia apenas pixels vazios na borda; tudo o que nao for alcancado vira 255
    for x in range(largura):
        if not mascara[x]:
            cheia[x] = 0
            push(x)
        base = (altura - 1) * largura + x
        if not mascara[base] and cheia[base]:
            cheia[base] = 0
            push(base)
    for y in range(1, altura - 1):
        esq = y * largura
        if not mascara[esq]:
            cheia[esq] = 0
            push(esq)
        dir_ = esq + largura - 1
        if not mascara[dir_] and cheia[dir_]:
            cheia[dir_] = 0
            push(dir_)
    pop = pilha.pop
    while pilha:
        p = pop()
        x = p % largura
        if x > 0 and not mascara[p - 1] and cheia[p - 1]:
            cheia[p - 1] = 0
            push(p - 1)
        if x < largura - 1 and not mascara[p + 1] and cheia[p + 1]:
            cheia[p + 1] = 0
            push(p + 1)
        acima = p - largura
        if acima >= 0 and not mascara[acima] and cheia[acima]:
            cheia[acima] = 0
            push(acima)
        abaixo = p + largura
        if abaixo < total and not mascara[abaixo] and cheia[abaixo]:
            cheia[abaixo] = 0
            push(abaixo)
    return bytes(cheia)


def _area_retangulo_minimo(mascara: Image.Image) -> int:
    """Menor area de retangulo (rotacionado) que contem a mascara."""
    areas = []
    for angulo in CARD_ANGULOS:
        girada = mascara.rotate(angulo, resample=Image.Resampling.NEAREST, expand=True, fillcolor=0)
        caixa = girada.getbbox()
        if caixa:
            areas.append((caixa[2] - caixa[0]) * (caixa[3] - caixa[1]))
    return min(areas) if areas else 0


def _mascara_local(comp: list[int], largura: int, caixa: tuple[int, int, int, int]) -> bytes:
    """Mascara do componente recortada em `caixa` (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = caixa
    largura_local = x1 - x0
    local = bytearray(largura_local * (y1 - y0))
    for p in comp:
        x, y = p % largura, p // largura
        local[(y - y0) * largura_local + (x - x0)] = 255
    return bytes(local)


def _avaliar_componente(
    comp: list[int],
    largura: int,
    total: int,
    parar_no_primeiro: bool = False,
) -> float:
    """Area fracionaria de card se o componente for card, senao 0.0."""
    xs = [p % largura for p in comp]
    ys = [p // largura for p in comp]
    margem = 2 * max(CARD_DILATACOES)
    x0, y0 = max(0, min(xs) - margem), max(0, min(ys) - margem)
    x1, y1 = max(xs) + margem + 1, max(ys) + margem + 1
    local = Image.frombytes("L", (x1 - x0, y1 - y0), _mascara_local(comp, largura, (x0, y0, x1, y1)))
    area_bruta = _area_retangulo_minimo(local)
    espessura = len(comp) / area_bruta if area_bruta else 1.0
    melhor = 0.0
    for dilatacao in CARD_DILATACOES:
        cheia = _preencher_buracos(local.filter(ImageFilter.MaxFilter(dilatacao)).tobytes(),
                                   *local.size)
        fechada = Image.frombytes("L", local.size, cheia).filter(ImageFilter.MinFilter(dilatacao))
        pixels = fechada.histogram()[255]
        area = pixels / total
        if not CARD_AREA_MIN <= area <= CARD_AREA_MAX:
            continue
        retangulo = _area_retangulo_minimo(fechada)
        if not retangulo:
            continue
        retang = pixels / retangulo
        moldura = retang >= CARD_MOLDURA_RETANG_MIN and espessura <= CARD_MOLDURA_ESPESSURA_MAX
        if (retang >= CARD_RETANG_MIN or moldura) and area > melhor:
            if parar_no_primeiro:
                return area
            melhor = area
    return melhor


def _area_card(util: Image.Image, parar_no_primeiro: bool = False) -> float:
    """Fracao da area util ocupada por um card, ou 0.0 se nao houver."""
    largura, altura = util.size
    total = largura * altura
    cinza = util.convert("L")
    base_topo = ImageChops.subtract(cinza, cinza.filter(ImageFilter.GaussianBlur(6)))
    minimo_px = max(40, int(total * 0.002))
    melhor_area = 0.0
    for alto, baixo, fechamento in CARD_LIMIARES:
        topo = base_topo
        if fechamento > 1:
            topo = topo.filter(ImageFilter.MaxFilter(fechamento)).filter(ImageFilter.MinFilter(fechamento))
        valores = topo.tobytes()
        mascara = topo.point(lambda v, lim=baixo: 255 if v >= lim else 0).tobytes()
        candidatos = _componentes(mascara, largura, altura, minimo_px)
        candidatos.sort(key=len, reverse=True)
        for comp in candidatos[:3]:
            if sum(1 for p in comp if valores[p] >= alto) < CARD_CONTRASTE_MIN:
                continue
            area = _avaliar_componente(comp, largura, total, parar_no_primeiro=parar_no_primeiro)
            if area > 0 and parar_no_primeiro:
                return area
            if area > melhor_area:
                melhor_area = area
    return melhor_area


def _recorte_util(img: Image.Image) -> Image.Image:
    """Recorta a area util (sem titulo em cima e sem legenda embaixo)."""
    largura, altura = img.size
    topo = int(altura * CARD_RECORTE_TOPO)
    base = altura - int(altura * CARD_RECORTE_BASE)
    return img.crop((0, topo, largura, base))


def _normalizar(img: Image.Image) -> Image.Image:
    """Leva o quadro para a largura de calibracao (270 px), mantendo a proporcao."""
    if img.size[0] == CARD_LARGURA:
        return img
    altura = max(2, round(img.size[1] * CARD_LARGURA / img.size[0]))
    return img.resize((CARD_LARGURA, altura), Image.Resampling.BILINEAR)


def tem_card(img: Image.Image) -> bool:
    """True se o quadro tem um card (cena encolhida em moldura retangular).

    Funcao pura sobre um quadro PIL: nao depende do video. A area do card (fracao
    da area util) sai em `_area_card`.
    """
    return _area_card(_recorte_util(_normalizar(img)), parar_no_primeiro=True) > 0


def _cor_borda(rgb: Image.Image) -> tuple[int, int, int]:
    largura, altura = rgb.size
    faixa = max(1, int(altura * 0.03))
    borda = Image.new("RGB", (largura, faixa * 2))
    borda.paste(rgb.crop((0, 0, largura, faixa)), (0, 0))
    borda.paste(rgb.crop((0, altura - faixa, largura, altura)), (0, faixa))
    return tuple(int(v) for v in ImageStat.Stat(borda).median)


def _ocupacao(rgb: Image.Image, cor: tuple[int, int, int]) -> float:
    fundo = Image.new("RGB", rgb.size, cor)
    dif = ImageChops.difference(rgb, fundo)
    r, g, b = dif.split()
    distancia = ImageChops.lighter(ImageChops.lighter(r, g), b)
    histograma = distancia.histogram()
    distantes = sum(histograma[DISTANCIA_OCUPACAO + 1:])
    total = rgb.size[0] * rgb.size[1]
    return distantes / total if total else 0.0


def card_e_ocupacao(video: Path) -> tuple[float, float, float]:
    """(fracao_quadros_com_card, area_card_mediana, ocupacao_mediana)."""
    largura, altura = dimensoes(video)
    altura_card = max(2, round(altura * CARD_LARGURA / largura))
    filtro = f"fps={FPS_CARD},scale={CARD_LARGURA}:{altura_card},format=rgb24"
    areas: list[float] = []
    ocupacoes: list[float] = []
    total_quadros = 0
    for quadro in _quadros(video, filtro, CARD_LARGURA, altura_card):
        total_quadros += 1
        util = _recorte_util(quadro)
        areas.append(_area_card(util))
        ocupacoes.append(_ocupacao(util, _cor_borda(util)))
    if not total_quadros:
        return (0.0, 0.0, 0.0)
    com_card = [area for area in areas if area > 0]
    return (
        len(com_card) / total_quadros,
        median(com_card) if com_card else 0.0,
        median(ocupacoes),
    )


def medir(video: Path) -> dict:
    _exigir_ferramentas()
    duracao = duracao_s(video)
    congelado_max, congelado_total = congelados(video, duracao)
    mov_mediana, mov_p10, quase_parado = movimento(video)
    total_cortes, por_min, maior_intervalo = cortes(video, duracao)
    fracao_card, area_card, ocupacao = card_e_ocupacao(video)
    return {
        "video": str(video),
        "duracao_s": round(duracao, 3),
        "congelado_max_s": round(congelado_max, 3),
        "congelado_total_s": round(congelado_total, 3),
        "congelado_fracao": round(min(1.0, congelado_total / duracao), 4) if duracao else 0.0,
        "movimento_mediana": round(mov_mediana, 3),
        "movimento_p10": round(mov_p10, 3),
        "fracao_quase_parado": round(quase_parado, 4),
        "cortes_total": total_cortes,
        "cortes_por_min": round(por_min, 3),
        "maior_intervalo_sem_corte_s": round(maior_intervalo, 3),
        "fracao_quadros_com_card": round(fracao_card, 4),
        "area_card_mediana": round(area_card, 4),
        "ocupacao_mediana": round(ocupacao, 4),
    }


def main(argv: list[str]) -> int:
    if not argv:
        print("uso: medir_render.py <video.mp4> [...]", file=sys.stderr)
        return 2
    _exigir_ferramentas()
    resultados = []
    for bruto in argv:
        caminho = Path(bruto)
        if not caminho.is_file():
            print(f"arquivo nao encontrado: {caminho}", file=sys.stderr)
            return 2
        resultados.append(medir(caminho))
    print(json.dumps(resultados, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
