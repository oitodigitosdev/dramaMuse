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
import contextvars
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
from pathlib import Path
from typing import Any, Iterator

import requests
from PIL import Image, ImageFilter

from . import direcao_visual, plano_visual, remotion_tsx
from .remotion_executor import rodar_comando
from .utils import executar_http, redigir, sem_bearer, verificar_http

from . import gastos, recuperacao

# A validacao pura do plano e as constantes do dominio vivem em `plano_visual`
# e a composicao deterministica do `Episode.tsx` em `remotion_tsx`. Reexportados
# aqui para nao quebrar clientes nem os mocks que miram este modulo.
SFX_VALIDOS = plano_visual.SFX_VALIDOS
PALETAS_VALIDAS = plano_visual.PALETAS_VALIDAS
ESCALAS_VALIDAS = plano_visual.ESCALAS_VALIDAS
ENTRADAS_VALIDAS = plano_visual.ENTRADAS_VALIDAS
POSES_VALIDAS = plano_visual.POSES_VALIDAS
POSES_OBRIGATORIAS = plano_visual.POSES_OBRIGATORIAS
COMPOSICOES_VALIDAS = plano_visual.COMPOSICOES_VALIDAS
GRAFICOS_VALIDOS = plano_visual.GRAFICOS_VALIDOS
BATIDA_MIN_FRAMES = plano_visual.BATIDA_MIN_FRAMES
BATIDA_MAX_FRAMES = plano_visual.BATIDA_MAX_FRAMES
MAX_APOIO = plano_visual.MAX_APOIO
_ID_ASSET = plano_visual._ID_ASSET
_e_inteiro = plano_visual._e_inteiro
_validar_plano = plano_visual._validar_plano
_validar_exigencias_de_historia = plano_visual._validar_exigencias_de_historia
_dividir_documento = remotion_tsx._dividir_documento
_from_para_entrada = remotion_tsx._from_para_entrada
_layout_batida = remotion_tsx._layout_batida
gerar_tsx_deterministico = remotion_tsx.gerar_tsx_deterministico
_caixa_elemento = remotion_tsx._caixa_elemento
_sobreposicao_fracao = remotion_tsx._sobreposicao_fracao
_encaixar_x = remotion_tsx._encaixar_x
_encaixar_y = remotion_tsx._encaixar_y
_altura_do_sticker = remotion_tsx._altura_do_sticker
_resolver_colisoes = remotion_tsx._resolver_colisoes
_finalizar_layout = remotion_tsx._finalizar_layout
_palavras_das_cues = remotion_tsx._palavras_das_cues
_palavras_enfatizadas = remotion_tsx._palavras_enfatizadas
_peso_palavra = remotion_tsx._peso_palavra
agendar_cortes = remotion_tsx.agendar_cortes
_intervalos_de_corte = remotion_tsx._intervalos_de_corte
_caixa_visivel = remotion_tsx._caixa_visivel
_colide_com = remotion_tsx._colide_com
_afastar_das_caixas = remotion_tsx._afastar_das_caixas
_ajustar_y_rotacao = remotion_tsx._ajustar_y_rotacao
_limitar_por_zona = remotion_tsx._limitar_por_zona
_reenquadrar_sticker = remotion_tsx._reenquadrar_sticker
_reenquadrar_ou_nada = remotion_tsx._reenquadrar_ou_nada
_jsx_reenquadro = remotion_tsx._jsx_reenquadro
_jsx_cutout_segmento = remotion_tsx._jsx_cutout_segmento
_x_oposto = remotion_tsx._x_oposto
_aspecto_recorte = remotion_tsx._aspecto_recorte
_caixa_por_fracao = remotion_tsx._caixa_por_fracao
_centro_na_base = remotion_tsx._centro_na_base
_reservar_faixa_titulo = remotion_tsx._reservar_faixa_titulo
_assinatura_enquadramento = remotion_tsx._assinatura_enquadramento
_ocupacao_palco = remotion_tsx._ocupacao_palco
_maior_regiao_livre = remotion_tsx._maior_regiao_livre
_fundo_do_vizinho = remotion_tsx._fundo_do_vizinho
Trecho = remotion_tsx.Trecho
_dados_do_heroi = remotion_tsx._dados_do_heroi
_jsx_do_trecho = remotion_tsx._jsx_do_trecho
_jsx_do_ato = remotion_tsx._jsx_do_ato
cortes_dos_trechos = remotion_tsx.cortes_dos_trechos
_gerar_tsx_e_trechos = remotion_tsx._gerar_tsx_e_trechos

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
REFERENCIA_ESTILO_SUFIXO = (
    "Use the attached mascot image as a STYLE REFERENCE ONLY (line weight, outline, "
    "flat colors, shading and natural proportions); do NOT copy the boy's identity, "
    "face, hair, clothes or pose onto monsters, animals, objects or other characters. "
    "Keep each subject's own identity and appearance as described in the prompt."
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
# Distancia minima do corte interno em relacao a batida (inicio e fim): com 4
# quadros um corte agendado colava na virada da batida e criava trechos de
# 7-13 quadros (piscadas). 15 quadros = 0,5 s de tela para cada lado do corte,
# sem zerar o reenquadro nas batidas curtas (~2 s) do T1.
MARGEM_CORTE_BATIDA = remotion_tsx.MARGEM_CORTE_BATIDA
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
# Rotulos que a marca do TSX pode refinar no registro de cortes.
_MODOS_DETERMINISTICOS = ("deterministico", "deterministico_fallback")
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


# Provedor que de fato gerou o ultimo asset; `None` quando a tentativa falhou
# antes do provedor ou veio de um `_tentar_gerar_imagem` injetado em teste.
_ULTIMO_PROVEDOR_IMAGEM: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "remotion_ultimo_provedor_imagem", default=None,
)


class _ContagemImagens(int):
    """Total de tentativas de asset (int) com sucessos por provedor e reuso.

    Continua sendo um `int` para preservar a assinatura
    `(manifest, n_imagens)` de `preparar_assets_plano_visual`. O total conta
    apenas as tentativas: `runware`/`minimax` contam somente os assets gerados
    por cada provedor e `reuso` conta os brutos reaproveitados sem POST (sem
    somar o reuso ao total).
    """

    runware: int
    minimax: int
    reuso: int

    def __new__(
        cls, total: int, *, runware: int = 0, minimax: int = 0, reuso: int = 0,
    ) -> "_ContagemImagens":
        contagem = super().__new__(cls, total)
        contagem.runware = runware
        contagem.minimax = minimax
        contagem.reuso = reuso
        return contagem


def _provedor_imagens() -> str:
    """Provedor efetivo dos recortes/fundos (configuracao + chaves presentes)."""
    from . import minimax

    ativo = recortes_provedor_ativo()
    if ativo == "runware" and minimax.chaves_runware():
        return "runware"
    if sem_bearer(os.getenv("MINIMAX_API_KEY", "")):
        return "minimax"
    return ativo


def _detalhar_imagens(n_imagens: int) -> dict[str, int]:
    """Separa tentativas, sucessos por provedor e reuso de brutos.

    O total e sempre o numero de tentativas de asset; `runware`/`minimax` sao
    os assets que cada provedor gerou e `reuso` os brutos que nao chamaram a
    API. Quando o retorno e um `int` opaco (chamador antigo ou teste que injeta
    a contagem), atribui ao provedor efetivo em vez de chamar tudo de MiniMax.
    """
    total = int(n_imagens)
    runware = getattr(n_imagens, "runware", None)
    minimax = getattr(n_imagens, "minimax", None)
    reuso = int(getattr(n_imagens, "reuso", 0) or 0)
    if runware is None or minimax is None:
        if _provedor_imagens() == "runware":
            runware, minimax = total, 0
        else:
            runware, minimax = 0, total
    return {
        "n_imagens_minimax": int(minimax),
        "n_imagens_runware": int(runware),
        "n_imagens_asset_tentativas": total,
        "n_imagens_asset_reuso": reuso,
    }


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


