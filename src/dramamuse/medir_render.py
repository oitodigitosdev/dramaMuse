#!/usr/bin/env python3
"""Mede o quanto um short vertical "parece slideshow" (exploratorio, offline).

Uso:

    .venv/bin/python scripts/medir_render.py <video.mp4> [<video2.mp4> ...]

`scripts/medir_render.py` e um wrapper fino desta funcao. Imprime no stdout um
JSON (lista, um objeto por video). Tudo sai da midia via ffmpeg/ffprobe: nao le
TSX nem manifesto, nao usa rede nem API paga e nao grava arquivo nenhum.

Metricas:
- duracao_s.
- Congelado: filtro `freezedetect` (n=0.003, d=0.5).
- Movimento: quadros a 4 fps em cinza 135x240; media da diferenca absoluta
  entre quadros consecutivos.
- Cortes: filtro `scdet` (threshold 10). Deteccoes vizinhas (<= 0.2 s) contam
  como o mesmo corte. Se houver `cortes_montagem.json` na pasta do video com
  `sha256_short` igual ao do MP4, os cortes vem desse registro (o scdet so
  confirma, a threshold 8, porque o 10 do fallback nao ve o reenquadro; ver
  `cortes_da_montagem`).
- Card: amostra 1 quadro a cada 3 s, ignora os 15% de cima (titulo) e os 25% de
  baixo (legenda), binariza por contraste local (top-hat claro: imagem menos
  blur gaussiano),
  acha o maior componente conexo e mede a retangularidade = area do componente
  (com buracos preenchidos) / area do retangulo minimo que o contem. Card =
  area entre 6% e 60% da area util e retangularidade alta; recorte de sujeito
  com contorno irregular (adesivo) tem retangularidade baixa. Ver `tem_card`.
- Ocupacao: fracao da area util cujo pixel difere da cor dominante da borda
  em mais de 30 (distancia = maior |dR|,|dG|,|dB|).
- Estagnacao e picos: quadros a 4 fps na faixa central y 22%-73% (ignora titulo
  e legenda). `estagnacao_max_s` e a maior sequencia de pares consecutivos com
  diferenca media absoluta < 0.8. `fracao_segundos_com_pico` e a fracao dos
  segundos inteiros com ao menos um par acima de 4.0.
- Fundo repetido: assinatura de cor das bordas laterais (8% da largura de cada
  lado, histograma RGB 4x4x4) a 1 quadro/s; maior fracao da duracao em que a
  assinatura fica a distancia L1 normalizada < 0.25 de uma mesma assinatura.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import select
import shutil
import subprocess
import sys
import threading
from itertools import pairwise
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageFilter, ImageStat

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

# Teto de tempo por processo ffmpeg/ffprobe. Midia corrompida pode travar sem
# emitir quadros; o timeout garante falha explicita em vez de bloqueio eterno.
TIMEOUT_S = 900.0
# stderr de video corrompido pode crescer sem limite: guarda so a cauda, sem
# segurar o stderr inteiro em RAM (o stdout continua lido quadro a quadro).
MAX_STDERR_BYTES = 64 * 1024

FPS_MOVIMENTO = 4
MOV_LARGURA, MOV_ALTURA = 135, 240
FPS_CARD = 1 / 3  # 1 quadro a cada 3 s (custo do verificar)
CARD_LARGURA = 270
CARD_RECORTE_TOPO = 0.15  # ignora os 15% de cima (titulo)
CARD_RECORTE_BASE = 0.25  # ignora os 25% de baixo (legenda)
DISTANCIA_OCUPACAO = 30

# Faixa central das metricas de pulsacao: ignora titulo (topo) e legenda (base).
FAIXA_CENTRAL = (0.22, 0.73)
ESTAGNACAO_LIMIAR = 0.8  # diferenca media abaixo disso = par parado
PICO_LIMIAR = 4.0        # diferenca media acima disso = par com pico
# Bordas laterais para a assinatura de fundo.
BORDA_FRACAO = 0.08
FUNDO_BINS = 4           # 4x4x4 = 64 bins por canal
FUNDO_LIMIAR_L1 = 0.25   # distancia L1 normalizada (0..1) abaixo disso = parecido

# Rodada 12: o registro de montagem (`cortes_montagem.json`, escrito pelo
# renderer deterministico ao lado do short.mp4) conta os cortes; o scdet fica
# so como confirmacao. Um corte registrado conta como confirmado quando o
# detector acha uma deteccao ate CONFIRMACAO_RAIO_S dele. Menos de
# CONFIRMACAO_MIN_FRACAO dos registrados confirmados = registro suspeito.
CORTES_MONTAGEM = "cortes_montagem.json"
CONFIRMACAO_RAIO_S = 0.25
CONFIRMACAO_MIN_FRACAO = 0.25
# A confirmacao roda o scdet mais sensivel que o fallback: o threshold 10 e
# cego justamente aos cortes que o registro existe para contar (reenquadro da
# mesma figura, inicio de batida com a mesma luz). O threshold 10 continua no
# fallback (video sem registro), sem mudar o comportamento antigo.
CONFIRMACAO_SCDET_THRESHOLD = 8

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


def _ffmpeg_bin() -> str:
    if FFMPEG is None:
        raise FileNotFoundError("ffmpeg nao encontrado no PATH")
    return FFMPEG


def _ffprobe_bin() -> str:
    if FFPROBE is None:
        raise FileNotFoundError("ffprobe nao encontrado no PATH")
    return FFPROBE


def _exigir_ferramentas() -> tuple[str, str]:
    return _ffmpeg_bin(), _ffprobe_bin()


def _ffprobe(args: list[str]) -> str:
    saida = subprocess.run(
        [_ffprobe_bin(), "-v", "error", *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_S,
    )
    return saida.stdout.strip()


def _validar_dimensoes(dimensoes_video: tuple[int, int]) -> tuple[int, int]:
    largura, altura = dimensoes_video
    if largura <= 0 or altura <= 0:
        raise ValueError(f"dimensoes invalidas: {largura}x{altura}")
    return int(largura), int(altura)


def _drenar_stderr(stream, destino: bytearray) -> None:
    """Consome stderr em paralelo para o pipe nao encher e travar o ffmpeg.

    Guarda apenas a cauda limitada em `MAX_STDERR_BYTES`; o restante e descartado.
    """
    try:
        while True:
            bloco = stream.read(8192)
            if not bloco:
                return
            destino.extend(bloco)
            excesso = len(destino) - MAX_STDERR_BYTES
            if excesso > 0:
                del destino[:excesso]
    except (OSError, ValueError):
        return


def _ler_bloco(stream, tamanho: int, timeout: float, cmd: list[str]) -> bytes:
    """Le ate `tamanho` bytes esperando no maximo `timeout` por progresso.

    A espera reinicia a cada bloco recebido: o tempo que o consumidor gasta
    entre yields nao conta para o timeout, so a falta de dados do subprocesso
    estoura. Le no maximo um quadro por vez em memoria, sem thread por quadro.
    """
    fd = stream.fileno()
    dados = bytearray()
    while len(dados) < tamanho:
        prontos, _, _ = select.select([fd], [], [], timeout)
        if not prontos:
            raise subprocess.TimeoutExpired(cmd, timeout)
        bloco = os.read(fd, tamanho - len(dados))
        if not bloco:
            break
        dados.extend(bloco)
    return bytes(dados)


def _recolher_processo(processo: subprocess.Popen, espera: float = 5.0) -> None:
    """Finaliza e recolhe (wait) o subprocesso, sem deixar zumbi nem pipe aberto."""
    if processo.poll() is None:
        try:
            processo.terminate()
            processo.wait(timeout=espera)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        processo.wait(timeout=espera)
    except subprocess.TimeoutExpired:
        try:
            processo.kill()
        except OSError:
            pass
        try:
            processo.wait(timeout=espera)
        except subprocess.TimeoutExpired:
            pass
    except OSError:
        pass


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
    if largura <= 0 or altura <= 0:
        raise ValueError(f"dimensoes invalidas: {largura}x{altura}")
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
        _ffmpeg_bin(), "-v", "error", "-i", str(video), "-an", "-vf", filtro,
        "-f", "rawvideo", "-pix_fmt", pix_fmt, "-",
    ]
    processo = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    tamanho = largura * altura * canais
    assert processo.stdout is not None and processo.stderr is not None

    stderr_bytes = bytearray()
    drenagem = threading.Thread(
        target=_drenar_stderr,
        args=(processo.stderr, stderr_bytes),
        daemon=True,
    )
    drenagem.start()

    concluido = False
    try:
        while True:
            dados = _ler_bloco(processo.stdout, tamanho, TIMEOUT_S, cmd)
            if len(dados) < tamanho:
                concluido = True
                break
            yield Image.frombytes(modo, (largura, altura), dados)
    finally:
        try:
            processo.stdout.close()
        except OSError:
            pass
        if concluido:
            try:
                codigo = processo.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                _recolher_processo(processo)
                codigo = processo.returncode
        else:
            _recolher_processo(processo)
            codigo = processo.returncode
        drenagem.join(timeout=5.0)
        try:
            processo.stderr.close()
        except OSError:
            pass
        stderr = bytes(stderr_bytes).decode("utf-8", errors="replace")
        # nao mascara a excecao que ja esta saindo (timeout, GeneratorExit etc.)
        if concluido and codigo != 0:
            raise subprocess.CalledProcessError(codigo, cmd, stderr=stderr)


def congelados(video: Path, duracao: float | None = None) -> tuple[float, float]:
    """Retorna (maior congelamento, total congelado) em segundos."""
    processo = subprocess.run(
        [_ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(video),
         "-vf", "freezedetect=n=0.003:d=0.5", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_S,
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


def _tempos_scdet(video: Path, threshold: int = 10) -> list[float]:
    """Tempos de corte do scdet, vizinhos <= 0.2 s no mesmo corte.

    `threshold` e o mesmo do filtro (`scdet=threshold=N`); o fallback usa 10 e
    a confirmacao do registro usa `CONFIRMACAO_SCDET_THRESHOLD`.
    """
    processo = subprocess.run(
        [_ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(video),
         "-vf", f"scdet=threshold={threshold}", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_S,
    )
    tempos = [float(m.group(1)) for m in _RE_SCD_TIME.finditer(processo.stderr)]
    # deteccoes em quadros vizinhos sao o mesmo corte
    unicos: list[float] = []
    for tempo in tempos:
        if not unicos or tempo - unicos[-1] > 0.2:
            unicos.append(tempo)
    return unicos


def _resumo_cortes(tempos: list[float], duracao: float) -> tuple[float, float]:
    """(cortes por minuto, maior intervalo sem corte), contando as bordas.

    Os intervalos vao do inicio ao primeiro corte e do ultimo corte ao fim: um
    video sem corte nenhum tem o video inteiro como maior intervalo.
    """
    pontos = [0.0, *sorted(tempos), duracao]
    maior_intervalo = max((b - a for a, b in pairwise(pontos)), default=duracao)
    por_min = len(tempos) / (duracao / 60.0) if duracao > 0 else 0.0
    return (por_min, maior_intervalo)


def cortes(video: Path, duracao: float) -> tuple[int, float, float]:
    """(total de cortes, cortes por minuto, maior intervalo sem corte)."""
    unicos = _tempos_scdet(video)
    por_min, maior_intervalo = _resumo_cortes(unicos, duracao)
    return (len(unicos), por_min, maior_intervalo)


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _duracao_para_filtrar(
    video: Path, registro: dict, duracao: float | None,
) -> float | None:
    """Duracao que corta o registro: a passada, a do proprio registro ou o ffprobe."""
    if duracao is not None:
        return float(duracao)
    guardada = registro.get("duracao_s")
    if (
        isinstance(guardada, (int, float)) and not isinstance(guardada, bool)
        and math.isfinite(float(guardada)) and float(guardada) > 0
    ):
        return float(guardada)
    try:
        medida = float(duracao_s(Path(video)))
    except Exception:  # noqa: BLE001 - sem ffprobe, cai no filtro so por 0 < t
        return None
    return medida if math.isfinite(medida) and medida > 0 else None


def _duracao_do_registro(video: Path) -> float | None:
    """`duracao_s` guardada no `cortes_montagem.json`, so se o sha bater.

    Usada quando o ffprobe do video falha no inicio das metricas do portao: a
    montagem ainda pode filtrar/medir os cortes pela duracao que ela mesma
    registrou. Registro de outro render (sha diferente) nao vale.
    """
    arquivo = Path(video).parent / CORTES_MONTAGEM
    try:
        with open(arquivo, encoding="utf-8") as f:
            registro = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(registro, dict):
        return None
    sha = registro.get("sha256_short")
    if not isinstance(sha, str) or not sha:
        return None
    try:
        if _sha256(Path(video)) != sha:
            return None
    except OSError:
        return None
    guardada = registro.get("duracao_s")
    if (
        isinstance(guardada, (int, float)) and not isinstance(guardada, bool)
        and math.isfinite(float(guardada)) and float(guardada) > 0
    ):
        return float(guardada)
    return None


def cortes_da_montagem(
    video: Path, duracao: float | None = None,
) -> list[float] | None:
    """Tempos de corte registrados pela montagem, se o registro confere com o video.

    Le `cortes_montagem.json` da pasta do video. Devolve None (e o chamador cai
    no scdet) quando o arquivo nao existe, esta malformado, o `sha256_short`
    nao bate com o video verificado (render refeito, fallback ffmpeg ou capa
    que reescreveu o MP4) ou nao ha duracao validavel para filtrar os tempos.
    Devolve `[]` quando o registro e valido e nao tem corte nenhum: zero corte
    e um resultado legitimo da montagem, nao um registro invalido. Tempos fora
    de `0 < t < duracao` sao sempre descartados; sem `duracao`, usa a
    `duracao_s` do registro e, por fim, o ffprobe do video.
    """
    arquivo = Path(video).parent / CORTES_MONTAGEM
    try:
        with open(arquivo, encoding="utf-8") as f:
            registro = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(registro, dict):
        return None
    sha = registro.get("sha256_short")
    if not isinstance(sha, str) or not sha:
        return None
    try:
        if _sha256(Path(video)) != sha:
            return None
    except OSError:
        return None
    cortes = registro.get("cortes")
    if not isinstance(cortes, list):
        return None
    tempos_validos: list[float] = []
    for item in cortes:
        try:
            tempo = float(item["tempo_s"]) if isinstance(item, dict) else float("nan")
        except (KeyError, TypeError, ValueError):
            return None
        if not math.isfinite(tempo):
            return None
        tempos_validos.append(tempo)
    limite = _duracao_para_filtrar(Path(video), registro, duracao)
    if limite is None:
        # Sem duracao (nem passada, nem `duracao_s`, nem ffprobe) nao da para
        # validar os tempos: registro invalido, o chamador cai no detector.
        return None
    tempos: list[float] = []
    for tempo in tempos_validos:
        if tempo <= 0:
            continue  # fora de 0 < t
        if tempo >= limite:
            continue  # fora de t < duracao
        tempos.append(tempo)
    return sorted(set(tempos))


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
    r, g, b = ImageStat.Stat(borda).median
    return (int(r), int(g), int(b))


def _ocupacao(rgb: Image.Image, cor: tuple[int, int, int]) -> float:
    fundo = Image.new("RGB", rgb.size, cor)
    dif = ImageChops.difference(rgb, fundo)
    r, g, b = dif.split()
    distancia = ImageChops.lighter(ImageChops.lighter(r, g), b)
    histograma = distancia.histogram()
    distantes = sum(histograma[DISTANCIA_OCUPACAO + 1:])
    total = rgb.size[0] * rgb.size[1]
    return distantes / total if total else 0.0


def card_e_ocupacao(
    video: Path,
    dimensoes_hint: tuple[int, int] | None = None,
) -> tuple[float, float, float]:
    """(fracao_quadros_com_card, area_card_mediana, ocupacao_mediana)."""
    if dimensoes_hint is None:
        largura, altura = dimensoes(video)
    else:
        largura, altura = _validar_dimensoes(dimensoes_hint)
    if largura <= 0 or altura <= 0:
        raise ValueError(f"dimensoes invalidas: {largura}x{altura}")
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


def _diferencas_faixa_central(video: Path) -> list[float]:
    """Diferencas medias absolutas entre pares consecutivos na faixa central, a 4 fps."""
    filtro = f"fps={FPS_MOVIMENTO},scale={MOV_LARGURA}:{MOV_ALTURA}"
    y0 = int(MOV_ALTURA * FAIXA_CENTRAL[0])
    y1 = int(MOV_ALTURA * FAIXA_CENTRAL[1])
    diferencas: list[float] = []
    anterior: Image.Image | None = None
    for cinza in _quadros(video, filtro, MOV_LARGURA, MOV_ALTURA, pix_fmt="gray"):
        faixa = cinza.crop((0, y0, MOV_LARGURA, y1))
        if anterior is not None:
            diferencas.append(ImageStat.Stat(ImageChops.difference(faixa, anterior)).mean[0])
        anterior = faixa
    return diferencas


def _calcular_estagnacao_e_picos(diferencas: list[float]) -> tuple[float, float]:
    if not diferencas:
        return (0.0, 0.0)
    maior = atual = 0
    for valor in diferencas:
        if valor < ESTAGNACAO_LIMIAR:
            atual += 1
            maior = max(maior, atual)
        else:
            atual = 0
    segundos: dict[int, bool] = {}
    for indice, valor in enumerate(diferencas):
        segundo = indice // FPS_MOVIMENTO
        segundos[segundo] = segundos.get(segundo, False) or valor > PICO_LIMIAR
    com_pico = sum(1 for tem in segundos.values() if tem)
    return (maior / FPS_MOVIMENTO, com_pico / len(segundos))


def estagnacao_e_picos(video: Path) -> tuple[float, float]:
    """(estagnacao_max_s, fracao_segundos_com_pico) na faixa central a 4 fps.

    estagnacao_max_s: maior sequencia continua de pares consecutivos com
    diferenca media absoluta < ESTAGNACAO_LIMIAR, em segundos (pares a 4 fps).
    fracao_segundos_com_pico: fracao dos segundos inteiros do video com ao menos
    um par acima de PICO_LIMIAR.
    """
    return _calcular_estagnacao_e_picos(_diferencas_faixa_central(video))


def _card_ocupacao_estagnacao_picos(
    video: Path,
    dimensoes_video: tuple[int, int] | None = None,
) -> tuple[float, float, float, float, float]:
    """Combina o decode de `card_e_ocupacao` e `estagnacao_e_picos` em uma passada."""
    largura, altura = (
        dimensoes(video) if dimensoes_video is None else _validar_dimensoes(dimensoes_video)
    )
    altura_card = max(2, round(altura * CARD_LARGURA / largura))
    filtro = f"fps={FPS_MOVIMENTO},scale={CARD_LARGURA}:{altura_card},format=rgb24"
    passo_card = max(1, round(FPS_MOVIMENTO / FPS_CARD))
    y0 = int(MOV_ALTURA * FAIXA_CENTRAL[0])
    y1 = int(MOV_ALTURA * FAIXA_CENTRAL[1])

    areas: list[float] = []
    ocupacoes: list[float] = []
    total_card = 0
    diferencas: list[float] = []
    anterior: Image.Image | None = None

    fase_card = passo_card // 2
    for idx, quadro in enumerate(_quadros(video, filtro, CARD_LARGURA, altura_card)):
        if idx % passo_card == fase_card:
            total_card += 1
            util = _recorte_util(quadro)
            areas.append(_area_card(util))
            ocupacoes.append(_ocupacao(util, _cor_borda(util)))
        cinza = quadro.convert("L").resize((MOV_LARGURA, MOV_ALTURA), Image.Resampling.BILINEAR)
        faixa = cinza.crop((0, y0, MOV_LARGURA, y1))
        if anterior is not None:
            diferencas.append(ImageStat.Stat(ImageChops.difference(faixa, anterior)).mean[0])
        anterior = faixa

    if total_card:
        com_card = [area for area in areas if area > 0]
        fracao_card = len(com_card) / total_card
        area_card = median(com_card) if com_card else 0.0
        ocupacao = median(ocupacoes)
    else:
        fracao_card, area_card, ocupacao = 0.0, 0.0, 0.0
    estagnacao, fracao_pico = _calcular_estagnacao_e_picos(diferencas)
    return (fracao_card, area_card, ocupacao, estagnacao, fracao_pico)


def _assinatura_das_bordas(rgb: Image.Image) -> list[float]:
    """Histograma RGB grosso (FUNDO_BINS^3 bins) das duas faixas laterais, normalizado."""
    largura, altura = rgb.size
    faixa = max(1, int(largura * BORDA_FRACAO))
    histograma = [0] * (FUNDO_BINS ** 3)
    total = 0
    for recorte in (rgb.crop((0, 0, faixa, altura)),
                    rgb.crop((largura - faixa, 0, largura, altura))):
        pixels = recorte.tobytes()
        for i in range(0, len(pixels), 3):
            r = pixels[i] * FUNDO_BINS // 256
            g = pixels[i + 1] * FUNDO_BINS // 256
            b = pixels[i + 2] * FUNDO_BINS // 256
            histograma[(r * FUNDO_BINS + g) * FUNDO_BINS + b] += 1
            total += 1
    return [valor / total for valor in histograma] if total else [0.0] * len(histograma)


def _distancia_l1(a: list[float], b: list[float]) -> float:
    """Metade da L1 entre histogramas normalizados (distancia total de variacao, 0..1)."""
    return sum(abs(x - y) for x, y in zip(a, b, strict=False)) / 2


def fundo_repetido(
    video: Path,
    dimensoes_hint: tuple[int, int] | None = None,
) -> float:
    """Maior fracao da duracao com a mesma assinatura de cor das bordas laterais.

    Amostra a 1 quadro/s; a assinatura de cada amostra e comparada com todas as
    outras e a referencia que mais repete (distancia L1 normalizada < 0.25) da a
    fracao. 1.0 = o fundo nao muda o video todo.
    """
    if dimensoes_hint is None:
        largura, altura = dimensoes(video)
    else:
        largura, altura = _validar_dimensoes(dimensoes_hint)
    if largura <= 0 or altura <= 0:
        raise ValueError(f"dimensoes invalidas: {largura}x{altura}")
    largura_amostra = MOV_LARGURA
    altura_amostra = max(2, round(altura * largura_amostra / largura))
    filtro = f"fps=1,scale={largura_amostra}:{altura_amostra},format=rgb24"
    assinaturas = [
        _assinatura_das_bordas(quadro)
        for quadro in _quadros(video, filtro, largura_amostra, altura_amostra)
    ]
    if not assinaturas:
        return 0.0
    melhor = 0
    for referencia in assinaturas:
        parecidos = sum(1 for outra in assinaturas
                        if _distancia_l1(referencia, outra) < FUNDO_LIMIAR_L1)
        melhor = max(melhor, parecidos)
    return melhor / len(assinaturas)


def _confirmar_cortes(
    registrados: list[float], detector: list[float],
    raio: float = CONFIRMACAO_RAIO_S,
) -> int:
    """Quantos cortes registrados o detector confirma (1 deteccao = 1 corte).

    Emparelhamento maximo 1-para-1 dentro de `raio`. As duas listas vao
    ordenadas e um par viavel nunca "atrapalha" outro mais adiante, entao a
    varredura de dois ponteiros que casa o par viavel mais cedo e otima em
    intervalos. O guloso antigo pelo vizinho mais proximo podia gastar um corte
    que outra deteccao so ela alcancava e confirmar menos do que o possivel.
    """
    cortes = sorted(registrados)
    deteccoes = sorted(detector)
    confirmados = 0
    i = j = 0
    while i < len(cortes) and j < len(deteccoes):
        tempo = deteccoes[j]
        corte = cortes[i]
        if tempo < corte - raio:
            # Deteccao cedo demais: nenhum corte atual ou seguinte alcanca.
            j += 1
        elif tempo > corte + raio:
            # Corte sem deteccao possivel: passa para o proximo corte.
            i += 1
        else:
            confirmados += 1
            i += 1
            j += 1
    return confirmados


def metricas_do_portao(
    video: Path,
    duracao_s_hint: float | None = None,
    dimensoes_hint: tuple[int, int] | None = None,
) -> dict:
    """Mede so o que o portao do renderer Remotion usa (custo menor que `medir`).

    `cortes_fonte` diz de onde vieram os cortes ("montagem" ou "detector") e,
    na montagem, `cortes_confirmados`/`cortes_registrados` trazem a confirmacao
    pelo scdet (rodada 12).
    """
    _exigir_ferramentas()
    if duracao_s_hint is not None:
        duracao: float | None = float(duracao_s_hint)
    else:
        try:
            duracao = float(duracao_s(video))
        except (subprocess.CalledProcessError, OSError, ValueError):
            # ffprobe falhou no inicio: a montagem ainda usa a duracao que o
            # proprio registro guardou, desde que o sha do video confira.
            duracao = _duracao_do_registro(Path(video))
    registro = cortes_da_montagem(video, duracao)
    if registro is None:
        # Registro invalido (sem arquivo, sha diferente, malformado ou sem
        # duracao validavel): comportamento antigo, scdet=10.
        detector = _tempos_scdet(video)
        fonte = "detector"
        tempos = detector
        registrados = confirmados = len(detector)
    else:
        # O registro conta os cortes; o scdet so confirma que ele corresponde
        # ao video. Threshold mais sensivel porque o 10 e cego ao reenquadro.
        detector = _tempos_scdet(video, CONFIRMACAO_SCDET_THRESHOLD)
        fonte = "montagem"
        tempos = registro
        registrados = len(registro)
        confirmados = _confirmar_cortes(registro, detector)
    if duracao is None:
        # Nem ffprobe nem registro deram duracao: o detector rodou, mas sem
        # duracao nao ha intervalo honesto para reportar. O verificador trata
        # como "nao medido" em vez de inventar numero.
        raise ValueError("duracao do video indisponivel (ffprobe e registro)")
    por_min, maior_intervalo = _resumo_cortes(tempos, duracao)
    fracao_card, _, ocupacao, estagnacao, fracao_pico = _card_ocupacao_estagnacao_picos(
        video, dimensoes_video=dimensoes_hint,
    )
    return {
        "duracao_s": round(duracao, 3),
        "cortes_por_min": round(por_min, 3),
        "maior_intervalo_sem_corte_s": round(maior_intervalo, 3),
        "cortes_fonte": fonte,
        "cortes_registrados": registrados,
        "cortes_confirmados": confirmados,
        "fracao_quadros_com_card": round(fracao_card, 4),
        "ocupacao_mediana": round(ocupacao, 4),
        "estagnacao_max_s": round(estagnacao, 3),
        "fracao_segundos_com_pico": round(fracao_pico, 4),
    }


def medir(video: Path) -> dict:
    _exigir_ferramentas()
    duracao = duracao_s(video)
    dimensoes_video = dimensoes(video)
    congelado_max, congelado_total = congelados(video, duracao)
    mov_mediana, mov_p10, quase_parado = movimento(video)
    total_cortes, por_min, maior_intervalo = cortes(video, duracao)
    fracao_card, area_card, ocupacao = card_e_ocupacao(video, dimensoes_hint=dimensoes_video)
    estagnacao, fracao_pico = estagnacao_e_picos(video)
    fundo = fundo_repetido(video, dimensoes_hint=dimensoes_video)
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
        "estagnacao_max_s": round(estagnacao, 3),
        "fracao_segundos_com_pico": round(fracao_pico, 4),
        "fundo_repetido_fracao": round(fundo, 4),
    }


def main(argv: list[str]) -> int:
    if not argv:
        print("uso: medir_render.py <video.mp4> [...]", file=sys.stderr)
        return 2
    try:
        _exigir_ferramentas()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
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
