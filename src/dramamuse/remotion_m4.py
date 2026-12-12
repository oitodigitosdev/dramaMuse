"""Renderer motion-graphics em camadas (Remotion + MiniMax-M4).

Orquestra o episodio em um workspace de runtime isolado (fora do checkout),
reaproveitando o Design System de terror em `remotion_kit/` e as fontes oficiais
do canal. Se o ambiente nao tiver `MINIMAX_API_KEY`, Node/Remotion ou falhar em
qualquer etapa, o chamador (`pipeline.py`) faz fallback automatico para o
`render.py` classico em ffmpeg.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, TypeGuard

import requests
from PIL import Image, ImageFilter

from .remotion_executor import rodar_comando
from .utils import executar_http, redigir, sem_bearer, verificar_http

FPS = 30
WIDTH = 1080
HEIGHT = 1920
# Zonas fixas do palco (espelham HorrorKit.tsx): margem de seguranca de 64 px,
# cabecalho 250..360, legenda a partir de ~1570. Nenhum elemento atravessa.
MARGEM_SEGURA = 64
FAIXA_CABECALHO_TOPO = 250
FAIXA_CABECALHO_BASE = 360
FAIXA_PALCO_TOPO = FAIXA_CABECALHO_BASE + MARGEM_SEGURA  # 424
FAIXA_PALCO_BASE = 1570 - MARGEM_SEGURA  # 1506
MARGEM_X_RECORTE = 24
MAX_SOBREPOSICAO = 0.08
# Rodada 6: enquanto o cabecalho (titulo de ato ou carimbo) esta visivel, a
# caixa visivel do recorte nao invade a faixa do titulo. O recorte desce/reduz
# no maximo o necessario e mantem 24 px de folga abaixo da faixa (regra 1/2).
FOLGA_TITULO_RECORTE = 24
TITULO_ENTRADA_QUADROS = 6
TITULO_SAIDA_QUADROS = 6
# Regra 9: recorte principal entre 55% e 70% da altura do palco; na dupla o
# segundo plano tem 62% da altura do primeiro. Regra 11: zoom 1.00 -> 1.04.
FRACAO_HERO_MIN = 0.55
FRACAO_HERO_MAX = 0.98
FRACAO_HERO_PADRAO = 0.80
FRACAO_APOIO = 0.58
# Rodada 5: o principal nunca fica pequeno no palco, mesmo marcado `apoio`.
FRACAO_PRINCIPAL_MIN = 0.78
# Recorte sozinho no palco: o desenho ocupa o palco inteiro (55% do quadro).
FRACAO_SOLO_MIN = 0.98
# Com cartao/grafico na batida o heroi cede espaco (regra 12): sem isso o
# cartao de papel nunca caberia e a regra 5 seria desrespeitada.
FRACAO_COM_CARTAO = 0.72
FRACAO_SEGUNDO_PLANO = 0.62
CAMERA_ZOOM_MAX = 1.04
PARALAXE_FUNDO = 1.02
# Regra 15: escorridos finos da metade de baixo (largura <= 6 px).
ABERTURA_ESCORRIDO_PX = 6
TITULO_HOLD_FRAMES = 45
TITULO_GANCHO_HOLD_FRAMES = 75
FLASH_MAX_OPACIDADE = 0.6
FLASH_FRAMES = 3
RENDERER_PADRAO = "remotion_m4"
RENDERERS_VALIDOS = ("remotion_m4", "ffmpeg")
REMOTION_MODO_PADRAO = "deterministico"
REMOTION_MODOS_VALIDOS = ("deterministico", "llm")
RECORTES_PROVEDOR_PADRAO = "runware"
RECORTES_PROVEDORES_VALIDOS = ("runware", "minimax")
KIT_DIR = Path(__file__).resolve().parent / "remotion_kit"
FONTES_DIR = Path(__file__).resolve().parent / "fontes"

_M4_URL_PADRAO = "https://api.minimax.io/v1/chat/completions"
_M4_MODEL_PADRAO = "MiniMax-M4"
_PRECO_M4_IN_M = 0.80
_PRECO_M4_OUT_M = 3.10

# Xilogravura sombria (identidade Legends in Ink): sujeito isolado em branco puro.
RECORTE_STYLE = (
    "dark woodcut print, linocut engraving, high contrast stark black ink and bone off-white "
    "with subtle deep blood-crimson accent, grim folklore horror bookplate etching, "
    "centered single isolated subject with generous empty margins, completely solid pure white "
    "#FFFFFF background, no scenery, no frame, no border, no ground shadow, no text, no letters, no watermark"
)
FUNDO_SUFIXO = (
    "dark woodcut print, linocut engraving, high contrast stark black ink and deep charcoal "
    "with subtle deep blood-crimson accent, atmospheric vertical folklore horror scene, "
    "dark moody vignette, no text, no letters, no border, no watermark"
)
AMEACA_SUFIXO_NEGATIVO = (
    "not cute, not anime, not a doll, no porcelain skin, no big round eyes, no childlike face"
)
SFX_VALIDOS = ("boom", "knock", "whoosh", "ring")
PALETAS_VALIDAS = ("noir", "paper", "crimson")
ESCALAS_VALIDAS = ("hero", "apoio")
ENTRADAS_VALIDAS = ("slam", "slide", "drift", "zoom")
POSES_VALIDAS = ("espreitando", "revelacao", "ataque", "close_rosto", "de_costas")
POSES_OBRIGATORIAS = ("revelacao", "close_rosto")
COMPOSICOES_VALIDAS = ("solo_close", "lado_a_lado", "entrada_lateral", "objeto_frente", "trio")
GRAFICOS_VALIDOS = ("relogio", "contagem", "linha_do_tempo", "mapa", "diagrama")
BATIDA_MIN_FRAMES = 15
BATIDA_MAX_FRAMES = 120
MAX_APOIO = 2
# Rodada 11: o close do FUNDO em tela cheia saiu (ampliado virava textura
# abstrata que nao contava historia). O corte agora e sempre sobre a FIGURA:
# punch (close do proprio recorte ancorado no rosto/topo do bbox do alfa),
# lado e espelho. Nada de flash nem escurecimento.
INTERVALO_MAX_SEM_CORTE_S = 3.6
MARGEM_CORTE_BATIDA = 4
ESPACAMENTO_MIN_CORTE_S = 2.2
# Tipos de corte em ciclo, alternados para nao repetir o mesmo reenquadro duas
# vezes seguidas. `punch` corta o proprio PNG (alphaBox fechado no rosto) e
# troca a area da figura por um close grande; `lado` desloca o heroi; `espelho`
# inverte e desloca para o lado oposto. Todos mudam area suficiente para o
# `scdet=10` do `--verificar` contar.
TIPOS_CORTE = ("punch", "lado", "espelho")
# Espelho + deslocamento grande: centro vai para o lado oposto do quadro; a
# caixa continua fechada nas zonas. A altura pode crescer, nunca diminuir.
ESPELHO_ESCALA = 1.2
# Cartao: duracao maxima por cartao e espacamento minimo entre cartoes. Sem
# isso o 07-noite ficava 29% do video com cartao (limiar do portao: 20%).
CARD_DURACAO_MAX_FRAMES = 20
CARD_ESPACAMENTO_MIN_S = 12.0
# Variantes de reenquadramento; todas sao corte seco. `recuo` saiu (encolher o
# heroi viola a regra 9) e o close do fundo saiu na rodada 11. `punch` e o
# close do rosto; lado/espelho deslocam o heroi.
REENQUADRAMENTOS = ("punch", "lado", "espelho")
# Marca no TSX deterministico: `regerar_cortes_montagem` so aceita refazer o
# registro de um episodio que a montagem deterministica escreveu.
MARCA_TSX_DETERMINISTICO = "// dramamuse: montagem deterministica"
_ESCALA_REENQUADRO = {"lado": 1.5}
_DESLOCAMENTO_Y_REENQUADRO = {"lado": 0.04}
_DESLOCAMENTO_X_LADO = 220.0
# Punch (rodada 11): close do proprio recorte heroi, ancorado no topo do bbox
# do alfa (rosto) e com o recorte permitido sair pela borda lateral. A caixa
# visivel (fracao do bbox do alfa) pega cabeca e tronco; a escala fica em
# ~1,45-1,7x a caixa do heroi para o `scdet=10` enxergar o corte. A faixa da
# legenda e o cabecalho continuam intocaveis (nunca verticalmente).
_PUNCH_FAIXA = (0.0, 0.0, 1.0, 0.62)
_PUNCH_ESCALA = 1.6
# Rodada 8 (A): a caixa reenquadrada passa pelo MESMO clamp do layout normal.
# Margem de 24 px nas laterais (exceto o punch, declarado sangria lateral, que
# nunca corta a faixa da legenda nem o cabecalho) e nunca entra na faixa da
# legenda (base em FAIXA_PALCO_BASE) nem sobe para a faixa do cabecalho.
TOPO_MAXIMO_REENQUADRO = FAIXA_CABECALHO_TOPO
BASE_MAXIMA_REENQUADRO = FAIXA_PALCO_BASE
# Fundo (bbox do alfa) da caixa reenquadrada nao pode ficar sob cartao, grafico
# ou carimbo. Tolerancia de 1 px para arredondamento.
FOLGA_COLISAO_REFORCO = 1.0
# Rodada 7 (B): nenhum recorte de apoio entra menor que 22% do palco.
FRACAO_MINIMA_APOIO = 0.22
ALTURA_MINIMA_APOIO = FRACAO_MINIMA_APOIO * (FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO)
# Rodada 7 (C): fundo branco preso sob o sujeito (entre as pernas/sombra) que o
# flood-fill nao alcanca por estar cercado pelo desenho.
FRACAO_MINIMA_BURACO_FUNDO = 0.006
LARGURA_MINIMA_BURACO_FUNDO = 0.08
ALTURA_MINIMA_BURACO_FUNDO = 0.72
EXEMPLO_PILOTO = KIT_DIR / "exemplo_piloto.json"
# Medicao real (piloto): plano visual de 85 s gastou 22900 tokens de saida e 232 s.
_PLANO_MAX_TOKENS = 32000
_PLANO_TIMEOUT_S = 600
_ID_ASSET = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


def renderer_ativo() -> str:
    """Renderer configurado via DRAMAMUSE_RENDERER (padrao: remotion_m4)."""
    bruto = os.getenv("DRAMAMUSE_RENDERER", RENDERER_PADRAO).strip().lower()
    return bruto if bruto in RENDERERS_VALIDOS else RENDERER_PADRAO


def remotion_modo_ativo() -> str:
    """Modo de geracao do Episode.tsx via DRAMAMUSE_REMOTION_MODO (padrao: deterministico).

    Rodada 6: o caminho de producao passa a ser o deterministico ("o modelo
    dirige, o kit executa"): o modelo so escreve o plano_visual e o kit decide
    posicao, tamanho e animacao. O modo `llm` (modelo escrevendo o TSX) so roda
    com DRAMAMUSE_REMOTION_MODO=llm explicito.
    """
    bruto = os.getenv("DRAMAMUSE_REMOTION_MODO", "").strip().lower()
    if not bruto:
        return REMOTION_MODO_PADRAO
    if bruto not in REMOTION_MODOS_VALIDOS:
        raise ValueError(
            f"DRAMAMUSE_REMOTION_MODO invalido: {bruto!r}; "
            f"use um de {REMOTION_MODOS_VALIDOS}"
        )
    return bruto


def recortes_provedor_ativo() -> str:
    """Provedor dos recortes/fundos via DRAMAMUSE_RECORTES_PROVEDOR (padrao: runware)."""
    bruto = os.getenv("DRAMAMUSE_RECORTES_PROVEDOR", "").strip().lower()
    if not bruto:
        return RECORTES_PROVEDOR_PADRAO
    if bruto not in RECORTES_PROVEDORES_VALIDOS:
        raise ValueError(
            f"DRAMAMUSE_RECORTES_PROVEDOR invalido: {bruto!r}; "
            f"use um de {RECORTES_PROVEDORES_VALIDOS}"
        )
    return bruto


def disponivel() -> tuple[bool, str]:
    """Verifica pre-requisitos minimos de runtime sem fazer chamadas de rede."""
    chave = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    if not chave:
        return False, "MINIMAX_API_KEY ausente"
    if not shutil.which("node"):
        return False, "node ausente no PATH"
    if not shutil.which("npx"):
        return False, "npx ausente no PATH"
    if not (KIT_DIR / "package.json").is_file():
        return False, f"remotion_kit ausente em {KIT_DIR}"
    return True, ""


def _revisao_ligada() -> bool:
    """Revisao visual multimodal do M4 ligada por padrao; `DRAMAMUSE_M4_REVISAO=0` desliga."""
    return os.getenv("DRAMAMUSE_M4_REVISAO", "1").strip().lower() not in {
        "0", "false", "nao", "off", "",
    }


def _sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _copiar(origem: str | Path, destino: str | Path) -> None:
    """Copia para o workspace; o destino chega pronto para o lint de donos.

    As copias de `capa.jpg` e `narracao.mp3` vivem so no cache de runtime, nao
    sao os artefatos do episodio; um wrapper evita que o lint estatico de
    `artifacts.DONOS` confunda a copia com uma gravacao do episodio.
    """
    shutil.copy2(origem, destino)


@contextmanager
def _trava(work_dir: Path) -> Iterator[None]:
    """Lock exclusivo do workspace: dois processos nunca pisam nos mesmos assets."""
    import fcntl

    work_dir.mkdir(parents=True, exist_ok=True)
    with open(work_dir / ".lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("workspace Remotion ocupado") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _duracao_media(caminho: str) -> float:
    proc = rodar_comando(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", caminho,
        ],
        timeout=30, o_que="medir duração para o Remotion",
    )
    return float(proc.stdout.strip())


# Legendas: o SRT chega dividido por tempo, cortando a frase no meio ("A village
# on stilts between the" | "rice fields."). Cues contiguas sao reagrupadas para
# terminar em pontuacao de frase/oração e as longas sao partidas na pontuacao.
MAX_CUE_PALAVRAS = 8
MAX_CUE_CARACTERES = 42
# Junta um pouco alem do limite so quando a emenda evita um fragmento orfao
# (cue anterior terminando em palavra funcional, ou proxima cue com 1-2 palavras).
MAX_CUE_CARACTERES_MOLE = 48
MAX_GAP_CONTIGUO_S = 0.05  # subs.py deixa ~10 ms entre cues contiguas
PONTUACAO_FIM = (".", "!", "?", ",", ";", ":", "—")
# Pontuacao que fecha a frase: um grupo de legenda nunca atravessa estes sinais.
PONTUACAO_FRASE = (".", "!", "?")
_FIM_DE_FRASE = re.compile(r"[.!?]")
_PALAVRAS_LIGACAO = frozenset({
    "the", "a", "an", "of", "for", "in", "on", "to", "and", "or", "but", "with",
    "at", "by", "from", "that", "is", "was", "were", "her", "his", "its", "their",
})


def _termina_em_pontuacao(texto: str) -> bool:
    return texto.rstrip().endswith(PONTUACAO_FIM)


def _ultima_palavra(texto: str) -> str:
    partes = texto.strip().split()
    return partes[-1].lower() if partes else ""


def _juntar_cues_partidas(cues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Junta cues contiguas cuja emenda fica curta e termina a ideia mais adiante."""
    saida: list[dict[str, Any]] = []
    for cue in cues:
        if saida:
            anterior = saida[-1]
            gap = cue["startSec"] - anterior["endSec"]
            contigua = -MAX_GAP_CONTIGUO_S <= gap <= MAX_GAP_CONTIGUO_S
            junto = f"{anterior['text']} {cue['text']}".strip()
            palavras = len(junto.split())
            cabe = palavras <= MAX_CUE_PALAVRAS and (
                len(junto) <= MAX_CUE_CARACTERES
                or (
                    len(junto) <= MAX_CUE_CARACTERES_MOLE
                    and (
                        _ultima_palavra(anterior["text"]) in _PALAVRAS_LIGACAO
                        or len(cue["text"].split()) <= 2
                    )
                )
            )
            # Regra 7: nunca emenda duas frases ("Fog on the water Then you").
            # Vence a fronteira de frase quando: (a) o texto junto tem um
            # . ! ? interno; ou (b) a proxima cue comeca em maiuscula e a
            # anterior nao termina numa palavra de ligacao (a frase nova comeca
            # ali, mesmo que o SRT tenha omitido o ponto).
            atravessa_frase = bool(_FIM_DE_FRASE.search(junto[:-1]))
            proxima = cue["text"].strip()
            comeca_frase = (
                bool(proxima)
                and proxima[0].isupper()
                and _ultima_palavra(anterior["text"]) not in _PALAVRAS_LIGACAO
            )
            if (
                contigua
                and not atravessa_frase
                and not comeca_frase
                and not _termina_em_pontuacao(anterior["text"])
                and cabe
            ):
                anterior["text"] = junto
                anterior["endSec"] = max(anterior["endSec"], cue["endSec"])
                anterior["endFrame"] = max(anterior["endFrame"], cue["endFrame"])
                continue
        saida.append(dict(cue))
    return saida


def _dividir_cue_longa(cue: dict[str, Any], fps: int) -> list[dict[str, Any]]:
    """Parte a cue na pontuacao interna, com tempo proporcional aos caracteres."""
    partes = [
        parte for parte in re.split(r"(?<=[.!?;:,—])\s+", cue["text"]) if parte
    ]
    if len(partes) <= 1:
        return [cue]
    grupos: list[str] = []
    atual: list[str] = []
    for parte in partes:
        anterior_fecha_frase = bool(atual) and _FIM_DE_FRASE.search(atual[-1])
        candidato = " ".join([*atual, parte])
        if atual and (
            anterior_fecha_frase
            or len(candidato.split()) > MAX_CUE_PALAVRAS
            or len(candidato) > MAX_CUE_CARACTERES
        ):
            grupos.append(" ".join(atual))
            atual = [parte]
        else:
            atual.append(parte)
    if atual:
        grupos.append(" ".join(atual))
    if len(grupos) <= 1:
        return [cue]

    inicio, fim = cue["startFrame"], cue["endFrame"]
    total = fim - inicio
    if total < len(grupos):
        return [cue]
    total_caracteres = sum(len(grupo) for grupo in grupos) or 1
    saida: list[dict[str, Any]] = []
    cursor = inicio
    acumulado = 0
    for indice, grupo in enumerate(grupos):
        acumulado += len(grupo)
        if indice == len(grupos) - 1:
            fim_grupo = fim
        else:
            restantes = len(grupos) - 1 - indice
            fim_grupo = inicio + int(round(total * acumulado / total_caracteres))
            fim_grupo = max(cursor + 1, min(fim_grupo, fim - restantes))
        saida.append({
            **cue,
            "text": grupo,
            "startFrame": cursor,
            "endFrame": fim_grupo,
            "startSec": round(cursor / fps, 3),
            "endSec": round(fim_grupo / fps, 3),
        })
        cursor = fim_grupo
    return saida


def _texto_do_roteiro(roteiro: dict[str, Any] | None) -> str:
    """Concatena as falas do roteiro (com pontuacao) para restaurar o SRT."""
    if not isinstance(roteiro, dict):
        return ""
    falas = [
        str(cena.get("fala") or "").strip()
        for cena in (roteiro.get("cenas") or [])
        if isinstance(cena, dict)
    ]
    return " ".join(fala for fala in falas if fala)


def _restaurar_pontuacao(
    cues: list[dict[str, Any]], texto_referencia: str | None,
) -> list[dict[str, Any]]:
    """Devolve ao SRT a pontuacao das falas quando a contagem de palavras bate.

    O TTS entrega as cues sem . ! ? ("Fog on the water Then you"), o que
    impede a regra 7 de enxergar a fronteira de frase. A narracao do roteiro
    tem exatamente as mesmas palavras; quando as contagens coincidem, cada
    palavra do SRT herda a pontuacao da palavra correspondente. Sem
    coincidencia exata nada e alterado.
    """
    if not texto_referencia:
        return cues
    tokens_ref = texto_referencia.split()
    total_srt = sum(len(cue["text"].split()) for cue in cues)
    if not total_srt or total_srt != len(tokens_ref):
        return cues
    idx = 0
    saida: list[dict[str, Any]] = []
    for cue in cues:
        palavras: list[str] = []
        for palavra in cue["text"].split():
            referencia = tokens_ref[idx]
            idx += 1
            limpa = palavra.rstrip(".,!?;:—")
            pontuacao = referencia[len(referencia.rstrip(".,!?;:—")):]
            palavras.append((limpa or palavra) + pontuacao)
        saida.append({**cue, "text": " ".join(palavras)})
    return saida


def _separar_cues_por_frase(
    cues: list[dict[str, Any]], fps: int,
) -> list[dict[str, Any]]:
    """Garante a regra 7: nenhum grupo de legenda atravessa . ! ?.

    Depois de juntar/dividir, uma cue que ainda tenha uma fronteira de frase
    interna e partida ali, com o tempo distribuido pelos caracteres. A palavra
    acende no tempo do provedor porque o inicio de cada parte herda o frame
    proporcional; a folga de 1 quadro do verificador segue respeitada.
    """
    saida: list[dict[str, Any]] = []
    for cue in cues:
        partes = [
            parte
            for parte in re.split(r"(?<=[.!?])\s+", cue["text"]) if parte
        ]
        if len(partes) <= 1:
            saida.append(cue)
            continue
        inicio, fim = cue["startFrame"], cue["endFrame"]
        total = fim - inicio
        if total < len(partes):
            saida.append(cue)
            continue
        total_caracteres = sum(len(parte) for parte in partes) or 1
        cursor = inicio
        acumulado = 0
        for indice, parte in enumerate(partes):
            acumulado += len(parte)
            if indice == len(partes) - 1:
                fim_parte = fim
            else:
                restantes = len(partes) - 1 - indice
                fim_parte = inicio + int(round(total * acumulado / total_caracteres))
                fim_parte = max(cursor + 1, min(fim_parte, fim - restantes))
            saida.append({
                **cue,
                "text": parte,
                "startFrame": cursor,
                "endFrame": fim_parte,
                "startSec": round(cursor / fps, 3),
                "endSec": round(fim_parte / fps, 3),
            })
            cursor = fim_parte
    return saida


def _segundos_do_ass(ts: str) -> float:
    h, m, s = ts.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _segmentos_karaoke(texto_ass: str) -> list[tuple[float, float, str]]:
    """Fatia o texto ASS em (inicio_cs, fim_cs, texto) pelos tags \\k.

    O karaoke do provedor conta centesimos de segundo por palavra (e pelos
    espacos entre elas). Tags sem texto (o \\N entre dois \\k) tambem avancam o
    relogio, senao a palavra seguinte anda para tras.
    """
    partes = re.split(r"(\{[^}]*\})", texto_ass)
    segmentos: list[tuple[float, float, str]] = []
    cursor_cs = 0.0
    pendente: float | None = None

    def _somar_pendente() -> None:
        nonlocal cursor_cs, pendente
        if pendente is not None:
            cursor_cs += pendente
            pendente = None

    for parte in partes:
        if parte.startswith("{") and parte.endswith("}"):
            for achado in re.finditer(r"\\k(?:f|o)?(\d+)", parte):
                _somar_pendente()
                pendente = float(achado.group(1))
            continue
        visivel = parte.replace("\\N", " ").replace("\\n", " ")
        if not visivel:
            continue
        if visivel.strip():
            duracao = pendente or 0.0
            segmentos.append((cursor_cs, cursor_cs + duracao, visivel))
            cursor_cs += duracao
            pendente = None
        else:
            # Espaco entre palavras: consome o \\k do proprio espaco.
            _somar_pendente()
    _somar_pendente()
    return segmentos


def _palavras_do_ass(caminho: str | Path, fps: int = FPS) -> list[dict[str, Any]]:
    """Palavras da camada 0 do ASS com inicio/fim reais do karaoke."""
    palavras: list[dict[str, Any]] = []
    indice_linha = 0
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        if not linha.startswith("Dialogue:"):
            continue
        campos = linha.split(",", 4)
        if len(campos) < 5 or campos[0].strip() != "Dialogue: 0":
            continue
        indice_linha += 1
        inicio_s = _segundos_do_ass(campos[1])
        fim_s = _segundos_do_ass(campos[2])
        texto_ass = campos[4]
        for ini_cs, fim_cs, texto in _segmentos_karaoke(texto_ass):
            pedacos = texto.split()
            if not pedacos:
                continue
            total = max(1, len(texto))
            for pedaco in pedacos:
                pos = texto.find(pedaco)
                if pos < 0:
                    pos = 0
                ini_palavra = inicio_s + (ini_cs + (fim_cs - ini_cs) * pos / total) / 100
                fim_palavra = inicio_s + (
                    ini_cs + (fim_cs - ini_cs) * (pos + len(pedaco)) / total
                ) / 100
                palavras.append({
                    "text": pedaco,
                    "startSec": max(inicio_s, min(fim_s, ini_palavra)),
                    "endSec": max(inicio_s, min(fim_s, max(ini_palavra, fim_palavra))),
                    "startFrame": int(round(max(inicio_s, ini_palavra) * fps)),
                    "endFrame": int(round(max(inicio_s, min(fim_s, fim_palavra)) * fps)),
                    "linha": indice_linha,
                })
    return palavras


def _palavras_do_srt(srt_path: str) -> int:
    """Conta as palavras visiveis do SRT (sem indice nem tempo)."""
    if not os.path.isfile(srt_path):
        return 0
    texto = Path(srt_path).read_text(encoding="utf-8")
    total = 0
    for bloco in re.split(r"\n\s*\n", texto.strip()):
        linhas = [ln.strip() for ln in bloco.splitlines() if ln.strip()]
        if len(linhas) < 3:
            continue
        total += len(" ".join(linhas[2:]).split())
    return total


def converter_ass_para_cues(
    ass_path: str,
    *,
    fps: int = FPS,
    duracao_s: float | None = None,
    texto_referencia: str | None = None,
) -> list[dict[str, Any]]:
    """Cues com inicio/fim por palavra a partir do karaoke do ASS (camada 0)."""
    if not os.path.isfile(ass_path):
        return []
    palavras = _palavras_do_ass(ass_path, fps)
    if not palavras:
        return []

    # O texto do ASS vem sem pontuacao; o roteiro devolve . ! ? por palavra.
    tokens_ref = texto_referencia.split() if texto_referencia else []
    if tokens_ref and len(tokens_ref) == len(palavras):
        for palavra, referencia in zip(palavras, tokens_ref, strict=True):
            limpa = palavra["text"].rstrip(".,!?;:—")
            pontuacao = referencia[len(referencia.rstrip(".,!?;:—")):]
            palavra["text"] = (limpa or palavra["text"]) + pontuacao

    if duracao_s is not None:
        limite = int(round(duracao_s * fps))
        palavras = [p for p in palavras if p["startFrame"] <= limite]
    if not palavras:
        return []
    ultimo_frame = max(p["endFrame"] for p in palavras)
    if duracao_s is not None:
        ultimo_frame = min(ultimo_frame, int(round(duracao_s * fps)))

    # A palavra fica acesa ate a proxima comecar (os \k dos espacos viram
    # buracos de 1-2 quadros). Em pausa longa ou fim de frase, para no fim do
    # karaoke original.
    limite_gap = int(round(0.45 * fps))
    for indice, palavra in enumerate(palavras):
        if palavra["text"].rstrip().endswith((".", "!", "?")):
            continue
        if indice + 1 < len(palavras):
            proximo = palavras[indice + 1]["startFrame"]
            if palavra["startFrame"] <= proximo <= palavra["endFrame"] + limite_gap:
                palavra["endFrame"] = proximo
    palavras[-1]["endFrame"] = min(palavras[-1]["endFrame"], ultimo_frame)
    for indice, palavra in enumerate(palavras[:-1]):
        if palavra["endFrame"] > palavras[indice + 1]["startFrame"]:
            palavra["endFrame"] = palavras[indice + 1]["startFrame"]
    for palavra in palavras:
        if palavra["endFrame"] <= palavra["startFrame"]:
            palavra["endFrame"] = palavra["startFrame"] + 1

    # 1) blocos por linha Dialogue; 2) corte em . ! ?; 3) emenda blocos
    # vizinhos que nao terminam frase e ainda cabem na cue.
    blocos: list[list[dict[str, Any]]] = []
    linha_atual: int | None = None
    bloco: list[dict[str, Any]] = []
    for palavra in palavras:
        if linha_atual is not None and palavra["linha"] != linha_atual:
            if bloco:
                blocos.append(bloco)
            bloco = []
        linha_atual = palavra["linha"]
        bloco.append(palavra)
    if bloco:
        blocos.append(bloco)

    pedacos: list[list[dict[str, Any]]] = []
    for bloco in blocos:
        atual: list[dict[str, Any]] = []
        for palavra in bloco:
            atual.append(palavra)
            if palavra["text"].rstrip().endswith((".", "!", "?")):
                pedacos.append(atual)
                atual = []
        if atual:
            pedacos.append(atual)

    agrupados: list[list[dict[str, Any]]] = []
    for pedaco in pedacos:
        if agrupados:
            anterior = agrupados[-1]
            junto = [*anterior, *pedaco]
            texto_junto = " ".join(p["text"] for p in junto)
            fecha_frase = anterior[-1]["text"].rstrip().endswith((".", "!", "?"))
            if (
                not fecha_frase
                and len(junto) <= MAX_CUE_PALAVRAS
                and len(texto_junto) <= MAX_CUE_CARACTERES
            ):
                agrupados[-1] = junto
                continue
        agrupados.append(list(pedaco))

    cues: list[dict[str, Any]] = []
    for grupo in agrupados:
        cues.append({
            "startFrame": grupo[0]["startFrame"],
            "endFrame": grupo[-1]["endFrame"],
            "startSec": round(grupo[0]["startFrame"] / fps, 3),
            "endSec": round(grupo[-1]["endFrame"] / fps, 3),
            "text": " ".join(p["text"] for p in grupo),
            "words": [
                {
                    "text": p["text"],
                    "startFrame": p["startFrame"],
                    "endFrame": p["endFrame"],
                }
                for p in grupo
            ],
        })
    return cues


def converter_srt_para_cues(
    srt_path: str,
    duracao_s: float | None = None,
    fps: int = FPS,
    texto_referencia: str | None = None,
    ass_path: str | None = None,
) -> list[dict[str, Any]]:
    """Converte legendas.srt/legendas.ass em cues com frames exatos.

    Quando o ASS do provedor existe e as palavras batem com o SRT, os tempos
    por palavra vem do karaoke (\\k). Sem ASS (ou com contagem divergente), cai
    no caminho antigo: SRT com o destaque proporcional ao tamanho da palavra.
    """
    if ass_path and os.path.isfile(ass_path):
        total_ass = len(_palavras_do_ass(ass_path, fps))
        total_srt = _palavras_do_srt(srt_path)
        if total_ass > 0 and total_ass == total_srt:
            cues_ass = converter_ass_para_cues(
                ass_path,
                fps=fps,
                duracao_s=duracao_s,
                texto_referencia=texto_referencia,
            )
            if cues_ass:
                return cues_ass
    if not os.path.isfile(srt_path):
        return []

    def _seg(ts: str) -> float:
        h, m, s = ts.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    texto = Path(srt_path).read_text(encoding="utf-8")
    blocos = re.split(r"\n\s*\n", texto.strip())
    cues: list[dict[str, Any]] = []
    for bloco in blocos:
        linhas = [ln.strip() for ln in bloco.splitlines() if ln.strip()]
        if len(linhas) < 3:
            continue
        m = re.match(
            r"(\d\d:\d\d:\d\d,\d\d\d)\s*-->\s*(\d\d:\d\d:\d\d,\d\d\d)",
            linhas[1],
        )
        if not m:
            continue
        s0, s1 = _seg(m.group(1)), _seg(m.group(2))
        if duracao_s is not None and s0 >= duracao_s:
            break
        if duracao_s is not None:
            s1 = min(s1, duracao_s)
        if s1 <= s0:
            continue
        cues.append({
            "startSec": round(s0, 3),
            "endSec": round(s1, 3),
            "startFrame": int(round(s0 * fps)),
            "endFrame": int(round(s1 * fps)),
            "text": " ".join(linhas[2:]),
        })
    # Primeiro separa as frases que o SRT entregou coladas, depois reagrupa os
    # fragmentos contiguos (agora sem atravessar . ! ?) e por fim parte as
    # cues longas. A ultima passada e a trava final.
    cues = _restaurar_pontuacao(cues, texto_referencia)
    return _separar_cues_por_frase(
        [
            dividida
            for cue in _juntar_cues_partidas(_separar_cues_por_frase(cues, fps))
            for dividida in _dividir_cue_longa(cue, fps)
        ],
        fps,
    )


def borda_clara(origem: str | Path, limiar: float = 0.45) -> bool:
    """A borda da imagem e clara o bastante para o flood-fill do sticker?."""
    with Image.open(origem) as imagem:
        img = imagem.convert("RGBA")
        w, h = img.size
        pix = img.load()

        def _claro(x: int, y: int) -> bool:
            r, g, b, _ = pix[x, y]
            return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30

        borda_total = 2 * (w + h)
        claros = (
            sum(1 for x in range(w) if _claro(x, 0))
            + sum(1 for x in range(w) if _claro(x, h - 1))
            + sum(1 for y in range(h) if _claro(0, y))
            + sum(1 for y in range(h) if _claro(w - 1, y))
        )
    return claros >= borda_total * limiar


def _abertura_metade_inferior(
    mascara: Image.Image, largura_px: int = ABERTURA_ESCORRIDO_PX,
) -> Image.Image:
    """Regra 15: corta escorridos finos (largura <= 6 px, altura >= 15 px).

    Aplica uma abertura morfologica na direcao horizontal (erosao seguida de
    dilatacao com kernel do tamanho do escorrido) somente na metade de baixo da
    mascara. Estruturas verticais estreitas — os pingos que escorrem da barra
    do recorte — somem; o corpo do sujeito, mais largo que o kernel, volta
    intacto. As linhas de cima ficam como estavam.
    """
    largura, altura = mascara.size
    if largura <= 1 or altura <= 2:
        return mascara
    raio = max(1, largura_px // 2)
    dados = mascara.tobytes()
    inicio = altura // 2
    erodida = bytearray(dados)

    def _passar(
        origem: bytes | bytearray,
        destino: bytearray,
        manter_se_todos: bool,
    ) -> None:
        for y in range(inicio, altura):
            base = y * largura
            prefixo = [0] * (largura + 1)
            for x in range(largura):
                prefixo[x + 1] = prefixo[x] + (1 if origem[base + x] >= 128 else 0)
            for x in range(largura):
                lo = max(0, x - raio)
                hi = min(largura, x + raio + 1)
                total = prefixo[hi] - prefixo[lo]
                vidros = hi - lo
                cheio = total == vidros
                algum = total > 0
                if manter_se_todos:
                    destino[base + x] = 255 if cheio else 0
                else:
                    destino[base + x] = 255 if algum else 0

    _passar(dados, erodida, manter_se_todos=True)
    aberta = bytearray(dados)
    _passar(erodida, aberta, manter_se_todos=False)
    return Image.frombytes("L", (largura, altura), bytes(aberta))


def _remover_ilhas_alfa(
    mascara: Image.Image, fracao: float = 0.005, minimo: int = 200,
) -> Image.Image:
    """Regra 3: remove ilhas soltas de alfa (pingos/poeira) da mascara.

    A abertura da regra 15 pode desconectar fragmentos que estavam ligados por
    fios finos; sem esta passada eles virariam contornos flutuantes na borda de
    baixo. O componente principal e qualquer parte com pelo menos 0,5% da area
    dele ficam; o resto some.
    """
    largura, altura = mascara.size
    dados = bytearray(mascara.tobytes())
    visitado = bytearray(largura * altura)
    componentes: list[list[int]] = []
    for inicio in range(largura * altura):
        if dados[inicio] < 128 or visitado[inicio]:
            continue
        fila: collections.deque[int] = collections.deque([inicio])
        visitado[inicio] = 1
        comp: list[int] = []
        while fila:
            atual = fila.popleft()
            comp.append(atual)
            cx, cy = atual % largura, atual // largura
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < largura and 0 <= ny < altura:
                    vizinho = ny * largura + nx
                    if dados[vizinho] >= 128 and not visitado[vizinho]:
                        visitado[vizinho] = 1
                        fila.append(vizinho)
        componentes.append(comp)
    if len(componentes) <= 1:
        return mascara
    maior = max(len(c) for c in componentes)
    limiar = max(minimo, int(maior * fracao))
    for comp in componentes:
        if len(comp) < limiar:
            for indice in comp:
                dados[indice] = 0
    return Image.frombytes("L", (largura, altura), bytes(dados))


def _limpar_mascara_alfa(mascara: Image.Image) -> Image.Image:
    """Tratamento de alfa da regra 3: fecha furos, erode 1 px e suaviza a borda.

    O flood-fill so marca como fundo o branco alcancavel pela borda, entao
    brancos internos do sujeito ja ficam opacos (furos fechados). A erosao de
    1 px tira o halo claro que sobra da imagem gerada, a abertura da metade de
    baixo (regra 15) corta os escorridos finos e o blur de 1,2 px suaviza o
    serrilhado antes do contorno.
    """
    sem_halo = mascara.filter(ImageFilter.MinFilter(3))  # erosao 1 px
    limpa = _abertura_metade_inferior(sem_halo)
    # Segunda abertura com kernel maior: os restos de barra do recorte que
    # sobram acima de 6 px viram pingos de contorno na borda inferior.
    limpa = _abertura_metade_inferior(limpa, largura_px=16)
    # Mediana so na metade de baixo: arredonda os degraus largos da barra que
    # a abertura horizontal nao corta, para o contorno nao virar pontilhado.
    largura, altura = limpa.size
    topo = limpa.crop((0, 0, largura, altura // 2))
    baixo = limpa.crop((0, altura // 2, largura, altura))
    baixo = baixo.filter(ImageFilter.MedianFilter(size=11))
    limpa = Image.new("L", (largura, altura))
    limpa.paste(topo, (0, 0))
    limpa.paste(baixo, (0, altura // 2))
    limpa = _remover_ilhas_alfa(limpa)
    return limpa.filter(ImageFilter.GaussianBlur(radius=1.2))


def _remover_fundo_preso_sob_o_sujeito(
    bg: bytearray,
    claro: "collections.abc.Callable[[int, int], bool]",
    largura: int,
    altura: int,
) -> None:
    """Rodada 7 (C): tira o fundo claro preso entre as pernas/sombra.

    O flood-fill de `recortar_sticker` so marca o branco alcancavel pela borda.
    Quando o desenho fecha um bolsao de fundo com as pernas e a sombra do chao,
    esse branco fica opaco e aparece como uma mancha branca sob os pes. Aqui os
    buracos claros GRANDES que se abrem na parte de baixo do desenho voltam a
    ser fundo; detalhes claros pequenos da figura (olho, dente, brilho) e
    buracos do meio do corpo continuam opacos.
    """
    total = largura * altura
    visitado = bytearray(total)
    minimo = max(400, int(FRACAO_MINIMA_BURACO_FUNDO * total))
    for inicio in range(total):
        if bg[inicio] or visitado[inicio]:
            continue
        x0, y0 = inicio % largura, inicio // largura
        if not claro(x0, y0):
            visitado[inicio] = 1
            continue
        fila: collections.deque[int] = collections.deque([inicio])
        visitado[inicio] = 1
        comp: list[int] = []
        while fila:
            atual = fila.popleft()
            comp.append(atual)
            cx, cy = atual % largura, atual // largura
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < largura and 0 <= ny < altura:
                    vizinho = ny * largura + nx
                    if not bg[vizinho] and not visitado[vizinho] and claro(nx, ny):
                        visitado[vizinho] = 1
                        fila.append(vizinho)
        xs = [indice % largura for indice in comp]
        ys = [indice // largura for indice in comp]
        if len(comp) < minimo:
            continue
        if max(ys) < altura * ALTURA_MINIMA_BURACO_FUNDO:
            continue
        if (max(xs) - min(xs) + 1) < largura * LARGURA_MINIMA_BURACO_FUNDO:
            continue
        for indice in comp:
            bg[indice] = 1


def recortar_sticker(origem: str | Path, destino: str | Path, borda_px: int = 6) -> tuple[int, int]:
    """Recorta um sujeito em fundo branco e devolve sticker RGBA com contorno off-white.

    Mesmo `make_sticker` do piloto aprovado: flood-fill nas bordas (PIL puro,
    preservando brancos internos), limpeza de alfa (regra 3: ilhas fora, furos
    fechados, erosao de 1 px e borda suavizada) e contorno unico de 6 px em
    (246,242,233,255), com 8 px de folga. Nao existe mais o ramo de card
    emoldurado para cena cheia: imagem sem borda clara e recusada antes de
    chegar aqui.
    """
    img = Image.open(origem).convert("RGBA")
    w, h = img.size
    pix = img.load()

    def _claro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30

    bg = bytearray(w * h)
    q: collections.deque[tuple[int, int]] = collections.deque()
    for x in range(w):
        if _claro(x, 0):
            bg[x] = 1
            q.append((x, 0))
        if _claro(x, h - 1):
            bg[(h - 1) * w + x] = 1
            q.append((x, h - 1))
    for y in range(h):
        if _claro(0, y) and not bg[y * w]:
            bg[y * w] = 1
            q.append((0, y))
        if _claro(w - 1, y) and not bg[y * w + (w - 1)]:
            bg[y * w + (w - 1)] = 1
            q.append((w - 1, y))
    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not bg[idx] and _claro(nx, ny):
                    bg[idx] = 1
                    q.append((nx, ny))

    # Remove ilhas pequenas de poeira/respingo de tinta longe do sujeito principal
    # para nao virarem quadradinhos brancos flutuando apos o MaxFilter da borda.
    visited = bytearray(w * h)
    comps: list[list[int]] = []
    for i in range(w * h):
        if bg[i] == 0 and not visited[i]:
            comp: list[int] = []
            cq: collections.deque[int] = collections.deque([i])
            visited[i] = 1
            while cq:
                cur = cq.popleft()
                comp.append(cur)
                cx, cy = cur % w, cur // w
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * w + nx
                        if bg[nidx] == 0 and not visited[nidx]:
                            visited[nidx] = 1
                            cq.append(nidx)
            comps.append(comp)
    if len(comps) > 1:
        maior = max(len(c) for c in comps)
        # Limiar suave (2.5% da maior ilha, teto de 800 px) evita degrau brusco
        # em imagens medias e preserva partes secundarias legitimas do sujeito.
        limiar = min(800, max(1, int(maior * 0.025)))
        for comp in comps:
            if len(comp) < limiar:
                for idx in comp:
                    bg[idx] = 1

    _remover_fundo_preso_sob_o_sujeito(bg, _claro, w, h)
    fg_mask = Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in bg))
    fg_mask = _limpar_mascara_alfa(fg_mask)
    border_mask = fg_mask.filter(ImageFilter.MaxFilter(size=borda_px * 2 + 1))
    border_mask = border_mask.filter(ImageFilter.GaussianBlur(radius=0.8))

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    border_layer = Image.new("RGBA", (w, h), (246, 242, 233, 255))
    canvas.paste(border_layer, (0, 0), border_mask)
    fg_rgba = img.copy()
    fg_rgba.putalpha(fg_mask)
    canvas = Image.alpha_composite(canvas, fg_rgba)
    bbox = canvas.getbbox()
    if bbox:
        pad = 8
        canvas = canvas.crop((
            max(0, bbox[0] - pad),
            max(0, bbox[1] - pad),
            min(w, bbox[2] + pad),
            min(h, bbox[3] + pad),
        ))

    canvas.save(destino, "PNG")
    return canvas.size


def gerar_sfx_procedurais(sfx_dir: Path, duracao_s: float) -> None:
    """Gera banco curto de SFX procedurais de terror via ffmpeg (sem custo)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    dur_drone = max(5.0, duracao_s + 0.5)
    fade_out = max(0.5, dur_drone - 2.0)

    comandos = [
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=55:duration=1.2,afade=t=in:st=0:d=0.03,afade=t=out:st=0.25:d=0.95,volume=0.55",
            str(sfx_dir / "boom.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.08,lowpass=f=280,afade=t=out:st=0.02:d=0.06,volume=2.2",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.35",
            "-filter_complex", "[0:a][1:a][0:a][1:a][0:a]concat=n=5:v=0:a=1",
            str(sfx_dir / "knock.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "anoisesrc=color=pink:duration=0.45,bandpass=f=1200:w=800,afade=t=in:st=0:d=0.08,afade=t=out:st=0.18:d=0.27,volume=0.45",
            str(sfx_dir / "whoosh.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=3200:duration=2.2,afade=t=in:st=0:d=0.3,afade=t=out:st=1.4:d=0.8,volume=0.08",
            str(sfx_dir / "ring.mp3"),
        ],
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=65:duration={dur_drone:.2f},volume=0.10",
            "-f", "lavfi", "-i", f"sine=frequency=97.5:duration={dur_drone:.2f},volume=0.06",
            "-f", "lavfi", "-i", f"anoisesrc=color=brown:duration={dur_drone:.2f},lowpass=f=180,volume=0.07",
            "-filter_complex", f"[0:a][1:a][2:a]amix=inputs=3:duration=first,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.8",
            str(sfx_dir / "drone.mp3"),
        ],
    ]
    for cmd in comandos:
        rodar_comando(cmd, timeout=60, o_que="gerar efeitos do Remotion")


_DIMENSOES_RUNWARE: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "3:4": (768, 1024),
    "9:16": (768, 1344),
}


def _gerar_imagem_runware(
    prompt: str, destino: Path, aspect: str, custo: dict | None = None,
) -> None:
    """Chama o Runware (runware:400@2 por padrao) para recortes/fundos em xilogravura."""
    from . import minimax

    chaves = minimax.chaves_runware()
    if not chaves:
        raise RuntimeError("RUNWARE_API_KEY ausente para gerar os assets do plano visual")
    model = os.getenv("RUNWARE_MODEL", "runware:400@2")
    width, height = _DIMENSOES_RUNWARE.get(aspect, (768, 1344))
    minimax._gerar_runware(
        prompt, str(destino), key=chaves, model=model, width=width, height=height,
        custo=custo,
    )


def _gerar_imagem_minimax(prompt: str, destino: Path, aspect: str) -> None:
    """Chama o MiniMax image-01 do caminho existente em `minimax.py`."""
    from . import minimax

    key = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    if not key:
        raise RuntimeError("MINIMAX_API_KEY ausente para gerar os assets do plano visual")
    base = os.getenv(
        "MINIMAX_BASE", os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1"),
    ).rstrip("/")
    model = os.getenv("MINIMAX_MODEL", os.getenv("MINIMAX_IMAGE_MODEL", "image-01"))
    minimax._gerar_minimax(prompt, str(destino), base, model, key, aspect=aspect)


def _tentar_gerar_imagem(
    prompt: str, destino: Path, aspect: str, *,
    custo: dict | None = None, permitir_minimax: bool = True,
) -> bool:
    """Tenta gerar no provedor ativo (Runware por padrao com fallback MiniMax).

    `custo` acumula o gasto Runware (mesmo formato de `custo_runware` do T1).
    `permitir_minimax=False` desliga o fallback pago do MiniMax: o T2 so usa
    MiniMax com ok explicito do Marcos, entao sem Runware a imagem nao sai.
    """
    from . import custo as orcamento, minimax

    provedor = recortes_provedor_ativo()
    if provedor == "runware" and minimax.chaves_runware():
        try:
            if custo is None:
                _gerar_imagem_runware(prompt, destino, aspect)
            else:
                _gerar_imagem_runware(prompt, destino, aspect, custo=custo)
            return True
        except Exception as exc:  # noqa: BLE001 - falha no Runware cai no MiniMax
            destino.unlink(missing_ok=True)
            if not permitir_minimax:
                if isinstance(exc, orcamento.OrcamentoEsgotado):
                    raise
                print(
                    f"Aviso: Runware falhou ao gerar asset ({redigir(str(exc))[:120]}); "
                    "fallback MiniMax desligado neste caminho.",
                    flush=True,
                )
                return False
            print(
                f"Aviso: Runware falhou ao gerar asset ({redigir(str(exc))[:120]}); "
                "tentando MiniMax.",
                flush=True,
            )
    if not permitir_minimax:
        return False
    try:
        _gerar_imagem_minimax(prompt, destino, aspect)
        return True
    except RuntimeError:
        destino.unlink(missing_ok=True)
        return False


def _prefixar_ameaca(texto: str, descricao: str) -> str:
    """Prefixa `descricao` sem duplicar se `texto` ja comeca com ela."""
    limpo = texto.strip()
    desc = descricao.strip()
    if not desc:
        return limpo
    chave = desc.rstrip(".,;:")
    if chave and limpo.casefold().startswith(chave.casefold()):
        return limpo
    return f"{desc}, {limpo}"


def _composicoes_por_apoio(n_apoio: int) -> tuple[str, ...]:
    """Composicoes validas para uma quantidade de recortes de apoio."""
    if n_apoio <= 0:
        return ("solo_close", "entrada_lateral")
    if n_apoio == 1:
        return ("objeto_frente", "lado_a_lado")
    return ("trio",)


def _aparar_borda_clara(im: Image.Image, largura_max: int = 64) -> Image.Image:
    """Corta a moldura clara (~200 de luminancia) que o gerador de fundo embute.

    Rodada 4: os fundos vinham com uma borda clara e uniforme de ~20 px. Depois
    do blur e da vinheta ela virava a moldura cinza visivel em volta do video.
    So corta linhas/colunas quase uniformes e claras, para nao mexer em fundo
    que nao tenha moldura.
    """
    from PIL import ImageStat

    rgb = im.convert("RGB")
    w, h = rgb.size
    cinza = rgb.convert("L")

    def _linha_clara(y: int) -> bool:
        stat = ImageStat.Stat(cinza.crop((0, y, w, y + 1)))
        return stat.mean[0] > 150 and stat.stddev[0] < 25

    def _coluna_clara(x: int) -> bool:
        stat = ImageStat.Stat(cinza.crop((x, 0, x + 1, h)))
        return stat.mean[0] > 150 and stat.stddev[0] < 25

    topo = 0
    while topo < largura_max and topo < h // 4 and _linha_clara(topo):
        topo += 1
    base = h
    while h - base < largura_max and h - base < h // 4 and _linha_clara(base - 1):
        base -= 1
    esq = 0
    while esq < largura_max and esq < w // 4 and _coluna_clara(esq):
        esq += 1
    direita = w
    while w - direita < largura_max and w - direita < w // 4 and _coluna_clara(direita - 1):
        direita -= 1
    if (topo, base, esq, direita) == (0, h, 0, w):
        return rgb
    return rgb.crop((esq, topo, direita, base))


def preparar_assets_plano_visual(
    pasta: str | Path,
    plano: dict[str, Any],
    public_dir: Path,
    *,
    capa: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Gera/reaproveita recortes e fundos do plano visual e monta o manifest.

    O bruto fica na pasta do episodio (`recorte-<id>.png` / `fundo-<id>.png`):
    se ja existe, nao chama a API de novo. Cada recorte sem borda clara e
    gerado outra vez UMA vez; se insistir, e descartado (nunca vira card).
    Devolve (manifest, n_imagens_minimax).
    """
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    assets_dir = public_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
    if capa and os.path.isfile(capa):
        _copiar(capa, assets_dir / "capa.jpg")

    n_imagens = 0
    validos: list[dict[str, Any]] = []
    ids_ameacas_plano = {
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    }
    descricao_ameaca = plano.get("ameaca_descricao")
    descricao_ameaca = (
        descricao_ameaca.strip()
        if isinstance(descricao_ameaca, str) and descricao_ameaca.strip()
        else ""
    )
    for item in plano["recortes"]:
        aid = item["id"]
        eh_ameaca = item.get("ameaca") is True
        corpo_sujeito = (
            _prefixar_ameaca(item["prompt_sujeito"], descricao_ameaca)
            if eh_ameaca else item["prompt_sujeito"].strip()
        )
        corpo_suave = (
            _prefixar_ameaca(item["prompt_suave"], descricao_ameaca)
            if eh_ameaca else item["prompt_suave"].strip()
        )
        sufixo_ameaca = f", {AMEACA_SUFIXO_NEGATIVO}" if eh_ameaca else ""
        suave = f"{corpo_suave}, {RECORTE_STYLE}{sufixo_ameaca}"
        prompt = f"{corpo_sujeito}, {RECORTE_STYLE}{sufixo_ameaca}"
        raw = pasta / f"recorte-{aid}.png"
        chamadas = 0
        if not raw.is_file():
            # Prompt do sujeito pode ser barrado pelo filtro do image-01: uma
            # unica segunda tentativa com a versao mais contida.
            chamadas += 1
            if not _tentar_gerar_imagem(prompt, raw, item["aspect"]):
                prompt = suave
                chamadas += 1
                if not _tentar_gerar_imagem(prompt, raw, item["aspect"]):
                    prompt = ""
        if prompt and raw.is_file() and not borda_clara(raw):
            # A tentativa extra por borda nao clara continua valendo,
            # limitada ao teto de 3 chamadas por recorte.
            raw.unlink(missing_ok=True)
            chamadas += 1
            if not _tentar_gerar_imagem(prompt, raw, item["aspect"]):
                if prompt != suave and chamadas < 3:
                    chamadas += 1
                    _tentar_gerar_imagem(suave, raw, item["aspect"])
        n_imagens += chamadas
        if not raw.is_file() or not borda_clara(raw):
            raw.unlink(missing_ok=True)
            print(f"Aviso: recorte {aid} sem fundo branco nem na segunda geração; "
                  "descartado", flush=True)
            continue
        dst = assets_dir / f"{aid}.png"
        w, h = recortar_sticker(raw, dst, borda_px=6)
        # bbox real do alfa (o PNG tem 8 px de folga): a escala do heroi e
        # medida pelo desenho, nao pela caixa com transparencia.
        bbox_alfa = Image.open(dst).convert("RGBA").getchannel("A").getbbox()
        manifest.append({
            "id": aid,
            "kind": "cutout",
            "file": f"assets/{aid}.png",
            "w": w,
            "h": h,
            "bbox_alpha": list(bbox_alfa) if bbox_alfa else [0, 0, w, h],
        })
        validos.append(item)

    if len(validos) < 4:
        raise RuntimeError(
            f"plano visual com {len(validos)} recortes validos; o Remotion exige ao menos 4"
        )

    poses_ok = [item for item in validos if item.get("ameaca") is True]
    poses_ok_nomes = [item.get("pose") for item in poses_ok]
    if len(poses_ok) < 2 or "revelacao" not in poses_ok_nomes:
        raise RuntimeError(
            "plano visual sem poses suficientes da ameaca apos o descarte: "
            "ao menos 2 poses e a `revelacao` sao obrigatorias"
        )

    # O plano persistido so aponta para recortes que existem no disco.
    ids_validos = {item["id"] for item in validos}
    ids_ameaca_validos = [item["id"] for item in poses_ok]
    ids_fecho_validos = [
        item["id"] for item in poses_ok if item.get("pose") in POSES_OBRIGATORIAS
    ] or ids_ameaca_validos
    ameaca_id = ids_ameaca_validos[0]
    descartadas_ameaca = ids_ameacas_plano - ids_validos
    plano["recortes"] = validos
    candidatos = [ameaca_id] + [item["id"] for item in validos]
    candidatos = list(dict.fromkeys(candidatos))
    batidas = [batida for ato in plano["atos"] for batida in ato["batidas"]]
    for indice, batida in enumerate(batidas):
        # Recorte descartado some tambem da lista de apoio da batida.
        apoio = [aid for aid in batida.get("apoio") or [] if aid in ids_validos]
        if apoio != (batida.get("apoio") or []):
            if apoio:
                batida["apoio"] = apoio
            else:
                batida.pop("apoio", None)
        if batida["recorte"] in ids_validos:
            continue
        # Recorte descartado: no fecho fica sempre em hero com revelacao/close_rosto;
        # nas demais, troca por outra pose da ameaca (ou candidato valido),
        # alternando a escala quando nenhum candidato evita colisao com vizinhos.
        eh_fecho = indice == len(batidas) - 1
        alvo = (
            ids_fecho_validos
            if eh_fecho
            else (
                ids_ameaca_validos
                if batida["recorte"] in descartadas_ameaca
                else candidatos
            )
        )
        vizinhos = []
        if indice > 0:
            vizinhos.append(batidas[indice - 1])
        if indice + 1 < len(batidas):
            vizinhos.append(batidas[indice + 1])

        def _colide(
            cand: str,
            escala: str,
            viz: list[dict[str, Any]] = vizinhos,
        ) -> bool:
            return any(
                v["recorte"] == cand and v["escala"] == escala for v in viz
            )

        if eh_fecho:
            batida["escala"] = "hero"
            escolhido = next((c for c in alvo if not _colide(c, "hero")), alvo[0])
            batida["recorte"] = escolhido
            if (
                indice > 0
                and batidas[indice - 1]["recorte"] == escolhido
                and batidas[indice - 1]["escala"] == "hero"
            ):
                batidas[indice - 1]["escala"] = "apoio"
                if (
                    indice >= 2
                    and batidas[indice - 2]["recorte"] == escolhido
                    and batidas[indice - 2]["escala"] == "apoio"
                ):
                    alternativo = next(
                        (c for c in ids_ameaca_validos if c != escolhido),
                        candidatos[0],
                    )
                    penultima = batidas[indice - 1]
                    penultima["recorte"] = alternativo
                    if alternativo in (penultima.get("apoio") or []):
                        novo_apoio = [
                            aid for aid in penultima["apoio"] if aid != alternativo
                        ]
                        if novo_apoio:
                            penultima["apoio"] = novo_apoio
                        else:
                            penultima.pop("apoio", None)
        else:
            escolhido = next(
                (c for c in alvo if not _colide(c, batida["escala"])),
                None,
            )
            if escolhido is not None:
                batida["recorte"] = escolhido
            else:
                outra_escala = "apoio" if batida["escala"] == "hero" else "hero"
                escolhido = next(
                    (c for c in alvo if not _colide(c, outra_escala)),
                    alvo[0],
                )
                batida["recorte"] = escolhido
                batida["escala"] = outra_escala

        if batida["recorte"] in (batida.get("apoio") or []):
            novo_apoio = [aid for aid in batida["apoio"] if aid != batida["recorte"]]
            if novo_apoio:
                batida["apoio"] = novo_apoio
            else:
                batida.pop("apoio", None)

    # Ajusta `composicao` quando o descarte encolheu o `apoio` de alguma batida.
    for indice, batida in enumerate(batidas):
        composicao = batida.get("composicao")
        if composicao is None:
            continue
        validas = _composicoes_por_apoio(len(batida.get("apoio") or []))
        if composicao in validas:
            continue
        comp_ant = batidas[indice - 1].get("composicao") if indice > 0 else None
        comp_prox = (
            batidas[indice + 1].get("composicao")
            if indice + 1 < len(batidas) else None
        )
        nova = next(
            (c for c in validas if c != comp_ant and c != comp_prox),
            next((c for c in validas if c != comp_ant), validas[0]),
        )
        batida["composicao"] = nova
        k = indice + 1
        while (
            k < len(batidas)
            and batidas[k].get("composicao") == batidas[k - 1].get("composicao")
        ):
            prox = batidas[k]
            validas_prox = _composicoes_por_apoio(len(prox.get("apoio") or []))
            comp_prev = batidas[k - 1].get("composicao")
            comp_depois = (
                batidas[k + 1].get("composicao")
                if k + 1 < len(batidas) else None
            )
            alt_prox = next(
                (c for c in validas_prox if c != comp_prev and c != comp_depois),
                next((c for c in validas_prox if c != comp_prev), None),
            )
            if alt_prox is None:
                break
            prox["composicao"] = alt_prox
            k += 1

    fundos_usados = {
        ato["fundo_id"]
        for ato in plano["atos"]
        if ato.get("fundo_id")
    }
    sem_fundo: set[str] = set()
    for item in plano["fundos"]:
        aid = item["id"]
        if aid not in fundos_usados:
            continue
        prompt = f"{item['prompt_ambiente']}, {FUNDO_SUFIXO}"
        raw = pasta / f"fundo-{aid}.png"
        if not raw.is_file():
            # Fundo barrado pelo filtro: uma unica segunda tentativa; se falhar
            # de novo, o episodio segue sem ele.
            for tentativa in range(2):
                n_imagens += 1
                if _tentar_gerar_imagem(prompt, raw, "9:16"):
                    break
                if tentativa == 1:
                    sem_fundo.add(aid)
        if aid in sem_fundo or not raw.is_file():
            sem_fundo.add(aid)
            print(f"Aviso: fundo {aid} barrado nas duas gerações; seguindo sem ele",
                  flush=True)
            continue
        dst = assets_dir / f"{aid}.png"
        with Image.open(raw) as im:
            rgb = _aparar_borda_clara(im)
            rgb.save(dst, "PNG")
            w, h = rgb.size
        manifest.append({
            "id": aid,
            "kind": "bg",
            "file": f"assets/{aid}.png",
            # Caminho real para o gerador medir a janela do close (rodada 10).
            "path": str(dst),
            "w": w,
            "h": h,
        })

    if sem_fundo:
        # O plano persistido continua relivavel (a lista de fundos nao muda),
        # mas nenhum ato aponta para o fundo que nao existe no disco.
        for ato in plano["atos"]:
            if ato.get("fundo_id") in sem_fundo:
                ato["fundo_id"] = None

    (pasta / "plano_visual.json").write_text(
        json.dumps(plano, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    (public_dir / "assets_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8",
    )
    return manifest, n_imagens


def _extrair_tsx(texto: str) -> str:
    limpo = re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()
    cercado = _extrair_tsx_opcional(limpo)
    if cercado is not None:
        return cercado
    inicio = re.search(r"^\s*import[ \t]+", limpo, flags=re.M)
    if inicio:
        limpo = limpo[inicio.start():]
    else:
        limpo = limpo.partition("<think>")[0]
    return limpo.strip() + "\n"


def _extrair_tsx_opcional(texto: str) -> str | None:
    """Retorna o último bloco com o export do Episode, se houver."""
    limpo = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)
    blocos = re.findall(
        r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*\r?$",
        limpo, flags=re.S | re.M,
    )
    for linguagem, corpo in reversed(blocos):
        if linguagem.strip() in {"tsx", "typescript", "ts", ""} and "export const Episode" in corpo:
            return corpo.strip() + "\n"
    return None


_RE_TAG_JANELA = re.compile(
    r"<Sequence\b[^>]*>|</Sequence>|<ChalkStamp\b[^>]*>|<KineticTitle\b[^>]*>"
)


def _atributo_numerico(tag: str, nome: str) -> float | None:
    """Valor de um atributo `{123}` do TSX; None quando e expressao/ausente."""
    achado = re.search(rf"\b{nome}=\{{(-?\d+(?:\.\d+)?)\}}", tag)
    return float(achado.group(1)) if achado else None


def _janelas_sobrepoem(
    a: tuple[float, float | None], b: tuple[float, float | None],
) -> bool:
    inicio_a, fim_a = a
    inicio_b, fim_b = b
    fim_a = math.inf if fim_a is None else fim_a
    fim_b = math.inf if fim_b is None else fim_b
    return inicio_a < fim_b and inicio_b < fim_a


_RE_ABAICO_FALSE = re.compile(
    r"abaixoDoTitulo\s*=\s*\{\s*false\s*\}"
)


def _forcar_abaixo_do_titulo(tag: str) -> str:
    # `={false}`, `= { false }` e ` = {false}` sao todos aceitos; a prop
    # sozinha (`abaixoDoTitulo`) ja vale `true` no kit e fica como esta.
    if _RE_ABAICO_FALSE.search(tag):
        return _RE_ABAICO_FALSE.sub("abaixoDoTitulo={true}", tag, count=1)
    if re.search(r"\babaixoDoTitulo\b", tag):
        return tag
    return tag.replace(
        "<ChalkStamp", "<ChalkStamp\n            abaixoDoTitulo={true}", 1,
    )


def _injetar_abaixo_do_titulo(tsx: str) -> str:
    """Empilha carimbo abaixo do titulo so quando as janelas se sobrepoem.

    O TSX do LLM pode omitir a prop opcional ou trazer `abaixoDoTitulo={false}`;
    sem ela o carimbo fica na faixa 250..360 e cruza a caixa do titulo (que com
    o sublinhado chega a ~379 px). A injecao age apenas nos `ChalkStamp` cuja
    janela de tempo (Sequence que o contem) se sobrepoe a um `KineticTitle`:
    nesses, forca `true` mesmo se o TSX trouxer `={false}`. Carimbo de cena sem
    titulo fica como esta (nao desce para a faixa dos recortes).
    """
    if "<KineticTitle" not in tsx:
        return tsx

    # Pilha de Sequences com inicio absoluto acumulado e duracao.
    pilha: list[tuple[float, float | None]] = []
    titulos: list[tuple[float, float | None]] = []
    carimbos: list[tuple[float, float | None, re.Match[str]]] = []
    for achado in _RE_TAG_JANELA.finditer(tsx):
        tag = achado.group(0)
        if tag.startswith("</Sequence"):
            if pilha:
                pilha.pop()
            continue
        if tag.startswith("<Sequence"):
            base = pilha[-1][0] if pilha else 0.0
            inicio = base + (_atributo_numerico(tag, "from") or 0.0)
            dur = _atributo_numerico(tag, "durationInFrames")
            pilha.append((inicio, dur))
            continue
        base = pilha[-1][0] if pilha else 0.0
        # A janela do titulo nunca passa do MENOR fim entre TODAS as Sequences
        # ancestrais (from + durationInFrames, offsets aninhados ja somados):
        # um titulo numa Sequence interna que termina depois da externa fica
        # limitado pela externa e nao desloca o carimbo da cena seguinte.
        fim_pai: float | None = None
        for inicio_ano, dur_ano in pilha:
            if dur_ano is None:
                continue
            fim_ano = inicio_ano + dur_ano
            fim_pai = fim_ano if fim_pai is None else min(fim_pai, fim_ano)
        if tag.startswith("<KineticTitle"):
            # Janela real do titulo: [enterFrame, enterFrame + hold + saida]
            # dentro da Sequence pai, e nunca alem do fim dela (from +
            # durationInFrames, com offsets aninhados ja somados em `base`).
            # Sem isso o titulo de uma cena pintava a janela inteira do ato e
            # deslocava o carimbo de uma cena seguinte que nao tem titulo.
            enter = _atributo_numerico(tag, "enterFrame") or 0.0
            hold = _atributo_numerico(tag, "holdFrames")
            hold = TITULO_HOLD_FRAMES if hold is None else hold
            inicio_titulo = base + enter
            fim_titulo = inicio_titulo + max(1.0, hold) + TITULO_SAIDA_QUADROS
            if fim_pai is not None:
                fim_titulo = min(fim_titulo, fim_pai)
            titulos.append((inicio_titulo, fim_titulo))
        else:
            carimbos.append((base, fim_pai, achado))

    if not titulos or not carimbos:
        return tsx

    partes: list[str] = []
    cursor = 0
    for inicio, fim, achado in carimbos:
        precisa = any(
            _janelas_sobrepoem((inicio, fim), titulo) for titulo in titulos
        )
        partes.append(tsx[cursor:achado.start()])
        partes.append(
            _forcar_abaixo_do_titulo(achado.group(0)) if precisa
            else achado.group(0)
        )
        cursor = achado.end()
    partes.append(tsx[cursor:])
    return "".join(partes)


def _chamar_m4_api(
    mensagens: list[dict[str, Any]],
    key: str,
    *,
    temperature: float = 0.4,
    max_tokens: int = 16000,
    timeout: int = 300,
) -> tuple[str, dict[str, Any]]:
    url = os.getenv("DRAMAMUSE_M4_URL", _M4_URL_PADRAO).strip() or _M4_URL_PADRAO
    model = os.getenv("DRAMAMUSE_M4_MODEL", _M4_MODEL_PADRAO).strip() or _M4_MODEL_PADRAO
    t0 = time.monotonic()
    resp = executar_http(
        requests.post,
        url,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": mensagens,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "reasoning_effort": "low",
        },
        timeout=timeout,
        _servico="minimax_m4",
    )
    verificar_http(resp)
    data = resp.json()
    dt = time.monotonic() - t0

    usage = data.get("usage") or {}
    in_tok = int(usage.get("prompt_tokens") or 0)
    out_tok = int(usage.get("completion_tokens") or 0)
    cost = (in_tok * _PRECO_M4_IN_M + out_tok * _PRECO_M4_OUT_M) / 1_000_000
    escolha = (data.get("choices") or [{}])[0]
    content = str((escolha.get("message") or {}).get("content") or "")
    return content, {
        "model": data.get("model", model),
        "elapsed_sec": round(dt, 2),
        "prompt_tokens": in_tok,
        "completion_tokens": out_tok,
        "finish_reason": escolha.get("finish_reason"),
        "estimated_cost_usd": round(cost, 5),
    }


def _extrair_plano(texto: str) -> dict[str, Any]:
    """Le o JSON estrito do plano visual, tolerando cerca e bloco de raciocinio."""
    limpo = re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()
    candidatos: list[str] = []
    cercado = re.search(r"```(?:json)?[ \t]*\n(.*?)```", limpo, flags=re.S)
    if cercado:
        candidatos.append(cercado.group(1).strip())
    candidatos.append(limpo)
    inicio, fim = limpo.find("{"), limpo.rfind("}")
    if 0 <= inicio < fim:
        candidatos.append(limpo[inicio:fim + 1])
    for candidato in candidatos:
        try:
            plano = json.loads(candidato)
        except (ValueError, TypeError):
            continue
        if isinstance(plano, dict):
            return plano
    raise RuntimeError("plano visual: resposta do M4 sem JSON valido")


def _e_inteiro(valor: Any) -> TypeGuard[int]:
    return isinstance(valor, int) and not isinstance(valor, bool)


def _validar_plano(plano: Any, total_frames: int, minimo: int = 5) -> None:
    """Recusa na fronteira o plano que o diretor nao consegue executar.

    `minimo` cai para 4 ao reler o plano persistido: recortes sem fundo branco
    sao descartados e o plano em disco guarda so os validos.
    """
    if not isinstance(plano, dict):
        raise RuntimeError("plano visual invalido: JSON nao e um objeto")

    recortes = plano.get("recortes")
    if not isinstance(recortes, list) or not minimo <= len(recortes) <= 9:
        raise RuntimeError(f"plano visual invalido: recortes fora de {minimo}..9")
    ids: set[str] = set()
    for item in recortes:
        if not isinstance(item, dict):
            raise RuntimeError("plano visual invalido: recorte nao e objeto")
        rid = item.get("id")
        if not isinstance(rid, str) or not _ID_ASSET.match(rid) or rid in ids:
            raise RuntimeError(f"plano visual invalido: id de recorte repetido/invalido ({rid!r})")
        if not isinstance(item.get("prompt_sujeito"), str) or not item["prompt_sujeito"].strip():
            raise RuntimeError(f"plano visual invalido: recorte {rid} sem prompt_sujeito")
        if not isinstance(item.get("prompt_suave"), str) or not item["prompt_suave"].strip():
            raise RuntimeError(f"plano visual invalido: recorte {rid} sem prompt_suave")
        ameaca = item.get("ameaca", False)
        if not isinstance(ameaca, bool):
            raise RuntimeError(f"plano visual invalido: ameaca do recorte {rid} nao e booleano")
        pose = item.get("pose")
        if pose is not None and pose not in POSES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: pose do recorte {rid} fora de {POSES_VALIDAS}"
            )
        if item.get("aspect") not in ("1:1", "3:4"):
            raise RuntimeError(f"plano visual invalido: aspecto do recorte {rid} fora de 1:1/3:4")
        ids.add(rid)

    fundos = plano.get("fundos")
    if not isinstance(fundos, list) or len(fundos) != 2:
        raise RuntimeError("plano visual invalido: fundos precisa de exatamente 2")
    ids_fundos: set[str] = set()
    for item in fundos:
        if not isinstance(item, dict):
            raise RuntimeError("plano visual invalido: fundo nao e objeto")
        fid = item.get("id")
        if not isinstance(fid, str) or not _ID_ASSET.match(fid) or fid in ids_fundos:
            raise RuntimeError(f"plano visual invalido: id de fundo repetido/invalido ({fid!r})")
        if fid in ids:
            raise RuntimeError(f"plano visual invalido: id de fundo colide com recorte ({fid!r})")
        if not isinstance(item.get("prompt_ambiente"), str) or not item["prompt_ambiente"].strip():
            raise RuntimeError(f"plano visual invalido: fundo {fid} sem prompt_ambiente")
        ids_fundos.add(fid)

    atos = plano.get("atos")
    if not isinstance(atos, list) or not 4 <= len(atos) <= 7:
        raise RuntimeError("plano visual invalido: atos fora de 4..7")
    paletas_usadas: set[str] = set()
    anterior: dict[str, Any] | None = None
    esperado = 0
    for numero, ato in enumerate(atos, 1):
        if not isinstance(ato, dict):
            raise RuntimeError(f"plano visual invalido: ato {numero} nao e objeto")
        inicio, fim = ato.get("inicio_frame"), ato.get("fim_frame")
        if not _e_inteiro(inicio) or not _e_inteiro(fim) or fim <= inicio:
            raise RuntimeError(f"plano visual invalido: frames do ato {numero} invalidos")
        if inicio != esperado:
            raise RuntimeError(
                f"plano visual invalido: ato {numero} comeca em {inicio}, esperado {esperado}"
            )
        if fim > total_frames:
            raise RuntimeError(f"plano visual invalido: ato {numero} passa do fim do video")
        esperado = fim
        if ato.get("paleta") not in PALETAS_VALIDAS:
            raise RuntimeError(f"plano visual invalido: paleta do ato {numero} invalida")
        paletas_usadas.add(ato["paleta"])
        fundo_id = ato.get("fundo_id")
        if fundo_id is not None and (not isinstance(fundo_id, str) or fundo_id not in ids_fundos):
            raise RuntimeError(f"plano visual invalido: fundo desconhecido no ato {numero}")
        if not isinstance(ato.get("titulo"), str):
            raise RuntimeError(f"plano visual invalido: ato {numero} sem titulo")
        batidas = ato.get("batidas")
        if not isinstance(batidas, list) or not batidas:
            raise RuntimeError(f"plano visual invalido: ato {numero} sem batidas")
        esperado_batida = inicio
        for indice, batida in enumerate(batidas, 1):
            onde = f"batida {indice} do ato {numero}"
            if not isinstance(batida, dict):
                raise RuntimeError(f"plano visual invalido: {onde} nao e objeto")
            b_inicio, b_fim = batida.get("inicio_frame"), batida.get("fim_frame")
            if not _e_inteiro(b_inicio) or not _e_inteiro(b_fim) or b_fim <= b_inicio:
                raise RuntimeError(f"plano visual invalido: frames da {onde} invalidos")
            if b_inicio != esperado_batida:
                raise RuntimeError(
                    f"plano visual invalido: {onde} comeca em {b_inicio}, esperado {esperado_batida}"
                )
            duracao = b_fim - b_inicio
            if not BATIDA_MIN_FRAMES <= duracao <= BATIDA_MAX_FRAMES:
                raise RuntimeError(
                    f"plano visual invalido: {onde} dura {duracao} frames "
                    f"(fora de {BATIDA_MIN_FRAMES}..{BATIDA_MAX_FRAMES})"
                )
            esperado_batida = b_fim
            rid = batida.get("recorte")
            if not isinstance(rid, str) or rid not in ids:
                raise RuntimeError(f"plano visual invalido: recorte {rid!r} inexistente na {onde}")
            apoio = batida.get("apoio")
            if apoio is None:
                apoio = []
            if not isinstance(apoio, list) or len(apoio) > MAX_APOIO:
                raise RuntimeError(
                    f"plano visual invalido: apoio da {onde} fora de 0..{MAX_APOIO}"
                )
            for aid in apoio:
                if not isinstance(aid, str) or aid not in ids:
                    raise RuntimeError(
                        f"plano visual invalido: recorte de apoio {aid!r} inexistente na {onde}"
                    )
                if aid == rid:
                    raise RuntimeError(
                        f"plano visual invalido: apoio da {onde} repete o recorte principal"
                    )
            if len(set(apoio)) != len(apoio):
                raise RuntimeError(f"plano visual invalido: apoio da {onde} com id repetido")
            if batida.get("escala") not in ESCALAS_VALIDAS:
                raise RuntimeError(f"plano visual invalido: escala da {onde} invalida")
            if batida.get("entrada") not in ENTRADAS_VALIDAS:
                raise RuntimeError(f"plano visual invalido: entrada da {onde} invalida")
            composicao = batida.get("composicao")
            if composicao is not None and composicao not in COMPOSICOES_VALIDAS:
                raise RuntimeError(f"plano visual invalido: composicao da {onde} invalida")
            if anterior is not None and (
                anterior["recorte"] == rid and anterior["escala"] == batida["escala"]
            ):
                raise RuntimeError(
                    f"plano visual invalido: {onde} repete recorte `{rid}` na escala "
                    f"`{batida['escala']}` da batida anterior"
                )
            documento, carimbo = batida.get("documento"), batida.get("carimbo")
            for campo, valor in (("documento", documento), ("carimbo", carimbo)):
                if valor is not None and not isinstance(valor, str):
                    raise RuntimeError(f"plano visual invalido: {campo} da {onde} invalido")
            if documento is not None and carimbo is not None:
                raise RuntimeError(
                    f"plano visual invalido: {onde} tem documento e carimbo ao mesmo tempo"
                )
            sfx = batida.get("sfx")
            if sfx is None:
                sfx = []
            if not isinstance(sfx, list):
                raise RuntimeError(f"plano visual invalido: sfx da {onde} invalido")
            normalizados = []
            for efeito in sfx:
                if not isinstance(efeito, dict):
                    raise RuntimeError(f"plano visual invalido: sfx da {onde} invalido")
                nome = str(efeito.get("arquivo") or "").removesuffix(".mp3")
                frame = efeito.get("frame")
                if nome not in SFX_VALIDOS:
                    raise RuntimeError(
                        f"plano visual invalido: sfx {efeito.get('arquivo')!r} "
                        f"fora de {SFX_VALIDOS}"
                    )
                if not _e_inteiro(frame) or not b_inicio <= frame <= b_fim:
                    raise RuntimeError(
                        f"plano visual invalido: frame do sfx {nome} fora da {onde}"
                    )
                normalizados.append({"arquivo": f"{nome}.mp3", "frame": frame})
            batida["sfx"] = normalizados
            anterior = batida
        if esperado_batida != fim:
            raise RuntimeError(
                f"plano visual invalido: batidas do ato {numero} cobrem ate "
                f"{esperado_batida}, o ato termina em {fim}"
            )
    if esperado != total_frames:
        raise RuntimeError(
            f"plano visual invalido: atos cobrem ate {esperado}, o video tem {total_frames} frames"
        )
    faltando = [paleta for paleta in PALETAS_VALIDAS if paleta not in paletas_usadas]
    if faltando:
        raise RuntimeError(
            f"plano visual invalido: atos sem as paletas {', '.join(faltando)}"
        )


def _validar_exigencias_de_historia(
    plano: dict[str, Any],
    *,
    apos_descarte: bool = False,
) -> None:
    """Regras de historia que o exemplo antigo do piloto nao cumpre.

    O plano e lido depois da validacao estrutural (`_validar_plano`): aqui vive
    a ameaca como protagonista em varias poses, o fecho nela, a composicao
    variada e o grafico que explica a fala. Em `apos_descarte=True` (releitura
    do plano persistido, espelhando `minimo=4`), bastam 2 poses da ameaca com
    `revelacao` entre elas.
    """
    descricao = plano.get("ameaca_descricao")
    if not isinstance(descricao, str) or not descricao.strip():
        raise RuntimeError("plano visual invalido: ameaca_descricao ausente")

    recortes = plano.get("recortes")
    if not isinstance(recortes, list):
        raise RuntimeError("plano visual invalido: recortes ausentes")
    ameacas = [
        item for item in recortes
        if isinstance(item, dict) and item.get("ameaca") is True
    ]
    min_poses = 2 if apos_descarte else 3
    if not min_poses <= len(ameacas) <= 5:
        raise RuntimeError(
            f"plano visual invalido: a ameaca precisa de {min_poses}..5 poses "
            f"(tem {len(ameacas)})"
        )
    poses: list[str] = []
    for item in ameacas:
        pose = item.get("pose")
        if pose not in POSES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: pose {pose!r} da ameaca fora de {POSES_VALIDAS}"
            )
        poses.append(pose)
    if len(set(poses)) != len(poses):
        raise RuntimeError(f"plano visual invalido: poses da ameaca repetidas ({poses})")
    obrigatorias = ("revelacao",) if apos_descarte else POSES_OBRIGATORIAS
    for obrigatoria in obrigatorias:
        if obrigatoria not in poses:
            raise RuntimeError(
                f"plano visual invalido: a ameaca precisa da pose `{obrigatoria}`"
            )

    atos = plano.get("atos")
    if not isinstance(atos, list) or not atos:
        raise RuntimeError("plano visual invalido: atos ausentes")
    ids_ameaca = {item["id"] for item in ameacas}
    ids_fecho = {
        item["id"] for item in ameacas
        if item.get("pose") in POSES_OBRIGATORIAS
    }
    ato_um = atos[0].get("batidas") if isinstance(atos[0], dict) else None
    if not isinstance(ato_um, list) or not any(
        isinstance(b, dict) and b.get("recorte") in ids_ameaca for b in ato_um
    ):
        raise RuntimeError(
            "plano visual invalido: a ameaca nao aparece nas batidas do ato 1"
        )
    ultimo_ato = atos[-1] if isinstance(atos[-1], dict) else {}
    ultimas = ultimo_ato.get("batidas")
    if not isinstance(ultimas, list) or not ultimas:
        raise RuntimeError("plano visual invalido: ultimo ato sem batidas")
    fecho = ultimas[-1]
    if (
        not isinstance(fecho, dict)
        or fecho.get("recorte") not in ids_fecho
        or fecho.get("escala") != "hero"
    ):
        raise RuntimeError(
            "plano visual invalido: a ultima batida do ultimo ato precisa da pose "
            "`revelacao` ou `close_rosto` da ameaca como principal na escala hero"
        )

    batidas = [
        b for ato in atos if isinstance(ato, dict)
        for b in (ato.get("batidas") or []) if isinstance(b, dict)
    ]
    if not batidas:
        raise RuntimeError("plano visual invalido: nenhuma batida")
    for indice, batida in enumerate(batidas):
        onde = f"batida {indice + 1}"
        composicao = batida.get("composicao")
        if composicao not in COMPOSICOES_VALIDAS:
            raise RuntimeError(
                f"plano visual invalido: composicao da {onde} ausente ou invalida"
            )
        if indice and batidas[indice - 1].get("composicao") == composicao:
            raise RuntimeError(
                f"plano visual invalido: composicao `{composicao}` repetida na {onde} "
                "e na anterior"
            )
        apoio = batida.get("apoio") or []
        if composicao in ("solo_close", "entrada_lateral") and apoio:
            raise RuntimeError(
                f"plano visual invalido: {onde} e {composicao} e nao pode ter apoio"
            )
        if composicao in ("lado_a_lado", "objeto_frente") and len(apoio) != 1:
            raise RuntimeError(
                f"plano visual invalido: {onde} e {composicao} e exige exatamente 1 apoio"
            )
        if composicao == "trio" and len(apoio) != 2:
            raise RuntimeError(
                f"plano visual invalido: {onde} e trio e exige exatamente 2 apoios"
            )

    total = len(batidas)
    lado_a_lado = sum(
        1 for b in batidas if b.get("composicao") == "lado_a_lado"
    )
    if lado_a_lado > 0.30 * total:
        raise RuntimeError(
            f"plano visual invalido: lado_a_lado em {lado_a_lado}/{total} batidas "
            "(maximo 30%)"
        )
    solo_close = sum(
        1 for b in batidas if b.get("composicao") == "solo_close"
    )
    if solo_close < 0.20 * total:
        raise RuntimeError(
            f"plano visual invalido: solo_close em {solo_close}/{total} batidas "
            "(minimo 20%)"
        )

    com_grafico = [
        b for b in batidas if b.get("grafico") is not None
    ]
    if not 1 <= len(com_grafico) <= 3:
        raise RuntimeError(
            f"plano visual invalido: o episodio precisa de 1..3 batidas com grafico "
            f"(tem {len(com_grafico)})"
        )
    for indice, batida in enumerate(batidas):
        grafico = batida.get("grafico")
        if grafico is None:
            continue
        onde = f"batida {indice + 1}"
        if not isinstance(grafico, dict):
            raise RuntimeError(f"plano visual invalido: grafico da {onde} nao e objeto")
        if grafico.get("tipo") not in GRAFICOS_VALIDOS:
            raise RuntimeError(
                f"plano visual invalido: tipo do grafico da {onde} fora de {GRAFICOS_VALIDOS}"
            )
        rotulos = grafico.get("rotulos")
        if (
            not isinstance(rotulos, list) or not rotulos
            or not all(isinstance(r, str) and r.strip() for r in rotulos)
        ):
            raise RuntimeError(f"plano visual invalido: rotulos do grafico da {onde} invalidos")
        valor = grafico.get("valor", None)
        if valor is not None and (
            isinstance(valor, bool) or not isinstance(valor, (str, int))
        ):
            raise RuntimeError(f"plano visual invalido: valor do grafico da {onde} invalido")
        if batida.get("documento") is not None or batida.get("carimbo") is not None:
            raise RuntimeError(
                f"plano visual invalido: {onde} tem grafico e documento/carimbo ao mesmo tempo"
            )
        if (
            batida.get("composicao") not in ("solo_close", "entrada_lateral")
            or (batida.get("apoio") or [])
        ):
            raise RuntimeError(
                f"plano visual invalido: {onde} com grafico exige composicao "
                "solo_close ou entrada_lateral (sem apoio)"
            )



def _exemplo_piloto() -> dict[str, Any]:
    """Exemplo resolvido do piloto aprovado (few-shot do plano visual)."""
    try:
        exemplo = json.loads(EXEMPLO_PILOTO.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise RuntimeError(f"exemplo do piloto ilegivel: {erro}") from None
    if not isinstance(exemplo, dict) or not isinstance(exemplo.get("plano"), dict):
        raise RuntimeError("exemplo do piloto sem plano visual")
    return exemplo


def gerar_plano_visual(
    roteiro: dict[str, Any],
    captions: list[dict[str, Any]],
    total_frames: int,
    key: str,
    *,
    pasta: str | Path,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Chamada M4 (mais uma correcao, se preciso) devolve recortes, fundos e a direcao ato por ato em JSON estrito."""
    system_prompt = (
        "You are the art director of a 9:16 (1080x1920, 30fps) cutout-animation horror short.\n"
        "Return ONLY one JSON object (no prose, no markdown) with exactly this shape:\n"
        '{"ameaca_descricao":"...",'
        '"recortes":[{"id":"snake_case","prompt_sujeito":"...","prompt_suave":"...",'
        '"ameaca":false,"pose":null|"espreitando"|"revelacao"|"ataque"|"close_rosto"|"de_costas",'
        '"aspect":"1:1"|"3:4"}],'
        '"fundos":[{"id":"snake_case","prompt_ambiente":"..."}],'
        '"atos":[{"inicio_frame":0,"fim_frame":123,"paleta":"noir"|"paper"|"crimson",'
        '"fundo_id":"snake_case"|null,"titulo":"...",'
        '"batidas":[{"inicio_frame":0,"fim_frame":60,"recorte":"id",'
        '"apoio":["id"]|[],"composicao":"solo_close"|"lado_a_lado"|"entrada_lateral"|'
        '"objeto_frente"|"trio",'
        '"escala":"hero"|"apoio","entrada":"slam"|"slide"|"drift"|"zoom",'
        '"documento":"..."|null,"carimbo":"..."|null,'
        '"grafico":{"tipo":"relogio"|"contagem"|"linha_do_tempo"|"mapa"|"diagrama",'
        '"rotulos":["..."],"valor":"..."|123|null}|null,'
        '"sfx":[{"arquivo":"boom"|"knock"|"whoosh"|"ring","frame":45}]}]}]}\n\n'
        "RULES:\n"
        "- THE THREAT IS THE PROTAGONIST. The story is told by the threat's poses: the "
        "cutouts of the threat carry the tale, not the supporting figures.\n"
        "- `ameaca_descricao` is the FIXED description of the threat's look (appearance, "
        "colors, defining traits). The renderer automatically prepends it to every threat "
        "pose prompt to keep the images consistent, so write it as one reusable sentence "
        "and do not repeat it inside `prompt_sujeito` or `prompt_suave`.\n"
        "- 3 to 5 cutouts have `ameaca`: true. Each threat cutout has one `pose`, all "
        "different: use only \"espreitando\", \"revelacao\", \"ataque\", \"close_rosto\" "
        "or \"de_costas\". \"revelacao\" and \"close_rosto\" are mandatory. The "
        "\"revelacao\" prompt describes the threat's full monstrous body (not the human "
        "disguise); the other poses can stay at the waist up. For \"close_rosto\" (and "
        "threat poses in general), `prompt_sujeito` must ask for gaunt, hollow eyes, "
        "unsettling grin — eerie and menacing, never cute or doll-like.\n"
        "- 5 to 9 cutouts total; the threat poses take the place of supporting cutouts.\n"
        "- Each cutout is ONE story subject (character from the waist up, creature or key "
        "object). No scenery in a cutout prompt.\n"
        "- `prompt_sujeito` describes ONLY the subject: who or what it is, pose, clothing, "
        "expression, one defining marking. NO art style, medium, background, frame, border, "
        "and never words like transparent or isolated: the renderer adds the illustration "
        "style and the solid pure white background afterwards.\n"
        "- Tell horror by suggestion: no explicit gore (viscera, dripping blood, mutilation), "
        "no nudity, no child in danger; describe any young character as \"young adult\".\n"
        "- Every cutout also needs `prompt_suave`: the same subject described in a more "
        "restrained way, used if the first prompt is rejected by the image filter.\n"
        "- Exactly 2 backgrounds: the story environment, no people, 9:16.\n"
        "- 4 to 7 acts covering frames 0..TOTAL exactly, no gaps and no overlap.\n"
        "- Each act has a `batidas` list: the beats of the act. The beats of an act cover "
        "exactly its `inicio_frame..fim_frame`, in order, with no gap and no overlap.\n"
        "- Each beat lasts 15 to 120 frames (0.5 to 4 s).\n"
        "- Reuse cutouts across many beats, changing the scale and the entry between them. "
        "Two consecutive beats never repeat the same cutout with the same scale.\n"
        "- Act 1 has a beat whose main cutout is the threat. The LAST beat of the LAST act "
        "always closes on the threat's \"revelacao\" or \"close_rosto\" pose as the main "
        "cutout at `hero` scale, alone (no `apoio`).\n"
        "- Every beat has `composicao`, one of: \"solo_close\" (only the main cutout, big), "
        "\"lado_a_lado\" (main + 1 support side by side), \"entrada_lateral\" (only the main "
        "cutout entering from the side), \"objeto_frente\" (an object in the foreground, the "
        "figure behind), \"trio\" (main + 2 supports). Two consecutive beats never share the "
        "same `composicao`; \"lado_a_lado\" in at most 30% of the beats; \"solo_close\" in at "
        "least 20%. Supporting cutouts must match: \"solo_close\" and \"entrada_lateral\" "
        "have no `apoio`; \"lado_a_lado\" and \"objeto_frente\" have exactly 1 `apoio`; "
        "\"trio\" has 2.\n"
        "- A beat may list up to 2 `apoio` ids: supporting cutouts shown beside the main one "
        "at supporting scale, never the same as the main cutout and never duplicated.\n"
        "- A beat has at most one of `documento` or `carimbo`, never both.\n"
        "- 1 to 3 beats have `grafico`, an explainer graphic that explains the narration "
        "without repeating the caption text: {\"tipo\": one of \"relogio\", \"contagem\", "
        "\"linha_do_tempo\", \"mapa\", \"diagrama\", \"rotulos\": [1+ strings], "
        "\"valor\": string|int|null}. A beat with `grafico` uses `composicao` \"solo_close\" "
        "or \"entrada_lateral\" (no `apoio`), and has no `documento` and no `carimbo`.\n"
        "- `carimbo` (ChalkStamp) sits in a free area (the top band below the title, or a "
        "side lane), NEVER over a cutout, and is rendered after the beat's cutouts.\n"
        "- Use noir, paper and crimson at least once each across the acts.\n"
        "- SFX only boom, knock, whoosh or ring, inside the beat frame range.\n"
        "- keep the beat rhythm close to the example: most beats 1-3 s, never a stretch "
        "longer than 3 s without a visual event (cutout change, entry, title, card or stamp)."
    )
    cenas = [
        {"cena": i + 1, "fala": c.get("fala", "")}
        for i, c in enumerate(roteiro.get("cenas") or [])
    ]
    exemplo = _exemplo_piloto()
    exemplo_cenas = json.dumps(
        exemplo["cenas"], ensure_ascii=False, separators=(",", ":"),
    )
    exemplo_plano = json.dumps(
        exemplo["plano"], ensure_ascii=False, separators=(",", ":"),
    )
    user_prompt = (
        f'Direct the visual plan of "{roteiro.get("titulo", "Folklore Horror")}" '
        f"({total_frames} frames @ {FPS}fps).\n\n"
        "### Example of an approved direction (approved by the channel owner — DIFFERENT "
        "story: learn the density, rhythm, cutout reuse, supporting cutouts, palette flips "
        "and SFX timing; NEVER copy its subjects, names or texts):\n"
        f"Scenes:\n{exemplo_cenas}\n\n"
        f"Plan:\n```json\n{exemplo_plano}\n```\n\n"
        "NOTE: this approved example predates the threat-pose and explainer-graphic "
        "rules, so it shows only one threat cutout and no graphic. It is here for density, "
        "rhythm and reuse only. The RULES above always win over the example.\n\n"
        f"### Script Scenes:\n{json.dumps(cenas, ensure_ascii=False, indent=2)}\n\n"
        f"### Voice Captions (frames):\n{json.dumps(captions, ensure_ascii=False, indent=2)}\n\n"
        f"Return the JSON object now, with TOTAL = {total_frames}."
    )
    bruto, uso = _chamar_m4_api(
        [{"role": "system", "content": system_prompt},
         {"role": "user", "content": user_prompt}],
        key, temperature=0.3,
        max_tokens=_PLANO_MAX_TOKENS, timeout=_PLANO_TIMEOUT_S,
    )
    usos = [{**uso, "etapa": "plano_visual"}]
    mensagens = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    pasta = Path(pasta)
    try:
        plano = _extrair_plano(bruto)
        _validar_plano(plano, total_frames)
        _validar_exigencias_de_historia(plano)
    except RuntimeError as erro:
        (pasta / "remotion_m4_raw-plano_visual-1.txt").write_text(
            bruto, encoding="utf-8",
        )
        mensagens.append({"role": "assistant", "content": bruto})
        mensagens.append({
            "role": "user",
            "content": (
                f"{erro}\nReturn ONLY the complete corrected JSON object, "
                "with the same shape and every required field. Do not include reasoning."
            ),
        })
        bruto, uso = _chamar_m4_api(
            mensagens, key, temperature=0.3,
            max_tokens=_PLANO_MAX_TOKENS, timeout=_PLANO_TIMEOUT_S,
        )
        usos.append({**uso, "etapa": "plano_visual_correcao"})
        (pasta / "remotion_m4_raw-plano_visual-2.txt").write_text(
            bruto, encoding="utf-8",
        )
        try:
            plano = _extrair_plano(bruto)
            _validar_plano(plano, total_frames)
            _validar_exigencias_de_historia(plano)
        except RuntimeError as erro_final:
            raise RuntimeError(
                f"{erro_final} (finish_reason={uso.get('finish_reason')})"
            ) from None
    return plano, usos


def _plano_em_formato_antigo(plano: Any) -> bool:
    """Plano da geração anterior ao formato de batidas (ato sem `batidas`)."""
    if not isinstance(plano, dict):
        return False
    atos = plano.get("atos")
    if not isinstance(atos, list):
        return False
    return any(isinstance(ato, dict) and "batidas" not in ato for ato in atos)


def _plano_anterior_as_regras_de_historia(plano: Any) -> bool:
    """Plano salvo antes da rodada de poses da ameaca, composicao e grafico."""
    if not isinstance(plano, dict):
        return False
    if "ameaca_descricao" not in plano:
        return True
    recortes = plano.get("recortes")
    if isinstance(recortes, list):
        ameacas = [
            r for r in recortes
            if isinstance(r, dict) and r.get("ameaca") is True
        ]
        if ameacas and all("pose" not in r for r in ameacas):
            return True
    atos = plano.get("atos")
    if isinstance(atos, list):
        batidas = [
            b for ato in atos if isinstance(ato, dict)
            for b in (ato.get("batidas") or []) if isinstance(b, dict)
        ]
        if batidas and all("composicao" not in b for b in batidas):
            return True
    return False


def _carregar_ou_gerar_plano(
    pasta: str | Path,
    roteiro: dict[str, Any],
    captions: list[dict[str, Any]],
    total_frames: int,
    key: str,
) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    """Reaproveita `plano_visual.json` da pasta; so chama o M4 quando ele falta.

    Plano persistido no formato antigo (atos sem `batidas` ou anterior as regras
    de historia) e apagado e gerado de novo; os `recorte-*.png`/`fundo-*.png` ja
    em disco continuam valendo quando o id do plano novo coincide. Qualquer outra
    invalidez segue erro.
    """
    caminho = Path(pasta) / "plano_visual.json"
    if caminho.is_file():
        try:
            plano = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError) as erro:
            raise RuntimeError(f"plano_visual.json ilegivel: {erro}") from None
        try:
            _validar_plano(plano, total_frames, minimo=4)
        except RuntimeError:
            if not _plano_em_formato_antigo(plano):
                raise
            print("Aviso: plano_visual.json no formato antigo (sem batidas); gerando de novo",
                  flush=True)
            caminho.unlink(missing_ok=True)
        else:
            try:
                _validar_exigencias_de_historia(plano, apos_descarte=True)
            except RuntimeError:
                if not _plano_anterior_as_regras_de_historia(plano):
                    raise
                print("Aviso: plano_visual.json anterior as regras de poses da ameaca, "
                      "composicao e grafico; gerando de novo", flush=True)
                caminho.unlink(missing_ok=True)
            else:
                return plano, None
    plano, usos_plano = gerar_plano_visual(roteiro, captions, total_frames, key, pasta=pasta)
    caminho.write_text(json.dumps(plano, ensure_ascii=False, indent=2), encoding="utf-8")
    return plano, usos_plano


def _falas_do_ato(ato: dict[str, Any], captions: list[dict[str, Any]]) -> str:
    textos = [
        str(cue.get("text") or "")
        for cue in captions
        if ato["inicio_frame"] <= int(cue.get("startFrame") or 0) < ato["fim_frame"]
    ]
    return " ".join(t for t in textos if t).strip()


def _direcao_criativa(plano: dict[str, Any], captions: list[dict[str, Any]]) -> str:
    linhas: list[str] = []
    recortes_por_id = {
        item["id"]: item for item in plano.get("recortes") or []
    }
    for numero, ato in enumerate(plano["atos"], 1):
        inicio, fim = ato["inicio_frame"], ato["fim_frame"]
        falas = _falas_do_ato(ato, captions)
        extras = [f"palette `{ato['paleta']}`"]
        extras.append(
            f"background `{ato['fundo_id']}`" if ato.get("fundo_id")
            else "solid palette background"
        )
        if ato.get("titulo"):
            extras.append(f'KineticTitle "{ato["titulo"]}"')
        linha = (
            f"- **Act {numero} (frames {inicio}-{fim}, {inicio / FPS:.1f}s-{fim / FPS:.1f}s)**: "
            f'"{falas}"\n  - ' + "; ".join(extras) + "."
        )
        linhas.append(linha)
        for indice, batida in enumerate(ato["batidas"], 1):
            b_inicio, b_fim = batida["inicio_frame"], batida["fim_frame"]
            partes = [
                f"Beat {indice} (frames {b_inicio}-{b_fim}, "
                f"{batida['escala']}/{batida['entrada']}): cutout `{batida['recorte']}`"
            ]
            if batida.get("composicao"):
                partes.append(f"composition `{batida['composicao']}`")
            recorte = recortes_por_id.get(batida["recorte"]) or {}
            if recorte.get("ameaca") is True and recorte.get("pose"):
                partes.append(f"threat pose `{recorte['pose']}`")
            if batida.get("apoio"):
                partes.append("support cutouts " + ", ".join(
                    f"`{aid}`" for aid in batida["apoio"]))
            if batida.get("documento"):
                partes.append(f'DocumentCard "{batida["documento"]}"')
            if batida.get("carimbo"):
                partes.append(f'ChalkStamp "{batida["carimbo"]}"')
            if batida.get("grafico"):
                grafico = batida["grafico"]
                rotulos = ", ".join(grafico.get("rotulos") or [])
                valor = grafico.get("valor")
                partes.append(
                    f'ExplainerGraphic type `{grafico["tipo"]}` labels [{rotulos}]'
                    + (f" value `{valor}`" if valor is not None else "")
                )
            if batida.get("sfx"):
                partes.append("sfx " + ", ".join(
                    f'{efeito["arquivo"]}@{efeito["frame"]}' for efeito in batida["sfx"]))
            linhas.append("  - " + "; ".join(partes) + ".")
    return "\n".join(linhas)


def _avancar_literal_ou_comentario(codigo: str, i: int) -> int:
    """Se `codigo[i:]` abre string ou comentario TS, devolve o indice logo apos o fecho."""
    n = len(codigo)
    ch = codigo[i]
    if ch in ("'", '"', "`"):
        j = i + 1
        while j < n:
            if codigo[j] == "\\":
                j += 2
                continue
            if codigo[j] == ch:
                return j + 1
            j += 1
        return n
    if ch == "/" and i + 1 < n:
        prox = codigo[i + 1]
        if prox == "/":
            fim = codigo.find("\n", i + 2)
            return n if fim == -1 else fim + 1
        if prox == "*":
            fim = codigo.find("*/", i + 2)
            return n if fim == -1 else fim + 2
    return i


def _resumo_api_horror_kit(codigo: str) -> str:
    """Extrai apenas as declaracoes exportadas e JSDocs curtos de `HorrorKit.tsx`.

    Mantem 100% dos tipos, interfaces, constantes, funcoes e assinaturas de props
    dos componentes necessarios para o `Episode.tsx` compilar no `tsc`, sem enviar
    as implementacoes JSX/SVG no prompt.
    """
    n = len(codigo)
    blocos: list[str] = []
    jsdoc_pendente: str | None = None
    i = 0

    def _emitir(declaracao: str) -> None:
        nonlocal jsdoc_pendente
        texto = declaracao.strip()
        if not texto:
            jsdoc_pendente = None
            return
        if jsdoc_pendente:
            blocos.append(f"{jsdoc_pendente}\n{texto}")
            jsdoc_pendente = None
        else:
            blocos.append(texto)

    def _pular_bloco_balanceado(pos: int, abre: str, fecha: str) -> int:
        prof = 0
        j = pos
        while j < n:
            pulado = _avancar_literal_ou_comentario(codigo, j)
            if pulado != j:
                j = pulado
                continue
            if codigo[j] == abre:
                prof += 1
            elif codigo[j] == fecha:
                prof -= 1
                if prof == 0:
                    return j + 1
            j += 1
        return n

    def _fim_declaracao(pos: int) -> int:
        prof_ch = prof_par = prof_col = 0
        j = pos
        while j < n:
            pulado = _avancar_literal_ou_comentario(codigo, j)
            if pulado != j:
                j = pulado
                continue
            c = codigo[j]
            if c == "{":
                prof_ch += 1
            elif c == "}":
                prof_ch = max(0, prof_ch - 1)
            elif c == "(":
                prof_par += 1
            elif c == ")":
                prof_par = max(0, prof_par - 1)
            elif c == "[":
                prof_col += 1
            elif c == "]":
                prof_col = max(0, prof_col - 1)
            elif c == ";" and prof_ch == 0 and prof_par == 0 and prof_col == 0:
                return j + 1
            j += 1
        return n

    while i < n:
        # Processa apenas no inicio de linha (declaracoes de nivel superior).
        if codigo[i] in (" ", "\t", "\r", "\n"):
            i += 1
            continue

        # Comentario JSDoc /** ... */ no nivel superior
        if codigo.startswith("/**", i):
            fim = codigo.find("*/", i + 3)
            if fim == -1:
                break
            jsdoc = codigo[i:fim + 2].strip()
            jsdoc_pendente = jsdoc if len(jsdoc) <= 240 else None
            i = fim + 2
            continue

        # Comentario de linha ou bloco comum: ignora (limpa jsdoc se houver codigo)
        if codigo.startswith("//", i) or codigo.startswith("/*", i):
            i = _avancar_literal_ou_comentario(codigo, i)
            continue

        # Apenas declaracoes `export ` no nivel superior
        if not codigo.startswith("export ", i):
            jsdoc_pendente = None
            # Pula ate o fim desta linha (ou bloco balanceado) para nao pescar exports aninhados
            fim_linha = codigo.find("\n", i)
            i = n if fim_linha == -1 else fim_linha + 1
            continue

        if codigo.startswith("export type ", i):
            fim = _fim_declaracao(i)
            _emitir(codigo[i:fim])
            i = fim
            continue

        if codigo.startswith("export interface ", i):
            abre = codigo.find("{", i)
            if abre == -1:
                fim = _fim_declaracao(i)
                _emitir(codigo[i:fim])
                i = fim
            else:
                fim = _pular_bloco_balanceado(abre, "{", "}")
                _emitir(codigo[i:fim])
                i = fim
            continue

        if codigo.startswith("export function ", i):
            abre_par = codigo.find("(", i)
            if abre_par == -1:
                fim = _fim_declaracao(i)
                _emitir(codigo[i:fim])
                i = fim
                continue
            apos_par = _pular_bloco_balanceado(abre_par, "(", ")")
            j = apos_par
            prof_ch = prof_par = prof_ang = prof_col = 0
            ultimo_nao_ws = ")"
            corpo_inicio = -1
            while j < n:
                pulado = _avancar_literal_ou_comentario(codigo, j)
                if pulado != j:
                    j = pulado
                    continue
                c = codigo[j]
                if c in (" ", "\t", "\r", "\n"):
                    j += 1
                    continue
                if (
                    c == "{"
                    and prof_ch == 0 and prof_par == 0 and prof_ang == 0 and prof_col == 0
                    and ultimo_nao_ws not in (":", "|", "&", "=", "?", ",", "(", "[", "<")
                ):
                    corpo_inicio = j
                    break
                if c == "{":
                    prof_ch += 1
                elif c == "}":
                    prof_ch = max(0, prof_ch - 1)
                elif c == "(":
                    prof_par += 1
                elif c == ")":
                    prof_par = max(0, prof_par - 1)
                elif c == "[":
                    prof_col += 1
                elif c == "]":
                    prof_col = max(0, prof_col - 1)
                elif c == "<":
                    prof_ang += 1
                elif c == ">" and codigo[j - 1] != "=":
                    prof_ang = max(0, prof_ang - 1)
                ultimo_nao_ws = c
                j += 1
            if corpo_inicio != -1:
                _emitir(codigo[i:corpo_inicio].rstrip() + ";")
                i = _pular_bloco_balanceado(corpo_inicio, "{", "}")
            else:
                fim = _fim_declaracao(i)
                _emitir(codigo[i:fim])
                i = fim
            continue

        if codigo.startswith("export const ", i):
            fim = _fim_declaracao(i)
            decl = codigo[i:fim]
            # Procura `:` e `=` no nivel 0 (fora de <>, {}, (), []).
            prof_ch = prof_par = prof_ang = prof_col = 0
            pos_dois_pontos = -1
            pos_igual = -1
            pos_seta = -1
            j = 0
            m = len(decl)
            while j < m:
                pulado = _avancar_literal_ou_comentario(decl, j)
                if pulado != j:
                    j = pulado
                    continue
                c = decl[j]
                prox = decl[j + 1] if j + 1 < m else ""
                if c == "{":
                    prof_ch += 1
                elif c == "}":
                    prof_ch = max(0, prof_ch - 1)
                elif c == "(":
                    prof_par += 1
                elif c == ")":
                    prof_par = max(0, prof_par - 1)
                elif c == "[":
                    prof_col += 1
                elif c == "]":
                    prof_col = max(0, prof_col - 1)
                elif c == "<":
                    prof_ang += 1
                elif c == ">" and (j == 0 or decl[j - 1] != "="):
                    prof_ang = max(0, prof_ang - 1)
                elif prof_ch == 0 and prof_par == 0 and prof_ang == 0 and prof_col == 0:
                    if c == ":" and pos_dois_pontos == -1 and pos_igual == -1:
                        pos_dois_pontos = j
                    elif c == "=" and prox not in ("=", ">") and (j == 0 or decl[j - 1] not in ("=", "!", "<", ">")):
                        if pos_igual == -1:
                            pos_igual = j
                    elif c == "=" and prox == ">" and pos_igual != -1 and pos_seta == -1:
                        pos_seta = j
                        j += 2
                        continue
                j += 1

            if pos_dois_pontos != -1 and pos_igual != -1:
                # Ex.: `export const Stage: React.FC<{ ... }> = (...) => { ... };`
                _emitir(decl[:pos_igual].rstrip() + ";")
            elif pos_seta != -1:
                # Ex.: `export const limitar = (valor: number, ...): number => ...;`
                _emitir(decl[:pos_seta].rstrip() + " => ...;")
            elif pos_igual != -1 and decl[pos_igual + 1:].lstrip().startswith("{") and decl.count("\n") > 3:
                # Objeto literal grande: mantem apenas a cabeca + chaves de topo.
                cabeca = decl[:pos_igual].rstrip()
                corpo_obj = decl[pos_igual + 1:].lstrip()
                chaves = re.findall(r"^\s{2}([A-Za-z0-9_]+)\s*:", corpo_obj, flags=re.M)
                resumo_chaves = ", ".join(chaves)
                _emitir(f"{cabeca} = {{ {resumo_chaves} }};" if resumo_chaves else f"{cabeca} = {{ ... }};")
            else:
                _emitir(decl)
            i = fim
            continue

        # Outro export generico
        fim = _fim_declaracao(i)
        _emitir(codigo[i:fim])
        i = fim

    return "\n\n".join(blocos)


def _montar_prompts_m4(
    roteiro: dict[str, Any],
    captions: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    plano: dict[str, Any],
    total_frames: int,
    kit_code: str,
    tem_capa: bool,
) -> tuple[str, str]:
    capa_regra = (
        "6. The frame 0 is already covered by a full-screen cover image composed in the root; "
        "you do not draw or import it. Keep the visual stage readable when it is behind the cover.\n"
        if tem_capa else ""
    )
    system_prompt = (
        "You are an elite horror motion-graphics director and Remotion (React + TypeScript) engineer.\n"
        "You design 9:16 (1080x1920, 30fps) dark folklore dossier shorts in the style of Legends in Ink:\n"
        "layered cutout cards/stickers with spring physics, kinetic Bebas Neue titles with crimson SVG underlines,\n"
        "dark dossier document cards, chalk/stamp effects, palette flips (pitch noir <-> dark aged sepia paper <-> dark crimson),\n"
        "impact flashes, and frame-accurate SFX.\n\n"
        "THE COMPOSITOR ALREADY OWNS THREE LAYERS (composed in the root, not in your file):\n"
        "- the narration track (`audio/narracao.mp3`) is already played by the root;\n"
        "- the synced word captions (`SyncedCaptions` over `captions.json`) are already rendered by the root;\n"
        "- the frame 0 is covered by the channel cover when it exists.\n"
        "Do NOT add narration audio, do NOT import or render `SyncedCaptions`, do NOT render the cover.\n\n"
        "STRICT RULES:\n"
        "1. Output ONLY valid, self-contained TypeScript/TSX inside a single ```tsx ... ``` block for `src/Episode.tsx`.\n"
        "2. Export `export const Episode: React.FC = () => { ... }`.\n"
        '3. Import ONLY from `"react"`, `"remotion"`, and `"./components/HorrorKit"`.\n'
        '   From `"remotion"`, import only: `AbsoluteFill`, `Audio`, `Sequence`, `staticFile`, `useCurrentFrame`, `interpolate`, `spring`, `useVideoConfig`.\n'
        f"4. Total duration is {total_frames} frames ({total_frames / FPS:.2f}s at {FPS}fps).\n"
        "5. Audio: ONLY short SFX via `<Audio src={staticFile(\"sfx/drone.mp3\")} volume={0.28} />` and\n"
        "   `<Sequence from={FRAME} durationInFrames={...}>` triggers: `sfx/boom.mp3` (36f), `sfx/knock.mp3` (45f),\n"
        "   `sfx/whoosh.mp3` (15f), `sfx/ring.mp3` (66f). Never add the narration track.\n"
        f"{capa_regra}"
        "7. Beats & Layout (1080x1920):\n"
        "   - Titles are clamped by the kit to the header band `y=250..360` (pass `y={250}` or omit "
        "`y`; never place a title above that band).\n"
        "   - ONE beat = ONE `<Sequence>` covering exactly the beat frames, with that beat's cutout visible "
        "from its first to its last frame: the stage is NEVER left without a cutout.\n"
        "   - `CutoutSticker` width follows the beat scale: `hero` between 620 and 780; `apoio` between 420 and 560.\n"
        "   - Translate the beat `composition` into the layout:\n"
        "     * `solo_close`: only the main cutout, big (width 680-780), centered, no support.\n"
        "     * `lado_a_lado`: main cutout and the one support side by side, main slightly larger, faces visible, no overlap.\n"
        "     * `entrada_lateral`: only the main cutout, entering from the side (`from=\"left\"` or `from=\"right\"`), wide and low in the stage.\n"
        "     * `objeto_frente`: the support object in the foreground (larger, lower, partially in front) while the main figure stands behind it.\n"
        "     * `trio`: main cutout centered and larger, the two supports flanking it at supporting scale, never covering its face.\n"
        "   - A beat's `apoio` list (0-2 cutouts) shows them at supporting "
        "scale (width 420-560), placed asymmetrically and never covering the main cutout's face.\n"
        "   - Center the stage between `y={620}` and `y={1120}` so stickers NEVER overlap top titles or bottom captions.\n"
        "   - LEAVE THE CAPTION BAND FREE: no text, sticker or card below `y >= 1230` (the root burns the synced captions there).\n"
        "   - The act palette commands the background: `noir` near black; `paper` warm dark sepia paper (#1E1914); `crimson` deep blood red.\n"
        "   - `ChalkStamp` only in a beat without a `DocumentCard`, never over the cutout: it owns the "
        "band y=250..360 right below the title (default y=330; the kit clamps it there and shrinks the font to fit "
        "x=64..1016, so never place it elsewhere). When a beat also shows a `KineticTitle`, pass "
        "`abaixoDoTitulo` to `ChalkStamp`: the kit stacks it at y>=376 below the title (never overlapping it). "
        "On a beat with a `ChalkStamp`, NO cutout starts above "
        "y=400: `CutoutSticker` `y` is the vertical center, so place cutouts low enough (`y` >= 820 for tall "
        "figures, top edge always >= 400) on every cutout of that beat (main and supports), and always render "
        "the stamp AFTER the beat's cutouts so its z-index stays above every sticker.\n"
        "   - `DocumentCard` renders above every cutout (its kit z-index is between the cutouts and the "
        "stamp), so a cutout can never cover the card text; still keep it in the y<=1240 band and render "
        "it after the beat's cutouts.\n"
        "   - A beat with `grafico` gives the graphic a dedicated band: render `ExplainerGraphic` with `width` "
        "between 760 and 920, centered horizontally (`x={540}`) in the upper half or center (`y` around 560-720), "
        "and place the beat's cutout at supporting size (`width` 440 to 540) below it or in a lower corner, never "
        "overlapping the graphic and above `y < 1230`. The graphic must explain the spoken line and must NOT repeat "
        "the caption text. Types: `relogio` (hands animate to the given time), `contagem` (number counts up to N), "
        "`linha_do_tempo` (dots and labels enter in sequence), `mapa` (simple outline, pulsing pin and place label), "
        "`diagrama` (2-4 items with a simple icon and label). Pass `tipo`, `rotulos` and `valor` from the plan.\n"
        "   - FINALE: on the LAST beat of the episode, render the closing threat cutout (`revelacao` or `close_rosto`) "
        "alone and centered with `CutoutSticker` `width` of at least 820 (820-940, or extreme close-up).\n"
        "   - HARD CUTS BETWEEN BEATS: every beat transition MUST produce a strong, detectable visual cut so there is "
        "never a long static stretch. Alternate the cutout's side/entry or scale dramatically on every beat change, "
        "shift or zoom the background between beats, and import and render `<ImpactFlash atFrames={...} />` "
        "(2 to 3 frames) on every threat pose change and act change.\n"
        "   - Follow the plan's beats exactly (frames, cutout, apoio, composition, scale, entry, "
        "document/stamp/graphic, SFX). Do not invent other beats.\n"
        "7b. PILOT-GRADE MOTION GRAPHICS CRAFT (the approved pilot is the bar):\n"
        "   a) NO generic PowerPoint: do NOT write one static `const BEATS = [...]` array rendered by a "
        "mechanical `<BeatView />` that wipes everything every 2s. Compose narrative act components "
        "(`ActOne`, `ActTwo`, ...) where cutouts, `EvidenceTag`, `DocumentCard` and graphics enter with "
        "`enterFrame` synced to the spoken line and accumulate/interact in a continuous scene (still "
        "respecting each beat's cuts and palette changes).\n"
        "   b) Dynamic editorial titles with `kicker`: inside every act, update the `KineticTitle` with a "
        "crimson `kicker` + strong `title` on each narrative turn (2-3 titles per act, never frozen 15s "
        "on one generic label).\n"
        "   c) Sound married to the visual on the SAME frame: for every `sfx/knock.mp3` and `sfx/boom.mp3` "
        "hit, fire `<SoundBurst atFrames={[...]} label=\"...\" />` + `shakeAtFrames` on `Stage` + "
        "`<ImpactFlash />` on the same frame as the audio.\n"
        "   d) Editorial contrast: alternate a light `DocumentCard` (`dark={false}`, cream paper "
        "`#E5DCC8`) in dossier/evidence moments with `dark={true}` in the dark scenes, and use "
        "`<EvidenceTag />` (2-4 per episode) to mark story facts/evidence.\n"
        "   e) Bespoke story SVG effects: build 2-4 small animated SVG components specific to this story "
        "inside `Episode.tsx` (e.g. dashed line linking places/objects, falling particles, time/gaze "
        "marker, silhouette crossing), synced to the narration line.\n"
        "   f) Strong visual presence (occupancy >= 35%): prefer generous `hero` cutouts (near 740-780 px, "
        "and 820-940 px in the finale) and `apoio` at 480-560 px, avoiding big empty black areas.\n"
        "8. Use ONLY asset filenames listed in the provided assets manifest. Strict TypeScript must pass with zero errors.\n"
    )

    cenas_resumo = [
        {"cena": i + 1, "fala": c.get("fala", "")}
        for i, c in enumerate(roteiro.get("cenas") or [])
    ]
    kit_resumo = _resumo_api_horror_kit(kit_code) or kit_code
    user_prompt = (
        f'Create `src/Episode.tsx` for this {total_frames / FPS:.2f}s ({total_frames} frames @ {FPS}fps) '
        f'folklore horror short: "{roteiro.get("titulo", "Folklore Horror")}".\n\n'
        f"### Script Scenes:\n{json.dumps(cenas_resumo, ensure_ascii=False, indent=2)}\n\n"
        f"### Available Assets (pass `file` to `src`/`bgImage`):\n{json.dumps(assets, indent=2)}\n\n"
        f"### Voice Captions timing (already rendered by the root; use only to sync visual beats):\n"
        f"{json.dumps(captions, ensure_ascii=False, indent=2)}\n\n"
        f"### Creative Direction:\n{_direcao_criativa(plano, captions)}\n\n"
        f"### Available Components in `./components/HorrorKit.tsx` (exported API):\n```tsx\n{kit_resumo}\n```\n\n"
        "Write the complete, polished `src/Episode.tsx` now."
    )
    return system_prompt, user_prompt


def _root_tsx(total_frames: int, tem_capa: bool) -> str:
    """Root deterministico: Episode (visual/SFX do M4) + narracao + legendas + capa."""
    imports = 'import React from "react";\n'
    imports += 'import { AbsoluteFill, Audio, Composition, staticFile } from "remotion";\n'
    imports += 'import { Episode } from "./Episode";\n'
    imports += 'import { SyncedCaptions'
    imports += ', Frame0Cover' if tem_capa else ""
    imports += ' } from "./components/HorrorKit";\n'
    imports += 'import captionsData from "./captions.json";\n\n'
    capa = (
        '    <Frame0Cover src="assets/capa.jpg" />\n' if tem_capa else ""
    )
    return (
        imports
        + "const Layers: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        "    <Episode />\n"
        '    <Audio src={staticFile("audio/narracao.mp3")} volume={1} />\n'
        "    <SyncedCaptions cues={captionsData} />\n"
        f"{capa}"
        "  </AbsoluteFill>\n"
        ");\n\n"
        "export const RemotionRoot: React.FC = () => (\n"
        "  <Composition\n"
        '    id="DramaMuseEpisode"\n'
        "    component={Layers}\n"
        f"    durationInFrames={{{total_frames}}}\n"
        f"    fps={{{FPS}}}\n"
        f"    width={{{WIDTH}}}\n"
        f"    height={{{HEIGHT}}}\n"
        "  />\n"
        ");\n"
    )


def _dependencias_sincronizadas(work_dir: Path) -> bool:
    """Carimbo dentro de node_modules confere E o binario do remotion existe."""
    from .remotion_executor import kit_instalado

    return kit_instalado(work_dir, _sha256_arquivo(KIT_DIR / "package-lock.json"))


def preparar_workspace_remotion(
    work_dir: Path, total_frames: int, tem_capa: bool = False,
) -> None:
    """Sincroniza o kit Remotion versionado + fontes oficiais no cache de runtime.

    `npm ci` roda so quando o sha256 do `package-lock.json` muda (carimbo
    `node_modules/.dramamuse-lock.sha256`); o lock do workspace fica em `_trava`.
    """
    from .remotion_executor import gravar_carimbo

    (work_dir / "src/components").mkdir(parents=True, exist_ok=True)
    (work_dir / "public/fonts").mkdir(parents=True, exist_ok=True)
    (work_dir / "public/audio").mkdir(parents=True, exist_ok=True)
    (work_dir / "out").mkdir(parents=True, exist_ok=True)

    for rel in (
        "package.json", "package-lock.json", "tsconfig.json",
        "src/index.ts", "src/components/HorrorKit.tsx",
    ):
        shutil.copy2(KIT_DIR / rel, work_dir / rel)

    for fonte in ("BebasNeue-Regular.ttf", "Montserrat-ExtraBold.ttf"):
        src_f = FONTES_DIR / fonte
        if src_f.is_file():
            shutil.copy2(src_f, work_dir / "public/fonts" / fonte)

    (work_dir / "src/Root.tsx").write_text(
        _root_tsx(total_frames, tem_capa), encoding="utf-8",
    )

    if not _dependencias_sincronizadas(work_dir):
        rodar_comando(
            ["npm", "ci", "--no-audit", "--no-fund"],
            cwd=str(work_dir),
            timeout=600,
            o_que="npm ci na VPS",
        )
        gravar_carimbo(work_dir, _sha256_arquivo(KIT_DIR / "package-lock.json"))


def finalizar_mp4_com_audio(
    remotion_mp4: str | Path,
    destino: str | Path,
    *,
    bgm: str | None = None,
    total_s: float | None = None,
) -> str:
    """Mixa a trilha com ducking do `render.filtro_audio`, normaliza LUFS e aplica faststart.

    O audio do mp4 do Remotion (narracao + SFX) entra como voz no mesmo grafo do
    caminho ffmpeg, entao o checker `trilha` do `--verificar` (pausas mudas < -45 dB)
    e o alvo de LUFS continuam iguais.
    """
    from . import render

    remotion_mp4 = str(remotion_mp4)
    destino = str(destino)
    tmp_out = f"{destino}.tmp.mp4"
    total = float(total_s) if total_s and total_s > 0 else _duracao_media(remotion_mp4)
    try:
        if bgm and os.path.isfile(bgm):
            grafo = render.filtro_audio(
                total, idx_voz=0, idx_trilha=1,
                loudnorm="loudnorm=I=-14:TP=-1.5:LRA=11",
            )
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", remotion_mp4,
                "-i", bgm,
                "-filter_complex", grafo,
                "-map", "0:v:0", "-map", "[a]",
                "-c:v", "copy", *render.ARGS_MP4_FINAL, "-shortest",
                tmp_out,
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", remotion_mp4,
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:v", "copy", *render.ARGS_MP4_FINAL,
                # O loudnorm acrescenta ~0,1 s de padding no fim; corta no
                # relogio do video para a duracao nao mudar.
                "-t", f"{total:.3f}",
                tmp_out,
            ]
        rodar_comando(cmd, timeout=600, o_que="mixar áudio do Remotion")
        tamanho = os.path.getsize(tmp_out)
        if tamanho == 0:
            raise RuntimeError("MP4 final do Remotion vazio")
        if tamanho > 90_000_000:
            raise RuntimeError(
                f"MP4 final do Remotion tem {tamanho} bytes e excede o limite de 90 MB"
            )
        os.replace(tmp_out, destino)
    finally:
        if os.path.exists(tmp_out):
            os.unlink(tmp_out)
    return destino


def _rodar_tsc(work_dir: Path) -> subprocess.CompletedProcess[str]:
    return rodar_comando(
        ["npx", "--no-install", "tsc", "--noEmit"],
        cwd=str(work_dir),
        timeout=180,
        o_que="tsc do Remotion",
        check=False,
    )


def _frames_de_amostra(total_frames: int, n: int = 4) -> list[int]:
    """Frames espalhados (20%, 40%, 60%, 80%), evitando o frame 0 coberto pela capa."""
    return [max(1, min(total_frames - 1, int(total_frames * (i + 1) / (n + 1))))
            for i in range(n)]


def _renderizar_stills(work_dir: Path, total_frames: int, n: int = 4) -> list[Path]:
    stills_dir = work_dir / "out/stills"
    if stills_dir.exists():
        shutil.rmtree(stills_dir)
    stills_dir.mkdir(parents=True, exist_ok=True)
    arquivos: list[Path] = []
    for frame in _frames_de_amostra(total_frames, n):
        destino = stills_dir / f"frame_{frame}.png"
        rodar_comando(
            ["timeout", "-k", "10s", "285s", "npx", "--no-install",
             "remotion", "still", "src/index.ts", "DramaMuseEpisode",
             str(destino), f"--frame={frame}", "--log=error"],
            cwd=str(work_dir),
            timeout=300,
            o_que="remotion still",
        )
        arquivos.append(destino)
    return [p for p in arquivos if p.is_file()]


def _prompt_revisao(tsx: str) -> str:
    return (
        "You are reviewing 4 rendered 9:16 frames from our Remotion horror short `src/Episode.tsx`. "
        "The root already burns the synced captions in the band below y=1230 and covers frame 0 with the cover, "
        "so judge only the visual stage (titles, stickers, cards). Inspect each frame for:\n"
        "1. Overlapping text or stickers colliding with the bottom caption band.\n"
        "2. Clipped titles or unreadable low-contrast text.\n"
        "3. Stickers looking too small, cut off at screen edges, or visually cluttered.\n\n"
        "If all 4 frames look clean, balanced, and studio-grade, reply with ONLY the word `OK` "
        "followed by a 2-sentence critique.\n"
        "If there is a real layout issue, briefly list what is wrong and output the COMPLETE fixed "
        "`src/Episode.tsx` inside a ```tsx ... ``` code fence.\n\n"
        f"Current `src/Episode.tsx`:\n```tsx\n{tsx}\n```"
    )


def _codificar_still_revisao(
    caminho: Path, *, largura_max: int = 540, qualidade: int = 82,
) -> str:
    """Redimensiona still para largura maxima `largura_max` e codifica em JPEG base64."""
    with Image.open(caminho) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if w > largura_max:
            nova_altura = max(1, int(round(h * (largura_max / w))))
            rgb = rgb.resize((largura_max, nova_altura), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=qualidade, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _revisar_visual(
    work_dir: Path, episode_tsx: Path, key: str, total_frames: int, pasta: Path, n: int = 4,
) -> dict[str, Any]:
    """Manda 4 stills ao M4 e aplica o TSX corrigido so se ele passar no tsc."""
    stills = _renderizar_stills(work_dir, total_frames, n)
    if len(stills) != n:
        raise RuntimeError("revisao visual Remotion sem todos os quadros")
    anterior = episode_tsx.read_text(encoding="utf-8")
    partes: list[dict[str, Any]] = [{"type": "text", "text": _prompt_revisao(anterior)}]
    for sf in stills:
        b64 = _codificar_still_revisao(sf)
        partes.append({"type": "text", "text": f"Frame: {sf.name}"})
        partes.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        })
    bruto, uso = _chamar_m4_api(
        [{"role": "user", "content": partes}], key,
        temperature=0.2, max_tokens=12000,
    )
    (pasta / "remotion_m4_raw-revisao_visual-1.txt").write_text(bruto, encoding="utf-8")
    corrigido = _extrair_tsx_opcional(bruto)
    aplicou = False
    if corrigido and len(corrigido) >= 200:
        corrigido = _injetar_abaixo_do_titulo(corrigido)
        episode_tsx.write_text(corrigido, encoding="utf-8")
        try:
            tsc = _rodar_tsc(work_dir)
            aplicou = tsc.returncode == 0
        except RuntimeError:
            aplicou = False
        if not aplicou:
            episode_tsx.write_text(anterior, encoding="utf-8")
    return {**uso, "etapa": "revisao_visual", "aplicou_correcao": aplicou}


_SFX_DURACOES: dict[str, int] = {
    "boom": 36,
    "knock": 45,
    "whoosh": 15,
    "ring": 66,
}
_SFX_VOLUMES: dict[str, float] = {
    "boom": 0.65,
    "knock": 0.7,
    "whoosh": 0.45,
    "ring": 0.35,
}


def _dividir_documento(texto: str) -> tuple[str, str, str | None]:
    """Extrai (label, quote, sublabel) do texto livre `documento` de uma batida."""
    limpo = texto.strip()
    if " — " in limpo:
        label, resto = limpo.split(" — ", 1)
        if " / " in resto:
            quote, sublabel = resto.split(" / ", 1)
            return label.strip() or "CASE FILE", quote.strip() or limpo, sublabel.strip() or None
        return label.strip() or "CASE FILE", resto.strip() or limpo, None
    if " / " in limpo:
        partes = [p.strip() for p in limpo.split(" / ", 2) if p.strip()]
        if len(partes) == 3:
            return partes[0], partes[1], partes[2]
        if len(partes) == 2:
            return "DOSSIER", partes[0], partes[1]
    return "CASE FILE", limpo or "CLASSIFIED", None


def _from_para_entrada(entrada: str, indice_batida: int, composicao: str) -> str:
    """Traduz `entrada` e `composicao` do plano para a prop `from` do CutoutSticker."""
    if composicao == "entrada_lateral":
        return "left" if indice_batida % 2 == 0 else "right"
    if entrada in ("slam", "zoom"):
        return "scale"
    if entrada == "slide":
        return "left" if indice_batida % 2 == 0 else "right"
    return "bottom"


def _caixa_elemento(
    x: float, y: float, largura: float, altura: float,
) -> tuple[float, float, float, float]:
    """Caixa (esquerda, topo, direita, base) de um elemento centrado em x/y."""
    return (x - largura / 2, y - altura / 2, x + largura / 2, y + altura / 2)


def _sobreposicao_fracao(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    """Area de intersecao sobre a area do menor elemento (0..1)."""
    largura = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    altura = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    intersecao = largura * altura
    menor = min(
        (a[2] - a[0]) * (a[3] - a[1]),
        (b[2] - b[0]) * (b[3] - b[1]),
    )
    return intersecao / menor if menor > 0 else 0.0


def _encaixar_x(x: float, largura: float) -> float:
    return min(
        max(x, MARGEM_X_RECORTE + largura / 2),
        WIDTH - MARGEM_X_RECORTE - largura / 2,
    )


def _encaixar_y(y: float, altura: float) -> float:
    faixa = FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO
    if altura >= faixa:
        return (FAIXA_PALCO_TOPO + FAIXA_PALCO_BASE) / 2
    return min(
        max(y, FAIXA_PALCO_TOPO + altura / 2),
        FAIXA_PALCO_BASE - altura / 2,
    )


def _altura_do_sticker(
    sticker: dict[str, Any],
    dimensoes: dict[str, tuple[int, int]] | None,
) -> float:
    """Altura renderizada do recorte; 1,25x a largura quando o asset e desconhecido."""
    info = (dimensoes or {}).get(str(sticker.get("_id") or ""))
    if info and info[0] > 0:
        return sticker["width"] * info[1] / info[0]
    return sticker["width"] * 1.25


def _resolver_colisoes(stickers: list[dict[str, Any]]) -> None:
    """Regra 1: dois elementos nunca se sobrepoem mais de 8%.

    O layout ja nasce separado; esta passada e a trava final. O elemento de
    menor zIndex (ou o posterior, no empate) e empurrado para o lado oposto ao
    centro do vizinho, sem sair da zona do palco.
    """
    for _ in range(8):
        mudou = False
        for i, primeiro in enumerate(stickers):
            for segundo in stickers[i + 1:]:
                a = _caixa_elemento(
                    primeiro["x"], primeiro["y"],
                    primeiro["width"], primeiro["height"],
                )
                b = _caixa_elemento(
                    segundo["x"], segundo["y"],
                    segundo["width"], segundo["height"],
                )
                if _sobreposicao_fracao(a, b) <= MAX_SOBREPOSICAO:
                    continue
                mover, outro = (
                    (segundo, primeiro)
                    if segundo["zIndex"] <= primeiro["zIndex"]
                    else (primeiro, segundo)
                )
                referencia = _caixa_elemento(
                    outro["x"], outro["y"], outro["width"], outro["height"],
                )
                direita = mover["x"] >= outro["x"]
                alvo_x = (
                    referencia[2] + mover["width"] / 2 + 8
                    if direita
                    else referencia[0] - mover["width"] / 2 - 8
                )
                alvo_x = _encaixar_x(alvo_x, mover["width"])
                if abs(alvo_x - mover["x"]) > 0.5:
                    mover["x"] = alvo_x
                    mudou = True
                else:
                    mover["y"] = _encaixar_y(
                        referencia[3] + mover["height"] / 2 + 8,
                        mover["height"],
                    )
                break
            if mudou:
                break
        if not mudou:
            break


def _finalizar_layout(
    stickers: list[dict[str, Any]],
    dimensoes: dict[str, tuple[int, int]] | None,
) -> list[dict[str, Any]]:
    """Aplica altura real e as zonas a cada sticker, depois resolve colisoes."""
    for sticker in stickers:
        if not sticker.get("height"):
            sticker["height"] = int(round(_altura_do_sticker(sticker, dimensoes)))
        sticker["height"] = int(round(sticker["height"]))
        sticker["x"] = _encaixar_x(sticker["x"], sticker["width"])
        sticker["y"] = _encaixar_y(sticker["y"], sticker["height"])
    _resolver_colisoes(stickers)
    return stickers


def _palavras_das_cues(captions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Palavras (inicio/fim) das cues do ASS, uma por quadro de inicio."""
    palavras: list[dict[str, Any]] = []
    for cue in captions or []:
        for palavra in cue.get("words") or []:
            texto = str(palavra.get("text") or "").strip()
            inicio = palavra.get("startFrame")
            if not texto or not isinstance(inicio, (int, float)):
                continue
            fim = palavra.get("endFrame")
            palavras.append({
                "text": texto,
                "startFrame": int(inicio),
                "endFrame": int(fim) if isinstance(fim, (int, float)) else int(inicio),
            })
    vistas: set[int] = set()
    saida: list[dict[str, Any]] = []
    for palavra in sorted(palavras, key=lambda p: p["startFrame"]):
        if palavra["startFrame"] in vistas:
            continue
        vistas.add(palavra["startFrame"])
        saida.append(palavra)
    return saida


def _palavras_enfatizadas(plano: dict[str, Any]) -> frozenset[str]:
    """Palavras que o plano destaca (titulo de ato, carimbo e documento)."""
    textos: list[str] = []
    for ato in plano.get("atos") or []:
        titulo = ato.get("titulo")
        if isinstance(titulo, str):
            textos.append(titulo)
        for batida in ato.get("batidas") or []:
            for campo in ("carimbo", "documento"):
                valor = batida.get(campo)
                if isinstance(valor, str):
                    textos.append(valor)
    palavras = set()
    for texto in textos:
        for bruto in texto.split():
            limpo = bruto.strip(".,!?;:—\"'()[]").lower()
            if len(limpo) > 2:
                palavras.add(limpo)
    return frozenset(palavras)


def _peso_palavra(palavra: dict[str, Any], enfatizadas: frozenset[str]) -> float:
    """Preferencia do corte: enfase do plano > palavra longa/substantivo."""
    limpo = str(palavra.get("text") or "").strip(".,!?;:—\"'()[]").lower()
    if not limpo:
        return -9.0
    peso = 0.0
    if limpo in enfatizadas:
        peso += 3.0
    if len(limpo) >= 8:
        peso += 2.0
    elif len(limpo) >= 6:
        peso += 1.0
    if limpo in _PALAVRAS_LIGACAO:
        peso -= 2.0
    return peso


def agendar_cortes(
    inicio_frame: int,
    fim_frame: int,
    palavras: list[dict[str, Any]],
    *,
    intervalo_max_s: float = INTERVALO_MAX_SEM_CORTE_S,
    espacamento_min_s: float = ESPACAMENTO_MIN_CORTE_S,
    enfatizadas: frozenset[str] | None = None,
    permitidos: list[tuple[int, int]] | None = None,
    fps: int = FPS,
) -> list[int]:
    """Frames de corte seco, sempre no inicio de uma palavra da legenda.

    O ritmo e global (o `--verificar` mede o video inteiro): a cada
    `intervalo_max_s` o kit procura a melhor palavra na vizinhanca do alvo
    (enfase do plano e palavras longas primeiro) e corta ali. Assim nenhum
    trecho fica mais de ~`intervalo_max_s` + meia janela sem corte, e o corte
    cai no tempo do ASS, colado na fala.
    """
    enfatizadas = enfatizadas or frozenset()
    fps_s = float(fps)
    intervalo = intervalo_max_s * fps_s
    minimo = espacamento_min_s * fps_s
    janela = intervalo * 0.35
    def _permitido(frame: int) -> bool:
        return not permitidos or any(
            inicio <= frame <= fim for inicio, fim in permitidos
        )

    candidatas = [
        p for p in palavras
        if inicio_frame < p["startFrame"] < fim_frame
        and _permitido(p["startFrame"])
    ]
    if not candidatas or intervalo < 1:
        return []
    cortes: list[int] = []
    alvo = float(inicio_frame) + intervalo
    anterior = float(inicio_frame)
    while alvo < fim_frame:
        vizinhas = [
            p for p in candidatas
            if p["startFrame"] - anterior >= minimo
            and abs(p["startFrame"] - alvo) <= janela
        ]
        if vizinhas:
            escolhida = max(
                vizinhas,
                key=lambda p: (
                    _peso_palavra(p, enfatizadas),
                    -abs(p["startFrame"] - alvo),
                ),
            )
        else:
            # Sem palavra perto do alvo: pega a mais proxima a frente para o
            # espacamento maximo nao estourar.
            adiante = [
                p for p in candidatas if p["startFrame"] - anterior >= minimo
            ]
            if not adiante:
                break
            escolhida = min(
                adiante,
                key=lambda p: (
                    abs(p["startFrame"] - alvo),
                    -_peso_palavra(p, enfatizadas),
                ),
            )
        corte = escolhida["startFrame"]
        if corte <= anterior:
            alvo += janela
            continue
        cortes.append(corte)
        anterior = float(corte)
        alvo = anterior + intervalo
    return cortes


def _intervalos_de_corte(atos: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Trechos onde um corte seco pode cair: dentro das batidas, longe das
    bordas (o corte de virada ja existe) e fora da janela do titulo do ato."""
    intervalos: list[tuple[int, int]] = []
    for ato in atos:
        ato_inicio = int(ato["inicio_frame"])
        batidas = ato.get("batidas") or []
        titulo = str(ato.get("titulo") or "").strip()
        primeira = batidas[0] if batidas else {}
        janela = 0
        if titulo and not primeira.get("carimbo"):
            hold = (
                TITULO_GANCHO_HOLD_FRAMES if ato_inicio == 0
                else TITULO_HOLD_FRAMES
            )
            janela = hold + TITULO_ENTRADA_QUADROS + TITULO_SAIDA_QUADROS
        for batida in batidas:
            inicio = max(
                int(batida["inicio_frame"]) + MARGEM_CORTE_BATIDA,
                ato_inicio + janela,
            )
            fim = int(batida["fim_frame"]) - MARGEM_CORTE_BATIDA
            if fim - inicio >= 6:
                intervalos.append((inicio, fim))
    return intervalos


def _caixa_visivel(sticker: dict[str, Any]) -> tuple[float, float, float, float]:
    """Caixa visivel (bbox do alfa) do recorte renderizado, em pixels."""
    return _caixa_elemento(
        float(sticker["x"]), float(sticker["y"]),
        float(sticker["width"]), float(sticker["height"]),
    )


def _colide_com(
    caixa: tuple[float, float, float, float],
    evitar: list[tuple[float, float, float, float]] | None,
) -> bool:
    """True se a caixa visivel encosta em cartao/grafico/carimbo/outro recorte."""
    for outra in evitar or ():
        largura = min(caixa[2], outra[2]) - max(caixa[0], outra[0])
        altura = min(caixa[3], outra[3]) - max(caixa[1], outra[1])
        if largura > FOLGA_COLISAO_REFORCO and altura > FOLGA_COLISAO_REFORCO:
            return True
    return False


def _afastar_das_caixas(
    caixa: tuple[float, float, float, float],
    largura: float,
    evitar: list[tuple[float, float, float, float]] | None,
    *,
    margem_x: float = MARGEM_X_RECORTE,
) -> float | None:
    """Empurra a caixa no eixo X para fora do cartao/grafico/carimbo.

    Devolve o novo centro ou `None` se nao ha posicao segura dentro da margem.
    """
    evitar = list(evitar or ())
    if not _colide_com(caixa, evitar):
        return (caixa[0] + caixa[2]) / 2
    meia = largura / 2
    centro = (caixa[0] + caixa[2]) / 2
    for _ in range(4):
        conflito = next(
            (
                outra for outra in evitar
                if min(caixa[2], outra[2]) - max(caixa[0], outra[0])
                > FOLGA_COLISAO_REFORCO
                and min(caixa[3], outra[3]) - max(caixa[1], outra[1])
                > FOLGA_COLISAO_REFORCO
            ),
            None,
        )
        if conflito is None:
            return centro
        candidatos = [
            conflito[2] + FOLGA_COLISAO_REFORCO + meia,
            conflito[0] - FOLGA_COLISAO_REFORCO - meia,
        ]
        validos = [
            valor for valor in candidatos
            if margem_x + meia - 0.01 <= valor <= WIDTH - margem_x - meia + 0.01
        ]
        if not validos:
            return None
        centro = min(validos, key=lambda valor: abs(valor - centro))
        caixa = _caixa_elemento(
            centro, (caixa[1] + caixa[3]) / 2, largura, caixa[3] - caixa[1],
        )
    return centro if not _colide_com(caixa, evitar) else None


def _ajustar_y_rotacao(
    caixa: dict[str, Any], topo_minimo: float,
) -> bool:
    """Fecha o centro vertical considerando a rotacao do retangulo.

    O kit gira o recorte em volta do centro; sem esta folga o canto de uma
    caixa larga sobe ~40 px e entra na faixa do cabecalho mesmo com o centro
    abaixo dela. Devolve False se nem a caixa mais alta couber nas faixas.
    """
    largura = float(caixa["width"])
    altura = float(caixa["height"])
    rad = (abs(float(caixa.get("rotateDeg") or 0)) + 1.6) * math.pi / 180
    meia_altura = (largura * math.sin(rad) + altura * math.cos(rad)) / 2
    minimo = topo_minimo + meia_altura
    maximo = BASE_MAXIMA_REENQUADRO - meia_altura
    if minimo - 0.01 > maximo:
        return False
    caixa["y"] = round(min(max(float(caixa["y"]), minimo), maximo), 2)
    return True


def _limitar_por_zona(
    largura: float, altura: float, topo_minimo: float, *,
    margem_x: float = MARGEM_X_RECORTE,
    rotate_deg: float = 0.0,
) -> tuple[float, float]:
    """Reduz a caixa ate caber entre a faixa do cabecalho e o palco (regra 1).

    A base nunca entra na faixa da legenda (`FAIXA_PALCO_BASE`) e a lateral
    respeita `margem_x` (24 px; o punch e sangria lateral declarada). A
    contagem usa o retangulo rotacionado: o canto inclinado sobe/desce mais que
    a caixa reta e nao pode cruzar as faixas.
    """
    rad = (abs(float(rotate_deg)) + 1.6) * math.pi / 180
    largura_efetiva = largura * math.cos(rad) + altura * math.sin(rad)
    altura_efetiva = largura * math.sin(rad) + altura * math.cos(rad)
    largura_maxima = WIDTH - 2 * margem_x
    altura_maxima = max(1.0, BASE_MAXIMA_REENQUADRO - topo_minimo)
    escala = min(1.0, largura_maxima / max(1.0, largura_efetiva),
                 altura_maxima / max(1.0, altura_efetiva))
    return largura * escala, altura * escala


def _reenquadrar_sticker(
    sticker: dict[str, Any],
    variante: str,
    topo_minimo: float = TOPO_MAXIMO_REENQUADRO,
    evitar: list[tuple[float, float, float, float]] | None = None,
) -> dict[str, Any] | None:
    """Caixa do mesmo recorte para o corte seco: punch (close do rosto), lado ou espelho.

    Muda a escala, o centro e (no "lado") o sinal da inclinacao; o corte e
    instantaneo no TSX, entao o espectador ve um reenquadramento e nao uma
    animacao. Nada de flash ou escurecimento.

    Rodada 8 (A): a caixa passa pelo clamp das zonas do layout normal. Se a
    caixa visivel encostar em cartao/grafico/carimbo (`evitar`) ou nao couber
    no palco, devolve `None` — quem chama tenta outra variante ou nao corta.
    """
    topo_minimo = max(float(topo_minimo), float(TOPO_MAXIMO_REENQUADRO))
    novo = dict(sticker)
    if variante == "punch":
        # Close do proprio recorte heroi (rodada 11): o PNG vira um quadro
        # fechado no rosto/topo do bbox do alfa (alphaBox recortado), entao o
        # corte troca a area da figura pelo close sem sair da historia. O topo
        # do recorte ancora logo abaixo do cabecalho; a base continua fora da
        # faixa da legenda. Sangria lateral declarada (margem 0): o close pode
        # sair pela borda, mas nunca corta as faixas verticais.
        alfa = sticker.get("alphaBox") or [0.0, 0.0, 1.0, 1.0]
        ax0, ay0, ax1, ay1 = (float(v) for v in alfa)
        vis_w, vis_h = max(0.05, ax1 - ax0), max(0.05, ay1 - ay0)
        fx0, fy0, fx1, fy1 = _PUNCH_FAIXA
        novo["alphaBox"] = [
            round(ax0 + fx0 * vis_w, 5), round(ay0 + fy0 * vis_h, 5),
            round(ax0 + fx1 * vis_w, 5), round(ay0 + fy1 * vis_h, 5),
        ]
        # Aspecto do recorte exibido = aspecto da janela cortada do bbox.
        aspecto = (
            float(sticker["width"]) * (fx1 - fx0)
            / max(1.0, float(sticker["height"]) * (fy1 - fy0))
        )
        altura = _PUNCH_ESCALA * float(sticker["height"])
        largura = altura * aspecto
        largura, altura = _limitar_por_zona(
            largura, altura, topo_minimo, margem_x=0.0,
            rotate_deg=float(novo.get("rotateDeg") or 0),
        )
        # Ancora no rosto: o recorte comeca no topo do palco (abaixo do
        # cabecalho) e o centro horizontal acompanha o heroi, podendo sangrar.
        x = min(max(float(sticker["x"]), 0.2 * WIDTH), 0.8 * WIDTH)
        novo.update({
            "x": round(x, 2),
            "y": round(topo_minimo + altura / 2, 2),
            "width": round(largura, 2),
            "height": round(altura, 2),
        })
        caixa = _caixa_visivel(novo)
        if _colide_com(caixa, evitar):
            x_novo = _afastar_das_caixas(
                caixa, largura, evitar, margem_x=0.0,
            )
            if x_novo is not None:
                novo["x"] = round(x_novo, 2)
            if _colide_com(_caixa_visivel(novo), evitar):
                # Close do rosto: em vez de desistir, desce para a maior faixa
                # livre abaixo do cartao/carimbo e cabe ali.
                topo_livre = max(
                    (
                        outra[3] + FOLGA_COLISAO_REFORCO + 8
                        for outra in (evitar or ())
                        if outra[3] < BASE_MAXIMA_REENQUADRO
                    ),
                    default=topo_minimo,
                )
                topo_livre = max(topo_livre, topo_minimo)
                disponivel = BASE_MAXIMA_REENQUADRO - topo_livre
                if disponivel < 0.45 * _PUNCH_ESCALA * float(sticker["height"]):
                    return None
                altura_livre = min(altura, disponivel)
                largura_livre = altura_livre * aspecto
                largura_livre, altura_livre = _limitar_por_zona(
                    largura_livre, altura_livre, topo_livre, margem_x=0.0,
                    rotate_deg=float(novo.get("rotateDeg") or 0),
                )
                novo.update({
                    "y": round(topo_livre + altura_livre / 2, 2),
                    "width": round(largura_livre, 2),
                    "height": round(altura_livre, 2),
                })
        if not _ajustar_y_rotacao(novo, topo_minimo):
            return None
        if _colide_com(_caixa_visivel(novo), evitar):
            return None
        return novo
    if variante == "espelho":
        # Rodada 9: espelho + deslocamento grande. O centro vai para o lado
        # oposto do quadro (nunca encosta na margem) e a altura pode ate
        # crescer um pouco; encolher o heroi e proibido.
        largura = float(sticker["width"]) * ESPELHO_ESCALA
        altura = float(sticker["height"]) * ESPELHO_ESCALA
        largura, altura = _limitar_por_zona(
            largura, altura, topo_minimo,
            rotate_deg=float(sticker.get("rotateDeg") or 0),
        )
        # Espelho em torno do centro nao deslocava um heroi ja centralizado (a
        # rodada 9 media 8,4 s sem corte num trecho desses). Agora o alvo e o
        # lado oposto de verdade: se o deslocamento ficaria pequeno, empurra
        # para uma das laterais (0,26 / 0,74 da largura).
        alvo = WIDTH - float(sticker["x"])
        if abs(alvo - float(sticker["x"])) < 240:
            alvo = WIDTH * (
                0.74 if float(sticker["x"]) <= WIDTH / 2 else 0.26
            )
        x = _encaixar_x(alvo, largura)
        y = min(
            max(float(sticker["y"]), topo_minimo + altura / 2),
            BASE_MAXIMA_REENQUADRO - altura / 2,
        )
        novo["espelhado"] = not bool(sticker.get("espelhado"))
        novo.update({"x": round(x, 2), "y": round(y, 2),
                     "width": round(largura, 2), "height": round(altura, 2)})
        if not _ajustar_y_rotacao(novo, topo_minimo):
            return None
        caixa = _caixa_visivel(novo)
        if _colide_com(caixa, evitar):
            x_novo = _afastar_das_caixas(caixa, largura, evitar)
            if x_novo is None:
                return None
            novo["x"] = round(x_novo, 2)
            if _colide_com(_caixa_visivel(novo), evitar):
                return None
        return novo
    escala = _ESCALA_REENQUADRO.get(variante, 1.2)
    desloc_y = _DESLOCAMENTO_Y_REENQUADRO.get(variante, 0.1)
    largura = float(sticker["width"]) * escala
    altura = float(sticker["height"]) * escala
    inclinacao_final = abs(float(sticker.get("rotateDeg") or 0)) + (
        2.0 if variante == "lado" else 0.0
    )
    largura, altura = _limitar_por_zona(
        largura, altura, topo_minimo, rotate_deg=inclinacao_final,
    )
    x = float(sticker["x"])
    y = float(sticker["y"]) - float(sticker["height"]) * desloc_y
    if variante == "lado":
        x = x - _DESLOCAMENTO_X_LADO if x >= WIDTH / 2 else x + _DESLOCAMENTO_X_LADO
        novo["rotateDeg"] = -float(sticker.get("rotateDeg") or 0) + (
            2 if x < WIDTH / 2 else -2
        )
    # Largura efetiva do retangulo rotacionado (o `reframe` pula o clamp de
    # rotacao do kit) para a margem de 24 px valer tambem nos cantos.
    inclinacao = (abs(float(novo.get("rotateDeg") or 0)) + 1.6) * math.pi / 180
    largura_efetiva = largura * math.cos(inclinacao) + altura * math.sin(inclinacao)
    x = _encaixar_x(x, largura_efetiva)
    # Centro entre a faixa do cabecalho (topo_minimo) e o palco (nunca legenda).
    y = min(max(y, topo_minimo + altura / 2), BASE_MAXIMA_REENQUADRO - altura / 2)
    novo.update({"x": round(x, 2), "y": round(y, 2),
                 "width": round(largura, 2), "height": round(altura, 2)})
    if not _ajustar_y_rotacao(novo, topo_minimo):
        return None
    caixa = _caixa_visivel(novo)
    if _colide_com(caixa, evitar):
        x_novo = _afastar_das_caixas(caixa, largura, evitar)
        if x_novo is None:
            return None
        novo["x"] = round(x_novo, 2)
        if _colide_com(_caixa_visivel(novo), evitar):
            return None
    return novo


def _reenquadrar_ou_nada(
    sticker: dict[str, Any],
    variante: str,
    *,
    topo_minimo: float,
    evitar: list[tuple[float, float, float, float]] | None,
    anterior: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str] | None:
    """Primeira variante segura a partir da desejada; `None` = nao corta."""
    inicio = REENQUADRAMENTOS.index(variante) if variante in REENQUADRAMENTOS else 0
    caixa_anterior = _caixa_visivel(anterior) if anterior else None
    fallback = REENQUADRAMENTOS
    for passo in range(len(fallback)):
        tentativa = fallback[(inicio + passo) % len(fallback)]
        caixa = _reenquadrar_sticker(
            sticker, tentativa, topo_minimo=topo_minimo, evitar=evitar,
        )
        if caixa is None:
            continue
        # Dois cortes seguidos com a mesma caixa seriam um nao-corte.
        if caixa_anterior is not None:
            nova = _caixa_visivel(caixa)
            if (abs(nova[0] - caixa_anterior[0]) < 6
                    and abs(nova[2] - caixa_anterior[2]) < 6
                    and abs(nova[1] - caixa_anterior[1]) < 6
                    and abs(nova[3] - caixa_anterior[3]) < 6):
                continue
        # Punch e lado so valem se a mudanca for grande o bastante para o
        # `scdet` (threshold 10) enxergar: sem isso o trecho fica sem corte e
        # estoura o intervalo maximo do `--verificar`. O punch fecha o bbox do
        # alfa no rosto (zoom de conteudo), entao vale mesmo com a caixa visivel
        # presa nas zonas; o lado precisa deslocar ou crescer de verdade.
        nova = _caixa_visivel(caixa)
        referencia = _caixa_visivel(anterior) if anterior else _caixa_visivel(sticker)
        if tentativa == "punch":
            if not caixa.get("alphaBox") or caixa.get("alphaBox") == sticker.get("alphaBox"):
                continue
        elif tentativa == "lado":
            deslocou = abs(
                (nova[0] + nova[2]) - (referencia[0] + referencia[2])
            ) >= 0.09 * WIDTH
            cresceu = (nova[3] - nova[1]) >= 1.2 * (referencia[3] - referencia[1])
            if not deslocou and not cresceu:
                continue
        return caixa, tentativa
    return None


def _jsx_reenquadro(
    sticker: dict[str, Any],
    *,
    camera_frames: str,
    camera_start: int,
    z_index: int,
) -> str:
    """CutoutSticker de um corte seco: entra ja na caixa nova (sem animacao)."""
    props_alfa = ""
    if sticker.get("alphaBox"):
        props_alfa = (
            "\n            alphaBox={"
            + json.dumps([round(float(v), 5) for v in sticker["alphaBox"]])
            + "}"
        )
    props_espelho = (
        "\n            espelhado={true}" if sticker.get("espelhado") else ""
    )
    return (
        "          <CutoutSticker\n"
        f"            src={{{json.dumps(sticker['src'], ensure_ascii=False)}}}\n"
        f"            x={{{sticker['x']}}}\n"
        f"            y={{{sticker['y']}}}\n"
        f"            width={{{sticker['width']}}}\n"
        f"            height={{{sticker['height']}}}" + props_alfa + props_espelho + "\n"
        f'            from="{sticker["from"]}"\n'
        "            enterFrame={0}\n"
        f"            rotateDeg={{{float(sticker.get('rotateDeg') or 0)}}}\n"
        f"            floatAmp={{{sticker.get('floatAmp', 8)}}}\n"
        f"            zIndex={{{z_index}}}\n"
        "            reframe={true}\n"
        "            continuous={true}\n"
        f"            fromX={{{sticker['x']}}}\n"
        f"            fromY={{{sticker['y']}}}\n"
        f"            fromWidth={{{sticker['width']}}}\n"
        f"            fromHeight={{{sticker['height']}}}\n"
        f"            cameraFrames={{{camera_frames}}}\n"
        f"            cameraStart={{{camera_start}}}\n"
        "          />"
    )


def _jsx_cutout_segmento(
    sticker: dict[str, Any],
    *,
    camera_frames: str,
    camera_start: int,
    reframe: bool = False,
) -> str:
    """CutoutSticker de um trecho de batida: entra ja pronto (sem animacao)."""
    props_alfa = ""
    if sticker.get("alphaBox"):
        props_alfa = (
            "\n            alphaBox={"
            + json.dumps([round(float(v), 5) for v in sticker["alphaBox"]])
            + "}"
        )
    props_plano = ""
    if sticker.get("background"):
        props_plano = (
            "\n            background={true}"
            f"\n            blurPx={{{sticker.get('blurPx', 2.2)}}}"
            f"\n            darken={{{sticker.get('darken', 0.72)}}}"
        )
    props_espelho = (
        "\n            espelhado={true}" if sticker.get("espelhado") else ""
    )
    props_reframe = "\n            reframe={true}" if reframe else ""
    return (
        "          <CutoutSticker\n"
        f"            src={{{json.dumps(sticker['src'], ensure_ascii=False)}}}\n"
        f"            x={{{sticker['x']}}}\n"
        f"            y={{{sticker['y']}}}\n"
        f"            width={{{sticker['width']}}}\n"
        f"            height={{{sticker['height']}}}" + props_alfa + props_espelho + "\n"
        f'            from="{sticker["from"]}"\n'
        "            enterFrame={0}\n"
        f"            rotateDeg={{{float(sticker.get('rotateDeg') or 0)}}}\n"
        f"            floatAmp={{{sticker.get('floatAmp', 8)}}}\n"
        f"            zIndex={{{sticker['zIndex']}}}" + props_plano + props_reframe + "\n"
        "            continuous={true}\n"
        f"            fromX={{{sticker['x']}}}\n"
        f"            fromY={{{sticker['y']}}}\n"
        f"            fromWidth={{{sticker['width']}}}\n"
        f"            fromHeight={{{sticker['height']}}}\n"
        f"            cameraFrames={{{camera_frames}}}\n"
        f"            cameraStart={{{camera_start}}}\n"
        "          />"
    )


def _x_oposto(x_recorte: float, largura: float) -> float:
    """Cartao/grafico no lado oposto ao recorte (regra 5: nao cobre o rosto)."""
    if x_recorte < WIDTH / 2:
        return _encaixar_x(WIDTH - MARGEM_SEGURA - largura / 2, largura)
    return _encaixar_x(MARGEM_SEGURA + largura / 2, largura)


def _aspecto_recorte(
    rid: str, dimensoes: dict[str, tuple[int, int]] | None,
) -> float:
    """Proporcao largura/altura do recorte; 0,8 quando o asset e desconhecido."""
    info = (dimensoes or {}).get(rid)
    if info and info[0] > 0 and info[1] > 0:
        return info[0] / info[1]
    return 0.8


def _caixa_por_fracao(
    rid: str,
    fracao: float,
    dimensoes: dict[str, tuple[int, int]] | None,
    caixa_alfa: tuple[float, float, float, float] | None = None,
) -> tuple[float, float]:
    """Largura x altura *visiveis* (bbox do alfa) para `fracao` do palco.

    `caixa_alfa` e o bbox do canal alfa em fracao do PNG (x0, y0, x1, y1); o
    PNG pode ter muita borda transparente. A caixa devolvida e a do desenho:
    o kit recebe o mesmo bbox e infla o PNG por tras dela, entao o sujeito (nao
    a moldura transparente) ocupa a fracao pedida do palco.
    """
    faixa = FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO
    x0, y0, x1, y1 = caixa_alfa or (0.0, 0.0, 1.0, 1.0)
    alfa_w = max(0.05, x1 - x0)
    alfa_h = max(0.05, y1 - y0)
    aspecto = _aspecto_recorte(rid, dimensoes) * (alfa_w / alfa_h)
    largura_maxima = WIDTH - 2 * MARGEM_X_RECORTE
    # Piso no calculo para a caixa arredondada nunca passar de FRACAO_MAX.
    largura = min(int(fracao * faixa * aspecto), int(largura_maxima))
    # Sem teto vertical: a borda transparente do PNG pode passar do palco; o
    # que respeita a faixa e o desenho (o kit clampa a caixa visivel).
    return largura, int(largura / aspecto)


def _centro_na_base(altura: float, folga: float = 10.0) -> float:
    """Centro vertical do recorte apoiado no chao do palco."""
    return FAIXA_PALCO_BASE - altura / 2 - folga


def _reservar_faixa_titulo(
    stickers: list[dict[str, Any]], topo_minimo: float,
) -> None:
    """Regra 2 (rodada 6): o recorte nao invade a faixa do cabecalho.

    Enquanto o titulo de ato ou o carimbo esta visivel, a caixa visivel do
    recorte (bbox do alfa) tem de ficar abaixo de `topo_minimo`. A base do
    recorte continua apoiada no chao do palco: reduz largura e altura juntas
    (sem distorcer o desenho) ate o topo caber. Nunca mexe na margem lateral
    nem passa da faixa da legenda, entao a regra 1 segue intacta.
    """
    for sticker in stickers:
        base = sticker["y"] + sticker["height"] / 2
        excesso = topo_minimo - (sticker["y"] - sticker["height"] / 2)
        if excesso <= 0:
            continue
        altura = max(1.0, sticker["height"] - excesso)
        proporcao = altura / sticker["height"]
        sticker["height"] = altura
        sticker["width"] = sticker["width"] * proporcao
        sticker["y"] = base - altura / 2
        sticker["x"] = _encaixar_x(sticker["x"], sticker["width"])


def _assinatura_enquadramento(
    stickers: list[dict[str, Any]] | None,
) -> tuple[Any, ...] | None:
    """Assinatura do enquadramento exibido: recorte, caixa e espelho do heroi.

    Rodada 12: e o que decide se o inicio de uma batida e corte de verdade. O
    FLIP continua so quando a assinatura nao muda em relacao ao ultimo trecho
    exibido (o fim da batida anterior, ja com o ultimo reenquadro).
    """
    if not stickers:
        return None
    heroi = stickers[0]
    return (
        str(heroi.get("_id") or ""),
        round(float(heroi.get("x") or 0.0), 2),
        round(float(heroi.get("y") or 0.0), 2),
        round(float(heroi.get("width") or 0.0), 2),
        round(float(heroi.get("height") or 0.0), 2),
        bool(heroi.get("espelhado")),
    )


def _layout_batida(
    batida: dict[str, Any],
    arquivos_recorte: dict[str, str],
    *,
    indice_global: int,
    eh_fecho: bool,
    dimensoes: dict[str, tuple[int, int]] | None = None,
    caixas_alfa: dict[str, tuple[float, float, float, float]] | None = None,
    fracoes_alfa: dict[str, float] | None = None,
    topo_minimo: float | None = None,
) -> list[dict[str, Any]]:
    """Calcula posicao, escala e entrada deterministica dos cutouts de uma batida.

    Regra 9: o recorte principal ocupa 55-70% da altura do palco, medido pelo
    bbox real do alfa (a borda transparente do PNG nao conta); na dupla o
    segundo plano fica menor, mais alto e com profundidade (blur/escurecido).
    Regra 12: o fecho repete a composicao do primeiro plano (loop) — o gerador
    repassa `composicao`/`escala` da primeira batida quando `eh_fecho`.
    """
    caixas_alfa = caixas_alfa or {}

    def _alfa(rid: str) -> tuple[float, float, float, float]:
        caixa = caixas_alfa.get(rid)
        if caixa:
            return caixa
        # Compat: quem so conhece a fracao vertical usa bbox de largura cheia.
        altura = (fracoes_alfa or {}).get(rid)
        if altura:
            return (0.0, 0.0, 1.0, altura)
        return (0.0, 0.0, 1.0, 1.0)

    def _aspecto_visivel(rid: str) -> float:
        x0, y0, x1, y1 = _alfa(rid)
        return (
            _aspecto_recorte(rid, dimensoes)
            * max(0.05, x1 - x0) / max(0.05, y1 - y0)
        )
    def _src(rid: str) -> str:
        return arquivos_recorte.get(rid, f"assets/{rid}.png")

    rid = str(batida["recorte"])
    apoio = [str(aid) for aid in (batida.get("apoio") or [])]
    escala = str(batida.get("escala") or "hero")
    entrada = str(batida.get("entrada") or "drift")
    composicao = str(
        batida.get("composicao")
        or ("trio" if len(apoio) >= 2 else "lado_a_lado" if len(apoio) == 1 else "solo_close")
    )
    from_main = _from_para_entrada(entrada, indice_global, composicao)
    rot_sinal = -1 if indice_global % 2 == 0 else 1
    fracao = FRACAO_HERO_PADRAO if escala == "hero" else FRACAO_APOIO
    # Rodada 5: o principal nunca fica pequeno no palco, mesmo marcado `apoio`.
    fracao = max(fracao, FRACAO_PRINCIPAL_MIN)
    # Regra 9: recorte sozinho no palco tambem precisa de presenca de heroi.
    if not apoio and composicao in ("solo_close", "entrada_lateral"):
        fracao = max(fracao, FRACAO_SOLO_MIN)
    # Cartao/grafico na batida: o heroi cede espaco para nao cobri-lo.
    if (
        isinstance(batida.get("grafico"), dict)
        or str(batida.get("documento") or "").strip()
    ):
        fracao = min(fracao, FRACAO_COM_CARTAO)
    w_main, h_main = _caixa_por_fracao(rid, fracao, dimensoes, _alfa(rid))
    y_main = _centro_na_base(h_main)
    main_topo = y_main - h_main / 2

    def _apoio_sticker(
        aid: str,
        x: float,
        *,
        fracao_h: float = FRACAO_SEGUNDO_PLANO,
        largura_max: float | None = None,
        enter: int = 4,
        from_: str = "bottom",
        rot: float = 0.0,
        z: int = 7,
    ) -> dict[str, Any] | None:
        h = h_main * fracao_h
        w = h * _aspecto_visivel(aid)
        if largura_max is not None and w > largura_max:
            w = largura_max
            h = w / max(0.01, _aspecto_visivel(aid))
        # Rodada 7 (B): apoio miniatura nao entra. Sem altura minima no palco,
        # a composicao perde o apoio em vez de mostrar uma figurinha.
        if h < ALTURA_MINIMA_APOIO:
            return None
        # Segundo plano mais alto que o primeiro: topo alinhado, centro acima.
        y = main_topo + h / 2 - 18
        return {
            "_id": aid,
            "src": _src(aid),
            "alphaBox": list(_alfa(aid)) if _alfa(aid) != (0.0, 0.0, 1.0, 1.0) else None,
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "from": from_,
            "enterFrame": enter,
            "rotateDeg": rot,
            "floatAmp": 6,
            "zIndex": z,
            "background": True,
            "blurPx": 2.2,
            "darken": 0.72,
        }

    stickers: list[dict[str, Any]] = [{
        "_id": rid,
        "src": _src(rid),
        "alphaBox": list(_alfa(rid)) if _alfa(rid) != (0.0, 0.0, 1.0, 1.0) else None,
        "x": 540,
        "y": y_main,
        "width": w_main,
        "height": h_main,
        "from": from_main,
        "enterFrame": 0,
        "rotateDeg": rot_sinal * 2 if composicao != "trio" else 0,
        "floatAmp": 8,
        "zIndex": 12,
    }]

    if composicao == "entrada_lateral":
        lado = from_main if from_main in ("left", "right") else (
            "left" if indice_global % 2 == 0 else "right"
        )
        stickers[0]["x"] = 360 if lado == "left" else 720
        stickers[0]["from"] = lado
        stickers[0]["rotateDeg"] = 3 if lado == "left" else -3
    elif composicao == "lado_a_lado":
        main_esq = indice_global % 2 == 0
        stickers[0]["x"] = 300 if main_esq else 780
        stickers[0]["from"] = "left" if main_esq else "right"
        stickers[0]["rotateDeg"] = -2 if main_esq else 2
        if apoio:
            # Rodada 5: o principal cresceu; o apoio ocupa o que sobra do
            # lado, encostado na caixa real do heroi, sem sobrepor (regra 1).
            # Rodada 7 (B): o apoio tem altura minima no palco. Se o espaco ao
            # lado nao comporta, o heroi cede largura (base no chao) ate caber;
            # se nem no piso do heroi couber, o apoio nao entra.
            largura_minima_apoio = (
                ALTURA_MINIMA_APOIO * _aspecto_visivel(apoio[0])
            )
            piso_hero = (
                FRACAO_HERO_MIN
                * (FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO)
                * _aspecto_visivel(rid)
            )
            x_pedido = stickers[0]["x"]
            while True:
                main_x = _encaixar_x(x_pedido, w_main)
                main_lado = (
                    main_x + w_main / 2 if main_esq else main_x - w_main / 2
                )
                espaco = (
                    (WIDTH - MARGEM_X_RECORTE - main_lado - 8) if main_esq
                    else (main_lado - MARGEM_X_RECORTE - 8)
                )
                if espaco >= largura_minima_apoio or w_main <= piso_hero + 1:
                    break
                w_main = max(piso_hero, w_main * 0.94)
                h_main = w_main / _aspecto_visivel(rid)
                y_main = _centro_na_base(h_main)
                main_topo = y_main - h_main / 2
                stickers[0].update(
                    width=w_main, height=h_main, y=y_main, x=main_x,
                )
            if espaco >= largura_minima_apoio:
                w_apoio = min(
                    h_main * FRACAO_SEGUNDO_PLANO * _aspecto_visivel(apoio[0]),
                    espaco,
                )
                x_apoio = (
                    main_lado + 8 + w_apoio / 2 if main_esq
                    else main_lado - 8 - w_apoio / 2
                )
                apoio_st = _apoio_sticker(
                    apoio[0], _encaixar_x(x_apoio, w_apoio),
                    largura_max=w_apoio,
                    from_="right" if main_esq else "left",
                    rot=3 if main_esq else -3,
                )
                if apoio_st is not None:
                    stickers.append(apoio_st)
    elif composicao == "objeto_frente":
        stickers[0]["x"] = 370
        if apoio:
            # Rodada 5: o apoio entra encostado na borda direita, com a largura
            # que sobra ao lado do heroi (sem cobrir o principal). Rodada 7
            # (B): mesma altura minima do apoio, mesma cessao do heroi.
            largura_minima_apoio = (
                ALTURA_MINIMA_APOIO * _aspecto_visivel(apoio[0])
            )
            piso_hero = (
                FRACAO_HERO_MIN
                * (FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO)
                * _aspecto_visivel(rid)
            )
            x_pedido = stickers[0]["x"]
            while True:
                main_x = _encaixar_x(x_pedido, w_main)
                espaco = WIDTH - MARGEM_X_RECORTE - (main_x + w_main / 2) - 8
                if espaco >= largura_minima_apoio or w_main <= piso_hero + 1:
                    break
                w_main = max(piso_hero, w_main * 0.94)
                h_main = w_main / _aspecto_visivel(rid)
                y_main = _centro_na_base(h_main)
                main_topo = y_main - h_main / 2
                stickers[0].update(
                    width=w_main, height=h_main, y=y_main, x=main_x,
                )
            if espaco >= largura_minima_apoio:
                w_apoio = min(
                    h_main * FRACAO_SEGUNDO_PLANO * _aspecto_visivel(apoio[0]),
                    espaco,
                )
                x_apoio = main_x + w_main / 2 + 8 + w_apoio / 2
                apoio_st = _apoio_sticker(
                    apoio[0], _encaixar_x(x_apoio, w_apoio),
                    largura_max=w_apoio,
                    enter=4, from_="bottom", rot=-rot_sinal * 3,
                )
                if apoio_st is not None:
                    stickers.append(apoio_st)
    elif composicao == "trio":
        stickers[0]["x"] = 540
        stickers[0]["zIndex"] = 12
        # Dois apoios menores nas bordas, com folga para nao cobrir o heroi.
        espaco_lateral = (WIDTH - 2 * MARGEM_X_RECORTE - w_main) / 2 - 12
        largura_maxima = min(250.0, espaco_lateral)
        if len(apoio) >= 1 and largura_maxima >= 90:
            h = h_main * FRACAO_SEGUNDO_PLANO
            w = min(largura_maxima, h * _aspecto_recorte(apoio[0], dimensoes))
            apoio_st = _apoio_sticker(
                apoio[0], MARGEM_X_RECORTE + w / 2,
                largura_max=w, enter=4, from_="left", rot=-4,
            )
            if apoio_st is not None:
                stickers.append(apoio_st)
        if len(apoio) >= 2 and largura_maxima >= 90:
            h = h_main * FRACAO_SEGUNDO_PLANO
            w = min(largura_maxima, h * _aspecto_recorte(apoio[1], dimensoes))
            apoio_st = _apoio_sticker(
                apoio[1], WIDTH - MARGEM_X_RECORTE - w / 2,
                largura_max=w, enter=6, from_="right", rot=4,
            )
            if apoio_st is not None:
                stickers.append(apoio_st)
    else:
        stickers[0]["x"] = 540

    stickers = _finalizar_layout(stickers, dimensoes)
    if topo_minimo is not None:
        _reservar_faixa_titulo(stickers, topo_minimo)
    return stickers


def _ocupacao_palco(stickers: list[dict[str, Any]]) -> float:
    """Fracao da area do palco coberta pelas caixas dos recortes (regra 9)."""
    faixa_area = WIDTH * (FAIXA_PALCO_BASE - FAIXA_PALCO_TOPO)
    ocupada = 0.0
    for sticker in stickers:
        caixa = _caixa_elemento(
            sticker["x"], sticker["y"], sticker["width"], sticker["height"],
        )
        largura = max(0.0, min(caixa[2], WIDTH) - max(caixa[0], 0.0))
        altura = max(
            0.0,
            min(caixa[3], FAIXA_PALCO_BASE) - max(caixa[1], FAIXA_PALCO_TOPO),
        )
        ocupada += largura * altura
    return ocupada / faixa_area if faixa_area else 0.0


def _maior_regiao_livre(
    stickers: list[dict[str, Any]],
    largura: float,
    altura: float,
    *,
    passo: int = 10,
    margem: float = 16.0,
) -> tuple[float, float] | None:
    """Maior retangulo livre do palco (regra 12), longe das caixas dos recortes.

    Devolve o centro (x, y) onde um cartao/grafico de `largura` x `altura` cabe
    sem cobrir figura, ou None quando nao existe regiao livre suficiente — o
    cartao entao nao entra.
    """
    topo, base = FAIXA_PALCO_TOPO, FAIXA_PALCO_BASE
    colunas = int(WIDTH // passo) + 1
    linhas = int((base - topo) // passo) + 1
    obstaculos = []
    for sticker in stickers:
        caixa = _caixa_elemento(
            sticker["x"], sticker["y"], sticker["width"], sticker["height"],
        )
        obstaculos.append((
            caixa[0] - margem, caixa[1] - margem,
            caixa[2] + margem, caixa[3] + margem,
        ))

    ocupado = [[False] * colunas for _ in range(linhas)]
    for linha in range(linhas):
        y = topo + linha * passo
        for coluna in range(colunas):
            x = coluna * passo
            for box in obstaculos:
                if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                    ocupado[linha][coluna] = True
                    break

    # Maior retangulo de celulas livres (histograma + pilha).
    alturas = [0] * colunas
    melhor = (0, 0, 0, 0, 0)  # area, topo_linha, base_linha, col_ini, col_fim
    for linha in range(linhas):
        for coluna in range(colunas):
            alturas[coluna] = 0 if ocupado[linha][coluna] else alturas[coluna] + 1
        pilha: list[int] = []
        for coluna in range(colunas + 1):
            atual = alturas[coluna] if coluna < colunas else 0
            while pilha and alturas[pilha[-1]] >= atual:
                inicio = pilha.pop()
                largura_cel = coluna - (pilha[-1] + 1 if pilha else 0)
                altura_cel = alturas[inicio]
                area = largura_cel * altura_cel
                if area > melhor[0]:
                    col_ini = pilha[-1] + 1 if pilha else 0
                    melhor = (
                        area, linha - altura_cel + 1, linha, col_ini, coluna - 1,
                    )
            pilha.append(coluna)

    if melhor[0] <= 0:
        return None
    _, topo_linha, base_linha, col_ini, col_fim = melhor
    x0 = col_ini * passo
    x1 = min(WIDTH, (col_fim + 1) * passo)
    y0 = topo + topo_linha * passo
    y1 = min(base, topo + (base_linha + 1) * passo)
    if (x1 - x0) < largura or (y1 - y0) < altura:
        return None
    cx = min(max((x0 + x1) / 2, MARGEM_SEGURA + largura / 2),
             WIDTH - MARGEM_SEGURA - largura / 2)
    cy = min(max((y0 + y1) / 2, topo + altura / 2), base - altura / 2)
    return cx, cy


def _fundo_do_vizinho(atos: list[dict[str, Any]], indice: int) -> str | None:
    """Id do fundo do ato vizinho mais proximo (para o ato paper sem fundo)."""
    for distancia in range(1, len(atos)):
        for vizinho in (indice - distancia, indice + distancia):
            if 0 <= vizinho < len(atos):
                fid = atos[vizinho].get("fundo_id")
                if isinstance(fid, str) and fid:
                    return fid
    return None


@dataclass
class Trecho:
    """Um trecho de enquadramento do episodio: fonte unica do TSX e dos cortes.

    Cada trecho vira uma `Sequence` do TSX (o corpo da batida ou o bloco de um
    reenquadramento interno) e o registro de cortes sai deste mesmo dado: corte
    e o trecho que muda recorte/caixa/espelho em relacao ao anterior sem FLIP
    ativo (`continuidade` com `flip_origem` diferente da caixa nova; `from*`
    sem `continuous` nao anima no kit e conta como corte).
    """

    ato_indice: int
    ato_inicio: int
    ato_dur: int
    frame_inicio: int
    frame_fim: int
    tipo: str = "batida"
    prefixo: str = ""
    corpo: str | None = None
    stickers: tuple[dict[str, Any], ...] = ()
    conteudo_parado: tuple[str, ...] = ()
    reframe: bool = False
    camera_start: int = 0
    continuidade: bool = False
    flip_origem: tuple[float, float, float, float] | None = None
    recorte_id: str = ""
    caixa: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    espelhado: bool = False
    virada: bool = False

    def assinatura(self) -> tuple[Any, ...]:
        """(recorte, caixa arredondada x/y/w/h, espelho) do heroi exibido."""
        return (
            self.recorte_id,
            round(float(self.caixa[0]), 2),
            round(float(self.caixa[1]), 2),
            round(float(self.caixa[2]), 2),
            round(float(self.caixa[3]), 2),
            bool(self.espelhado),
        )


def _dados_do_heroi(
    stickers: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None,
) -> tuple[str, tuple[float, float, float, float], bool]:
    """(recorte, caixa x/y/largura/altura, espelho) do heroi de um trecho."""
    if not stickers:
        return ("", (0.0, 0.0, 0.0, 0.0), False)
    heroi = stickers[0]
    return (
        str(heroi.get("_id") or ""),
        (
            round(float(heroi.get("x") or 0.0), 2),
            round(float(heroi.get("y") or 0.0), 2),
            round(float(heroi.get("width") or 0.0), 2),
            round(float(heroi.get("height") or 0.0), 2),
        ),
        bool(heroi.get("espelhado")),
    )


def _jsx_do_trecho(trecho: Trecho) -> str:
    """`Sequence` do trecho: corpo da batida ou bloco de reenquadramento."""
    duracao = trecho.frame_fim - trecho.frame_inicio
    inicio_rel = trecho.frame_inicio - trecho.ato_inicio
    if trecho.corpo is not None:
        return (
            trecho.prefixo
            + f"        <Sequence from={{{inicio_rel}}} durationInFrames={{{duracao}}}>\n"
            + trecho.corpo
            + "\n        </Sequence>"
        )
    bloco = "\n".join(
        _jsx_cutout_segmento(
            st,
            camera_frames=str(trecho.ato_dur),
            camera_start=trecho.camera_start,
            reframe=trecho.reframe,
        )
        for st in trecho.stickers
    )
    if trecho.conteudo_parado:
        bloco += "\n" + "\n".join(trecho.conteudo_parado)
    return (
        trecho.prefixo
        + f"        <Sequence from={{{inicio_rel}}} durationInFrames={{{duracao}}}>\n"
        + bloco
        + "\n        </Sequence>"
    )


def _jsx_do_ato(meta: dict[str, Any], trechos: list[Trecho]) -> str:
    """Bloco do ato: `Sequence` do ato com `Stage`, titulo e seus trechos."""
    batidas = "\n".join(
        _jsx_do_trecho(t) for t in trechos if t.ato_indice == meta["indice"]
    )
    return (
        ("      {/* corte:virada */}\n" if meta["inicio"] > 0 else "")
        + f"      <Sequence from={{{meta['inicio']}}} durationInFrames={{{meta['dur']}}}>\n"
        + f"        <Stage {meta['stage']}>\n"
        + f"{meta['titulo']}"
        + batidas
        + "\n        </Stage>\n"
        "      </Sequence>"
    )


def cortes_dos_trechos(
    trechos: list[Trecho], fps: int = FPS,
) -> list[dict[str, Any]]:
    """Cortes secos derivados da lista de trechos (fonte unica do registro).

    Um trecho e corte quando o enquadramento efetivo do heroi (recorte, caixa e
    espelho) muda em relacao ao trecho anterior e o TSX nao anima a passagem:
    FLIP real = `continuidade` ativa com `flip_origem` diferente da caixa nova
    (o kit so faz FLIP com `continuous`; `from*` sem `continuous` cai seco). O
    inicio de cada ato depois do 0 tambem corta (virada), e o primeiro evento do
    mesmo quadro vence (virada antes de batida). O quadro 0 nunca conta.

    Devolve `[{frame, tempo_s, tipo}]` em ordem de quadro, sem duplicata.
    """
    eventos: list[tuple[int, int, str]] = []
    anterior: tuple[Any, ...] | None = None
    for trecho in trechos:
        if trecho.virada and trecho.frame_inicio > 0:
            eventos.append((trecho.frame_inicio, 0, "virada"))
        assinatura = trecho.assinatura()
        if anterior is not None and assinatura != anterior:
            anima = (
                trecho.continuidade
                and trecho.flip_origem is not None
                and trecho.recorte_id == anterior[0]
                and trecho.flip_origem != assinatura[1:5]
            )
            if not anima:
                eventos.append((trecho.frame_inicio, 1, trecho.tipo))
        anterior = assinatura

    cortes: dict[int, str] = {}
    for frame, _ordem, tipo in sorted(eventos, key=lambda e: (e[0], e[1])):
        if frame <= 0 or frame in cortes:
            continue
        cortes[frame] = tipo
    return [
        {"frame": frame, "tempo_s": round(frame / fps, 3), "tipo": tipo}
        for frame, tipo in sorted(cortes.items())
    ]

def _gerar_tsx_e_trechos(
    plano: dict[str, Any],
    assets: list[dict[str, Any]],
    total_frames: int,
    captions: list[dict[str, Any]] | None = None,
) -> tuple[str, list[Trecho]]:
    """Monta a lista de trechos (fonte unica) e o `src/Episode.tsx` a partir dela.

    `captions` (cues por palavra do ASS) liga o ritmo de corte da rodada 7: o
    kit agenda cortes secos de reenquadramento no inicio de palavras. Sem elas
    (testes de layout), nenhum corte interno e agendado.

    Devolve `(tsx, trechos)`. O TSX e renderizado dos trechos e o registro de
    cortes (`cortes_dos_trechos`) sai da mesma lista, sem reler o texto do TSX.
    """
    arquivos_recorte = {
        str(a["id"]): str(a["file"])
        for a in assets
        if a.get("kind") == "cutout" and a.get("id") and a.get("file")
    }
    arquivos_fundo = {
        str(a["id"]): str(a["file"])
        for a in assets
        if a.get("kind") == "bg" and a.get("id") and a.get("file")
    }
    dimensoes = {
        str(a["id"]): (int(a["w"]), int(a["h"]))
        for a in assets
        if a.get("id") and a.get("w") and a.get("h")
    }
    # Rodada 5: escala medida pelo bbox real do alfa. O PNG pode ter borda
    # transparente; o kit infla a imagem por tras da caixa visivel.
    caixas_alfa: dict[str, tuple[float, float, float, float]] = {}
    for a in assets:
        bbox = a.get("bbox_alpha")
        largura, altura = a.get("w"), a.get("h")
        if (
            a.get("id") and isinstance(bbox, (list, tuple)) and len(bbox) == 4
            and largura and altura
        ):
            x0 = max(0.0, min(1.0, float(bbox[0]) / float(largura)))
            y0 = max(0.0, min(1.0, float(bbox[1]) / float(altura)))
            x1 = max(0.0, min(1.0, float(bbox[2]) / float(largura)))
            y1 = max(0.0, min(1.0, float(bbox[3]) / float(altura)))
            if x1 - x0 > 0 and y1 - y0 > 0:
                caixas_alfa[str(a["id"])] = (x0, y0, x1, y1)
    atos = list(plano.get("atos") or [])
    total_batidas = sum(len(ato.get("batidas") or []) for ato in atos)
    # Rodada 7 (A): ritmo global de corte, ancorado nos tempos do ASS.
    palavras_corte = _palavras_das_cues(captions)
    cortes_globais = (
        agendar_cortes(
            0, total_frames, palavras_corte,
            enfatizadas=_palavras_enfatizadas(plano),
            permitidos=_intervalos_de_corte(atos),
        )
        if palavras_corte else []
    )
    indice_corte = 0
    # Rodada 9: ultimo cartao mostrado (frame absoluto) para espacar os cartoes.
    ultimo_cartao_frame: int | None = None

    usa_title = False
    usa_doc = False
    usa_stamp = False
    usa_grafico = False

    impact_frames: set[int] = set()
    # Cortes para preto da virada de ato (<= 4 quadros): sao os unicos que
    # acendem o ImpactFlash (regra 6). Batida nenhuma escurece o quadro.
    corte_para_preto: set[int] = set()
    sfx_seqs: list[str] = []
    atos_meta: list[dict[str, Any]] = []
    trechos: list[Trecho] = []

    indice_global = 0
    # Regra 10: stickers do ultimo trecho exibido (o fim da batida anterior,
    # ja com o ultimo reenquadro). O FLIP parte desta caixa, nao da caixa-base
    # da batida anterior (rodada 12: o FLIP antigo ignorava o ultimo trecho).
    trecho_anterior: list[dict[str, Any]] | None = None
    # O ultimo trecho exibido era um reenquadro interno (punch/lado/espelho)?
    # Batida seguinte com o mesmo recorte volta para a caixa-base: corte seco.
    trecho_anterior_reenquadro = False
    # Rodada 12: enquadramento efetivo do ultimo trecho exibido, so para a
    # assinatura (recorte e caixa) usada na regra de FLIP.
    enquadramento_anterior: tuple[Any, ...] | None = None
    # Regra 12: o ultimo plano repete a composicao do primeiro (loop).
    primeira_batida_plano = (
        (atos[0].get("batidas") or [None])[0] if atos else None
    )
    # A revelacao final (ultima batida com a ameaca em revelacao/close_rosto)
    # nunca e trocada pelo protagonista da abertura; sem isso o fecho perdia
    # a cara da ameaca.
    ids_revelacao = {
        str(item.get("id"))
        for item in (plano.get("recortes") or [])
        if isinstance(item, dict)
        and item.get("ameaca") is True
        and item.get("pose") in ("revelacao", "close_rosto")
    }

    for indice_ato, ato in enumerate(atos):
        ato_inicio = int(ato["inicio_frame"])
        ato_fim = int(ato["fim_frame"])
        ato_dur = max(1, ato_fim - ato_inicio)
        paleta = str(ato.get("paleta") or "noir")
        fundo_id = ato.get("fundo_id")
        # Ato paper sem fundo_id: reaproveita o fundo do ato vizinho mais
        # proximo com tratamento de papel (sepiado, desfocado, escurecido e com
        # grao por cima). Sem isso o palco ficava um gradiente marrom vazio.
        if paleta == "paper" and not fundo_id:
            fundo_id = _fundo_do_vizinho(atos, indice_ato)
        bg_image: str | None = None
        if isinstance(fundo_id, str) and fundo_id:
            bg_image = arquivos_fundo.get(fundo_id) if assets else f"assets/{fundo_id}.png"

        if ato_inicio > 0:
            impact_frames.add(ato_inicio)
            corte_para_preto.add(ato_inicio)

        # Regra 2: o cabecalho (titulo de ato ou carimbo) ocupa 250..360. Enquanto
        # ele esta visivel, os recortes reservam a faixa + 24 px.
        titulo = str(ato.get("titulo") or "").strip()
        primeira_batida = (ato.get("batidas") or [{}])[0]
        carimbo_no_inicio = bool(primeira_batida.get("carimbo"))
        hold_titulo = (
            TITULO_GANCHO_HOLD_FRAMES if ato_inicio == 0 else TITULO_HOLD_FRAMES
        )
        janela_titulo_fim = (
            hold_titulo + TITULO_ENTRADA_QUADROS + TITULO_SAIDA_QUADROS
        )
        mostra_titulo = bool(titulo) and not carimbo_no_inicio
        topo_cabecalho = FAIXA_CABECALHO_BASE + FOLGA_TITULO_RECORTE

        shake_rel: set[int] = set()
        primeiro_trecho_do_ato = True

        for batida in (ato.get("batidas") or []):
            b_inicio = int(batida["inicio_frame"])
            b_fim = int(batida["fim_frame"])
            b_rel = max(0, b_inicio - ato_inicio)
            b_dur = max(1, b_fim - b_inicio)
            eh_fecho = indice_global == total_batidas - 1
            # Titulo do ato visivel nos primeiros quadros; carimbo da batida
            # visivel do inicio ao fim da batida. Ambos reservam o cabecalho.
            cabecalho_visivel = mostra_titulo and b_rel < janela_titulo_fim
            if (
                not cabecalho_visivel
                and isinstance(batida.get("carimbo"), str)
                and batida["carimbo"].strip()
            ):
                cabecalho_visivel = True

            # Rodada 5 (C): troca de pose no meio do ato nao escurece o quadro
            # inteiro. O impacto da troca fica no shake (`slam`) e no corte;
            # o ImpactFlash so anima as viradas de ato (corte para preto <= 4
            # quadros), que nao deixam o quadro cinza.

            if batida.get("entrada") == "slam":
                shake_rel.add(b_rel)

            for efeito in (batida.get("sfx") or []):
                nome = str(efeito.get("arquivo") or "").removesuffix(".mp3")
                if nome not in SFX_VALIDOS:
                    continue
                frame_sfx = int(efeito["frame"])
                if nome == "boom" and ato_inicio <= frame_sfx < ato_fim:
                    shake_rel.add(frame_sfx - ato_inicio)
                if 0 <= frame_sfx < total_frames:
                    dur_sfx = min(_SFX_DURACOES.get(nome, 30), max(1, total_frames - frame_sfx))
                    vol_sfx = _SFX_VOLUMES.get(nome, 0.55)
                    sfx_seqs.append(
                        f'      <Sequence from={{{frame_sfx}}} durationInFrames={{{dur_sfx}}}>\n'
                        f'        <Audio src={{staticFile("sfx/{nome}.mp3")}} volume={{{vol_sfx}}} />\n'
                        f"      </Sequence>"
                    )

            recorte_trocado_no_fecho = False
            batida_layout = batida
            # Fecho que mostra a ameaca (revelacao/close_rosto) e intocavel:
            # nao repete o enquadramento da abertura nem perde o rosto da
            # ameaca para o protagonista. O loop so vale para o fecho comum.
            fecho_mostra_ameaca = (
                eh_fecho
                and str(batida.get("recorte") or "") in ids_revelacao
            )
            if (
                eh_fecho
                and not fecho_mostra_ameaca
                and isinstance(primeira_batida_plano, dict)
            ):
                # Regra 12: fecha repetindo o enquadramento do primeiro plano
                # (mesmo recorte, composicao, escala e apoio).
                recorte_fecho = primeira_batida_plano.get("recorte") or batida.get("recorte")
                recorte_trocado_no_fecho = recorte_fecho != batida.get("recorte")
                batida_layout = {
                    **batida,
                    "recorte": recorte_fecho,
                    "apoio": primeira_batida_plano.get("apoio") or [],
                    "composicao": primeira_batida_plano.get("composicao") or batida.get("composicao"),
                    "escala": primeira_batida_plano.get("escala") or "hero",
                    "entrada": primeira_batida_plano.get("entrada") or batida.get("entrada"),
                }
            # Rodada 12: a batida so e corte quando o enquadramento efetivo
            # (recorte, caixa x/y/largura/altura e espelho) muda em relacao ao
            # ultimo trecho exibido. Mesmo enquadramento continuando anima com
            # FLIP (continuous=true), regra 10.
            stickers = _layout_batida(
                batida_layout,
                arquivos_recorte,
                # O fecho usa o mesmo enquadramento (lado da entrada) do 1o plano,
                # exceto quando o fecho e a propria revelacao da ameaca.
                indice_global=(
                    indice_global
                    if fecho_mostra_ameaca
                    else (0 if eh_fecho else indice_global)
                ),
                eh_fecho=eh_fecho,
                dimensoes=dimensoes,
                caixas_alfa=caixas_alfa,
                topo_minimo=topo_cabecalho if cabecalho_visivel else None,
            )
            # Mesmo recorte continuando a partir de um trecho que NAO era
            # reenquadro interno: FLIP, animacao (nao e corte), mesmo que a
            # caixa mude de tamanho (ex.: 848 -> 692 px ao entrar na dupla).
            # So e corte quando o recorte troca ou quando o ultimo trecho
            # exibido foi um reenquadro (punch/lado/espelho): a batida volta
            # para a caixa-base e o corte seco reinicia o enquadramento.
            mesmo_recorte = (
                enquadramento_anterior is not None
                and trecho_anterior is not None
                and str(stickers[0]["_id"]) == str(trecho_anterior[0]["_id"])
            )
            continuar_flip = mesmo_recorte and not trecho_anterior_reenquadro
            # Rodada 12: o TSX carrega o tipo do corte num comentario proprio;
            # o registro (`cortes_dos_trechos`) deriva o corte da mesma lista
            # de trechos que renderiza o TSX. O comentario so rotula, nunca
            # decide se o quadro corta.
            marca_batida = (
                "" if continuar_flip else "        {/* corte:batida */}\n"
            )
            camadas: list[str] = []
            # Rodada 7 (A): cartao/carimbo/grafico sobrevivem ao corte de
            # reenquadramento (ficam parados enquanto o recorte corta).
            camadas_conteudo: list[str] = []
            anterior_por_id = {
                str(anterior["_id"]): anterior
                for anterior in (trecho_anterior or ())
            }
            continuidade_heroi = False
            flip_origem_heroi: tuple[float, float, float, float] | None = None
            for st in stickers:
                continuacao = anterior_por_id.get(str(st["_id"]))
                props_continuacao = ""
                if (
                    continuacao is not None
                    and continuar_flip
                    and not recorte_trocado_no_fecho
                ):
                    # Regra 10: FLIP puro, a partir da caixa do ultimo trecho
                    # exibido. Se o enquadramento mudou, e corte seco: o
                    # CutoutSticker entra na caixa nova sem animar do lugar
                    # antigo.
                    props_continuacao = (
                        "\n            continuous={true}"
                        f"\n            fromX={{{continuacao['x']}}}"
                        f"\n            fromY={{{continuacao['y']}}}"
                        f"\n            fromWidth={{{continuacao['width']}}}"
                        f"\n            fromHeight={{{continuacao['height']}}}"
                    )
                    if st is stickers[0]:
                        continuidade_heroi = True
                        flip_origem_heroi = (
                            round(float(continuacao["x"]), 2),
                            round(float(continuacao["y"]), 2),
                            round(float(continuacao["width"]), 2),
                            round(float(continuacao["height"]), 2),
                        )
                props_plano = ""
                if st.get("background"):
                    props_plano = (
                        "\n            background={true}"
                        f"\n            blurPx={{{st.get('blurPx', 2.2)}}}"
                        f"\n            darken={{{st.get('darken', 0.72)}}}"
                    )
                camada_camera_start = b_rel
                if eh_fecho and not fecho_mostra_ameaca and total_batidas > 1:
                    # Loop: o ultimo quadro tem o mesmo zoom do primeiro (1.00).
                    camada_camera_start = -(max(1, b_dur) - 1)
                props_alfa = ""
                if st.get("alphaBox"):
                    props_alfa = (
                        "\n            alphaBox={"
                        + json.dumps([round(float(v), 5) for v in st["alphaBox"]])
                        + "}"
                    )
                camadas.append(
                    "          <CutoutSticker\n"
                    f"            src={{{json.dumps(st['src'], ensure_ascii=False)}}}\n"
                    f"            x={{{st['x']}}}\n"
                    f"            y={{{st['y']}}}\n"
                    f"            width={{{st['width']}}}\n"
                    f"            height={{{st['height']}}}" + props_alfa + "\n"
                    f'            from="{st["from"]}"\n'
                    f"            enterFrame={{{st['enterFrame']}}}\n"
                    f"            rotateDeg={{{st['rotateDeg']}}}\n"
                    f"            floatAmp={{{st['floatAmp']}}}\n"
                    f"            zIndex={{{st['zIndex']}}}"
                    f"{props_plano}{props_continuacao}\n"
                    "            cameraFrames={__ATO_DUR__}\n"
                    f"            cameraStart={{{camada_camera_start}}}\n"
                    "          />"
                )

            grafico = batida.get("grafico")
            tem_grafico_batida = isinstance(grafico, dict) and (
                grafico.get("tipo") in GRAFICOS_VALIDOS
            )
            # Rodada 8 (A): caixas reais de cartao/grafico/carimbo. O reenquadro
            # nunca fica sob elas: colidiu, troca de variante ou nao corta
            # (regra 5/12). Recortes de apoio nao entram: eles se sobrepoem ao
            # heroi de proposito (profundidade) e nao sao "conteudo" da regra.
            caixas_conteudo: list[tuple[float, float, float, float]] = []
            cartao_jsx: str | None = None
            documento = batida.get("documento")
            # Regra 5/12: no maximo um cartao/grafico por batida, posicionado
            # na maior regiao livre calculada a partir das caixas reais dos
            # recortes. Sem regiao livre que caiba, o cartao nao entra.
            # Rodada 9: cartao curto e espacado (o 07-noite tinha 29% do video
            # com cartao; o portao aceita <= 20%).
            espacamento_cartao = CARD_ESPACAMENTO_MIN_S * FPS
            if (
                isinstance(documento, str)
                and documento.strip()
                and not tem_grafico_batida
                and (
                    ultimo_cartao_frame is None
                    or b_inicio - ultimo_cartao_frame >= espacamento_cartao
                )
            ):
                label, quote, sublabel = _dividir_documento(documento)
                linhas_card = max(1, math.ceil(len(quote) / 28))
                altura_card = 150 + linhas_card * 50
                regiao = _maior_regiao_livre(stickers, 620, altura_card)
                if regiao is not None:
                    usa_doc = True
                    x_card, y_card = regiao
                    caixas_conteudo.append(_caixa_elemento(
                        float(x_card), float(y_card), 620.0, float(altura_card),
                    ))
                    sub_prop = (
                        f"\n            sublabel={{{json.dumps(sublabel, ensure_ascii=False)}}}"
                        if sublabel else ""
                    )
                    cartao_jsx = (
                        "          <DocumentCard\n"
                        f"            label={{{json.dumps(label, ensure_ascii=False)}}}\n"
                        f"            quote={{{json.dumps(quote, ensure_ascii=False)}}}"
                        f"{sub_prop}\n"
                        f"            x={{{int(round(x_card))}}}\n"
                        f"            y={{{int(round(y_card))}}}\n"
                        "            width={620}\n"
                        "            enterFrame={4}\n"
                        "          />"
                    )
                    if b_dur > CARD_DURACAO_MAX_FRAMES:
                        cartao_jsx = (
                            "          <Sequence from={0}"
                            f" durationInFrames={{{CARD_DURACAO_MAX_FRAMES}}}>\n"
                            + cartao_jsx
                            + "\n          </Sequence>"
                        )
                    ultimo_cartao_frame = b_inicio

            carimbo = batida.get("carimbo")
            if isinstance(carimbo, str) and carimbo.strip():
                usa_stamp = True
                caixas_conteudo.append(
                    (0.0, float(FAIXA_CABECALHO_TOPO),
                     float(WIDTH), float(FAIXA_CABECALHO_BASE)),
                )
                # Titulo e carimbo na mesma cena: o carimbo empilha abaixo da
                # caixa real do titulo (com sublinhado), nunca por cima dela.
                props_abaixo = (
                    "\n            abaixoDoTitulo={true}"
                    if mostra_titulo and b_rel < janela_titulo_fim
                    else ""
                )
                camadas_conteudo.append(
                    "          <ChalkStamp\n"
                    f"            text={{{json.dumps(carimbo.strip(), ensure_ascii=False)}}}"
                    f"{props_abaixo}\n"
                    "            y={330}\n"
                    "            width={900}\n"
                    "            enterFrame={4}\n"
                    "          />"
                )

            if tem_grafico_batida:
                rotulos = [str(r) for r in (grafico.get("rotulos") or [])]
                valor = grafico.get("valor")
                # Regra 12: o grafico entra no maior vazio; se nem a versao
                # compacta cabe sem cobrir figura, ele nao entra.
                escolhido = None
                for largura_graf in (620, 520, 420, 380, 340, 300):
                    regiao = _maior_regiao_livre(
                        stickers, largura_graf, largura_graf * 0.9,
                    )
                    if regiao is not None:
                        escolhido = (largura_graf, regiao)
                        break
                if escolhido is not None:
                    usa_grafico = True
                    largura_graf, (x_graf, y_graf) = escolhido
                    caixas_conteudo.append(_caixa_elemento(
                        float(x_graf), float(y_graf),
                        float(largura_graf), float(largura_graf) * 0.9,
                    ))
                    valor_prop = (
                        f"\n            valor={{{json.dumps(valor, ensure_ascii=False)}}}"
                        if valor is not None else ""
                    )
                    camadas_conteudo.append(
                        "          <ExplainerGraphic\n"
                        f'            tipo="{grafico["tipo"]}"\n'
                        f"            rotulos={{{json.dumps(rotulos, ensure_ascii=False)}}}"
                        f"{valor_prop}\n"
                        f"            x={{{int(round(x_graf))}}}\n"
                        f"            y={{{int(round(y_graf))}}}\n"
                        f"            width={{{largura_graf}}}\n"
                        "            enterFrame={0}\n"
                        f'            palette="{paleta}"\n'
                        "          />"
                    )

            # Cartao entra depois dos demais conteudos, com o mesmo tratamento
            # de entrada; o corpo da batida inclui ele.
            conteudo_visual = camadas_conteudo + (
                [cartao_jsx] if cartao_jsx else []
            )
            corpo_batida = "\n".join(
                camadas + conteudo_visual,
            ).replace("__ATO_DUR__", str(ato_dur))
            # Rodada 11: cortes secos no inicio de palavras da legenda, sempre
            # sobre a FIGURA. O close do fundo em tela cheia saiu (ampliado vira
            # textura abstrata). Alterna punch (close do rosto), lado e espelho,
            # nunca repetindo o mesmo reenquadro duas vezes seguidas.
            cortes_batida = []
            # O fecho da ameaca nao recebe punch/reenquadro: a ultima batida
            # fecha no enquadramento da revelacao, sem trocar a figura nem
            # desfazer o fecho.
            if cortes_globais and not fecho_mostra_ameaca:
                cortes_batida = [
                    frame for frame in cortes_globais
                    if b_inicio + MARGEM_CORTE_BATIDA
                    <= frame
                    <= b_fim - MARGEM_CORTE_BATIDA
                ]
            # O conteudo fixo nao re-anima no corte: entra ja pronto. O cartao
            # so aparece no primeiro trecho (duracao curada acima).
            conteudo_parado = [
                re.sub(r"enterFrame=\{-?\d+\}", "enterFrame={-1000}", bloco)
                for bloco in camadas_conteudo
            ]
            topo_reframe = (
                FAIXA_CABECALHO_BASE + FOLGA_TITULO_RECORTE
                if cabecalho_visivel else TOPO_MAXIMO_REENQUADRO
            )
            # Trechos da batida: (inicio, fim, tipo, stickers). `None` = layout
            # base da batida; uma lista troca o recorte no trecho.
            segmentos: list[
                tuple[int, int, str, list[dict[str, Any]] | None]
            ] = []
            # Tipo de cada corte interno (punch/lado/espelho) por frame de
            # inicio do trecho; vira o comentario `corte:` do TSX.
            tipos_segmento: dict[int, str] = {}
            cursor = b_inicio
            override: list[dict[str, Any]] | None = None
            ultima_variante: str | None = None
            for frame_corte in cortes_batida:
                if frame_corte - cursor < MARGEM_CORTE_BATIDA:
                    continue
                base_anterior = override[0] if override else stickers[0]
                escolha = None
                for passo in range(len(TIPOS_CORTE)):
                    tipo = TIPOS_CORTE[
                        (indice_corte + passo) % len(TIPOS_CORTE)
                    ]
                    if tipo == ultima_variante:
                        continue
                    tentativa = _reenquadrar_ou_nada(
                        stickers[0], tipo,
                        topo_minimo=topo_reframe,
                        evitar=caixas_conteudo,
                        anterior=base_anterior,
                    )
                    if (
                        tentativa is not None
                        and tentativa[1] != ultima_variante
                    ):
                        escolha = tentativa
                        break
                # Nenhuma variante cabe nas zonas: o trecho segue o plano.
                if escolha is None:
                    continue
                segmentos.append((cursor, frame_corte, "hero", override))
                override = [escolha[0]]
                cursor = frame_corte
                tipos_segmento[frame_corte] = escolha[1]
                indice_corte += 1
                ultima_variante = escolha[1]
            segmentos.append((cursor, b_fim, "hero", override))

            recorte_heroi, caixa_heroi, espelho_heroi = _dados_do_heroi(stickers)
            if len(segmentos) == 1:
                # Sem corte interno: batida inteira de um trecho so.
                trechos.append(Trecho(
                    ato_indice=indice_ato,
                    ato_inicio=ato_inicio,
                    ato_dur=ato_dur,
                    frame_inicio=b_inicio,
                    frame_fim=b_fim,
                    tipo="batida",
                    prefixo=marca_batida,
                    corpo=corpo_batida,
                    continuidade=continuidade_heroi,
                    flip_origem=flip_origem_heroi,
                    recorte_id=recorte_heroi,
                    caixa=caixa_heroi,
                    espelhado=espelho_heroi,
                    virada=primeiro_trecho_do_ato and ato_inicio > 0,
                ))
                primeiro_trecho_do_ato = False
            else:
                # Primeiro trecho: layout completo (com FLIP e entrada).
                s0, e0, _tipo0, _payload0 = segmentos[0]
                if e0 > s0:
                    trechos.append(Trecho(
                        ato_indice=indice_ato,
                        ato_inicio=ato_inicio,
                        ato_dur=ato_dur,
                        frame_inicio=s0,
                        frame_fim=e0,
                        tipo="batida",
                        prefixo=marca_batida,
                        corpo=corpo_batida,
                        continuidade=continuidade_heroi,
                        flip_origem=flip_origem_heroi,
                        recorte_id=recorte_heroi,
                        caixa=caixa_heroi,
                        espelhado=espelho_heroi,
                        virada=primeiro_trecho_do_ato and ato_inicio > 0,
                    ))
                    primeiro_trecho_do_ato = False
                for inicio_seg, fim_seg, _tipo_seg, payload in segmentos[1:]:
                    if fim_seg <= inicio_seg:
                        continue
                    stickers_seg = (
                        payload if payload is not None else stickers
                    )
                    tipo_seg = tipos_segmento.get(inicio_seg, "corte")
                    rid_seg, caixa_seg, esp_seg = _dados_do_heroi(stickers_seg)
                    trechos.append(Trecho(
                        ato_indice=indice_ato,
                        ato_inicio=ato_inicio,
                        ato_dur=ato_dur,
                        frame_inicio=inicio_seg,
                        frame_fim=fim_seg,
                        tipo=tipo_seg,
                        prefixo=f"        {{/* corte:{tipo_seg} */}}\n",
                        stickers=tuple(stickers_seg),
                        conteudo_parado=tuple(conteudo_parado),
                        reframe=payload is not None,
                        camera_start=inicio_seg - ato_inicio,
                        # O bloco interno entra com `continuous` de si mesmo
                        # (from* = caixa nova): nao anima, e corte seco.
                        continuidade=True,
                        flip_origem=caixa_seg,
                        recorte_id=rid_seg,
                        caixa=caixa_seg,
                        espelhado=esp_seg,
                        virada=primeiro_trecho_do_ato and ato_inicio > 0,
                    ))
                    primeiro_trecho_do_ato = False
            ultimo_payload = segmentos[-1][3]
            trecho_anterior = (
                list(ultimo_payload) if ultimo_payload is not None else stickers
            )
            trecho_anterior_reenquadro = ultimo_payload is not None
            enquadramento_anterior = _assinatura_enquadramento(trecho_anterior)
            indice_global += 1

        titulo_jsx = ""
        # Regra 2: titulo so no gancho (<= 2,5 s) e cabecalho de ato so na
        # virada, com janela de ~1,5 s. Nunca junto do carimbo (mesma faixa).
        if mostra_titulo:
            usa_title = True
            tam = 84 if len(titulo) > 22 else (96 if len(titulo) > 16 else 110)
            titulo_jsx = (
                "        <KineticTitle\n"
                f"          title={{{json.dumps(titulo, ensure_ascii=False)}}}\n"
                "          y={250}\n"
                f"          size={{{tam}}}\n"
                "          enterFrame={0}\n"
                f"          holdFrames={{{hold_titulo}}}\n"
                "        />\n"
            )

        stage_props = [f'palette="{paleta}"']
        if bg_image:
            stage_props.append(f"bgImage={{{json.dumps(bg_image, ensure_ascii=False)}}}")
        if paleta == "crimson" or not bg_image:
            stage_props.append("rings")
        if shake_rel:
            stage_props.append(f"shakeAtFrames={{{json.dumps(sorted(shake_rel))}}}")

        atos_meta.append({
            "indice": indice_ato,
            "inicio": ato_inicio,
            "dur": ato_dur,
            "stage": " ".join(stage_props),
            "titulo": titulo_jsx,
        })

    blocos_atos = [
        _jsx_do_ato(meta, trechos) for meta in atos_meta
    ]

    usa_impact = bool(impact_frames)
    kit_imports = ["Stage", "CutoutSticker"]
    if usa_title:
        kit_imports.append("KineticTitle")
    if usa_doc:
        kit_imports.append("DocumentCard")
    if usa_stamp:
        kit_imports.append("ChalkStamp")
    if usa_grafico:
        kit_imports.append("ExplainerGraphic")
    if usa_impact:
        kit_imports.append("ImpactFlash")

    impact_jsx = (
        f"\n      <ImpactFlash atFrames={{{json.dumps(sorted(impact_frames))}}}"
        f" fullColorFrames={{{json.dumps(sorted(corte_para_preto))}}} />"
        if usa_impact else ""
    )
    sfx_bloco = ("\n" + "\n".join(sfx_seqs)) if sfx_seqs else ""

    tsx = (
        MARCA_TSX_DETERMINISTICO + "\n"
        'import React from "react";\n'
        'import { AbsoluteFill, Audio, Sequence, staticFile } from "remotion";\n'
        f'import {{ {", ".join(kit_imports)} }} from "./components/HorrorKit";\n\n'
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        '    <Audio src={staticFile("sfx/drone.mp3")} volume={0.28} />\n'
        + "\n".join(blocos_atos)
        + impact_jsx
        + sfx_bloco
        + "\n  </AbsoluteFill>\n"
        ");\n"
    )
    return tsx, trechos


def gerar_tsx_deterministico(
    plano: dict[str, Any],
    assets: list[dict[str, Any]],
    total_frames: int,
    captions: list[dict[str, Any]] | None = None,
    *,
    registro_cortes: list[dict[str, Any]] | None = None,
) -> str:
    """Gera `src/Episode.tsx` deterministico a partir de `plano_visual.json`.

    `registro_cortes`, quando dado, recebe os cortes derivados da MESMA lista de
    trechos que renderizou o TSX (`cortes_dos_trechos`): cada instante em que o
    enquadramento efetivo muda sem FLIP (virada de ato, inicio de batida,
    reenquadro agendado), sem o frame 0 e sem duplicatas. O
    `montar_remotion_m4` grava isso em `cortes_montagem.json` (rodada 12): e o
    registro que o `--verificar` usa no lugar do `scdet`, que nao enxerga
    reenquadro da mesma figura.
    """
    tsx, trechos = _gerar_tsx_e_trechos(plano, assets, total_frames, captions)
    if registro_cortes is not None:
        registro_cortes.extend(
            {"frame": corte["frame"], "tipo": corte["tipo"]}
            for corte in cortes_dos_trechos(trechos)
        )
    return tsx


def plano_de_trechos(
    plano: dict[str, Any],
    assets: list[dict[str, Any]],
    total_frames: int,
    captions: list[dict[str, Any]] | None = None,
) -> list[Trecho]:
    """Lista estruturada de trechos do episodio (fonte unica do TSX e dos cortes)."""
    return _gerar_tsx_e_trechos(plano, assets, total_frames, captions)[1]


def gravar_cortes_montagem(
    pasta: str | Path,
    cortes: list[dict[str, Any]],
    destino: str | Path,
    *,
    fps: int = FPS,
    duracao_s: float,
    modo: str = "deterministico",
) -> Path:
    """Grava `cortes_montagem.json` na pasta do episodio (rodada 12).

    `cortes` vem de `cortes_dos_trechos` sobre a lista de trechos que renderizou
    o TSX (`{frame, tempo_s, tipo}`); o `tempo_s` e recalculado do frame dividido
    pelo fps. O
    `sha256_short` e lido do MP4 final ja escrito em `destino`: o `--verificar`
    so usa o registro se ele bater com o `short.mp4` verificado, entao um
    fallback/capa que reescreva o video cai de volta no detector (scdet).

    `modo` marca de onde veio o registro. So a montagem deterministica produz
    os cortes registrados; o `regerar_cortes_montagem` recusa episodios de
    outro modo para nunca gravar cortes do deterministico no MP4 do LLM.
    """
    registros: dict[int, str] = {}
    for item in cortes:
        frame = int(item["frame"])
        if frame > 0 and frame not in registros:
            registros[frame] = str(item["tipo"])
    arquivo = Path(pasta) / "cortes_montagem.json"
    arquivo.write_text(
        json.dumps(
            {
                "fps": fps,
                "duracao_s": round(float(duracao_s), 3),
                "modo": str(modo),
                "sha256_short": _sha256_arquivo(Path(destino)),
                "cortes": [
                    {"frame": frame, "tempo_s": round(frame / fps, 3), "tipo": tipo}
                    for frame, tipo in sorted(registros.items())
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return arquivo


def _assets_do_disco(pasta: Path, plano: dict[str, Any]) -> list[dict[str, Any]]:
    """Manifest minimo a partir dos PNGs ja gravados na pasta do episodio.

    Usado so para recalcular o registro de cortes (a montagem ja foi
    renderizada). O registro nao depende do recorte aparado, apenas dos ids.
    """
    assets: list[dict[str, Any]] = []
    for item in plano.get("recortes") or []:
        aid = item.get("id")
        if not aid:
            continue
        arquivo = pasta / f"recorte-{aid}.png"
        if not arquivo.is_file():
            continue
        with Image.open(arquivo) as img:
            w, h = img.size
        assets.append({
            "id": str(aid), "kind": "cutout",
            "file": f"assets/{aid}.png", "w": w, "h": h,
        })
    for item in plano.get("fundos") or []:
        aid = item.get("id")
        if not aid:
            continue
        arquivo = pasta / f"fundo-{aid}.png"
        if not arquivo.is_file():
            continue
        with Image.open(arquivo) as img:
            w, h = img.size
        assets.append({
            "id": str(aid), "kind": "bg",
            "file": f"assets/{aid}.png", "path": str(arquivo), "w": w, "h": h,
        })
    return assets


def _modo_da_montagem(pasta: Path) -> str | None:
    """Modo que montou o episodio: marca do TSX, manifesto e registro validado.

    A ordem importa: a marca no `remotion_episode.tsx` efetivamente renderizado
    manda; depois o `remotion_modo` do manifesto; por ultimo o `modo` do
    `cortes_montagem.json`, e so quando o `sha256_short` bate com o `short.mp4`
    (registro velho de outro render nao pode decidir o modo).
    """
    tsx = pasta / "remotion_episode.tsx"
    if tsx.is_file():
        try:
            if MARCA_TSX_DETERMINISTICO in tsx.read_text(encoding="utf-8"):
                return "deterministico"
        except OSError:
            pass
    manifesto_path = pasta / "manifesto.json"
    if manifesto_path.is_file():
        try:
            manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifesto = None
        if isinstance(manifesto, dict):
            modo = manifesto.get("remotion_modo")
            if isinstance(modo, str) and modo.strip():
                return modo.strip()
    registro_path = pasta / "cortes_montagem.json"
    video = pasta / "short.mp4"
    if registro_path.is_file() and video.is_file():
        try:
            registro = json.loads(registro_path.read_text(encoding="utf-8"))
            sha = _sha256_arquivo(video)
        except (OSError, ValueError):
            return None
        if isinstance(registro, dict):
            modo = registro.get("modo")
            registro_sha = registro.get("sha256_short")
            if (
                isinstance(modo, str) and modo.strip()
                and isinstance(registro_sha, str) and registro_sha
                and registro_sha == sha
            ):
                return modo.strip()
    return None


def regerar_cortes_montagem(pasta: str | Path) -> Path:
    """Recalcula `cortes_montagem.json` de um episodio ja renderizado (rodada 12).

    Reconstroi as mesmas entradas do gravador (`plano_visual.json`, captions do
    SRT/ASS e `roteiro.json`) e roda `plano_de_trechos` so para coletar o
    registro. Mantem o `sha256_short` do `short.mp4` existente: nada e
    re-renderizado.

    So vale para episodio montado no modo deterministico: o `short.mp4` do LLM
    nao segue os cortes do gerador, e gravar o registro deterministico nele
    seria mentira com o sha do video errado. Recusa com erro claro.
    """
    pasta = Path(pasta)
    video = pasta / "short.mp4"
    if not video.is_file():
        raise FileNotFoundError(f"short.mp4 ausente em {pasta}")
    modo = _modo_da_montagem(pasta)
    if modo not in ("deterministico", "deterministico_fallback"):
        raise RuntimeError(
            "regerar_cortes_montagem so aceita episodio montado no modo "
            f"deterministico; {pasta} esta como {modo!r}"
        )
    plano = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    roteiro_path = pasta / "roteiro.json"
    roteiro = (
        json.loads(roteiro_path.read_text(encoding="utf-8"))
        if roteiro_path.is_file() else None
    )
    dur = _duracao_media(str(video))
    total_frames = max(FPS, int(math.ceil(dur * FPS)))
    ass = pasta / "legendas.ass"
    captions = converter_srt_para_cues(
        str(pasta / "legendas.srt"),
        duracao_s=dur,
        fps=FPS,
        texto_referencia=_texto_do_roteiro(roteiro),
        ass_path=str(ass) if ass.is_file() else None,
    )
    trechos = plano_de_trechos(
        plano, _assets_do_disco(pasta, plano), total_frames, captions,
    )
    return gravar_cortes_montagem(
        pasta, cortes_dos_trechos(trechos), video,
        fps=FPS, duracao_s=total_frames / FPS,
    )

def raiz_workspace_remotion() -> Path:
    return Path(os.getenv("DRAMAMUSE_REMOTION_DIR") or "/var/tmp/dramamuse-remotion").resolve()


def montar_remotion_m4(
    pasta: str,
    roteiro: dict[str, Any],
    imagens: list[str],
    audio: str,
    srt: str,
    destino: str,
    *,
    bgm: str | None = None,
    capa: str | None = None,
    duracao_s: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Renderiza `destino` usando Remotion + MiniMax-M4 e devolve metadados do render."""
    if dry_run:
        raise RuntimeError("remotion_m4 desabilitado em dry_run")
    modo = remotion_modo_ativo()
    ok, motivo = disponivel()
    if not ok:
        raise RuntimeError(f"remotion_m4 indisponivel: {motivo}")

    key = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    dur = float(duracao_s) if duracao_s and duracao_s > 0 else _duracao_media(audio)
    total_frames = max(FPS, int(math.ceil(dur * FPS)))
    tem_capa = bool(capa and os.path.isfile(capa))
    cache_root = raiz_workspace_remotion()

    with _trava(cache_root):
        preparar_workspace_remotion(cache_root, total_frames, tem_capa=tem_capa)

        # Copia audio da narracao para public/audio/narracao.mp3
        nar_dst = cache_root / "public/audio/narracao.mp3"
        if audio.lower().endswith(".mp3"):
            _copiar(audio, nar_dst)
        else:
            rodar_comando(
                ["ffmpeg", "-y", "-v", "error", "-i", audio, "-c:a", "libmp3lame",
                 "-q:a", "2", str(nar_dst)],
                timeout=600, o_que="converter narração para o Remotion",
            )

        gerar_sfx_procedurais(cache_root / "public/sfx", dur)
        ass_irmao = os.path.splitext(srt)[0] + ".ass"
        captions = converter_srt_para_cues(
            srt, duracao_s=dur, fps=FPS,
            texto_referencia=_texto_do_roteiro(roteiro),
            ass_path=ass_irmao if os.path.isfile(ass_irmao) else None,
        )
        (cache_root / "src/captions.json").write_text(
            json.dumps(captions, ensure_ascii=False, indent=2), encoding="utf-8",
        )

        plano, usos_plano = _carregar_ou_gerar_plano(
            pasta, roteiro, captions, total_frames, key,
        )
        assets, n_imagens = preparar_assets_plano_visual(
            pasta, plano, cache_root / "public", capa=capa,
        )
        if not assets:
            raise RuntimeError("remotion_m4 sem assets validos para renderizar")

        usos: list[dict[str, Any]] = []
        episode_tsx = cache_root / "src/Episode.tsx"
        modo_efetivo = modo
        fallback_motivo: str | None = None
        # Rodada 12: o deterministico registra os cortes que a montagem decide.
        cortes_registrados: list[dict[str, Any]] = []

        def _render_deterministico(motivo_fb: str | None = None) -> None:
            nonlocal modo_efetivo, fallback_motivo
            tsx_det = gerar_tsx_deterministico(
                plano, assets, total_frames, captions,
                registro_cortes=cortes_registrados,
            )
            episode_tsx.write_text(tsx_det, encoding="utf-8")
            tsc_det = _rodar_tsc(cache_root)
            if tsc_det.returncode != 0:
                raise RuntimeError(
                    f"TSX deterministico falhou no tsc --noEmit:\n{(tsc_det.stdout + tsc_det.stderr)[:2000]}"
                )
            if motivo_fb is not None:
                modo_efetivo = "deterministico_fallback"
                fallback_motivo = motivo_fb

        if modo == "deterministico":
            _render_deterministico()
            if usos_plano:
                usos.extend(usos_plano)
        else:
            kit_code = (cache_root / "src/components/HorrorKit.tsx").read_text(encoding="utf-8")
            sys_prompt, usr_prompt = _montar_prompts_m4(
                roteiro, captions, assets, plano, total_frames, kit_code, tem_capa,
            )

            mensagens: list[dict[str, Any]] = [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": usr_prompt},
            ]
            # O plano visual vem antes no tempo, mas o primeiro uso do manifesto
            # segue sendo a geracao (contrato de verificar._checar_render_remotion).
            m4_ok = False
            erro = ""
            for tentativa in range(3):
                etapa = "geracao" if tentativa == 0 else "correcao"
                numero = max(1, tentativa)
                try:
                    bruto, uso = _chamar_m4_api(
                        mensagens, key, max_tokens=24000,
                    )
                except Exception as exc:  # noqa: BLE001 - falha de API cai no deterministico
                    erro = f"{type(exc).__name__}: {exc}"
                    if tentativa == 2:
                        break
                    continue
                (Path(pasta) / f"remotion_m4_raw-{etapa}-{numero}.txt").write_text(
                    bruto, encoding="utf-8",
                )
                usos.append({**uso, "etapa": etapa})
                tsx = _injetar_abaixo_do_titulo(_extrair_tsx(bruto))
                if len(tsx) < 200 or "export const Episode" not in tsx:
                    erro = f"Invalid or incomplete TSX ({len(tsx)} chars)."
                else:
                    episode_tsx.write_text(tsx, encoding="utf-8")
                    tsc = _rodar_tsc(cache_root)
                    if tsc.returncode == 0:
                        m4_ok = True
                        break
                    erro = f"TypeScript failed tsc --noEmit:\n{(tsc.stdout + tsc.stderr)[:2000]}"
                    mensagens.append({"role": "assistant", "content": f"```tsx\n{tsx}```"})

                if tentativa < 2:
                    mensagens.append({
                        "role": "user",
                        "content": (
                            f"{erro}\nReturn ONLY the complete `src/Episode.tsx` file in a TSX code block, "
                            "with an export const Episode declaration. Do not include reasoning."
                        ),
                    })

            if m4_ok:
                if _revisao_ligada():
                    usos.append(_revisar_visual(cache_root, episode_tsx, key, total_frames, Path(pasta)))
            else:
                motivo_limpo = redigir(f"MiniMax-M4 falhou apos 3 tentativas: {erro[:400]}")
                print(
                    f"Aviso: {motivo_limpo[:240]}; usando fallback deterministico.",
                    flush=True,
                )
                _render_deterministico(motivo_fb=motivo_limpo)

            if usos_plano:
                usos.extend(usos_plano)

        raw_mp4 = cache_root / "out/remotion_raw.mp4"
        if raw_mp4.exists():
            raw_mp4.unlink()
        from . import remotion_executor

        # O passo pesado (`npx remotion render`) escolhe o executor: PC ligado,
        # Instabox so com `DRAMAMUSE_REMOTION_INSTABOX=1` ou a propria VPS;
        # falha remota cai no proximo.
        info_render = remotion_executor.executar_render(cache_root, raw_mp4)

        finalizar_mp4_com_audio(raw_mp4, destino, bgm=bgm, total_s=dur)
        shutil.copy2(episode_tsx, os.path.join(pasta, "remotion_episode.tsx"))
        # Registro da montagem depois que o MP4 final existe: o sha e do arquivo
        # que o --verificar vai medir (rodada 12).
        if cortes_registrados and os.path.isfile(destino):
            gravar_cortes_montagem(
                pasta, cortes_registrados, destino,
                fps=FPS, duracao_s=total_frames / FPS, modo=modo_efetivo,
            )

    custo = round(sum(float(u.get("estimated_cost_usd") or 0.0) for u in usos), 5)
    meta_saida: dict[str, Any] = {
        "mp4": os.path.basename(destino),
        "renderer": "remotion_m4",
        "remotion_modo": modo_efetivo,
        "recortes_provedor": recortes_provedor_ativo(),
        **info_render,
        "m4_usage": usos,
        "custo_m4_usd": custo,
        "n_imagens_minimax": n_imagens,
    }
    if fallback_motivo is not None:
        meta_saida["remotion_fallback_motivo"] = fallback_motivo
    return meta_saida