def _recorte_fundo_modo() -> str:
    """Modo da remocao de fundo dos recortes: birefnet (padrao) ou local."""
    return os.getenv("DRAMAMUSE_RECORTE_FUNDO", "birefnet").strip().lower() or "birefnet"


def _alfa_utilizavel(caminho: Path) -> bool:
    """Cache do BiRefNet so vale se abre e tem sujeito visivel no limiar da mascara."""
    from . import minimax

    try:
        with Image.open(caminho) as imagem:
            alfa = imagem.convert("RGBA").getchannel("A")
    except (OSError, ValueError):
        return False
    binaria = alfa.point(lambda v: 255 if v >= minimax.LIMIAR_ALFA_BG else 0)
    return binaria.getbbox() is not None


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


def _recorte_branco_defeituoso(origem: str | Path, fracao_minima: float = 0.02) -> bool:
    """Recorte quase todo branco (imagem vazia ou sujeito minusculo).

    `borda_clara` aceita qualquer imagem com borda clara, inclusive um PNG
    branco vazio devolvido pelo provedor. Esse bruto viraria um sticker sem
    sujeito visivel no palco. Exige tinta escura/colorida cobrindo ao menos
    `fracao_minima` da imagem.
    """
    with Image.open(origem) as imagem:
        img = imagem.convert("RGB")
        w, h = img.size
        pix = img.load()
        nao_claros = 0
        for y in range(h):
            for x in range(w):
                r, g, b = pix[x, y]
                if not (
                    min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30
                ):
                    nao_claros += 1
    return nao_claros < max(64, int(w * h * fracao_minima))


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


def _mascara_do_alfa(origem: str | Path, tamanho: tuple[int, int]) -> Image.Image:
    """Binariza o alfa do BiRefNet no limiar 128 preservando o anti-alias da borda."""
    with Image.open(origem) as imagem:
        alfa = imagem.convert("RGBA").getchannel("A")
    if alfa.size != tamanho:
        alfa = alfa.resize(tamanho, Image.LANCZOS)
    return alfa.point(lambda v: 0 if v < 128 else v)


def _inundar_fundo_das_bordas(
    img: Image.Image,
    claro: "collections.abc.Callable[[int, int], bool]",
    *,
    pular_inferior: set[int] | None = None,
) -> bytearray:
    """Marca (bytearray w*h) o claro conectado as bordas da imagem.

    `pular_inferior` permite ignorar colunas da borda de baixo: usado para
    preservar roupa clara cortada pela borda entre tracos escuros.
    """
    w, h = img.size
    bg = bytearray(w * h)
    q: collections.deque[tuple[int, int]] = collections.deque()

    def _semear(x: int, y: int) -> None:
        idx = y * w + x
        if not bg[idx] and claro(x, y):
            bg[idx] = 1
            q.append((x, y))

    for x in range(w):
        _semear(x, 0)
        if pular_inferior is None or x not in pular_inferior:
            _semear(x, h - 1)
    for y in range(h):
        _semear(0, y)
        _semear(w - 1, y)
    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not bg[idx] and claro(nx, ny):
                    bg[idx] = 1
                    q.append((nx, ny))
    return bg


def _limitar_mascara_fundo_externo(img: Image.Image, mascara: Image.Image) -> Image.Image:
    """Tira da mascara so o fundo quase puro conectado a borda externa.

    O BiRefNet as vezes inventa uma saia/aba de fundo branco abaixo do sujeito.
    O flood-fill aqui parte da borda do original e so alcanca pixeis quase
    puros (perto de branco e sem matiz), bem mais restrito que o limiar do
    fundo branco: roupas off-white/cinza e detalhes da gravura ficam intactos.
    Roupa clara cortada pela borda inferior entre tracos escuros (sujeito
    cortado) tambem nao recebe semente naquela borda e e preservada.
    """
    w, h = img.size
    pix = img.load()

    def _claro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return min(r, g, b) >= 245 and (max(r, g, b) - min(r, g, b)) <= 8

    def _escuro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return (r + g + b) < 160 * 3

    pular_inferior: set[int] = set()
    if h > 1:
        x = 0
        while x < w:
            if _escuro(x, h - 1):
                x += 1
                continue
            inicio = x
            while x < w and not _escuro(x, h - 1):
                x += 1
            # Corrida clara na borda inferior cercada por tracos escuros
            # dos dois lados: e roupa/sujeito cortado, nao fundo externo.
            if inicio > 0 and x < w:
                for xx in range(inicio, x):
                    if _claro(xx, h - 1):
                        pular_inferior.add(xx)

    bg = _inundar_fundo_das_bordas(img, _claro, pular_inferior=pular_inferior)

    dados = bytearray(mascara.tobytes())
    for idx, externo in enumerate(bg):
        if externo:
            dados[idx] = 0
    return Image.frombytes("L", (w, h), bytes(dados))


def _restaurar_claro_entre_contornos_verticais(
    img: Image.Image, mascara: Image.Image,
) -> Image.Image:
    """Devolve ao sujeito claros que o alfa do BiRefNet deixou vazarem.

    Em roupas off-white o BiRefNet as vezes abre buracos abertos para fora e
    apaga partes claras entre os tracos escuros da gravura. Aqui um claro do
    original (fora do fundo quase branco/neutro) so volta quando esta entre
    dois contornos quase verticais persistentes com apoio do alfa: procura
    pixeis escuros ancorados no alfa (dx <= 2), mede a persistencia vertical
    numa janela e preenche, linha a linha, os claros perdidos entre contornos
    consecutivos. Tons proximos ao fundo claro medido nas bordas (inclusive em
    vaos fechados), vaos entre bracos e a saia branca inventada na Lina ficam
    de fora pelo criterio de cor; mascara vazia nao e recuperada. O fechamento
    de micro-vaos so vale para lacunas encostadas em pixel restaurado e que
    nao sejam cor de fundo.
    """
    if mascara.getbbox() is None:
        return mascara
    w, h = img.size
    pix = img.load()
    dados_originais = mascara.tobytes()
    suporte = bytearray(1 if v >= 128 else 0 for v in dados_originais)

    def _escuro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return (r + g + b) < 160 * 3

    # Fundo claro real medido nas bordas: tons proximos a ele nao sao roupa,
    # mesmo quando um vao fechado os esconde da borda.
    amostras: list[tuple[int, int, int]] = []
    for x in range(w):
        for y in (0, h - 1):
            r, g, b, _ = pix[x, y]
            if min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30:
                amostras.append((r, g, b))
    for y in range(h):
        for x in (0, w - 1):
            r, g, b, _ = pix[x, y]
            if min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30:
                amostras.append((r, g, b))
    cor_fundo: tuple[int, int, int] | None = None
    if amostras:
        canais = [
            sorted(a[canal] for a in amostras)[len(amostras) // 2]
            for canal in range(3)
        ]
        cor_fundo = (canais[0], canais[1], canais[2])

    def _fundo_claro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        if min(r, g, b) >= 245 and (max(r, g, b) - min(r, g, b)) <= 3:
            return True
        if cor_fundo is not None:
            dr = r - cor_fundo[0]
            dg = g - cor_fundo[1]
            db = b - cor_fundo[2]
            if dr * dr + dg * dg + db * db <= 6 * 6:
                return True
        return False

    def _claro_do_sujeito(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        if min(r, g, b) < 216 or (max(r, g, b) - min(r, g, b)) > 30:
            return False
        # Fundo quase branco e antialias neutro claro da borda nao sao
        # roupa clara: o vestido off-white tem matiz perceptivel.
        if (max(r, g, b) - min(r, g, b)) <= 8:
            return False
        return not _fundo_claro(x, y)

    # Traco escuro com apoio do alfa por perto (mesma linha, +-2 px).
    ancorado = bytearray(w * h)
    for y in range(h):
        base = y * w
        for x in range(w):
            if not _escuro(x, y):
                continue
            for xx in range(max(0, x - 2), min(w, x + 3)):
                if suporte[base + xx]:
                    ancorado[base + x] = 1
                    break

    # Projecao horizontal +-2 px para tolerar traco quase vertical serrilhado.
    por_linha = bytearray(w * h)
    for y in range(h):
        base = y * w
        for x in range(w):
            for xx in range(max(0, x - 2), min(w, x + 3)):
                if ancorado[base + xx]:
                    por_linha[base + x] = 1
                    break

    prefixo = [0] * ((h + 1) * w)
    for y in range(h):
        base = y * w
        base_atual = (y + 1) * w
        for x in range(w):
            prefixo[base_atual + x] = prefixo[base + x] + por_linha[base + x]

    raio = max(8, min(24, min(w, h) // 24))
    contorno = bytearray(w * h)
    for y in range(h):
        inicio = max(0, y - raio)
        fim = min(h, y + raio + 1)
        minimo = (fim - inicio) * 0.65
        base = y * w
        for x in range(w):
            if not ancorado[base + x]:
                continue
            if prefixo[fim * w + x] - prefixo[inicio * w + x] >= minimo:
                contorno[base + x] = 1

    restaurado = bytearray(dados_originais)
    restaurado_agora = bytearray(w * h)
    for y in range(h):
        base = y * w
        esquerda: int | None = None
        for x in range(w):
            if not contorno[base + x]:
                continue
            if esquerda is not None:
                for xx in range(esquerda + 1, x):
                    if not suporte[base + xx] and _claro_do_sujeito(xx, y):
                        restaurado[base + xx] = 255
                        restaurado_agora[base + xx] = 1
            esquerda = x
    # Fecha micro-vaos horizontais (1-2 px) de antialias entre tracos ja
    # opacos: sem isso a abertura da limpeza de alfa corta a roupa restaurada.
    # So fecha lacuna encostada em pixel restaurado e nunca cobre fundo.
    for y in range(h):
        base = y * w
        x = 0
        while x < w:
            if restaurado[base + x] >= 128:
                x += 1
                continue
            inicio = x
            while x < w and restaurado[base + x] < 128:
                x += 1
            if inicio > 0 and x < w and (x - inicio) <= 2:
                encostado = (
                    restaurado_agora[base + inicio - 1]
                    or restaurado_agora[base + x]
                )
                if encostado and not any(
                    _fundo_claro(xx, y) for xx in range(inicio, x)
                ):
                    for xx in range(inicio, x):
                        restaurado[base + xx] = 255
    return Image.frombytes("L", (w, h), bytes(restaurado))


def _mascara_fundo_branco(img: Image.Image) -> Image.Image:
    """Flood-fill nas bordas claras: mascara L com brancos internos preservados."""
    w, h = img.size
    pix = img.load()

    def _claro(x: int, y: int) -> bool:
        r, g, b, _ = pix[x, y]
        return min(r, g, b) >= 216 and (max(r, g, b) - min(r, g, b)) <= 30

    bg = _inundar_fundo_das_bordas(img, _claro)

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
    return Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in bg))


def recortar_sticker(origem: str | Path, destino: str | Path, borda_px: int = 6,
                     mascara: str | Path | None = None) -> tuple[int, int]:
    """Recorta um sujeito e devolve sticker RGBA com contorno off-white.

    Mesmo `make_sticker` do piloto aprovado: flood-fill nas bordas (PIL puro,
    preservando brancos internos), limpeza de alfa (regra 3: ilhas fora, furos
    fechados, erosao de 1 px e borda suavizada) e contorno unico de 6 px em
    (246,242,233,255), com 8 px de folga. Com `mascara` (PNG com alfa, ex.:
    BiRefNet), o flood-fill e substituido por esse alfa ja limpo; o acabamento
    e o mesmo. Nao existe mais o ramo de card emoldurado para cena cheia:
    imagem sem borda clara e recusada antes de chegar aqui.
    """
    img = Image.open(origem).convert("RGBA")
    w, h = img.size
    if mascara is not None:
        fg_mask = _mascara_do_alfa(mascara, (w, h))
        fg_mask = _limitar_mascara_fundo_externo(img, fg_mask)
        if fg_mask.getbbox() is None:
            # Mascara binarizada no limiar 128 (ou so fundo externo) saiu
            # vazia: o chamador cai no flood-fill e apaga o cache -alfa.
            raise ValueError("mascara de alfa vazia no limiar da remocao de fundo")
        # Corrige buracos abertos de roupa clara em mascaras com sujeito.
        fg_mask = _restaurar_claro_entre_contornos_verticais(img, fg_mask)
    else:
        fg_mask = _mascara_fundo_branco(img)
    fg_mask = _limpar_mascara_alfa(fg_mask)
    if fg_mask.getbbox() is None:
        # Nada sobrou depois da limpeza (com ou sem mascara, inclusive no
        # fallback): nunca gravar PNG transparente.
        raise ValueError("mascara de alfa vazia apos a limpeza")
    if borda_px < 0:
        raise ValueError("borda_px deve ser não negativa")
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if borda_px:
        border_mask = fg_mask.filter(ImageFilter.MaxFilter(size=borda_px * 2 + 1))
        border_mask = border_mask.filter(ImageFilter.GaussianBlur(radius=0.8))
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
    referencia: str | None = None,
) -> None:
    """Chama o Runware (runware:400@2 por padrao) para recortes/fundos em xilogravura."""
    from . import minimax

    chaves = minimax.chaves_runware()
    if not chaves:
        raise RuntimeError("RUNWARE_API_KEY ausente para gerar os assets do plano visual")
    model = os.getenv("RUNWARE_MODEL", "runware:400@2")
    width, height = _DIMENSOES_RUNWARE.get(aspect, (768, 1344))
    extras: dict[str, Any] = {}
    if referencia and aspect != "9:16":
        # Referencia so em recortes (nunca fundos) e apenas como estilo.
        if not prompt.startswith("Same character as the reference."):
            prompt = f"{prompt}, {REFERENCIA_ESTILO_SUFIXO}"
        extras["referencia"] = referencia
    minimax._gerar_runware(
        prompt, str(destino), key=chaves, model=model, width=width, height=height,
        custo=custo, **extras,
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
    referencia: str | None = None,
) -> bool:
    """Tenta gerar no provedor ativo (Runware por padrao com fallback MiniMax).

    `custo` acumula o gasto Runware (mesmo formato de `custo_runware` do T1).
    `permitir_minimax=False` desliga o fallback pago do MiniMax: o T2 so usa
    MiniMax com ok explicito do Marcos, entao sem Runware a imagem nao sai.
    `referencia` e o PNG do mascote em data URI, aplicado so em recortes
    (fundos 9:16 nunca recebem referencia).
    """
    from . import custo as orcamento, minimax

    _ULTIMO_PROVEDOR_IMAGEM.set(None)
    if aspect == "9:16":
        referencia = None
    provedor = recortes_provedor_ativo()
    if provedor == "runware" and minimax.chaves_runware():
        try:
            if referencia is None:
                if custo is None:
                    _gerar_imagem_runware(prompt, destino, aspect)
                else:
                    _gerar_imagem_runware(prompt, destino, aspect, custo=custo)
            else:
                _gerar_imagem_runware(
                    prompt, destino, aspect, custo=custo, referencia=referencia)
            _ULTIMO_PROVEDOR_IMAGEM.set("runware")
            return True
        except orcamento.OrcamentoEsgotado:
            # Teto atingido nao e falha do provedor: nunca vira fallback pago.
            destino.unlink(missing_ok=True)
            raise
        except minimax.DownloadImagemFalhou:
            # O POST pago ja foi aceito: repetir no MiniMax pagaria duas vezes.
            # A gravacao e atomica; o destino anterior valido deve sobreviver.
            raise
        except Exception as exc:  # noqa: BLE001 - falha no Runware cai no MiniMax
            destino.unlink(missing_ok=True)
            if not permitir_minimax:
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
        _ULTIMO_PROVEDOR_IMAGEM.set("minimax")
        return True
    except orcamento.OrcamentoEsgotado:
        destino.unlink(missing_ok=True)
        raise
    except minimax.DownloadImagemFalhou:
        # O POST pago ja foi aceito: propagar como permanente, nao como falha omitida.
        # A gravacao e atomica; o destino anterior valido deve sobreviver.
        raise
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


def _persistir_custo_runware(pasta: str | Path, custo: dict | None) -> None:
    """Grava `custo_runware` no checkpoint depois de cada tentativa (inclusive falha).

    A tentativa que falhou no Runware pode ter custado: sem persistir, a retomada
    recomeçaria a contagem e o teto do episódio seria furado. Carrega o
    `recuperacao.json` existente (ou cria um novo quando ausente) e salva o
    custo; se a leitura ou a gravacao falhar, a falha vira `Permanente` para
    ninguem seguir gastando sem teto contabilizado.
    """
    if custo is None:
        return
    from . import recuperacao

    try:
        estado = recuperacao.carregar(str(pasta))
        estado["custo_runware"] = custo
        recuperacao.salvar(str(pasta), estado)
    except (OSError, ValueError, RuntimeError) as exc:
        motivo = redigir(str(exc)) or type(exc).__name__
        raise recuperacao.Permanente(
            f"falha ao persistir custo Runware no checkpoint: {motivo}"
        ) from exc


def preparar_assets_plano_visual(
    pasta: str | Path,
    plano: dict[str, Any],
    public_dir: Path,
    *,
    capa: str | None = None,
    custo: dict | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Gera/reaproveita recortes e fundos do plano visual e monta o manifest.

    O bruto fica na pasta do episodio (`recorte-<id>.png` / `fundo-<id>.png`):
    se ja existe, nao chama a API de novo. Cada recorte sem borda clara e
    gerado outra vez UMA vez; se insistir, e descartado (nunca vira card).
    `custo` e o mesmo `custo_runware` da capa: cada recorte, repeticao de borda
    e fundo acumula ali (contra o teto) e o checkpoint e atualizado a cada
    tentativa (inclusive falha).
    `DownloadImagemFalhou` de um asset opcional descarta so aquele item (sem
    novo POST, prompt suave, retry de borda/fundo ou MiniMax); se o descarte
    inviabilizar o minimo/poses obrigatorias, a falha permanente sobe.
    Devolve (manifest, n_imagens): o int e o total de tentativas de asset (sem
    somar o reuso), com os sucessos por provedor e os brutos reaproveitados nos
    campos de `_ContagemImagens`.
    """
    from . import minimax

    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    # Checagem local da direcao ANTES de qualquer gasto com imagens; plano
    # legado (sem `direcao`) segue o fluxo antigo intacto.
    _atos_pre = plano.get("atos") or []
    _total_pre = _atos_pre[-1].get("fim_frame") if _atos_pre else None
    direcao_visual.validar_direcao_visual(
        plano, total_frames=_total_pre if _e_inteiro(_total_pre) else None,
        obrigatoria=False, apos_descarte=True,
    )
    assets_dir = public_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    def _gerar(prompt: str, raw: Path, aspect: str) -> bool:
        # Persiste o custo da tentativa (sucesso ou falha) antes de seguir para
        # a proxima: a retomada conta o gasto mesmo se o render cair depois.
        try:
            return _tentar_gerar_imagem(prompt, raw, aspect, custo=custo)
        finally:
            _persistir_custo_runware(pasta, custo)

    manifest: list[dict[str, Any]] = []
    if capa and os.path.isfile(capa):
        _copiar(capa, assets_dir / "capa.jpg")

    n_imagens = 0
    n_runware = 0
    n_minimax = 0
    n_reuso = 0

    def _tentar_asset(prompt: str, raw: Path, aspect: str) -> bool:
        """Conta a tentativa e, se deu certo, o provedor que gerou o asset."""
        nonlocal n_imagens, n_runware, n_minimax
        _ULTIMO_PROVEDOR_IMAGEM.set(None)
        n_imagens += 1
        if not _gerar(prompt, raw, aspect):
            return False
        provedor = _ULTIMO_PROVEDOR_IMAGEM.get()
        if provedor == "runware":
            n_runware += 1
        elif provedor == "minimax":
            n_minimax += 1
        return True

    validos: list[dict[str, Any]] = []
    # Disjuntor do BiRefNet no episodio: a primeira falha (rede, timeout,
    # RunwareOcupada ou teto) desliga a remocao de fundo; os recortes seguintes
    # vao direto para o flood-fill, com um unico aviso.
    birefnet_ligado = True
    birefnet_aviso_dado = False
    ids_ameacas_plano = {
        item["id"] for item in plano["recortes"] if item.get("ameaca") is True
    }
    descricao_ameaca = plano.get("ameaca_descricao")
    descricao_ameaca = (
        descricao_ameaca.strip()
        if isinstance(descricao_ameaca, str) and descricao_ameaca.strip()
        else ""
    )
    for posicao, item in enumerate(plano["recortes"]):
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
        # So conta reuso se o bruto existente terminar como resultado final:
        # se ele for regenerado por borda nao clara, nao houve reaproveitamento.
        reusou = raw.is_file()
        try:
            if not raw.is_file():
                # Prompt do sujeito pode ser barrado pelo filtro do image-01: uma
                # unica segunda tentativa com a versao mais contida.
                chamadas += 1
                if not _tentar_asset(prompt, raw, item["aspect"]):
                    prompt = suave
                    chamadas += 1
                    if not _tentar_asset(prompt, raw, item["aspect"]):
                        prompt = ""
            if prompt and raw.is_file() and (
                not borda_clara(raw) or _recorte_branco_defeituoso(raw)
            ):
                # A tentativa extra por borda nao clara continua valendo,
                # limitada ao teto de 3 chamadas por recorte. O arquivo
                # anterior fica no disco ate a gravacao atomica da nova
                # imagem: se o download falhar, ele nao vira resultado novo.
                reusou = False
                chamadas += 1
                if not _tentar_asset(prompt, raw, item["aspect"]):
                    if prompt != suave and chamadas < 3:
                        chamadas += 1
                        _tentar_asset(suave, raw, item["aspect"])
        except minimax.DownloadImagemFalhou:
            # POST pago aceito e download perdido: repetir (suave, borda ou
            # MiniMax) pagaria outra imagem. Descarta so este item e segue,
            # desde que os restantes ainda consigam cumprir o plano. A
            # tentativa ja foi contada (e persistida) por `_tentar_asset`.
            print(
                f"Aviso: download do recorte {aid} falhou; descartando somente "
                "este item, sem repetir a geração paga",
                flush=True,
            )
            restantes = plano["recortes"][posicao + 1:]
            candidatos_restantes = validos + restantes
            ameacas_restantes = [
                candidato for candidato in candidatos_restantes
                if candidato.get("ameaca") is True
            ]
            poses_restantes = [candidato.get("pose") for candidato in ameacas_restantes]
            if (
                len(candidatos_restantes) < 4
                or len(ameacas_restantes) < 2
                or "revelacao" not in poses_restantes
            ):
                # O descarte inviabiliza minimo/poses: propaga a falha permanente
                # para o chamador nao cair no ffmpeg (que gera imagens pagas).
                raise
            continue
        if (
            not raw.is_file()
            or not borda_clara(raw)
            or _recorte_branco_defeituoso(raw)
        ):
            raw.unlink(missing_ok=True)
            print(f"Aviso: recorte {aid} sem fundo branco ou branco defeituoso "
                  "nem na segunda geração; descartado", flush=True)
            continue
        if reusou:
            n_reuso += 1
        dst = assets_dir / f"{aid}.png"
        mascara: Path | None = None
        if _recorte_fundo_modo() != "local" and birefnet_ligado:
            from . import minimax

            chaves = minimax.chaves_runware()
            if chaves:
                alfa = pasta / f"recorte-{aid}-alfa.png"
                atualizado = (alfa.is_file()
                              and alfa.stat().st_mtime >= raw.stat().st_mtime
                              and _alfa_utilizavel(alfa))
                if atualizado:
                    mascara = alfa
                else:
                    alfa.unlink(missing_ok=True)
                    removido = None
                    try:
                        removido = minimax.remover_fundo_runware(raw, alfa, chaves, custo=custo)
                    except recuperacao.Permanente:
                        # Falha ao persistir custo: parar, nunca seguir pagando.
                        raise
                    except Exception as exc:  # noqa: BLE001 - BiRefNet nunca derruba o episodio
                        birefnet_ligado = False
                        alfa.unlink(missing_ok=True)
                        if not birefnet_aviso_dado:
                            birefnet_aviso_dado = True
                            print(f"Aviso: remocao de fundo BiRefNet falhou para {aid} "
                                  f"({redigir(str(exc))[:160]}); usando o flood-fill de "
                                  "fundo branco nos recortes deste episodio.",
                                  flush=True)
                    finally:
                        # O BiRefNet pode ter cobrado mesmo falhando: o custo
                        # entra no mesmo registro do episodio e vai para o
                        # checkpoint antes de qualquer fallback.
                        _persistir_custo_runware(pasta, custo)
                    if removido is not None:
                        mascara = alfa
                    else:
                        # Teto do episodio nao comporta a remocao: pular sem
                        # erro e desligar no resto do episodio.
                        birefnet_ligado = False
        try:
            w, h = recortar_sticker(raw, dst, borda_px=6, mascara=mascara)
        except (OSError, ValueError) as exc:
            if mascara is None:
                raise
            # Cache -alfa invalido (ex.: mascara vazia no limiar 128): apaga e
            # refaz o recorte pelo flood-fill.
            mascara.unlink(missing_ok=True)
            print(f"Aviso: alfa de {aid} ilegivel ({redigir(str(exc))[:120]}); "
                  "usando o flood-fill de fundo branco.", flush=True)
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
    ids_nao_ameaca_validos = [
        item["id"] for item in validos if item.get("ameaca") is not True
    ]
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
        if eh_fecho:
            alvo = ids_fecho_validos
        elif (
            indice >= len(batidas) - 2
            and batida["recorte"] not in descartadas_ameaca
            and ids_nao_ameaca_validos
        ):
            # Acao final (batida imediatamente antes da revelacao): se o
            # recorte de protagonista/objeto descartar, troca por outro
            # recorte nao-ameaca em vez de deixar a criatura assumir a acao.
            alvo = ids_nao_ameaca_validos
        elif batida["recorte"] in descartadas_ameaca:
            alvo = ids_ameaca_validos
        else:
            alvo = candidatos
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
        if raw.is_file():
            n_reuso += 1
        if not raw.is_file():
            # Fundo barrado pelo filtro: uma unica segunda tentativa; se falhar
            # de novo, o episodio segue sem ele. Download perdido apos POST pago
            # nao repete nada: descarta so este fundo e mantem o arquivo anterior.
            try:
                for tentativa in range(2):
                    if _tentar_asset(prompt, raw, "9:16"):
                        break
                    if tentativa == 1:
                        sem_fundo.add(aid)
            except minimax.DownloadImagemFalhou:
                sem_fundo.add(aid)
                print(
                    f"Aviso: download do fundo {aid} falhou; seguindo sem ele, "
                    "sem repetir a geração paga",
                    flush=True,
                )
                continue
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

    # Revalida o plano EFETIVO (apos descartes/substituicoes) antes do render.
    direcao_visual.validar_direcao_visual(
        plano, total_frames=_total_pre if _e_inteiro(_total_pre) else None,
        obrigatoria=False, apos_descarte=True,
    )

    (pasta / "plano_visual.json").write_text(
        json.dumps(plano, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    (public_dir / "assets_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8",
    )
    return manifest, _ContagemImagens(
        n_imagens, runware=n_runware, minimax=n_minimax, reuso=n_reuso,
    )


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
    """Valor de um atributo `{123}` do TSX; None quando e expressao/ausente.

    Tolera espacos e quebras de linha em volta do `=` e das chaves
    (`durationInFrames = { 60 }`), que o TSX do LLM pode trazer.
    """
    achado = re.search(
        rf"\b{nome}\s*=\s*\{{\s*(-?\d+(?:\.\d+)?)\s*\}}", tag,
    )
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


def _token_uso(valor: Any) -> int | None:
    """Token valido; ausente/invalido vira desconhecido, nunca zero."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        return None
    return valor


def _primeira_escolha(escolhas: Any) -> dict[str, Any] | None:
    """Primeira escolha quando a resposta e uma lista de objetos; senao None."""
    if isinstance(escolhas, list) and escolhas and isinstance(escolhas[0], dict):
        return escolhas[0]
    return None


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
    try:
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
    except Exception as exc:  # noqa: BLE001 - a falha e registrada e propagada
        etapa, tentativa, chave = gastos.rotulo_atual()
        gastos.registrar_m4_falha(
            etapa, exc, tentativa=tentativa, chave=chave,
            duracao_s=time.monotonic() - t0,
        )
        raise
    dt = time.monotonic() - t0

    dados = data if isinstance(data, dict) else {}
    usage = dados.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    in_tok = _token_uso(usage.get("prompt_tokens"))
    out_tok = _token_uso(usage.get("completion_tokens"))
    # Sem usage valido o custo fica desconhecido (None), nao zero.
    cost = (
        round((in_tok * _PRECO_M4_IN_M + out_tok * _PRECO_M4_OUT_M) / 1_000_000, 5)
        if in_tok is not None and out_tok is not None else None
    )
    # `choices` malformado nao pode impedir o recibo: extrai o que der e grava
    # antes de devolver para o parser.
    escolha = _primeira_escolha(dados.get("choices"))
    content = ""
    finish = None
    if escolha is not None:
        finish = escolha.get("finish_reason")
        mensagem = escolha.get("message")
        if isinstance(mensagem, dict) and isinstance(mensagem.get("content"), str):
            content = mensagem["content"]
    modelo = dados.get("model")
    uso = {
        "model": modelo if isinstance(modelo, str) else model,
        "elapsed_sec": round(dt, 2),
        "prompt_tokens": in_tok,
        "completion_tokens": out_tok,
        "finish_reason": finish if isinstance(finish, str) else None,
        "estimated_cost_usd": cost,
    }
    # O recibo sai aqui, antes do parser e do fallback: truncamento ou resposta
    # invalida continua medido e a retomada nao repete a chamada paga.
    etapa, tentativa, chave = gastos.rotulo_atual()
    gastos.registrar_m4(etapa, uso, tentativa=tentativa, chave=chave)
    return content, uso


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


def _exemplo_piloto() -> dict[str, Any]:
    """Exemplo resolvido do piloto aprovado (few-shot do plano visual)."""
    try:
        exemplo = json.loads(EXEMPLO_PILOTO.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise RuntimeError(f"exemplo do piloto ilegivel: {erro}") from None
    if not isinstance(exemplo, dict) or not isinstance(exemplo.get("plano"), dict):
        raise RuntimeError("exemplo do piloto sem plano visual")
    return exemplo


def _cenas_do_roteiro_para_prompt(roteiro: dict[str, Any]) -> list[dict[str, Any]]:
    """Resumo das cenas para o prompt, preservando quem age e como e descrito.

    O roteiro EN ja traz por cena as imagens pedidas, com `descricao` (acao),
    `personagens` (elenco e aparencia) e `enquadramento`. O plano visual precisa
    dessa informacao para escolher o recorte principal de cada batida: sem ela
    o diretor so via a fala e colocava a ameaca no lugar do protagonista.
    """
    cenas: list[dict[str, Any]] = []
    for indice, cena in enumerate(roteiro.get("cenas") or []):
        if not isinstance(cena, dict):
            cenas.append({"cena": indice + 1, "fala": ""})
            continue
        item: dict[str, Any] = {
            "cena": indice + 1,
            "fala": cena.get("fala", ""),
        }
        imagens = []
        for imagem in cena.get("imagens") or []:
            if not isinstance(imagem, dict):
                continue
            resumo: dict[str, Any] = {}
            for campo in ("ancora", "descricao", "personagens", "enquadramento"):
                if campo in imagem and imagem[campo] is not None:
                    resumo[campo] = imagem[campo]
            if resumo:
                imagens.append(resumo)
        if imagens:
            item["imagens"] = imagens
        cenas.append(item)
    return cenas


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
        '"aspect":"1:1"|"3:4","entidade":"ficha_id","fase":"phase_name",'
        '"objetos":[{"nome":"...","mao":"esquerda"|"direita"|"ambas"|"corpo"|"nenhuma"}]}],'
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
        '"sfx":[{"arquivo":"boom"|"knock"|"whoosh"|"ring","frame":45}]}]}'
        f',"direcao":{{...}}}}\n\n{direcao_visual.texto_contrato()}\n\n'
        "RULES:\n"
        "- THE HUMAN CHARACTERS DRIVE THE ACTION. The threat has 3-5 poses, but the human "
        "characters named in the script perform the story's actions: whenever the narration "
        "or a scene image (`descricao`/`personagens`) shows a human character acting, the "
        "main cutout of that beat MUST be that human character. The threat may appear as a "
        "support cutout or in its own scare beat, never as the main cutout replacing the "
        "protagonist's action — especially the protagonist's FINAL action.\n"
        "- Keep the revelation: the LAST beat of the LAST act always closes on the threat's "
        "\"revelacao\" or \"close_rosto\" pose as the main cutout at `hero` scale, alone "
        "(no `apoio`). Do not swap that reveal beat for a human cutout.\n"
        "- Use each scene's `imagens` (descricao, personagens, enquadramento) to choose the "
        "main character/action of every beat and to write the cutout prompts; keep every "
        "named character's listed appearance consistent across cutouts.\n"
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
        "- For a Manananggal in flight, show the flying upper torso with a clear "
        "tapered silhouette and negative space below the waist. If its legs are "
        "needed, put the standing legs in a separate cutout, with two distinct "
        "feet and white space above the knees and between the legs. No skirt, solid black base or rectangular block.\n"
        "- 5 to 9 cutouts total; the threat poses take the place of supporting cutouts.\n"
        "- Each cutout is ONE story subject (character from the waist up, creature or key "
        "object). No scenery in a cutout prompt. Never ask for white slabs, blank white "
        "cards, white background blocks under/behind the figure or huge white garments that "
        "blend into the white background: the cutter removes the pure white background, so "
        "large white areas become defective cutouts. Keep a dark-inked silhouette and "
        "outline; small off-white clothing details are fine inside dark contour lines.\n"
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
        "- `carimbo` (ChalkStamp) sits in a free area (the lane starting at y=360, below the "
        "title's underline, or a side lane), NEVER over a cutout, and is rendered after the "
        "beat's cutouts.\n"
        "- Use noir, paper and crimson at least once each across the acts.\n"
        "- SFX only boom, knock, whoosh or ring, inside the beat frame range.\n"
        "- keep the beat rhythm close to the example: most beats 1-3 s, never a stretch "
        "longer than 3 s without a visual event (cutout change, entry, title, card or stamp)."
    )
    cenas = _cenas_do_roteiro_para_prompt(roteiro)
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
    with gastos.rotulo("plano_visual", tentativa=1):
        bruto, uso = _chamar_m4_api(
            [{"role": "system", "content": system_prompt},
             {"role": "user", "content": user_prompt}],
            key, temperature=0.3,
            max_tokens=_PLANO_MAX_TOKENS, timeout=_PLANO_TIMEOUT_S,
        )
    recibo_id = gastos.ultimo_id()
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
        direcao_visual.validar_direcao_visual(
            plano, captions=captions, total_frames=total_frames,
        )
    except RuntimeError as erro:
        (pasta / "remotion_m4_raw-plano_visual-1.txt").write_text(
            bruto, encoding="utf-8",
        )
        gastos.registrar_m4(
            "plano_visual", uso, tentativa=1, recibo_id=recibo_id,
            status="falha", motivo="plano_invalido",
        )
        mensagens.append({"role": "assistant", "content": bruto})
        mensagens.append({
            "role": "user",
            "content": (
                f"{erro}\nReturn ONLY the complete corrected JSON object, "
                "with the same shape and every required field. Do not include reasoning."
            ),
        })
        with gastos.rotulo("plano_visual", tentativa=2):
            bruto, uso = _chamar_m4_api(
                mensagens, key, temperature=0.3,
                max_tokens=_PLANO_MAX_TOKENS, timeout=_PLANO_TIMEOUT_S,
            )
        recibo_id = gastos.ultimo_id()
        usos.append({**uso, "etapa": "plano_visual_correcao"})
        (pasta / "remotion_m4_raw-plano_visual-2.txt").write_text(
            bruto, encoding="utf-8",
        )
        try:
            plano = _extrair_plano(bruto)
            _validar_plano(plano, total_frames)
            _validar_exigencias_de_historia(plano)
            direcao_visual.validar_direcao_visual(
                plano, captions=captions, total_frames=total_frames,
            )
        except RuntimeError as erro_final:
            gastos.registrar_m4(
                "plano_visual", uso, tentativa=2, recibo_id=recibo_id,
                status="falha", motivo="plano_invalido",
            )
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
                # Replay legado (sem `direcao`) nao regenera; com `direcao`,
                # a ficha persistida precisa continuar valida (apos descarte).
                direcao_visual.validar_direcao_visual(
                    plano, captions=captions, total_frames=total_frames,
                    obrigatoria=False, apos_descarte=True,
                )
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
        "   - `ChalkStamp` only in a beat without a `DocumentCard`, never over the cutout and never inside the "
        "title band: it owns the single lane starting at y=360, right below the title underline (the kit clamps "
        "y to y=250..360, but its default y=330 would collide with the title underline, so always pass y={360} "
        "explicitly; the font shrinks to fit x=64..1016). When a beat also shows a `KineticTitle`, pass "
        "`abaixoDoTitulo` to `ChalkStamp`: the kit stacks it below the title box (never overlapping it). "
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
        "9. LEGIBLE TITLES: the title band (top ~18% of the frame, y < 350) belongs to the `KineticTitle` alone, "
        "including its crimson underline (it reaches ~y=346). Never draw cutouts, stickers, cards, stamps or "
        "graphics over y < 350; keep the title bone-white on the dark stage with its underline fully visible. "
        "If a beat element would climb into y < 350, push it down; a title covered by art is a defect, not a style.\n"
    )

    cenas_resumo = _cenas_do_roteiro_para_prompt(roteiro)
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
    sono_wav: str | None = None
    try:
        if bgm and os.path.isfile(bgm):
            sono_wav = render.preparar_sonoplastia_m4(destino, total)
            grafo = render.filtro_audio(
                total, idx_voz=0, idx_trilha=1,
                idx_sonoplastia=2 if sono_wav else None,
                sonoplastia_wav=sono_wav,
                cortes_trilha_s=render.cortes_trilha_m4(destino, total) or None,
                loudnorm="loudnorm=I=-14:TP=-1.5:LRA=11",
            )
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", remotion_mp4,
                "-i", bgm,
                *(["-i", sono_wav] if sono_wav else []),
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
        render.limpar_sonoplastia(sono_wav)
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


_MAX_EDITS = 32
_MAX_BYTES_CAMPO_EDIT = 8_000
_MAX_BYTES_JSON_EDITS = 64_000


class _ErroEdits(ValueError):
    """Resposta de revisao com JSON de edits invalido (nunca aplicar)."""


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
        "If there is a real layout issue, PREFER a minimal edit list: reply with ONLY a ```json ... ``` "
        'block containing {"edits":[{"before":"exact literal snippet","after":"replacement"}]}. '
        "Each `before` must be a short, non-blank literal snippet that occurs exactly once in the "
        "current file (no regex); edits are applied simultaneously against the original text and "
        "their ranges must not overlap. "
        f"Send at most {_MAX_EDITS} edits, each field at most {_MAX_BYTES_CAMPO_EDIT} bytes. "
        "Do not re-send the whole file.\n\n"
        f"Current `src/Episode.tsx`:\n```tsx\n{tsx}\n```"
    )


def _bytes_utf8(texto: str) -> int:
    return len(texto.encode("utf-8"))


def _sem_chaves_duplicadas(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for chave, valor in pares:
        if chave in obj:
            raise _ErroEdits(f"chave duplicada: {chave}")
        obj[chave] = valor
    return obj


def _validar_edits(objeto: Any) -> list[tuple[str, str]]:
    if not isinstance(objeto, dict) or set(objeto) != {"edits"}:
        raise _ErroEdits("raiz deve ser objeto com a unica chave 'edits'")
    edits = objeto["edits"]
    if not isinstance(edits, list) or not edits:
        raise _ErroEdits("'edits' deve ser lista nao vazia")
    if len(edits) > _MAX_EDITS:
        raise _ErroEdits(f"'edits' excede {_MAX_EDITS} itens")
    saida: list[tuple[str, str]] = []
    for item in edits:
        if not isinstance(item, dict) or set(item) != {"before", "after"}:
            raise _ErroEdits("cada edit deve ter exatamente 'before' e 'after'")
        before, after = item["before"], item["after"]
        if not isinstance(before, str) or not isinstance(after, str):
            raise _ErroEdits("'before' e 'after' devem ser strings")
        if not before.strip():
            raise _ErroEdits("'before' nao pode ser branco")
        if _bytes_utf8(before) > _MAX_BYTES_CAMPO_EDIT:
            raise _ErroEdits("'before' excede o limite de bytes")
        if _bytes_utf8(after) > _MAX_BYTES_CAMPO_EDIT:
            raise _ErroEdits("'after' excede o limite de bytes")
        saida.append((before, after))
    return saida


def _edits_do_texto(texto: str) -> list[tuple[str, str]] | None:
    """Le o JSON de edits integral. None se nao houver JSON; `_ErroEdits` se invalido."""
    limpo = texto.strip()
    if limpo.startswith("```"):
        linhas = limpo.splitlines()
        if len(linhas) < 2 or linhas[-1].strip() != "```":
            raise _ErroEdits("cerca de codigo sem fechamento ou com texto extra")
        if any(linha.strip().startswith("```") for linha in linhas[1:-1]):
            raise _ErroEdits("mais de um bloco de codigo na resposta")
        linguagem = linhas[0].strip().removeprefix("```").strip().lower()
        if linguagem not in {"json", ""}:
            return None
        bruto = "\n".join(linhas[1:-1]).strip()
        if (
            not linguagem
            and not bruto.startswith("{")
            and not bruto.startswith("[")
            and "export const Episode" in bruto
        ):
            return None
        if not bruto.startswith("{"):
            raise _ErroEdits("bloco json de edits nao contem um objeto")
    elif limpo.startswith("{"):
        bruto = limpo
    elif limpo.startswith("["):
        raise _ErroEdits("JSON de edits deve ser um objeto, nao um array")
    elif '"edits"' in limpo or "```json" in limpo:
        raise _ErroEdits("JSON de edits cercado ou precedido por texto extra")
    else:
        return None
    try:
        if _bytes_utf8(bruto) > _MAX_BYTES_JSON_EDITS:
            raise _ErroEdits("JSON de edits excede o limite de bytes")
        objeto = json.loads(bruto, object_pairs_hook=_sem_chaves_duplicadas)
        return _validar_edits(objeto)
    except _ErroEdits:
        raise
    except (ValueError, TypeError, RecursionError, UnicodeEncodeError) as exc:
        raise _ErroEdits(f"JSON de edits invalido: {exc}") from exc


def _aplicar_edits_simultaneos(original: str, edits: list[tuple[str, str]]) -> str:
    """Substituicao literal simultanea, sem regex/eval; exige alvo unico e intervalos disjuntos."""
    intervalos: list[tuple[int, int, str]] = []
    for before, after in edits:
        inicio = original.find(before)
        if inicio == -1 or original.find(before, inicio + 1) != -1:
            raise _ErroEdits(
                f"'before' deve ocorrer exatamente uma vez (inclusive sobrepostas): {before!r}"
            )
        intervalos.append((inicio, inicio + len(before), after))
    intervalos.sort(key=lambda item: item[0])
    for (_, fim_anterior, _), (inicio, _, _) in zip(intervalos, intervalos[1:], strict=False):
        if inicio < fim_anterior:
            raise _ErroEdits("intervalos de edit se sobrepoem")
    partes: list[str] = []
    cursor = 0
    for inicio, fim, after in intervalos:
        partes.append(original[cursor:inicio])
        partes.append(after)
        cursor = fim
    partes.append(original[cursor:])
    return "".join(partes)


def _resposta_ok(bruto: str) -> bool:
    return bruto.lstrip().startswith("OK")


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
    from . import prechecagem_visual

    stills = _renderizar_stills(work_dir, total_frames, n)
    if len(stills) != n:
        raise RuntimeError("revisao visual Remotion sem todos os quadros")
    # Pre-checagem offline sobre os mesmos stills: so observacao. Se falhar,
    # a revisao segue normalmente (fallback preservado).
    medicoes: dict[str, Any] | None = None
    try:
        medicoes = prechecagem_visual.analisar_stills(stills)
    except Exception as exc:  # noqa: BLE001 - pre-checagem nunca bloqueia a revisao
        print(
            f"Aviso: pre-checagem visual indisponivel ({type(exc).__name__}); seguindo.",
            flush=True,
        )
    if medicoes is not None:
        try:
            prechecagem_visual.gravar_medicoes(pasta, medicoes)
        except OSError:
            pass
    anteriores = episode_tsx.read_bytes()
    anterior = anteriores.decode("utf-8")
    partes: list[dict[str, Any]] = [{"type": "text", "text": _prompt_revisao(anterior)}]
    if medicoes is not None:
        partes.append({"type": "text", "text": prechecagem_visual.texto_achados(medicoes)})
    for sf in stills:
        b64 = _codificar_still_revisao(sf)
        partes.append({"type": "text", "text": f"Frame: {sf.name}"})
        partes.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        })
    with gastos.rotulo("revisao_visual", tentativa=1):
        bruto, uso = _chamar_m4_api(
            [{"role": "user", "content": partes}], key,
            temperature=0.2, max_tokens=12000,
        )
    (pasta / "remotion_m4_raw-revisao_visual-1.txt").write_text(bruto, encoding="utf-8")
    aplicou = False
    truncado = uso.get("finish_reason") == "length"
    corrigido: str | None = None
    rejeitado = False
    legado = False
    if not truncado and not _resposta_ok(bruto):
        try:
            edits = _edits_do_texto(bruto)
            if edits is None:
                legado = True
                corrigido = _extrair_tsx_opcional(bruto)
            else:
                corrigido = _aplicar_edits_simultaneos(anterior, edits)
        except _ErroEdits:
            rejeitado = True
    if (
        corrigido is not None
        and corrigido != anterior
        and (not legado or len(corrigido) >= 200)
    ):
        corrigido = _injetar_abaixo_do_titulo(corrigido)
        episode_tsx.write_bytes(corrigido.encode("utf-8"))
        try:
            tsc = _rodar_tsc(work_dir)
            aplicou = tsc.returncode == 0
        except Exception:
            aplicou = False
        finally:
            if not aplicou:
                episode_tsx.write_bytes(anteriores)
    extra = (
        {"prechecagem_visual": prechecagem_visual.resumo_medicoes(medicoes)}
        if medicoes is not None else {}
    )
    resultado = {**uso, **extra, "etapa": "revisao_visual", "aplicou_correcao": aplicou}
    if truncado:
        resultado["revisao_rejeitada"] = "finish_reason_length"
    elif rejeitado:
        resultado["revisao_rejeitada"] = "edits_invalidos"
    return resultado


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

    A marca no `remotion_episode.tsx` efetivamente renderizado prova apenas que
    a montagem foi deterministica; o rotulo fino (`deterministico` ou
    `deterministico_fallback`) vem do `remotion_modo` do manifesto e, na falta
    dele, do `modo` do `cortes_montagem.json` — so quando o `sha256_short` bate
    com o `short.mp4` (registro velho de outro render nao pode decidir o modo).
    Manifesto/registro incompativel com a marca (ex.: `llm`) nao vale como
    rotulo: resta o deterministico da propria marca.
    """
    tsx = pasta / "remotion_episode.tsx"
    marcado = False
    if tsx.is_file():
        try:
            marcado = MARCA_TSX_DETERMINISTICO in tsx.read_text(encoding="utf-8")
        except OSError:
            marcado = False
    manifesto_path = pasta / "manifesto.json"
    if manifesto_path.is_file():
        try:
            manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifesto = None
        if isinstance(manifesto, dict):
            modo = manifesto.get("remotion_modo")
            if isinstance(modo, str) and modo.strip():
                modo = modo.strip()
                if not marcado or modo in _MODOS_DETERMINISTICOS:
                    return modo
    registro_path = pasta / "cortes_montagem.json"
    video = pasta / "short.mp4"
    if registro_path.is_file() and video.is_file():
        try:
            registro = json.loads(registro_path.read_text(encoding="utf-8"))
            sha = _sha256_arquivo(video)
        except (OSError, ValueError):
            return "deterministico" if marcado else None
        if isinstance(registro, dict):
            modo = registro.get("modo")
            registro_sha = registro.get("sha256_short")
            if (
                isinstance(modo, str) and modo.strip()
                and isinstance(registro_sha, str) and registro_sha
                and registro_sha == sha
                and (not marcado or modo.strip() in _MODOS_DETERMINISTICOS)
            ):
                return modo.strip()
    return "deterministico" if marcado else None


def regerar_cortes_montagem(pasta: str | Path) -> Path:
    """Recalcula `cortes_montagem.json` de um episodio ja renderizado (rodada 12).

    Reconstroi as mesmas entradas do gravador (`plano_visual.json`, captions do
    SRT/ASS e `roteiro.json`) e roda `plano_de_trechos` so para coletar o
    registro. Mantem o `sha256_short` do `short.mp4` existente e o `modo`
    original do registro/manifesto: nada e re-renderizado nem reinterpretado.

    So vale para episodio montado no modo deterministico: o `short.mp4` do LLM
    nao segue os cortes do gerador, e gravar o registro deterministico nele
    seria mentira com o sha do video errado. Recusa com erro claro.
    """
    pasta = Path(pasta)
    video = pasta / "short.mp4"
    if not video.is_file():
        raise FileNotFoundError(f"short.mp4 ausente em {pasta}")
    modo = _modo_da_montagem(pasta)
    if modo is None or modo not in ("deterministico", "deterministico_fallback"):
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
        fps=FPS, duracao_s=total_frames / FPS, modo=modo,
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
    custo_runware: dict | None = None,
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

        if modo == "llm":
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
            pasta, plano, cache_root / "public", capa=capa, custo=custo_runware,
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
                    with gastos.rotulo(etapa, tentativa=numero):
                        bruto, uso = _chamar_m4_api(
                            mensagens, key, max_tokens=24000,
                        )
                except Exception as exc:  # noqa: BLE001 - falha de API cai no deterministico
                    erro = f"{type(exc).__name__}: {exc}"
                    if tentativa == 2:
                        break
                    continue
                recibo_id = gastos.ultimo_id()
                (Path(pasta) / f"remotion_m4_raw-{etapa}-{numero}.txt").write_text(
                    bruto, encoding="utf-8",
                )
                usos.append({**uso, "etapa": etapa})
                tsx = _injetar_abaixo_do_titulo(_extrair_tsx(bruto))
                if len(tsx) < 200 or "export const Episode" not in tsx:
                    erro = f"Invalid or incomplete TSX ({len(tsx)} chars)."
                    gastos.registrar_m4(
                        etapa, uso, tentativa=numero, recibo_id=recibo_id,
                        status="falha", motivo="tsx_invalido",
                    )
                else:
                    episode_tsx.write_text(tsx, encoding="utf-8")
                    tsc = _rodar_tsc(cache_root)
                    if tsc.returncode == 0:
                        m4_ok = True
                        break
                    erro = f"TypeScript failed tsc --noEmit:\n{(tsc.stdout + tsc.stderr)[:2000]}"
                    gastos.registrar_m4(
                        etapa, uso, tentativa=numero, recibo_id=recibo_id,
                        status="falha", motivo="tsc_falhou",
                    )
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
        else:
            # Render sem registro (modo llm ou deterministico com 0 cortes):
            # apaga um `cortes_montagem.json` de um render anterior na pasta
            # para o --verificar nunca medir cortes de outro video.
            (Path(pasta) / "cortes_montagem.json").unlink(missing_ok=True)

    custo = round(sum(float(u.get("estimated_cost_usd") or 0.0) for u in usos), 5)
    meta_saida: dict[str, Any] = {
        "mp4": os.path.basename(destino),
        "renderer": "remotion_m4",
        "remotion_modo": modo_efetivo,
        "recortes_provedor": recortes_provedor_ativo(),
        **info_render,
        "m4_usage": usos,
        "custo_m4_usd": custo,
        **_detalhar_imagens(n_imagens),
    }
    if fallback_motivo is not None:
        meta_saida["remotion_fallback_motivo"] = fallback_motivo
    return meta_saida
