"""Orquestrador do piloto "recortes animados" (El Silbón).

Transforma o roteiro dirigido (`piloto/silbon.json`) em narração, imagens,
props JSON para o Remotion e (quando a composição já existe) nos dois mp4 do
piloto. Nada aqui toca em produção: a saída é sempre a pasta `--saida`.

Fluxo:
  1. valida o roteiro e o teto de 16 imagens;
  2. sintetiza uma fala por cena (Edge TTS em inglês, voz do perfil EN),
     concatena com 0,35 s de pausa e leva as marcas de palavra para tempos
     absolutos;
  3. gera/reaproveita os fundos (9:16) e recortes (1:1 em fundo branco,
     recortados com `recortar_sticker`);
  4. monta `props_<estilo>.json` conforme o contrato compartilhado;
  5. copia o kit para `<saida>/kit`, publica os assets em
     `public/piloto/` e roda o `npx remotion render` (ou para em `--so-props`).

`--dry-run` não faz chamada paga nem de rede: imagens viram placeholders com
Pillow e o áudio vira silêncio com tempos estimados a 150 palavras/min.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import inspect
import itertools
import json
import math
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ / "src") not in sys.path:
    sys.path.insert(0, str(_RAIZ / "src"))
if str(_RAIZ / "piloto") not in sys.path:
    sys.path.insert(0, str(_RAIZ / "piloto"))

from dramamuse.utils import linha_concat  # noqa: E402

import enquadramento as _enq  # noqa: E402  (função única de enquadramento)

# Configuração do template do T2 (o que é igual em todo episódio).
TEMPLATE_PADRAO = _RAIZ / "piloto" / "template_animado.json"
_TEMPLATE: dict = {}
PAPEIS_VALIDOS = ("monstro", "personagem", "animal", "objeto", "fundo")
MOMENTOS_VALIDOS = ("gancho", "normal", "tensao", "revelacao", "pausa", "fim")
# O mascote é a marca do T2: precisa abrir o episódio e aparecer em pelo menos
# metade das cenas (arredondada para cima), como no exemplo silbon (14 de 17).
MASCOTE_MINIMO_FRACAO = 0.5


def minimo_de_cenas_com_mascote(total: int) -> int:
    """Regra única (prompt e validação) de quantas cenas exigem o mascote."""
    return max(1, math.ceil(total * MASCOTE_MINIMO_FRACAO))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FPS = 30
LARGURA = 1080
ALTURA = 1920
MAX_IMAGENS = 16
PAUSA_CENAS_S = 0.35
# Gemini TTS limita chamadas por minuto: esperas curtas nos status transitórios
# (429/500/503), no máximo 5 novas tentativas depois da primeira.
ESPERAS_GEMINI_S = (20, 40, 60, 60, 60)
STATUS_GEMINI_TRANSITORIOS = (429, 500, 503)
# Orçamento de espera do Gemini por episódio do T2: somadas as esperas entre
# tentativas, passando disso o episódio inteiro cai para a voz Edge do template
# (como o T1), em vez de derrubar o episódio com 429.
ESPERA_GEMINI_MAX_S = 120
PAUSA_ENTRE_FALAS_GEMINI_S = 4
PALAVRAS_POR_MINUTO_DRY = 155  # espelha a meta do piloto (140-155)
RITMO_PILOTO = -15  # Edge TTS mais lento: virais ficam em 140-155 palavras/min
PASTA_MUSICA_PADRAO = "/projetos/dramaMuse-prod/musica"
PASTA_MASCOTE_PADRAO = "/root/piloto-mascote"
PASTA_SFX_PADRAO = "/root/piloto-sfx/px"
SR = 44100
# Formato único das falas (todos os provedores) e da narração: MP3 mono 44,1 kHz.
BITRATE_FALA = "128k"
# Aceleração máxima do `atempo` para chegar à meta de ritmo (preserva o tom).
ATEMPO_MAX = 1.25
# Desaceleração máxima do `atempo` (>= 0,85) quando a fala Edge, já
# ressintetizada no rate mais lento, ainda passa da meta.
ATEMPO_MIN = 0.85
# Rate mínimo do Edge na ressíntese corretiva (mais lento que isso fica arrastado).
RATE_MIN = -35
# Versão da calibração de ritmo: entra na assinatura da fala para invalidar
# áudios em cache sintetizados antes de o piloto corrigir para baixo.
CALIBRACAO_RITMO = "v3-desacelera-com-marcas"
# A narração concatenada pode divergir no máximo isto da soma das falas + pausas.
TOLERANCIA_NARRACAO_S = 0.3
GANHO_MUSICA = 1.0       # cama contínua; os -20 dB sob a voz vêm do ducking
GANHO_AMBIENTE = 0.063   # -24 dB (fallback procedural)
GANHO_AMBIENTE_REAL = 10 ** (-22 / 20)  # -22 dB para os ambientes reais
FADE_MUSICA_IN_S = 1.5
FADE_MUSICA_OUT_S = 2.0
TRANSAO_MUSICA_S = 0.6   # silêncio dramático entra/sai em 0,6 s
AMBIENTES_VALIDOS = (None, "grilos", "chuva", "vento")
# Tag em inglês do catálogo → ambiente sintetizado legado (sem biblioteca).
AMBIENTES_LEGADOS = {
    "crickets night": "grilos",
    "crickets insects night": "grilos",
    "city night": "chuva",
    "wind": "vento",
    "wind howling": "vento",
}
SFX_VALIDOS = ("whistle", "whistle_far", "thump", "bones", "bark", "whip", "heartbeat")

# SFX reais (Pixabay Content License) e o corte máximo de cada um.
SFX_ARQUIVOS = {
    "whistle": ("whistle_7.mp3", 3.5),
    "bark": ("bark_4.mp3", 2.2),
    "whip": ("whip_0.mp3", 0.8),
    "bones": ("bones_1.mp3", 2.5),
    "thump": ("thud_2.mp3", 1.5),
    "heartbeat": ("heart_1.mp3", 3.5),
}
AMBIENTES_ARQUIVOS = {
    "grilos": "crickets_2.mp3",
    "chuva": "rain_2.mp3",
    "vento": "wind_0.mp3",
}
LICENCA_PIXABAY = "Pixabay Content License"
# Extensões de áudio aceitas na pasta licenciada (o template cita os MP3
# originais, mas o acervo processado também traz WAV com o nome lógico).
EXTENSOES_AUDIO = (".mp3", ".wav", ".m4a", ".ogg", ".flac")


# -- biblioteca de assets (opcional: só entra quando a raiz existe) -----------
def _biblioteca_ativa():
    """Módulo `dramamuse.biblioteca` quando a pasta existe; senão None."""
    try:
        from dramamuse import biblioteca
    except Exception:  # noqa: BLE001 - biblioteca ausente não derruba o piloto
        return None
    try:
        return biblioteca if biblioteca.disponivel() else None
    except Exception:  # noqa: BLE001
        return None


def _poses_pedidas(asset: dict) -> list[str]:
    """Imagens que o asset precisa do catálogo (`base` ou todas as poses)."""
    poses = asset.get("poses") or {}
    if not poses:
        return ["base"]
    return [pose for pose in POSES_ASSET if pose in poses]


def _biblioteca_valida(asset: dict, *, avisar: bool = True) -> dict | None:
    """Entrada da biblioteca que o asset pode reutilizar por inteiro (ou None).

    Exige id existente, `estilo == "t2_recorte"`, tipo compatível e **todas** as
    imagens que o asset pede: `base` quando não tem poses, cada pose pedida
    quando tem. Faltando uma pose, com sha diferente ou tipo incompatível, a
    entrada não serve: o asset é gerado como NOVO (nada é anexado à entrada) e
    o aviso sai aqui. A validação do roteiro chama com `avisar=False` (só conta
    imagens): o aviso de entrada incompleta sai uma vez por asset, em
    `preparar_imagens`.
    """
    biblioteca = _biblioteca_ativa()
    id_ = asset.get("biblioteca")
    if biblioteca is None or not isinstance(id_, str) or not id_.strip():
        return None
    aid = asset.get("id")
    try:
        entrada = biblioteca.obter(id_)
    except Exception:  # noqa: BLE001 - catálogo ilegível gera normalmente
        return None
    if not entrada:
        print(f"aviso: biblioteca {id_}: id inexistente; asset {aid} gerado "
              "como novo", file=sys.stderr, flush=True)
        return None
    if entrada.get("estilo") != "t2_recorte":
        print(f"aviso: biblioteca {id_}: estilo {entrada.get('estilo')!r} != "
              f"t2_recorte; asset {aid} gerado como novo", file=sys.stderr, flush=True)
        return None
    if asset.get("tipo") == "fundo":
        compativel = entrada.get("tipo") == "fundo"
    else:
        compativel = entrada.get("tipo") in ("personagem", "objeto")
    if not compativel:
        print(f"aviso: biblioteca {id_}: tipo {entrada.get('tipo')!r} incompatível "
              f"com {asset.get('tipo')!r}; asset {aid} gerado como novo",
              file=sys.stderr, flush=True)
        return None
    faltando: list[str] = []
    alteradas: list[str] = []
    for pose in _poses_pedidas(asset):
        if not (entrada.get("arquivos") or {}).get(pose):
            faltando.append(pose)
            continue
        try:
            ok = biblioteca.arquivo_ok(entrada, pose)
        except Exception:  # noqa: BLE001 - arquivo ilegível conta como alterado
            ok = False
        if not ok:
            alteradas.append(pose)
    if faltando or alteradas:
        if avisar:
            detalhes = []
            if faltando:
                detalhes.append(f"faltam {', '.join(faltando)}")
            if alteradas:
                detalhes.append(f"sha256 diferente em {', '.join(alteradas)}")
            print(f"aviso: biblioteca {id_}: entrada incompleta "
                  f"({'; '.join(detalhes)}); asset {aid} gerado como novo, nada "
                  "anexado à entrada", file=sys.stderr, flush=True)
        return None
    return entrada


def _fonte_do_catalogo(entrada: dict, nome: str) -> dict:
    origem = entrada.get("origem") or {}
    return {
        "nome": nome,
        "pagina": str(origem.get("pagina") or ""),
        "autor": str(origem.get("autor") or ""),
        "licenca": str(origem.get("licenca") or ""),
    }


def _som_de_biblioteca(tag: str, biblioteca, contexto=None) -> str | None:
    if biblioteca is None:
        return None
    try:
        achados = biblioteca.buscar("sfx", [tag], template="animado",
                                    contexto=contexto)
    except Exception:  # noqa: BLE001 - catálogo ilegível cai no comportamento atual
        return None
    return str(achados[0]["id"]) if achados else None


def _resolver_som_sfx(tag, biblioteca, contexto=None) -> str | None:
    """Tag do gatilho → id na biblioteca ou o nome legado do `SFX_ARQUIVOS`."""
    alvo = str(tag or "")
    if not alvo:
        return None
    som = _som_de_biblioteca(alvo, biblioteca, contexto=contexto)
    if som:
        return som
    if alvo in SFX_ARQUIVOS or alvo in SFX_VALIDOS:
        return alvo
    return None


def _som_valido(som) -> bool:
    if som in SFX_VALIDOS:
        return True
    biblioteca = _biblioteca_ativa()
    if biblioteca is None:
        return False
    try:
        entrada = biblioteca.obter(str(som))
    except Exception:  # noqa: BLE001
        return False
    return bool(entrada and entrada.get("tipo") == "sfx")


def _ambiente_valido(ambiente) -> bool:
    if ambiente in AMBIENTES_VALIDOS:
        return True
    biblioteca = _biblioteca_ativa()
    if biblioteca is None:
        return False
    try:
        entrada = biblioteca.obter(str(ambiente))
    except Exception:  # noqa: BLE001
        return False
    return bool(entrada and entrada.get("tipo") == "ambiente")


def _ambiente_de_biblioteca(tag, biblioteca):
    """`tipo_fundo` → tags em inglês → id do ambiente na biblioteca.

    O mapa do template traz tags no formato do catálogo (`forest night`,
    `crickets night`): cada palavra vira um termo da busca. Sem resultado, usa
    o nome legado sintetizado (`crickets night` → grilos) quando existe, senão
    devolve a tag original (o chamador ainda tenta o próprio `tipo_fundo`).
    """
    if not tag:
        return tag
    legado = AMBIENTES_LEGADOS.get(str(tag).strip().lower())
    if biblioteca is None:
        return legado or tag
    try:
        achados = biblioteca.buscar("ambiente", str(tag).split(),
                                    template="animado")
    except Exception:  # noqa: BLE001
        return legado or tag
    return str(achados[0]["id"]) if achados else (legado or tag)


# Mascote em imagem: nome do PNG por pose/expressão (poses de lado olham à direita).
MASCOTES_IMAGENS = (
    "parado_curioso", "parado_medo", "pavor", "andando", "correndo",
    "lanterna", "encolhido", "alivio", "grito",
)
MASCOTES_POR_POSE = ("andando", "correndo", "lanterna", "encolhido")
MASCOTES_POR_EXPRESSAO = {
    "neutro": "parado_curioso",
    "curioso": "parado_curioso",
    "medo": "parado_medo",
    "pavor": "pavor",
    "grito": "grito",
    "alivio": "alivio",
}

# Legenda numa faixa baixa; se um rosto cruzar a faixa, sobe para o topo.
FAIXA_LEGENDA = (0.78, 0.94)
LEGENDA_BAIXA_Y = 0.86
LEGENDA_ALTA_Y = 0.14
# Inserção: 46% do quadro, escolhida entre 5 vagas pela menor sobreposição de rosto.
LARGURA_INSERCAO = 0.46
VAGAS_INSERCAO = (
    ("meio_esquerda", 0.27, 0.52),
    ("meio_direita", 0.73, 0.52),
    ("topo_esquerda", 0.27, 0.24),
    ("topo_direita", 0.73, 0.24),
    ("topo_centro", 0.50, 0.24),
    ("centro", 0.50, 0.52),
    ("centro_baixo", 0.50, 0.62),
)

PLANOS_VALIDOS = ("fundo_longe", "meio", "frente")
ENTRADAS_VALIDAS = (
    "nenhuma", "desliza_esq", "desliza_dir", "sobe", "surge",
    "entra_esq", "entra_dir", "cai", "pop",
)
ENQUADRAMENTOS_VALIDOS = ("geral", "medio", "close", "detalhe")
ZOOM_ENQUADRAMENTO = {"geral": 1.0, "medio": 1.45, "close": 2.1, "detalhe": 2.6}
TRANSICOES_VALIDAS = ("corte", "whip_esq", "whip_dir", "flash", "preto")
EFEITOS_VALIDOS = ("flash", "tremor", "rastro_chicote", "pulsa_olhos")
# Foco vertical da câmera no quadro (o mesmo do kit).
FOCO_CENTRO_Y = 0.52
DURACAO_PLANO_MAX_S = 4.5
DURACAO_PLANO_MIN_S = 2.5
ANIMS_VALIDAS = ("nenhuma", "respira", "balanca", "treme", "flutua")
CAMERAS_VALIDAS = ("push_in", "pull_out", "pan_esq", "pan_dir", "parada", "punch_in", "tremor")
PARTICULAS_VALIDAS = ("nenhuma", "vagalumes", "poeira", "chuva", "neblina", "folhas")
EXPRESSOES_VALIDAS = ("neutro", "medo", "pavor", "grito", "alivio", "curioso")
POSES_VALIDAS = ("parado", "andando", "correndo", "encolhido", "lanterna")
OLHARES_VALIDOS = ("esq", "dir", "frente")
INSERCOES_VALIDAS = ("ficha", "bilhete")

# T5 Roleta: abertura que sorteia a criatura da noite e revela antes do relato.
ROLETA_ARQUIVO = "roleta.json"
ROLETA_COR_PADRAO = "#e8b64c"
ROLETA_REVELACAO_S = 1.0      # cartão da criatura depois do sorteio
# A abertura do T5 (sorteio + cartão) nunca passa disto: o relato começa logo.
ROLETA_ABERTURA_MAX_S = 3.0
ROLETA_MIN_CRIATURAS = 2
# Poses de asset de recorte: `papel` personagem/animal pode declarar `poses`.
POSES_ASSET = ("parada", "acao", "reage")
# Grama na frente automática por `tipo_fundo` (exterior com grama).
GRAMAS_AUTOMATICAS = ("planicie", "cerca", "fazenda", "amanhecer")
# Fundo molhado: reflexo da figura no chão em vez de grama.
REFLEXOS_AUTOMATICOS = ("cidade",)
# Área segura da inserção (margem de 6% em cada lado).
MARGEM_SEGURA = 0.06
# Fonte mínima do texto do bilhete (px no quadro de 1080 de largura).
FONTE_MINIMA_INSERCAO = 40
# Fonte/medidas de projeto do cartão (as mesmas do kit).
DESIGN_BILHETE_W = 720.0
PADDING_BILHETE = 34.0
# Tempo máximo com a mesma figura na mesma pose antes da troca.
TROCA_POSE_S = 6.0
# v7: respiro, sobreposição do mascote e escala pela fala.
RESPIRO_MAX_S = 2.0          # nenhum respiro passa disto
RESPIRO_MIN_S = 1.0          # abaixo disto não compensa cortar
EVENTO_MARGEM_S = 1.0        # respiro nunca a menos disto de um evento
DESVIO_MINIMO_RESPIRO = 25.0  # desvio-padrão mínimo da região (cinza) do fundo
LIMITE_SOBREPOSICAO_MASCOTE = 0.20  # fração da menor caixa (mascote ou pessoa)
MASCOTE_REDUCAO_MAX = 0.15   # altura do mascote pode cair até 15%
# v7.1: a composição tem de caber no quadro 9:16.
LARGURA_UTIL = 0.92          # soma das larguras das pessoas + folgas
FOLGA_FIGURAS = 0.04         # vão mínimo entre duas figuras
ALTURA_MINIMA_ADULTO = 0.42  # adulto/personagem nunca abaixo disto
ALTURA_MINIMA_MASCOTE = 0.26  # o menino nunca abaixo disto
ALTURA_MINIMA_ANIMAL = 0.24   # animal no mínimo (assets às vezes panorâmicos)
# Palavras de tamanho na fala: objeto presente ganha +30% de escala.
PALAVRAS_ESCALA = (
    "huge", "giant", "enormous", "longer", "taller", "bigger", "massive",
    "colossal", "gigantic",
)
ESCALA_FALA = 1.30

PREFIXO_FUNDO = (
    "flat 2D vector illustration, simple geometric shapes, clean flat colors, "
    "subtle paper texture, night, muted dark blue and green palette with one warm "
    "light, minimalist cartoon background, no characters, no people, no text, "
    "no letters, vertical 9:16"
)
PREFIXO_RECORTE = (
    "single isolated character on pure white background, 2D graphic illustration "
    "in a teen suspense style, thick uniform black outline and cel shading like "
    "the series boy mascot, flat fill colors, strict coherent anatomy with "
    "natural proportions and correct number of limbs and arms, no oversized "
    "head, no cute baby proportions, no text, no shadows, no cast shadow, no "
    "base, no ground"
)
PREFIXO_RECORTE_MONSTRO = (
    "single isolated monster on pure white background, 2D graphic illustration "
    "in a teen suspense style, menacing and terrifying horror creature, same "
    "thick uniform black outline and cel shading as the series boy mascot, flat "
    "fill colors, strict coherent anatomy with natural proportions and correct "
    "limbs and arms, no anthropomorphic object features, no cute or baby "
    "proportions, keeps the terror mood, no text, no shadows, no cast shadow, "
    "no base, no ground"
)
PREFIXO_RECORTE_OBJETO = (
    "single isolated object on pure white background, 2D graphic illustration in "
    "a teen suspense style, ordinary object not anthropomorphized, no face, no "
    "eyes, no arms, no legs, flat fill colors, thick uniform black outline and "
    "cel shading like the series boy mascot, no text, no shadows, no cast "
    "shadow, no base, no ground"
)
PREFIXO_RECORTE_ANIMAL = (
    "one isolated animal, full body in side view on pure white background, 2D "
    "graphic illustration in a teen suspense style, natural animal anatomy and "
    "proportions, flat fill colors with cel shading, thick uniform black "
    "outline like the series boy mascot, no text, no shadows, no cast shadow, "
    "no base, no ground"
)
NEGATIVO = "fully clothed, no nudity, no text, no letters"
NEGATIVO_RECORTE = (
    "no shadows of any kind, no cast shadow, no drop shadow, no base, no ground, "
    "no floor"
)
# QA de estilo dos recortes novos contra o mascote (juiz de visão barato).
PAPEIS_QA_ESTILO = ("personagem", "animal", "monstro", "objeto")
NOTA_MINIMA_ESTILO = 7.0
TETO_QA_ESTILO = 12
ESTADO_JUIZ_NOME = "qa_estilo.json"
# Estimativa em dólares por imagem gerada, o mesmo valor de
# `estilo_xilogravura.CUSTO_ESTIMADO_USD` (evita import pesado no caminho CLI):
# usada só para checar o teto antes de reforçar o estilo quando o chamador não
# passou o acumulador de custo do pipeline.
CUSTO_IMAGEM_ESTIMADO_USD = 0.0008
MASCOTE_REFERENCIA = "parado_curioso"
REFORCO_ESTILO = (
    "keep the series 2D graphic teen suspense style: thick uniform black outline, "
    "cel shading with flat fill colors, strict coherent anatomy, natural "
    "proportions and correct arms; no realistic adult proportions, no oversized "
    "head, no thin outlines, no shadows, no base, no ground"
)
REFORCO_ESTILO_MONSTRO = (
    "keep the creature menacing and terrifying, never cute, with the mascot's "
    "thick uniform black outline, cel shading and flat fill colors, strict "
    "coherent anatomy and correct arms; no anthropomorphic object features, no "
    "realistic rendering, no thin outlines, no shadows, no base, no ground"
)
REFORCO_ESTILO_OBJETO = (
    "keep the mascot's thick uniform black outline, cel shading and flat fill "
    "colors, ordinary object not anthropomorphized with no face, eyes or limbs; "
    "no realistic rendering, no thin outlines, no shadows, no base, no ground"
)


# --------------------------------------------------------------------------
# roteiro
# --------------------------------------------------------------------------
def carregar_roteiro(caminho: str | Path) -> dict:
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def _exigir(cond: bool, mensagem: str) -> None:
    if not cond:
        raise ValueError(mensagem)


def _numero(valor) -> bool:
    return (isinstance(valor, (int, float)) and not isinstance(valor, bool)
            and (not isinstance(valor, float) or math.isfinite(valor)))


def _validar_numeros_finitos(valor, caminho: str) -> None:
    if isinstance(valor, float):
        _exigir(math.isfinite(valor), f"{caminho}: número precisa ser finito")
    elif isinstance(valor, dict):
        for chave, item in valor.items():
            _validar_numeros_finitos(item, f"{caminho}.{chave}")
    elif isinstance(valor, list):
        for indice, item in enumerate(valor):
            _validar_numeros_finitos(item, f"{caminho}[{indice}]")


def _normalizar_palavra(palavra: str) -> str:
    return re.sub(r"^[^a-z0-9]+|[^a-z0-9]+$", "", str(palavra).lower())


def _validar_sfx(cena_id: str, fala: str, sfx) -> None:
    """Cada SFX do roteiro precisa apontar para uma palavra que existe na fala."""
    if sfx is None:
        return
    _exigir(isinstance(sfx, list), f"cena {cena_id}: `sfx` deve ser lista")
    palavras = [_normalizar_palavra(p) for p in fala.split()]
    for entrada in sfx:
        _exigir(isinstance(entrada, dict), f"cena {cena_id}: sfx não é objeto")
        som = entrada.get("som")
        _exigir(_som_valido(som), f"cena {cena_id}: sfx {som!r} inválido")
        if entrada.get("em") is not None:
            # Som fora da grade de palavras (gancho em t=0, cauda do fim).
            _exigir(_numero(entrada["em"]) and entrada["em"] >= 0,
                    f"cena {cena_id}: `em` inválido em {som!r}")
            if entrada.get("volume_db") is not None:
                _exigir(_numero(entrada["volume_db"]),
                        f"cena {cena_id}: `volume_db` inválido em {som!r}")
            continue
        alvo = entrada.get("na_palavra")
        _exigir(isinstance(alvo, str) and alvo.strip(),
                f"cena {cena_id}: sfx {som!r} sem `na_palavra`")
        if entrada.get("ocorrencia") is not None:
            ocorrencia = entrada["ocorrencia"]
            _exigir(isinstance(ocorrencia, int) and not isinstance(ocorrencia, bool)
                    and ocorrencia >= 1,
                    f"cena {cena_id}: `ocorrencia` inválida em {som!r}")
        if entrada.get("volume_db") is not None:
            _exigir(_numero(entrada["volume_db"]),
                    f"cena {cena_id}: `volume_db` inválido em {som!r}")
        if entrada.get("repetir") is not None:
            repetir = entrada["repetir"]
            _exigir(isinstance(repetir, int) and not isinstance(repetir, bool)
                    and repetir >= 1,
                    f"cena {cena_id}: `repetir` inválido em {som!r}")
        if entrada.get("intervalo_s") is not None:
            _exigir(_numero(entrada["intervalo_s"]) and entrada["intervalo_s"] >= 0,
                    f"cena {cena_id}: `intervalo_s` inválido em {som!r}")
        ocorrencia = int(entrada.get("ocorrencia") or 1)
        normalizada = _normalizar_palavra(alvo)
        achados = sum(1 for p in palavras if p == normalizada)
        _exigir(
            achados >= ocorrencia,
            f"cena {cena_id}: sfx {som!r} pede a palavra {alvo!r} "
            f"(ocorrência {ocorrencia}), mas ela não aparece o suficiente na fala",
        )


def _indice_palavra(palavras: list[dict], alvo: str, ocorrencia: int = 1) -> int | None:
    """Índice da n-ésima ocorrência da palavra normalizada."""
    normalizada = _normalizar_palavra(alvo)
    achados = 0
    for i, palavra in enumerate(palavras):
        if _normalizar_palavra(palavra.get("t", "")) == normalizada:
            achados += 1
            if achados == ocorrencia:
                return i
    return None


def _validar_palavra(cena_id: str, fala: str, rotulo: str, alvo, ocorrencia) -> None:
    """Garante que a palavra marcada existe na fala (mesmo contrato do sfx)."""
    if alvo is None:
        return
    _exigir(isinstance(alvo, str) and alvo.strip(),
            f"cena {cena_id}: {rotulo} sem `na_palavra`")
    if ocorrencia is not None:
        _exigir(isinstance(ocorrencia, int) and not isinstance(ocorrencia, bool)
                and ocorrencia >= 1,
                f"cena {cena_id}: `ocorrencia` inválida em {rotulo}")
    palavras = [p for p in fala.split()]
    total = sum(1 for p in palavras if _normalizar_palavra(p) == _normalizar_palavra(alvo))
    _exigir(total >= int(ocorrencia or 1),
            f"cena {cena_id}: {rotulo} aponta para {alvo!r}, "
            f"mas a palavra não aparece o suficiente na fala")


def _validar_plano(cena_id: str, fala: str, i: int, plano) -> None:
    _exigir(isinstance(plano, dict), f"cena {cena_id}: plano {i} não é objeto")
    _exigir(plano.get("enquadramento") in ENQUADRAMENTOS_VALIDOS,
            f"cena {cena_id}: enquadramento inválido no plano {i}")
    if plano.get("mov") is not None:
        _exigir(plano["mov"] in CAMERAS_VALIDAS,
                f"cena {cena_id}: mov inválido no plano {i}")
    alvo = plano.get("alvo")
    _exigir(alvo is None or (isinstance(alvo, str) and alvo.strip()),
            f"cena {cena_id}: alvo inválido no plano {i}")
    if i > 0:
        _exigir(isinstance(plano.get("na_palavra"), str) and plano["na_palavra"].strip(),
                f"cena {cena_id}: plano {i} sem `na_palavra`")
        _validar_palavra(cena_id, fala, f"plano {i}", plano["na_palavra"],
                         plano.get("ocorrencia"))


def _validar_efeito(cena_id: str, fala: str, i: int, efeito) -> None:
    _exigir(isinstance(efeito, dict), f"cena {cena_id}: efeito {i} não é objeto")
    _exigir(efeito.get("tipo") in EFEITOS_VALIDOS,
            f"cena {cena_id}: tipo de efeito inválido em {i}")
    if efeito.get("em") is not None:
        _exigir(_numero(efeito["em"]) and efeito["em"] >= 0,
                f"cena {cena_id}: `em` inválido no efeito {i}")
    else:
        _validar_palavra(cena_id, fala, f"efeito {i}", efeito.get("na_palavra"),
                         efeito.get("ocorrencia"))
    if efeito.get("alvo") is not None:
        _exigir(isinstance(efeito["alvo"], str) and efeito["alvo"].strip(),
                f"cena {cena_id}: alvo inválido no efeito {i}")


def validar_roteiro(roteiro: dict) -> None:
    """Recusa o roteiro malformado e o que pede mais imagens que o teto."""
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    _validar_numeros_finitos(roteiro, "roteiro")
    assets = roteiro.get("assets")
    cenas = roteiro.get("cenas")
    _exigir(isinstance(assets, list) and assets, "roteiro sem `assets`")
    _exigir(isinstance(cenas, list) and cenas, "roteiro sem `cenas`")
    ids: dict[str, dict] = {}
    for asset in assets:
        _exigir(isinstance(asset, dict), "asset precisa ser objeto")
        aid = asset.get("id")
        _exigir(isinstance(aid, str) and aid.strip(), "asset sem `id`")
        _exigir(aid not in ids, f"asset repetido: {aid!r}")
        _exigir(asset.get("tipo") in ("fundo", "recorte"),
                f"asset {aid}: `tipo` deve ser fundo ou recorte")
        _exigir(isinstance(asset.get("sujeito"), str) and asset["sujeito"].strip(),
                f"asset {aid}: `sujeito` vazio")
        poses = asset.get("poses")
        if poses is not None:
            _exigir(isinstance(poses, dict) and "parada" in poses
                    and all(pose in POSES_ASSET for pose in poses),
                    f"asset {aid}: `poses` precisa incluir `parada` e usar poses válidas")
        ids[aid] = asset

    total_imagens = sum(len(nomes_das_imagens(asset)) for asset in assets)
    _exigir(total_imagens <= MAX_IMAGENS,
            f"roteiro pede {total_imagens} imagens; o teto do piloto é {MAX_IMAGENS}")

    vistos: set[str] = set()
    for i, cena in enumerate(cenas, 1):
        _exigir(isinstance(cena, dict), f"cena {i} não é objeto")
        cid = cena.get("id")
        _exigir(isinstance(cid, str) and cid.strip(), f"cena {i} sem `id`")
        _exigir(cid not in vistos, f"cena repetida: {cid!r}")
        vistos.add(cid)
        _exigir(isinstance(cena.get("fala"), str) and cena["fala"].strip(),
                f"cena {cid}: `fala` vazia")
        fundo = cena.get("fundo")
        _exigir(isinstance(fundo, str) and fundo in ids, f"cena {cid}: fundo {fundo!r} inexistente")
        _exigir(ids[fundo]["tipo"] == "fundo", f"cena {cid}: {fundo!r} não é fundo")

        camadas = cena.get("camadas") or []
        _exigir(isinstance(camadas, list), f"cena {cid}: `camadas` deve ser lista")
        for camada in camadas:
            _exigir(isinstance(camada, dict), f"cena {cid}: camada não é objeto")
            aid = camada.get("asset")
            _exigir(isinstance(aid, str) and aid in ids,
                    f"cena {cid}: camada com asset {aid!r} inexistente")
            _exigir(ids[aid]["tipo"] == "recorte", f"cena {cid}: camada {aid!r} não é recorte")
            _exigir(camada.get("plano") in PLANOS_VALIDOS,
                    f"cena {cid}: plano inválido em {aid!r}")
            _exigir(camada.get("entrada") in ENTRADAS_VALIDAS,
                    f"cena {cid}: entrada inválida em {aid!r}")
            _exigir(camada.get("anim") in ANIMS_VALIDAS,
                    f"cena {cid}: anim inválida em {aid!r}")
            for chave in ("x", "y", "altura"):
                _exigir(_numero(camada.get(chave)), f"cena {cid}: `{chave}` não numérico em {aid!r}")
            if camada.get("atraso_s") is not None:
                _exigir(_numero(camada["atraso_s"]),
                        f"cena {cid}: `atraso_s` não numérico em {aid!r}")
            if camada.get("olhos_brilham") is not None:
                _exigir(isinstance(camada["olhos_brilham"], bool),
                        f"cena {cid}: `olhos_brilham` deve ser booleano em {aid!r}")
            if camada.get("olhos") is not None:
                olhos = camada["olhos"]
                _exigir(isinstance(olhos, dict), f"cena {cid}: `olhos` deve ser objeto em {aid!r}")
                for chave in ("x", "y"):
                    _exigir(_numero(olhos.get(chave)),
                            f"cena {cid}: `olhos.{chave}` não numérico em {aid!r}")
            if camada.get("mao") is not None:
                mao = camada["mao"]
                _exigir(isinstance(mao, dict), f"cena {cid}: `mao` deve ser objeto em {aid!r}")
                _exigir(_numero(mao.get("x")) and _numero(mao.get("y")),
                        f"cena {cid}: `mao.x`/`mao.y` não numéricos em {aid!r}")
            for chave in ("chao", "deitado", "silhueta"):
                if camada.get(chave) is not None:
                    _exigir(isinstance(camada[chave], bool),
                            f"cena {cid}: `{chave}` deve ser booleano em {aid!r}")
            if camada.get("z") is not None:
                _exigir(_numero(camada["z"]),
                        f"cena {cid}: `z` não numérico em {aid!r}")
            _validar_palavra(cid, cena["fala"], "camada aparece_na_palavra",
                             camada.get("aparece_na_palavra"), camada.get("ocorrencia"))
            _validar_palavra(cid, cena["fala"], "camada sai_na_palavra",
                             camada.get("sai_na_palavra"), camada.get("sai_ocorrencia",
                                                                         camada.get("ocorrencia")))

        mascote = cena.get("mascote")
        if mascote is not None:
            _exigir(isinstance(mascote, dict), f"cena {cid}: `mascote` deve ser objeto ou null")
            _exigir(mascote.get("expressao") in EXPRESSOES_VALIDAS,
                    f"cena {cid}: expressão inválida")
            _exigir(mascote.get("pose") in POSES_VALIDAS, f"cena {cid}: pose inválida")
            _exigir(mascote.get("olhando") in OLHARES_VALIDOS, f"cena {cid}: olhar inválido")
            for chave in ("x", "y", "altura"):
                _exigir(_numero(mascote.get(chave)), f"cena {cid}: mascote `{chave}` não numérico")
            if mascote.get("entrada") is not None:
                _exigir(mascote["entrada"] in ENTRADAS_VALIDAS,
                        f"cena {cid}: entrada inválida no mascote")
            if mascote.get("z") is not None:
                _exigir(_numero(mascote["z"]), f"cena {cid}: `z` não numérico no mascote")
            _validar_palavra(cid, cena["fala"], "mascote aparece_na_palavra",
                             mascote.get("aparece_na_palavra"), mascote.get("ocorrencia"))
            _validar_palavra(cid, cena["fala"], "mascote sai_na_palavra",
                             mascote.get("sai_na_palavra"), mascote.get("sai_ocorrencia",
                                                                         mascote.get("ocorrencia")))

        camera = cena.get("camera")
        _exigir(isinstance(camera, dict), f"cena {cid}: `camera` ausente")
        _exigir(camera.get("mov") in CAMERAS_VALIDAS, f"cena {cid}: movimento de câmera inválido")
        _exigir(_numero(camera.get("intensidade")), f"cena {cid}: intensidade de câmera inválida")

        particulas = cena.get("particulas")
        _exigir(particulas in PARTICULAS_VALIDAS, f"cena {cid}: partículas inválidas")

        if cena.get("transicao_entrada") is not None:
            _exigir(cena["transicao_entrada"] in TRANSICOES_VALIDAS,
                    f"cena {cid}: transição {cena['transicao_entrada']!r} inválida")
        for chave in ("grama_frente", "vinheta_fecha", "lenta"):
            if cena.get(chave) is not None:
                _exigir(isinstance(cena[chave], bool),
                        f"cena {cid}: `{chave}` deve ser booleano")
        if cena.get("cor_grama") is not None:
            _exigir(isinstance(cena["cor_grama"], str) and cena["cor_grama"].strip(),
                    f"cena {cid}: `cor_grama` vazia")
        if cena.get("loop_s") is not None:
            _exigir(_numero(cena["loop_s"]) and 0 < cena["loop_s"] <= 3,
                    f"cena {cid}: `loop_s` inválido")

        planos = cena.get("planos")
        if planos is not None:
            _exigir(isinstance(planos, list) and planos,
                    f"cena {cid}: `planos` deve ser lista não vazia")
            for j, plano in enumerate(planos):
                _validar_plano(cid, cena["fala"], j, plano)

        efeitos = cena.get("efeitos")
        if efeitos is not None:
            _exigir(isinstance(efeitos, list), f"cena {cid}: `efeitos` deve ser lista")
            for j, efeito in enumerate(efeitos):
                _validar_efeito(cid, cena["fala"], j, efeito)

        ambiente = cena.get("ambiente")
        _exigir(_ambiente_valido(ambiente), f"cena {cid}: ambiente {ambiente!r} inválido")
        if cena.get("musica") is not None:
            _exigir(_numero(cena["musica"]) and 0.0 <= cena["musica"] <= 1.0,
                    f"cena {cid}: `musica` deve ficar entre 0 e 1")
        _validar_sfx(cid, cena["fala"], cena.get("sfx"))

        brilho = cena.get("brilho")
        if brilho is not None:
            _exigir(isinstance(brilho, dict), f"cena {cid}: brilho deve ser objeto ou null")
            for chave in ("x", "y", "raio"):
                _exigir(_numero(brilho.get(chave)), f"cena {cid}: brilho `{chave}` não numérico")
            _exigir(isinstance(brilho.get("cor"), str) and brilho["cor"].strip(),
                    f"cena {cid}: brilho sem cor")

        insercao = cena.get("insercao")
        if insercao is not None:
            _exigir(isinstance(insercao, dict), f"cena {cid}: inserção deve ser objeto ou null")
            _exigir(insercao.get("tipo") in INSERCOES_VALIDAS, f"cena {cid}: tipo de inserção inválido")
            _exigir(isinstance(insercao.get("titulo"), str) and insercao["titulo"].strip(),
                    f"cena {cid}: inserção sem título")
            imagem = insercao.get("imagem")
            if imagem is not None:
                _exigir(isinstance(imagem, str) and imagem in ids,
                        f"cena {cid}: imagem da inserção {imagem!r} inexistente")
            _exigir(_numero(insercao.get("ini")) and _numero(insercao.get("fim")),
                    f"cena {cid}: inserção sem ini/fim")
            if insercao.get("largura") is not None:
                _exigir(_numero(insercao["largura"]) and 0 < insercao["largura"] <= 1,
                        f"cena {cid}: `largura` da inserção inválida")
            _validar_palavra(cid, cena["fala"], "inserção aparece_na_palavra",
                             insercao.get("aparece_na_palavra"),
                             insercao.get("ocorrencia"))
            sai_occ = insercao.get("sai_ocorrencia", 1)
            _validar_palavra(cid, cena["fala"], "inserção sai_na_palavra",
                             insercao.get("sai_na_palavra"), sai_occ)
            linhas_palavra = insercao.get("linhas_na_palavra")
            if linhas_palavra is not None:
                _exigir(isinstance(linhas_palavra, list)
                        and all(isinstance(p, str) and p.strip() for p in linhas_palavra),
                        f"cena {cid}: `linhas_na_palavra` inválidas")
                _exigir(len(linhas_palavra) == len(insercao.get("linhas") or []),
                        f"cena {cid}: `linhas_na_palavra` deve ter o tamanho de `linhas`")
                for j, alvo in enumerate(linhas_palavra):
                    _validar_palavra(cid, cena["fala"], f"linha {j}", alvo, 1)

        chaves = cena.get("palavras_chave") or []
        _exigir(isinstance(chaves, list) and all(isinstance(k, str) for k in chaves),
                f"cena {cid}: `palavras_chave` inválida")


# --------------------------------------------------------------------------
# template do T2 e diretor automático
# --------------------------------------------------------------------------
def carregar_template(caminho: str | Path | None = None,
                      base: str | Path | None = None) -> dict:
    """Lê o template; só a ausência do arquivo padrão admite fallback."""
    if caminho is not None:
        _exigir(isinstance(caminho, (str, Path)) and bool(str(caminho).strip()),
                "template inválido: informe o caminho do arquivo")
    alvo = Path(caminho) if caminho is not None else Path(TEMPLATE_PADRAO)
    if not alvo.is_absolute() and base is not None:
        alvo = Path(base) / alvo
    try:
        dados = json.loads(alvo.read_text(encoding="utf-8"))
    except FileNotFoundError as erro:
        if caminho is None:
            return {}
        raise ValueError(f"template ausente: {alvo}") from erro
    except (OSError, ValueError) as erro:
        raise ValueError(f"template inválido: {alvo}") from erro
    _exigir(isinstance(dados, dict), f"template precisa ser um objeto JSON: {alvo}")
    _validar_numeros_finitos(dados, "template")
    return dados


def template_atual() -> dict:
    """Config efetiva: a última aplicada ou a do repositório."""
    if not _TEMPLATE:
        aplicar_template(carregar_template())
    return _TEMPLATE


def aplicar_template(config: dict | None) -> dict:
    """Leva a config para os globais do script (os padrões do código são o fallback)."""
    global _TEMPLATE
    global RITMO_PILOTO, PREFIXO_FUNDO, PREFIXO_RECORTE, NEGATIVO
    global PREFIXO_RECORTE_MONSTRO, PREFIXO_RECORTE_OBJETO
    global PASTA_MUSICA_PADRAO, PASTA_MASCOTE_PADRAO, PASTA_SFX_PADRAO
    global SFX_ARQUIVOS, AMBIENTES_ARQUIVOS, SFX_VALIDOS, AMBIENTES_VALIDOS
    global LICENCA_PIXABAY, GANHO_MUSICA, FADE_MUSICA_IN_S, FADE_MUSICA_OUT_S
    global TRANSAO_MUSICA_S, DURACAO_PLANO_MIN_S, DURACAO_PLANO_MAX_S
    global FAIXA_LEGENDA, LEGENDA_BAIXA_Y, LEGENDA_ALTA_Y, LARGURA_INSERCAO
    global MASCOTES_IMAGENS, MASCOTES_POR_POSE, MASCOTES_POR_EXPRESSAO
    global GRAMAS_AUTOMATICAS, REFLEXOS_AUTOMATICOS, TROCA_POSE_S
    global MARGEM_SEGURA, FONTE_MINIMA_INSERCAO

    config = {} if config is None else config
    _exigir(isinstance(config, dict), "template precisa ser um objeto JSON")
    _validar_numeros_finitos(config, "template")
    _exigir("modelo" not in ((config.get("voz") or {}).get("gemini") or {}),
            "template: `voz.gemini.modelo` não é lido; use GEMINI_TTS_MODELO")
    _TEMPLATE = config

    voz = config.get("voz") or {}
    if _numero(voz.get("ritmo")):
        RITMO_PILOTO = int(voz["ritmo"])

    estilo = config.get("prompt_estilo") or {}
    PREFIXO_FUNDO = str(estilo.get("fundo") or PREFIXO_FUNDO)
    PREFIXO_RECORTE = str(estilo.get("recorte") or PREFIXO_RECORTE)
    PREFIXO_RECORTE_MONSTRO = str(
        estilo.get("recorte_monstro") or PREFIXO_RECORTE_MONSTRO)
    PREFIXO_RECORTE_OBJETO = str(
        estilo.get("recorte_objeto") or PREFIXO_RECORTE_OBJETO)
    NEGATIVO = str(estilo.get("negativo") or NEGATIVO)

    musica = config.get("musica") or {}
    PASTA_MUSICA_PADRAO = str(musica.get("pasta") or PASTA_MUSICA_PADRAO)
    if _numero(musica.get("volume")):
        GANHO_MUSICA = float(musica["volume"])
    if _numero(musica.get("fade_in_s")):
        FADE_MUSICA_IN_S = float(musica["fade_in_s"])
    if _numero(musica.get("fade_out_s")):
        FADE_MUSICA_OUT_S = float(musica["fade_out_s"])
    if _numero(musica.get("transicao_s")):
        TRANSAO_MUSICA_S = float(musica["transicao_s"])

    sfx = config.get("sfx") or {}
    PASTA_SFX_PADRAO = str(sfx.get("pasta") or PASTA_SFX_PADRAO)
    LICENCA_PIXABAY = str(sfx.get("licenca") or LICENCA_PIXABAY)
    mapa = sfx.get("mapa") or {}
    if mapa:
        SFX_ARQUIVOS = {
            som: (str(item["arquivo"]), float(item["max_s"]))
            for som, item in mapa.items() if isinstance(item, dict)
            and item.get("arquivo") and _numero(item.get("max_s"))
        }
    ambientes = sfx.get("ambientes") or {}
    if ambientes:
        AMBIENTES_ARQUIVOS = {nome: str(arquivo) for nome, arquivo in ambientes.items()}
    SFX_VALIDOS = tuple(SFX_ARQUIVOS) + ("whistle_far",)
    AMBIENTES_VALIDOS = (None, *AMBIENTES_ARQUIVOS)

    mascote = config.get("mascote") or {}
    PASTA_MASCOTE_PADRAO = str(mascote.get("pasta") or PASTA_MASCOTE_PADRAO)
    if mascote.get("poses"):
        MASCOTES_IMAGENS = tuple(str(p) for p in mascote["poses"])
    if mascote.get("por_pose"):
        MASCOTES_POR_POSE = tuple(str(p) for p in mascote["por_pose"])
    if mascote.get("por_expressao"):
        MASCOTES_POR_EXPRESSAO = dict(mascote["por_expressao"])

    legenda = config.get("legenda") or {}
    if isinstance(legenda.get("faixa"), list) and len(legenda["faixa"]) == 2:
        FAIXA_LEGENDA = (float(legenda["faixa"][0]), float(legenda["faixa"][1]))
    if _numero(legenda.get("baixa_y")):
        LEGENDA_BAIXA_Y = float(legenda["baixa_y"])
    if _numero(legenda.get("alta_y")):
        LEGENDA_ALTA_Y = float(legenda["alta_y"])

    insercao = config.get("insercao") or {}
    if _numero(insercao.get("largura")):
        LARGURA_INSERCAO = float(insercao["largura"])
    if _numero(insercao.get("margem_segura")):
        MARGEM_SEGURA = float(insercao["margem_segura"])
    if _numero(insercao.get("fonte_minima_px")):
        FONTE_MINIMA_INSERCAO = int(insercao["fonte_minima_px"])

    ritmo = config.get("ritmo") or {}
    if _numero(ritmo.get("plano_min_s")):
        DURACAO_PLANO_MIN_S = float(ritmo["plano_min_s"])
    if _numero(ritmo.get("plano_max_s")):
        DURACAO_PLANO_MAX_S = float(ritmo["plano_max_s"])
    if _numero(ritmo.get("troca_pose_s")):
        TROCA_POSE_S = float(ritmo["troca_pose_s"])
    if isinstance(config.get("grama_por_fundo"), list):
        GRAMAS_AUTOMATICAS = tuple(str(v) for v in config["grama_por_fundo"])
    if isinstance(config.get("reflexo_por_fundo"), list):
        REFLEXOS_AUTOMATICOS = tuple(str(v) for v in config["reflexo_por_fundo"])
    return _TEMPLATE


def roteiro_e_minimo(roteiro: dict) -> bool:
    """Formato mínimo: cenas com `presentes` (sem `camadas` dirigidas à mão)."""
    if str(roteiro.get("formato") or "").lower() in ("minimo", "mínimo", "minimal"):
        return True
    cenas = roteiro.get("cenas") or []
    return any(isinstance(c, dict) and "presentes" in c for c in cenas) and not any(
        isinstance(c, dict) and "camadas" in c for c in cenas
    )


# Pronomes e termos genéricos nunca nomeiam a criatura: uma menção a "it",
# "voice", "snake" ou "Fire" (sozinho) não é a primeira menção narrada dela.
_PRONOMES_PADRAO = frozenset({
    "he", "him", "his", "himself", "she", "her", "hers", "herself",
    "they", "them", "their", "theirs", "themselves", "it", "its", "itself",
})
_TERMOS_GENERICOS_CRIATURA = frozenset({
    "a", "an", "the", "this", "that", "these", "those", "something",
    "anything", "someone", "somebody", "everyone", "everybody", "nobody",
    "thing", "things", "creature", "creatures", "monster", "monsters",
    "beast", "beasts", "entity", "entities", "being", "beings", "figure",
    "figures", "shadow", "shadows", "silhouette", "silhouettes", "shape",
    "shapes", "presence", "form", "forms", "voice", "voices", "sound",
    "sounds", "noise", "noises", "whisper", "whispers", "hum", "song",
    "thread", "threads", "hair", "hairs", "coil", "coils", "tail", "tails",
    "snake", "snakes", "serpent", "serpents", "fire", "fires", "flame",
    "flames", "smoke", "mist", "spark", "sparks", "ember", "embers",
    "light", "lights", "glow", "eye", "eyes", "teeth", "claw", "claws",
    "animal", "animals", "bird", "birds", "owl", "owls", "horse", "horses",
    "dog", "dogs", "cat", "cats", "mule", "mules", "mula", "mulas", "rider",
    "riders", "witch", "witches", "bruja", "brujas", "brujo", "brujos",
    "ghost", "ghosts", "spirit", "spirits", "phantom", "phantoms",
    "apparition", "apparitions", "demon", "demons", "devil", "devils",
    "man", "men", "woman", "women", "child", "children", "boy", "boys",
    "girl", "girls", "person", "people", "human", "humans", "stranger",
    "strangers", "traveler", "travellers", "travelers", "villain",
    "villains", "enemy", "enemies", "threat", "threats", "danger",
    "monstro", "monstros", "criatura", "criaturas", "coisa", "coisas",
    "voz", "vozes", "sombra", "sombras", "vulto", "vultos", "forma",
    "formas", "figura", "figuras", "bicho", "bichos", "bicha", "cobra",
    "cobras", "fogo", "chama", "chamas", "fio", "fios", "cabelo", "cabelos",
    "cavalo", "cavalos", "cavaleiro", "cavaleiros", "bruxa", "bruxas",
    "fantasma", "fantasmas", "espirito", "espiritos", "espírito",
    "espíritos", "assombracao", "assombração", "homem", "homens", "mulher",
    "mulheres", "menino", "meninos", "menina", "meninas", "pessoa",
    "pessoas", "gente", "ser", "entes", "dark", "black", "white", "pale",
    "tall", "thin", "old", "young", "little", "big", "giant", "huge",
    "dead", "evil", "scary", "creepy", "unknown", "mysterious",
})
_DETERMINANTES_NOME = frozenset({
    "the", "a", "an", "o", "os", "as", "um", "uma", "uns", "umas",
})


def _pronomes_do_config(config: dict) -> set[str]:
    config = config or {}
    pronomes = {_normalizar_palavra(p) for p in config.get("pronomes") or []}
    return pronomes | set(_PRONOMES_PADRAO)


def _tokens_do_nome(nome: str) -> list[str]:
    return [t for t in re.findall(r"[^\W_]+", str(nome).casefold()) if t]


def _token_eh_pronombre(token: str, pronomes: set[str]) -> bool:
    if token in pronomes:
        return True
    if token.endswith("s") and token[:-1] in pronomes:
        return True
    return False


def _nome_tem_pronombre(nome: str, pronomes: set[str]) -> bool:
    tokens = _tokens_do_nome(nome)
    return any(_token_eh_pronombre(t, pronomes) for t in tokens)


def _nome_especifico_de_criatura(nome: str, pronomes: set[str]) -> bool:
    """True quando o nome identifica a criatura, não um pronome/termo genérico."""
    tokens = _tokens_do_nome(nome)
    if not tokens:
        return False
    if any(_token_eh_pronombre(t, pronomes) for t in tokens):
        return False
    if len(tokens) == 1:
        return tokens[0] not in _TERMOS_GENERICOS_CRIATURA
    if (tokens[0] in _DETERMINANTES_NOME
            and all(t in _TERMOS_GENERICOS_CRIATURA or t in _DETERMINANTES_NOME
                    for t in tokens[1:])):
        brutos = [p for p in re.split(r"\s+", str(nome).strip()) if p]
        # "The Fire Snake" continua sendo o nome próprio; "The Creature" não.
        if len(tokens) < 3 or not all(p[:1].isupper() for p in brutos):
            return False
    if all(t in _TERMOS_GENERICOS_CRIATURA or t in _DETERMINANTES_NOME
           for t in tokens):
        # Ex.: "Dark Figure" (genérico) x "Fire Snake" (nome próprio em título).
        brutos = [p for p in re.split(r"\s+", str(nome).strip()) if p]
        capitalizado = (len(brutos) >= 2
                        and all(p[:1].isupper() for p in brutos)
                        and (brutos[0].casefold() not in _DETERMINANTES_NOME
                             or len(brutos) >= 3))
        if not capitalizado:
            return False
    return True


def _nomes_do_asset(asset: dict, config: dict) -> set[str]:
    """Nomes normalizados; para o monstro só nomes específicos (sem pronome/genérico)."""
    pronomes = _pronomes_do_config(config)
    nomes = set()
    for nome in asset.get("nomes") or []:
        if not isinstance(nome, str):
            continue
        normalizado = _normalizar_palavra(nome)
        if not normalizado:
            continue
        if asset.get("papel") == "monstro":
            if not _nome_especifico_de_criatura(nome, pronomes):
                continue
        elif normalizado in pronomes or _nome_tem_pronombre(nome, pronomes):
            continue
        nomes.add(normalizado)
    return nomes


def _texto_tem_id(texto: str, asset: dict) -> bool:
    """Reconhece o id cru e a forma com espaços usada nas fichas antigas."""
    palavras = " ".join(re.findall(r"[^\W_]+", texto.casefold()))
    identificador = " ".join(re.findall(r"[^\W_]+", asset["id"].casefold()))
    return bool(identificador) and (
        palavras == identificador or
        (" " in identificador and f" {identificador} " in f" {palavras} "))


def _nome_proprio(asset: dict, config: dict) -> str | None:
    """Nome próprio da lista `nomes` (não pronome, não palavra minúscula)."""
    pronomes = _pronomes_do_config(config)
    for nome in asset.get("nomes") or []:
        if not isinstance(nome, str):
            continue
        nome = nome.strip()
        normalizado = _normalizar_palavra(nome)
        if not normalizado or _nome_tem_pronombre(nome, pronomes):
            continue
        if not _nome_especifico_de_criatura(nome, pronomes):
            continue
        if nome[:1].isupper() and not _texto_tem_id(nome, asset):
            return nome
    return None


def _nome_de_exibicao(asset: dict, config: dict) -> str | None:
    """Nome legível do monstro para texto na tela; nunca o id do asset.

    Prefere `ficha.titulo`; sem ele, um nome próprio da lista `nomes` (não um
    pronome nem uma palavra genérica como "horse"). Sem nome confiável, devolve
    None e quem chama decide não mostrar a ficha.
    """
    pronomes = _pronomes_do_config(config)
    ficha = asset.get("ficha") or {}
    titulo = ficha.get("titulo")
    if (isinstance(titulo, str) and titulo.strip()
            and not _texto_tem_id(titulo, asset)
            and _nome_especifico_de_criatura(titulo, pronomes)):
        return titulo.strip()
    return _nome_proprio(asset, config)


def _corpo_do_monstro(roteiro: dict) -> dict | None:
    """Asset do corpo do monstro (o que não é o recorte do rosto)."""
    monstros = [a for a in roteiro.get("assets") or []
                if a.get("papel") == "monstro"]
    if not monstros:
        return None
    return next((a for a in monstros if not a["id"].endswith("_rosto")), monstros[0])


def _forma_casa(token: str, nomes: set[str]) -> bool:
    """O token é um dos nomes, com plural/possessivo simples."""
    normalizado = _normalizar_palavra(token)
    if normalizado in nomes:
        return True
    if normalizado.endswith("'s") and normalizado[:-2] in nomes:
        return True
    if normalizado.endswith("s") and normalizado[:-1] in nomes:
        return True
    return False


def _primeira_mencao_detalhe(fala: str, nomes: set[str]) -> tuple[str, int, int] | None:
    """(token da fala, ocorrência, índice) da primeira menção aos nomes.

    Aceita nome de uma palavra (plural/possessivo simples) e nome composto
    ("Borrowed Voice", "Headless Horseman", "Mula Sem Cabeça").
    """
    if not nomes:
        return None
    nomes = {_normalizar_palavra(n) for n in nomes if _normalizar_palavra(n)}
    if not nomes:
        return None
    tokens = fala.split()
    normalizados = [_normalizar_palavra(t) for t in tokens]
    simples = {n for n in nomes if " " not in n.strip()}
    melhor: tuple[int, int, int] | None = None  # (indice, ocorrencia, tamanho)
    if simples:
        for i, token in enumerate(tokens):
            if _forma_casa(token, simples):
                alvo = normalizados[i]
                occ = sum(1 for k in range(i + 1) if normalizados[k] == alvo)
                melhor = (i, occ, 1)
                break
    for nome in nomes:
        partes = [p for p in nome.split() if p]
        if len(partes) < 2:
            continue
        tam = len(partes)
        for i in range(0, len(tokens) - tam + 1):
            ok = True
            for k, alvo in enumerate(partes):
                if k == tam - 1:
                    if not (normalizados[i + k] == alvo
                            or _forma_casa(tokens[i + k], {alvo})):
                        ok = False
                        break
                elif normalizados[i + k] != alvo:
                    ok = False
                    break
            if not ok:
                continue
            alvo_tok = normalizados[i]
            occ = sum(1 for k in range(i + 1) if normalizados[k] == alvo_tok)
            candidato = (i, occ, tam)
            if (melhor is None or candidato[0] < melhor[0]
                    or (candidato[0] == melhor[0] and candidato[2] < melhor[2])):
                melhor = candidato
            break
    if melhor is None:
        return None
    indice, occ, _ = melhor
    return tokens[indice], occ, indice


def _primeira_mencao(fala: str, nomes: set[str]) -> str | None:
    detalhe = _primeira_mencao_detalhe(fala, nomes)
    return detalhe[0] if detalhe else None


def _frase_de_cada_palavra(fala: str) -> list[int]:
    """Índice da frase de cada palavra (frases quebradas em . ! ? e …)."""
    ids: list[int] = []
    frase = 0
    for token in fala.split():
        ids.append(frase)
        if _termina_pontuacao(token):
            frase += 1
    return ids


def _tem_verbo_queda(fala: str, config: dict) -> bool:
    verbos = {_normalizar_palavra(v) for v in (config.get("ritmo") or {}).get("queda_verbos") or []}
    return any(_normalizar_palavra(t) in verbos for t in fala.split())


def _gatilhos_da_cena(fala: str, config: dict) -> list[dict]:
    """Mapa palavra → som da fala, com o caso distante virando `whistle_far`.

    Cada valor do `gatilhos` é uma tag: a biblioteca é consultada primeiro
    (palavra → tags → `tipo=sfx`); sem resultado, vale o nome legado do
    `SFX_ARQUIVOS` (banco real/procedural de sempre)."""
    sfx = config.get("sfx") or {}
    gatilhos = sfx.get("gatilhos") or {}
    distante = sfx.get("som_distante") or {}
    palavras_distantes = {_normalizar_palavra(p) for p in distante.get("palavras") or []}
    origem_distante = distante.get("som_origem")
    biblioteca = _biblioteca_ativa()
    origem_resolvida = (_resolver_som_sfx(origem_distante, biblioteca)
                        if origem_distante else None)
    som_distante = _resolver_som_sfx(distante.get("som"), biblioteca)

    tokens = fala.split()
    frases = _frase_de_cada_palavra(fala)
    por_frase: dict[int, list[str]] = {}
    for pos, token in enumerate(tokens):
        por_frase.setdefault(frases[pos], []).append(token)
    entradas: list[dict] = []
    contagem: dict[str, int] = {}
    for i, token in enumerate(tokens):
        normalizado = _normalizar_palavra(token)
        alvo = gatilhos.get(normalizado)
        if not alvo:
            continue
        contexto = por_frase.get(frases[i]) or [token]
        som = _resolver_som_sfx(alvo, biblioteca, contexto=contexto)
        if not som:
            continue
        contagem[normalizado] = contagem.get(normalizado, 0) + 1
        if som == origem_resolvida and som_distante:
            na_mesma_frase = any(
                _normalizar_palavra(outro) in palavras_distantes
                for pos, outro in enumerate(tokens) if frases[pos] == frases[i]
            )
            if na_mesma_frase:
                som = som_distante
        entradas.append({
            "som": som,
            "gatilho": str(alvo),
            "na_palavra": token,
            "ocorrencia": contagem[normalizado],
        })
    return entradas


# -- geometria mínima usada pelo diretor (mesmo desenho do props) -------------
_ASPECTO_ESTIMADO = {"personagem": 0.55, "animal": 1.0, "objeto": 1.0, "monstro": 0.55}


def _caixa_geom(x: float, y: float, altura: float, aspecto: float) -> tuple[float, ...]:
    """Caixa em px (x, y = centro da base), pela função única do kit."""
    x0, y0, x1, y1 = _enq.caixa_no_quadro(
        {"x": x, "y": y, "altura": altura, "aspecto": aspecto})
    return (x0 * LARGURA, y0 * ALTURA, x1 * LARGURA, y1 * ALTURA)


def _zona_rosto_geom(x: float, y: float, altura: float, aspecto: float) -> tuple[float, ...]:
    x0, y0, x1, y1 = _caixa_geom(x, y, altura, aspecto)
    return (x0, y0, x1, y0 + 0.3 * (y1 - y0))


_CACHE_DESVIO: dict[tuple, float] = {}


def _desvio_regiao(caminho: str | Path | None, cx: float, cy: float,
                   meia_w: float = 0.12, meia_h: float = 0.12) -> float:
    """Desvio-padrão (cinza) de uma região do fundo: mede se o alvo tem conteúdo."""
    if not caminho:
        return 0.0
    chave = (str(caminho), round(cx, 3), round(cy, 3), meia_w, meia_h)
    if chave in _CACHE_DESVIO:
        return _CACHE_DESVIO[chave]
    desvio = 0.0
    try:
        from PIL import Image, ImageStat

        with Image.open(caminho) as imagem:
            cinza = imagem.convert("L")
            largura, altura = cinza.size
            x0 = int(max(0, (cx - meia_w) * largura))
            x1 = int(min(largura, (cx + meia_w) * largura))
            y0 = int(max(0, (cy - meia_h) * altura))
            y1 = int(min(altura, (cy + meia_h) * altura))
            if x1 - x0 >= 4 and y1 - y0 >= 4:
                desvio = float(ImageStat.Stat(cinza.crop((x0, y0, x1, y1))).stddev[0])
    except (OSError, ValueError):
        desvio = 0.0
    _CACHE_DESVIO[chave] = desvio
    return desvio


def _escala_por_fala(fala: str, asset: dict, config: dict | None = None) -> float:
    """Objeto presente com palavra de tamanho perto do nome ganha +30%."""
    if asset.get("papel") != "objeto":
        return 1.0
    escala_cfg = (config or {}).get("escala") or {}
    palavras_cfg = {_normalizar_palavra(p) for p in (
        escala_cfg.get("palavras") or PALAVRAS_ESCALA)}
    fator = float(escala_cfg.get("fator") or ESCALA_FALA)
    tokens = fala.split()
    normalizados = [_normalizar_palavra(t) for t in tokens]
    nomes = _nomes_do_asset(asset, config or {})
    if not nomes:
        return 1.0
    mencoes = [i for i, token in enumerate(tokens) if _forma_casa(token, nomes)]
    tamanhos = [i for i, token in enumerate(normalizados) if token in palavras_cfg]
    if not mencoes or not tamanhos:
        return 1.0
    for mencao in mencoes:
        for tamanho in tamanhos:
            if abs(tamanho - mencao) <= 12:
                return fator
    return 1.0


def _score_composicao(figuras: list[dict], mascote: dict | None) -> int:
    """Quantas figuras (z >= 0) cobrem a zona de rosto de outra."""
    caixas = []
    zonas = []
    for fig in figuras:
        if fig.get("silhueta"):
            continue
        aspecto = fig.get("aspecto", 1.0)
        caixas.append((fig["id"], fig.get("z", 0),
                       _caixa_geom(fig["x"], fig["y"], fig["altura"], aspecto)))
        zonas.append((fig["id"], fig.get("z", 0),
                      _zona_rosto_geom(fig["x"], fig["y"], fig["altura"], aspecto)))
    if mascote:
        aspecto = mascote.get("aspecto", 0.5)
        caixas.append(("mascote", mascote.get("z", 0),
                       _caixa_geom(mascote["x"], mascote["y"], mascote["altura"], aspecto)))
        zonas.append(("mascote", mascote.get("z", 0),
                      _zona_rosto_geom(mascote["x"], mascote["y"],
                                       mascote["altura"], aspecto)))
    score = 0
    for nome, z, caixa in caixas:
        if z < 0:
            continue
        for outro, z_outro, zona in zonas:
            if outro == nome or z < z_outro:
                continue
            if _area_intersecao(caixa, zona) > 0:
                score += 1
    # Rosto de pessoa/animal cortado pela borda do quadro: penaliza forte.
    for fig in figuras:
        if fig.get("papel") not in ("personagem", "animal") or fig.get("silhueta"):
            continue
        x0, y0, x1, _ = _zona_rosto_geom(fig["x"], fig["y"], fig["altura"],
                                         fig.get("aspecto", 1.0))
        if x0 < 0 or x1 > LARGURA or y0 < 0:
            score += 3
    return score


def _posicionar_figuras(figuras: list[dict], mascote: dict | None,
                        config: dict) -> tuple[list[dict], dict | None]:
    """Atribui x às figuras minimizando cruzamentos de rosto."""
    comp = config.get("composicao") or {}
    slots = [float(v) for v in comp.get("slots") or (0.18, 0.34, 0.5, 0.66, 0.82)]
    if mascote and figuras:
        media = sum(f.get("x", 0.5) for f in figuras) / len(figuras)
        candidatos = comp.get("mascote_slots") or (0.25, 0.75)
        mascote["x"] = float(candidatos[0] if media >= 0.5 else candidatos[-1])
    if not figuras:
        return figuras, mascote
    if len(figuras) > len(slots):
        passo = 0.8 / (len(figuras) - 1)
        slots = [round(0.1 + i * passo, 3) for i in range(len(figuras))]
    melhor: tuple[int, tuple[float, ...]] | None = None
    for xs in itertools.permutations(slots, len(figuras)):
        for fig, x in zip(figuras, xs, strict=True):
            fig["x"] = x
        score = _score_composicao(figuras, mascote)
        if melhor is None or score < melhor[0]:
            melhor = (score, xs)
        if score == 0:
            break
    assert melhor is not None
    for fig, x in zip(figuras, melhor[1], strict=True):
        fig["x"] = x
    # O que ainda cobrir o rosto do mascote vai para trás dele.
    if mascote:
        zona = _zona_rosto_geom(mascote["x"], mascote["y"],
                                mascote["altura"], mascote.get("aspecto", 0.5))
        for fig in figuras:
            if fig.get("papel") != "animal" or fig.get("silhueta"):
                continue
            caixa = _caixa_geom(fig["x"], fig["y"], fig["altura"],
                                fig.get("aspecto", 1.0))
            if _area_intersecao(caixa, zona) > 0:
                fig["z"] = -1
        _resolver_mascote(figuras, mascote, config)
    return figuras, mascote


def _violacoes_mascote(mascote: dict, pessoas: list[dict]) -> tuple[int, int]:
    """(pessoas com rosto coberto, pessoas com sobreposição acima do limite).

    A sobreposição é medida na MENOR das duas caixas: o mascote é pequeno e
    encostado na avó cobria só 19% da caixa dela, mas 100% da dele — visualmente
    ele ficava inteiro na frente do corpo. A regra tem de pegar os dois lados.
    """
    rosto = sobreposicao = 0
    caixa_m = _caixa_geom(mascote["x"], mascote["y"], mascote["altura"],
                          float(mascote.get("aspecto") or 0.5))
    area_m = max(1.0, (caixa_m[2] - caixa_m[0]) * (caixa_m[3] - caixa_m[1]))
    z_m = float(mascote.get("z", 0))
    for pessoa in pessoas:
        if float(pessoa.get("z", 0)) > z_m:
            continue  # a pessoa desenha na frente: o mascote não a cobre
        aspecto = float(pessoa.get("aspecto") or 0.55)
        caixa_p = _caixa_geom(pessoa["x"], pessoa["y"], pessoa["altura"], aspecto)
        area = max(1.0, (caixa_p[2] - caixa_p[0]) * (caixa_p[3] - caixa_p[1]))
        inter = _area_intersecao(caixa_m, caixa_p)
        if inter / min(area, area_m) > LIMITE_SOBREPOSICAO_MASCOTE:
            sobreposicao += 1
        if _area_intersecao(
                caixa_m,
                _zona_rosto_geom(pessoa["x"], pessoa["y"], pessoa["altura"], aspecto),
        ) > 0:
            rosto += 1
    return rosto, sobreposicao


def _resolver_mascote(figuras: list[dict], mascote: dict | None,
                      config: dict) -> None:
    """Ninguém cobre ninguém: testa x, z e por fim reduz a altura até 15%."""
    if not mascote:
        return
    pessoas = [f for f in figuras
               if f.get("papel") == "personagem" and not f.get("silhueta")]
    if not pessoas:
        return
    comp = config.get("composicao") or {}
    candidatos_x = [float(v) for v in comp.get("mascote_x") or (
        0.1, 0.18, 0.25, 0.32, 0.4, 0.5, 0.6, 0.68, 0.75, 0.82, 0.9)]
    x_atual = float(mascote.get("x", 0.5))
    if x_atual not in candidatos_x:
        candidatos_x.append(x_atual)
    altura = float(mascote.get("altura", 0.32))
    aspecto = float(mascote.get("aspecto") or 0.5)
    y = float(mascote.get("y", 0.9))
    melhor: tuple[tuple, dict] | None = None
    passos = 4  # 1,00 / 0,95 / 0,90 / 0,85 da altura
    for passo in range(passos):
        escala = 1.0 - (MASCOTE_REDUCAO_MAX / (passos - 1)) * passo
        for z in (0, -1):
            for x in candidatos_x:
                cand = {"x": x, "y": y, "altura": round(altura * escala, 4),
                        "z": z, "aspecto": aspecto}
                rosto, sobre = _violacoes_mascote(cand, pessoas)
                chave = (rosto, sobre, 0 if z == 0 else 1,
                         abs(escala - 1.0), abs(x - x_atual))
                if melhor is None or chave < melhor[0]:
                    melhor = (chave, cand)
    if melhor is None:
        return
    mascote["x"] = melhor[1]["x"]
    mascote["altura"] = melhor[1]["altura"]
    mascote["z"] = melhor[1]["z"]



NOMES_DO_NARRADOR = frozenset({"i", "me", "myself", "narrator", "protagonist"})
# Palavras comuns que, depois de "I'm"/"I am", nao sao nome de narrador:
# "I'm sure" virava o nome "Sure" (falso positivo do revisor).
_PALAVRAS_NAO_NOME = frozenset({
    "sure", "sorry", "fine", "okay", "ok", "alone", "here", "there", "home",
    "scared", "afraid", "tired", "hungry", "done", "coming", "going", "not",
    "so", "very", "really", "still", "just", "glad", "happy", "sad", "mad",
    "ready", "back", "out", "in", "up", "down", "on", "off", "all", "the",
    "a", "an", "it", "that", "this", "where", "when", "what", "who", "why",
    "how", "now", "then", "too", "also", "never", "always", "already",
    "finally", "good", "bad", "old", "young", "new", "late", "early",
})
# O narrador do T2 e o mascote: seu nome e o nome com que ele se apresenta nas
# falas ("my name is X", "call me X", "I'm X," / "I am X."). A palavra depois de
# "I'm"/"I am" precisa ser capitalizada e seguida de pontuacao de fim de
# apresentacao, e nao pode ser palavra comum.
_FALAS_DE_APRESENTACAO = re.compile(
    r"\b(?i:my name is|call me)\s+([A-Z][\w'’\-]*)"
    r"|\b(?i:I['’]m|I am)\s+([A-Z][\w'’\-]*)(?=[,.;:!?])"
)
_SUJEITO_DO_NARRADOR = re.compile(
    r"\b(?:narrator|protagonist|the one telling|who tells this story)\b",
    re.IGNORECASE,
)


def _nomes_do_narrador(cenas) -> set[str]:
    """Nomes com que o narrador se apresenta nas falas do roteiro."""
    nomes: set[str] = set()
    for cena in cenas or []:
        if not isinstance(cena, dict):
            continue
        fala = str(cena.get("fala") or "")
        for achado in _FALAS_DE_APRESENTACAO.finditer(fala):
            nome = _normalizar_palavra(achado.group(1) or achado.group(2) or "")
            if nome and nome not in _PALAVRAS_NAO_NOME:
                nomes.add(nome)
    return nomes


def _asset_eh_narrador(asset: dict, nomes_narrador=frozenset()) -> bool:
    """Heurística: recorte de personagem que representa o narrador do T2.

    No T2 quem narra em primeira pessoa é o mascote. Reprova quando `nomes`
    traz pronome de 1ª pessoa/narrador/protagonista, quando um nome do asset
    é o nome com que o narrador se apresenta nas falas, ou quando o `sujeito`
    diz narrator/protagonist/"the one telling"/"who tells this story". Um
    coadjuvante descrito como "storyteller"/"lantern" etc. passa.
    """
    if asset.get("papel") != "personagem":
        return False
    nomes = {_normalizar_palavra(n) for n in asset.get("nomes") or []
             if isinstance(n, str)}
    if nomes & NOMES_DO_NARRADOR:
        return True
    if nomes & set(nomes_narrador):
        return True
    sujeito = str(asset.get("sujeito") or "")
    return bool(_SUJEITO_DO_NARRADOR.search(sujeito))


def _remover_recortes_do_narrador(roteiro: dict) -> None:
    """Remove assets que representam o narrador, com aviso (nunca derruba).

    O narrador do T2 é sempre o mascote, qualquer que seja a idade dele no
    roteiro de origem. Um recorte de narrador é retirado do mínimo e das cenas
    que o citavam; os demais assets seguem.
    """
    assets = roteiro.get("assets")
    cenas = roteiro.get("cenas")
    if not isinstance(assets, list):
        return
    nomes_narrador = _nomes_do_narrador(cenas if isinstance(cenas, list) else [])
    mantidos: list = []
    removidos: set[str] = set()
    for asset in assets:
        if isinstance(asset, dict) and asset.get("tipo") == "recorte" \
                and _asset_eh_narrador(asset, nomes_narrador):
            removidos.add(str(asset.get("id")))
            print(f"qa: aviso [narrador] asset {asset.get('id')!r} removido: o "
                  "narrador do T2 é o mascote (nunca um recorte, em qualquer idade)",
                  flush=True)
            continue
        mantidos.append(asset)
    if not removidos:
        return
    roteiro["assets"] = mantidos
    if isinstance(cenas, list):
        for cena in cenas:
            if isinstance(cena, dict) and isinstance(cena.get("presentes"), list):
                cena["presentes"] = [aid for aid in cena["presentes"]
                                     if aid not in removidos]


def _validar_roleta(roteiro: dict) -> None:
    """Bloco opcional `roleta` do T5: pergunta + criaturas candidatas.

    O sorteio troca o corpo do monstro pelo sujeito da criatura escolhida; por
    isso o mínimo precisa de exatamente um asset de monstro (o corpo), sem
    contar o `_rosto`.
    """
    roleta = roteiro.get("roleta")
    if roleta is None:
        return
    _exigir(isinstance(roleta, dict), "`roleta` deve ser objeto")
    pergunta = roleta.get("pergunta")
    _exigir(isinstance(pergunta, str) and pergunta.strip(),
            "roleta sem `pergunta`")
    cenas = roteiro.get("cenas")
    _exigir(isinstance(cenas, list) and cenas and isinstance(cenas[0], dict)
            and cenas[0].get("fala") == pergunta and pergunta.rstrip().endswith("?"),
            "a primeira fala deve ser a pergunta da roleta")
    criaturas = roleta.get("criaturas")
    _exigir(isinstance(criaturas, list) and len(criaturas) >= ROLETA_MIN_CRIATURAS,
            f"roleta precisa de pelo menos {ROLETA_MIN_CRIATURAS} criaturas")
    ids: list[str] = []
    for i, criatura in enumerate(criaturas, 1):
        _exigir(isinstance(criatura, dict), f"criatura {i} da roleta não é objeto")
        cid = criatura.get("id")
        _exigir(isinstance(cid, str) and cid.strip(), f"criatura {i} sem `id`")
        _exigir(cid not in ids, f"criatura repetida na roleta: {cid!r}")
        ids.append(cid)
        for campo in ("nome", "sujeito"):
            valor = criatura.get(campo)
            _exigir(isinstance(valor, str) and valor.strip(),
                    f"criatura {cid} sem `{campo}`")
        nomes = criatura.get("nomes")
        if nomes is not None:
            _exigir(isinstance(nomes, list) and all(
                isinstance(nome, str) and nome.strip() for nome in nomes),
                f"criatura {cid}: `nomes` deve ser lista de textos")
        if criatura.get("ficha") is not None:
            _exigir(isinstance(criatura["ficha"], dict),
                    f"criatura {cid}: `ficha` deve ser objeto")
        if criatura.get("epiteto") is not None:
            _exigir(isinstance(criatura["epiteto"], str),
                    f"criatura {cid}: `epiteto` deve ser texto")
    escolhida = roleta.get("escolhida")
    if escolhida is not None:
        _exigir(escolhida in ids,
                f"roleta.escolhida {escolhida!r} não está em `criaturas`")
    seed = roleta.get("seed")
    if seed is not None:
        _exigir(isinstance(seed, str) and seed.strip(),
                "roleta.seed deve ser texto não vazio")
    cor = roleta.get("cor")
    if cor is not None:
        _exigir(isinstance(cor, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", cor),
                "roleta.cor deve ser #RRGGBB")
    monstros = [asset for asset in roteiro.get("assets") or []
                if isinstance(asset, dict) and asset.get("papel") == "monstro"
                and isinstance(asset.get("id"), str) and not asset["id"].endswith("_rosto")]
    _exigir(len(monstros) == 1,
            "roleta exige exatamente um asset de monstro (o corpo sorteado); "
            f"encontrei {len(monstros)}")


def _escolha_da_roleta(roleta: dict, anterior: str | None = None) -> str:
    """Id da criatura: retomada > `escolhida` fixa > sorteio pela `seed`.

    Sem seed o sorteio usa `secrets`; com seed é reproduzível entre máquinas
    (`random.Random` sobre texto é estável), o que mantém o exemplo offline
    determinístico nos testes.
    """
    ids = [criatura["id"] for criatura in roleta["criaturas"]]
    if anterior is not None:
        _exigir(anterior in ids, "criatura salva ausente na roleta atual")
        return anterior
    fixa = roleta.get("escolhida")
    if fixa in ids:
        return fixa
    seed = roleta.get("seed")
    if seed:
        return random.Random(str(seed)).choice(ids)
    return secrets.choice(ids)


def _ler_escolha_salva(saida: Path) -> str | None:
    """Escolha gravada por uma execução anterior da mesma pasta de saída."""
    try:
        dados = json.loads((saida / ROLETA_ARQUIVO).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    escolhida = dados.get("escolhida") if isinstance(dados, dict) else None
    _exigir(isinstance(escolhida, str) and escolhida, "roleta.json sem criatura salva")
    return escolhida


def _gravar_escolha(saida: Path, roleta: dict, escolhida: str,
                    retomada: bool) -> None:
    """Grava `roleta.json` de forma atômica; a retomada mantém a criatura."""
    dados = {
        "escolhida": escolhida,
        "origem": "retomada" if retomada else ("fixa" if roleta.get("escolhida") else "sorteio"),
        "seed": roleta.get("seed"),
        "criaturas": [criatura["id"] for criatura in roleta["criaturas"]],
    }
    destino = saida / ROLETA_ARQUIVO
    tmp = destino.with_name(destino.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        arquivo.flush()
        os.fsync(arquivo.fileno())
    os.replace(tmp, destino)


def _resolver_roleta(minimo: dict, saida: Path) -> tuple[dict, dict | None]:
    """Sorteia a criatura da noite e aplica ao corpo do monstro do episódio.

    Devolve o mínimo pronto para o diretor (corpo com sujeito/nomes/ficha da
    criatura escolhida) e o bloco que o kit usa para animar a roleta. A escolha
    vai para `<saida>/roleta.json`, então uma retomada nunca troca a criatura.
    """
    roleta = minimo.get("roleta")
    if not isinstance(roleta, dict):
        return minimo, None
    _validar_roleta(minimo)
    anterior = _ler_escolha_salva(saida)
    escolhida = _escolha_da_roleta(roleta, anterior)
    criatura = next(c for c in roleta["criaturas"] if c["id"] == escolhida)

    resolvido = copy.deepcopy(minimo)
    corpo = next(asset for asset in resolvido["assets"]
                 if asset.get("papel") == "monstro"
                 and not asset["id"].endswith("_rosto"))
    corpo["sujeito"] = criatura["sujeito"]
    corpo["nomes"] = list(criatura.get("nomes") or [criatura["nome"]])
    if criatura.get("ficha"):
        corpo["ficha"] = copy.deepcopy(criatura["ficha"])
    else:
        corpo.pop("ficha", None)

    indice = next(i for i, c in enumerate(roleta["criaturas"])
                  if c["id"] == escolhida)
    bloco = {
        "pergunta": roleta["pergunta"],
        "cor": roleta.get("cor") or ROLETA_COR_PADRAO,
        "criaturas": [
            {"id": c["id"], "nome": c["nome"],
             "epiteto": c.get("epiteto") or ""}
            for c in roleta["criaturas"]
        ],
        "escolhida": {"id": criatura["id"], "nome": criatura["nome"],
                      "epiteto": criatura.get("epiteto") or ""},
        "indice": indice,
        "asset": corpo["id"],
    }
    return resolvido, bloco


def _props_roleta(bloco: dict, narracao: dict, duracao_s: float) -> dict:
    """Timeline da abertura: o sorteio revela no fim da pergunta falada.

    A pergunta é a primeira frase da narração; o cartão da criatura fica
    `ROLETA_REVELACAO_S` depois da última palavra dela. Tudo em segundos
    absolutos, como o resto das props.
    """
    palavras = narracao.get("palavras") or []
    # O TTS pode remover a pontuação das marcas por palavra.
    quantidade = len(bloco["pergunta"].split())
    _exigir(len(palavras) >= quantidade, "faltam marcas para a pergunta da roleta")
    revelar_em = round(float(palavras[quantidade - 1]["fim"]), 3)
    _exigir(0 < revelar_em < duracao_s, "pergunta fora da duração da roleta")
    # O gancho pode durar mais que a roda. Desloque a roda, nunca a
    # revelação, e use o nome narrado se ele vier logo depois da pergunta.
    nome = [_normalizar_palavra(t) for t in (bloco.get("escolhida") or {}).get("nome", "").split()]
    if nome:
        for i in range(quantidade, len(palavras) - len(nome) + 1):
            inicio = float(palavras[i].get("ini", revelar_em))
            if inicio > revelar_em + 5.0:
                break
            trecho = [_normalizar_palavra(p["t"]) for p in palavras[i:i + len(nome)]]
            if trecho == nome and revelar_em <= inicio < duracao_s - ROLETA_REVELACAO_S:
                revelar_em = inicio
                break
    fim = min(duracao_s, round(revelar_em + ROLETA_REVELACAO_S, 3))
    return {
        **bloco,
        "ini": round(max(0.0, fim - ROLETA_ABERTURA_MAX_S), 3),
        "revelar_em": revelar_em,
        "fim": fim,
        "imagem": f"piloto/img/{bloco['asset']}.png",
    }


def _indices_gesto(fala: str, gesto: str) -> list[int]:
    palavras = [_normalizar_palavra(p) for p in fala.split()]
    trecho = [_normalizar_palavra(p) for p in gesto.split()]
    return [i for i in range(len(palavras) - len(trecho) + 1)
            if palavras[i:i + len(trecho)] == trecho]


def _validar_roteiro_minimo(roteiro: dict) -> None:
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    _validar_numeros_finitos(roteiro, "roteiro")
    assets = roteiro.get("assets")
    cenas = roteiro.get("cenas")
    _exigir(isinstance(assets, list) and assets, "roteiro sem `assets`")
    _exigir(isinstance(cenas, list) and cenas, "roteiro sem `cenas`")
    _validar_roleta(roteiro)
    _remover_recortes_do_narrador(roteiro)
    assets = roteiro["assets"]
    ids: dict[str, dict] = {}
    for asset in assets:
        _exigir(isinstance(asset, dict), "asset precisa ser objeto")
        aid = asset.get("id")
        _exigir(isinstance(aid, str) and aid.strip(), "asset sem `id`")
        _exigir(aid not in ids, f"asset repetido: {aid!r}")
        _exigir(asset.get("tipo") in ("fundo", "recorte"),
                f"asset {aid}: `tipo` deve ser fundo ou recorte")
        _exigir(isinstance(asset.get("sujeito"), str) and asset["sujeito"].strip(),
                f"asset {aid}: `sujeito` vazio")
        _exigir(asset.get("papel") in PAPEIS_VALIDOS,
                f"asset {aid}: `papel` inválido")
        if asset["tipo"] == "fundo":
            _exigir(asset["papel"] == "fundo", f"asset {aid}: fundo precisa de papel `fundo`")
            _exigir(isinstance(asset.get("tipo_fundo"), str) and asset["tipo_fundo"].strip(),
                    f"asset {aid}: fundo sem `tipo_fundo`")
        else:
            _exigir(asset["papel"] != "fundo", f"asset {aid}: recorte com papel `fundo`")
        poses = asset.get("poses")
        if poses is not None:
            _exigir(asset["tipo"] == "recorte",
                    f"asset {aid}: `poses` só vale para recorte")
            _exigir(asset["papel"] in ("personagem", "animal"),
                    f"asset {aid}: `poses` só vale para personagem ou animal")
            _exigir(isinstance(poses, dict) and poses,
                    f"asset {aid}: `poses` deve ser objeto não vazio")
            _exigir("parada" in poses, f"asset {aid}: `poses` sem `parada`")
            for chave, sufixo in poses.items():
                _exigir(chave in POSES_ASSET,
                        f"asset {aid}: pose {chave!r} inválida (use {POSES_ASSET})")
                _exigir(isinstance(sufixo, str) and sufixo.strip(),
                        f"asset {aid}: sufixo vazio em `poses.{chave}`")
        if "gesto" in asset:
            gesto = asset["gesto"]
            _exigir(isinstance(gesto, str) and len(gesto.split()) >= 2
                    and "reage" in (poses or {}),
                    f"asset {aid}: gesto exige pose reage e duas ou mais palavras da fala")
        acoes = asset.get("acoes")
        if acoes is not None:
            _exigir(isinstance(acoes, list)
                    and all(isinstance(v, str) and v.strip() for v in acoes),
                    f"asset {aid}: `acoes` deve ser lista de verbos")
        if asset.get("biblioteca") is not None:
            # Reuso inválido nunca derruba: só avisa e o asset é gerado normalmente.
            apontado = asset.get("biblioteca")
            if not isinstance(apontado, str) or not apontado.strip():
                print(f"aviso: asset {aid}: `biblioteca` inválida {apontado!r}; "
                      "gerando imagem normalmente", file=sys.stderr, flush=True)
        ids[aid] = asset
    # Cada pose é uma imagem gerada: o teto conta as variantes, não os assets.
    # Reuso por inteiro (entrada com todas as imagens pedidas) não gera nada.
    total_imagens = sum(len(nomes_das_imagens(asset)) for asset in assets
                        if _biblioteca_valida(asset, avisar=False) is None)
    _exigir(total_imagens <= MAX_IMAGENS,
            f"roteiro pede {total_imagens} imagens; o teto do piloto é {MAX_IMAGENS}")
    _exigir(any(a["papel"] == "monstro" for a in assets),
            "roteiro sem asset de papel `monstro`")
    vistos: set[str] = set()
    for i, cena in enumerate(cenas, 1):
        _exigir(isinstance(cena, dict), f"cena {i} não é objeto")
        cid = cena.get("id")
        _exigir(isinstance(cid, str) and cid.strip(), f"cena {i} sem `id`")
        _exigir(cid not in vistos, f"cena repetida: {cid!r}")
        vistos.add(cid)
        _exigir(isinstance(cena.get("fala"), str) and cena["fala"].strip(),
                f"cena {cid}: `fala` vazia")
        fundo = cena.get("fundo")
        _exigir(isinstance(fundo, str) and fundo in ids, f"cena {cid}: fundo {fundo!r} inexistente")
        _exigir(ids[fundo]["tipo"] == "fundo", f"cena {cid}: {fundo!r} não é fundo")
        if cena.get("momento") is not None:
            _exigir(cena["momento"] in MOMENTOS_VALIDOS,
                    f"cena {cid}: momento {cena['momento']!r} inválido")
        presentes = cena.get("presentes") or []
        _exigir(isinstance(presentes, list), f"cena {cid}: `presentes` deve ser lista")
        for aid in presentes:
            _exigir(isinstance(aid, str) and aid in ids,
                    f"cena {cid}: presente {aid!r} inexistente")
            _exigir(ids[aid]["tipo"] == "recorte", f"cena {cid}: {aid!r} não é recorte")
        mascote = cena.get("mascote")
        if mascote is not None:
            _exigir(isinstance(mascote, dict), f"cena {cid}: `mascote` deve ser objeto ou null")
            if mascote.get("pose") is not None:
                _exigir(mascote["pose"] in POSES_VALIDAS, f"cena {cid}: pose inválida")
            if mascote.get("expressao") is not None:
                _exigir(mascote["expressao"] in EXPRESSOES_VALIDAS,
                        f"cena {cid}: expressão inválida")
            if mascote.get("olhando") is not None:
                _exigir(mascote["olhando"] in OLHARES_VALIDOS,
                        f"cena {cid}: olhar inválido")
    for aid, asset in ids.items():
        if "gesto" in asset:
            ocorrencias = sum(len(_indices_gesto(cena["fala"], asset["gesto"]))
                              for cena in cenas if aid in (cena.get("presentes") or []))
            _exigir(ocorrencias == 1, f"asset {aid}: gesto precisa ocorrer uma vez com o personagem em cena")
    com_mascote = sum(1 for cena in cenas if isinstance(cena.get("mascote"), dict))
    exigido = minimo_de_cenas_com_mascote(len(cenas))
    _exigir(isinstance(cenas[0].get("mascote"), dict),
            f"cena {cenas[0]['id']}: `mascote` ausente na abertura (é a marca do T2)")
    _exigir(com_mascote >= exigido,
            f"roteiro mínimo com mascote em {com_mascote} de {len(cenas)} cenas; "
            f"o mínimo é {exigido} (abertura + metade das cenas, arredondada para cima)")


def _indice_revelacao(minimo: dict, monstro: dict, config: dict) -> int:
    cenas = minimo["cenas"]
    for i, cena in enumerate(cenas):
        if cena.get("momento") == "revelacao":
            return i
    nomes = _nomes_do_asset(monstro, config)
    total = max(1, sum(len(c.get("fala", "").split()) for c in cenas))
    acumulado = 0
    for i, cena in enumerate(cenas):
        acumulado += len(cena.get("fala", "").split())
        if acumulado < total * 0.4:
            continue
        if _primeira_mencao(cena["fala"], nomes):
            return i
        if _gatilhos_da_cena(cena["fala"], config):
            return i
    return max(0, len(cenas) - 2)


def _camada_base(asset: dict, config: dict, fala: str = "") -> dict:
    """Campos comuns de uma camada de recorte, antes da composição."""
    papel = asset["papel"]
    ritmo = config.get("ritmo") or {}
    alturas = ritmo.get("altura_por_papel") or {}
    alturas_chao = ritmo.get("y_chao") or {}
    altura = float(asset.get("altura") or alturas.get(papel) or 0.3)
    # Objeto citado na fala com palavra de tamanho ("longer than my arm") +30%.
    altura *= _escala_por_fala(fala, asset, config)
    if asset.get("deitado"):
        # Pegada impressa no chão: altura mínima de 0,55 (senão some como mancha).
        altura = max(0.55, altura)
    chao = asset.get("chao")
    if chao is None:
        chao = papel in ("personagem", "animal")
    y = asset.get("y")
    if y is None:
        y = float(alturas_chao.get(papel, alturas_chao.get("padrao", 0.96)) if chao else 0.78)
    if chao and papel == "objeto":
        # Objeto no chão (saco de ossos): base entre 0,95 e 0,98, nunca flutuando.
        y = min(0.98, max(0.95, float(y)))
    camada = {
        "id": asset["id"],
        "asset": asset["id"],
        "papel": papel,
        "plano": asset.get("plano") or ("meio" if papel == "personagem" else "frente"),
        "x": 0.5,
        "y": float(y),
        "altura": altura,
        "entrada": (ritmo.get("entrada_por_tipo") or {}).get(papel, "pop"),
        "espelhar": False,
        "anim": asset.get("anim") or "nenhuma",
        "chao": bool(chao),
    }
    for chave in ("deitado", "z", "espelhar"):
        if asset.get(chave) is not None:
            camada[chave] = asset[chave]
    if asset.get("mao"):
        camada["mao"] = dict(asset["mao"])
    return camada


def _palavras_por_segundo(config: dict) -> float:
    """Ritmo aproximado da fala, só para escolher a palavra da troca de pose."""
    ritmo = config.get("ritmo") or {}
    ppm = ritmo.get("palavras_por_minuto")
    return (float(ppm) if _numero(ppm) else float(PALAVRAS_POR_MINUTO_DRY)) / 60.0


def poses_da_figura(asset: dict, fala: str, momento: str,
                    config: dict) -> dict | None:
    """Pose inicial + trocas na palavra, para asset com `poses`.

    - verbo de `acoes` na fala → `acao` a partir da palavra do verbo;
    - cena `tensao`/`revelacao` → `reage`;
    - mais de `troca_pose_s` na mesma pose → alterna `parada`/`reage`.
    """
    poses = asset.get("poses") or {}
    if not poses:
        return None
    palavras = fala.split()
    if asset.get("gesto"):
        # Um gesto que comunica uma pista nunca é uma pose de descanso.
        trecho = asset["gesto"].strip().casefold()
        indices = _indices_gesto(fala, trecho)
        trocas = []
        if indices:
            i = indices[0]
            fim = i + len(trecho.split())
            for indice, pose in ((i, "reage"), (fim, "parada")):
                if indice < len(palavras):
                    alvo = _normalizar_palavra(palavras[indice])
                    ocorrencia = sum(_normalizar_palavra(t) == alvo for t in palavras[:indice + 1])
                    trocas.append({"pose": pose, "na_palavra": palavras[indice],
                                   "ocorrencia": ocorrencia})
        return {"pose": "parada", "trocas": trocas}
    acoes = {_normalizar_palavra(v) for v in (asset.get("acoes") or [])}
    token_acao = next((t for t in palavras if _normalizar_palavra(t) in acoes), None)
    if token_acao and "acao" in poses:
        inicial = "parada" if "parada" in poses else "acao"
        return {"pose": inicial,
                "trocas": [{"pose": "acao", "na_palavra": token_acao}]}
    inicial = "parada"
    if momento in ("tensao", "revelacao") and "reage" in poses:
        inicial = "reage"
    alternada = "reage" if inicial == "parada" else "parada"
    if alternada not in poses:
        alternada = "acao" if "acao" in poses else None
    limite = int(round(TROCA_POSE_S * _palavras_por_segundo(config)))
    if alternada and len(palavras) > limite + 3:
        return {"pose": inicial,
                "trocas": [{"pose": alternada, "na_palavra": palavras[limite]}]}
    return {"pose": inicial, "trocas": []}


def gerar_roteiro_rico(minimo: dict, config: dict | None = None) -> dict:
    """Expande o roteiro mínimo do episódio no roteiro rico que o piloto consome."""
    config = config if config is not None else template_atual()
    _validar_roteiro_minimo(minimo)
    ritmo = config.get("ritmo") or {}
    assets = {a["id"]: a for a in minimo["assets"]}
    cenas_min = minimo["cenas"]

    monstros = [a for a in minimo["assets"] if a["papel"] == "monstro"]
    corpo = next((a for a in monstros if not a["id"].endswith("_rosto")), monstros[0])
    rosto = next((a for a in monstros if a["id"].endswith("_rosto")), None)
    nomes_monstro = _nomes_do_asset(corpo, config)
    idx_revelacao = _indice_revelacao(minimo, corpo, config)
    corpos_monstro = [a for a in monstros if not a["id"].endswith("_rosto")]
    if not corpos_monstro:
        corpos_monstro = [corpo]
    elenco_monstros = len(corpos_monstro) > 1
    nomes_por_monstro = {a["id"]: _nomes_do_asset(a, config)
                         for a in corpos_monstro}
    primeira_mencao_por_monstro: dict[str, int | None] = {}
    for mid, nomes_mid in nomes_por_monstro.items():
        primeira_mencao_por_monstro[mid] = next(
            (i for i, c in enumerate(cenas_min)
             if _primeira_mencao(c.get("fala", ""), nomes_mid)),
            None,
        )
    tem_roleta = isinstance(minimo.get("roleta"), dict)

    sequencia_camera = list(ritmo.get("camera_sequencia") or ("push_in", "pan_dir", "pull_out"))
    intensidades = ritmo.get("camera_intensidade") or {}
    transicoes = [t for t in ritmo.get("transicoes") or ("corte", "whip_dir", "flash")
                  if t != "preto"]
    max_preto = int(ritmo.get("max_preto") or 2)
    entrada_por_tipo = ritmo.get("entrada_por_tipo") or {}
    ambientes_por_fundo = config.get("ambientes_por_fundo") or {}
    particulas_por_fundo = config.get("particulas_por_fundo") or {}
    luz_cfg = config.get("luz") or {}
    mascote_cfg = config.get("mascote") or {}
    fim_cfg = config.get("fim") or {}
    gancho_cfg = config.get("gancho") or {}
    insercao_cfg = config.get("insercao") or {}
    som_do_objeto = (config.get("sfx") or {}).get("som_do_objeto") or {}
    biblioteca = _biblioteca_ativa()

    rich_cenas: list[dict] = []
    anteriores: set[str] = set()
    ja_apareceu: set[str] = set()
    camera_i = 0
    transicao_i = 0
    preto_usados = 0
    prev_camera: str | None = None
    ficha_feita = False
    # R2/R3 têm uma lenda por asset: a ficha de uma não vaza para a cena de outra.
    titulo_ficha = None if elenco_monstros else _nome_de_exibicao(corpo, config)
    ficha = corpo.get("ficha") or {}
    subtitulo = ficha.get("subtitulo")
    if isinstance(subtitulo, str) and _texto_tem_id(subtitulo, corpo):
        subtitulo = None
    linhas_ficha = [linha for linha in ficha.get("linhas") or []
                    if not isinstance(linha, str) or not _texto_tem_id(linha, corpo)]

    for indice, cena in enumerate(cenas_min):
        cid = cena["id"]
        fala = cena["fala"]
        momento = cena.get("momento") or (
            "gancho" if indice == 0 else "fim" if indice == len(cenas_min) - 1 else "normal")
        fundo = assets[cena["fundo"]]
        presentes = [pid for pid in (cena.get("presentes") or [])
                     if rosto is None or pid != rosto["id"]]

        # câmera: rotação da config, sem repetir o mesmo mov em duas cenas
        camera_mov = None
        for passo in range(len(sequencia_camera)):
            candidato = sequencia_camera[(camera_i + passo) % len(sequencia_camera)]
            if candidato != prev_camera:
                camera_mov = candidato
                camera_i = (camera_i + passo + 1) % len(sequencia_camera)
                break
        camera_mov = camera_mov or sequencia_camera[0]
        prev_camera = camera_mov

        # transição: rotação; preto só em pausa, no máximo 2 no episódio
        if indice == 0:
            transicao = "corte"
        elif momento == "revelacao":
            transicao = str(ritmo.get("transicao_revelacao") or "flash")
        elif momento == "pausa" and preto_usados < max_preto:
            transicao = str(ritmo.get("transicao_pausa") or "preto")
            preto_usados += 1
        else:
            transicao = transicoes[transicao_i % len(transicoes)]
            transicao_i += 1

        em_gancho = momento == "gancho"
        emitidos: set[str] = set()
        ocultou_monstro = False
        camadas: list[dict] = []
        for pid in presentes:
            asset = assets[pid]
            if asset.get("papel") == "monstro":
                nomes_asset = nomes_por_monstro.get(pid, set())
                detalhe = _primeira_mencao_detalhe(fala, nomes_asset)
                mencao = detalhe[0] if detalhe else None
                occ_mencao = detalhe[1] if detalhe else 1
                primeira = primeira_mencao_por_monstro.get(pid)
                ja_mencionado = primeira is not None and primeira < indice
                emitir = False
                silhueta = False
                if elenco_monstros:
                    if pid in anteriores:
                        emitir = True
                    elif em_gancho:
                        emitir = False  # abertura só com pistas
                    elif detalhe is not None:
                        emitir = True
                    elif momento == "revelacao" or pid in ja_apareceu:
                        emitir = True
                    if not emitir:
                        ocultou_monstro = True
                        continue
                    camada = _camada_base(asset, config, fala)
                    poses_fig = poses_da_figura(asset, fala, momento, config)
                    if poses_fig:
                        camada["pose"] = poses_fig["pose"]
                        if poses_fig["trocas"]:
                            camada["trocas"] = poses_fig["trocas"]
                    if pid in anteriores:
                        camada["entrada"] = "nenhuma"
                    else:
                        camada["entrada"] = entrada_por_tipo.get("monstro", "pop")
                        if detalhe is not None:
                            camada["aparece_na_palavra"] = mencao
                            if occ_mencao > 1:
                                camada["ocorrencia"] = occ_mencao
                    camadas.append(camada)
                    emitidos.add(pid)
                    ja_apareceu.add(pid)
                    continue

                if pid == corpo["id"]:
                    silhueta = indice < idx_revelacao
                    if pid in anteriores:
                        emitir = True
                    elif em_gancho:
                        emitir = False  # abertura só com pistas
                    elif silhueta:
                        emitir = bool(detalhe is not None or ja_mencionado)
                    else:
                        emitir = True
                    if not emitir:
                        ocultou_monstro = True
                        continue
                    restante = _camada_base(asset, config)
                    if silhueta:
                        restante.update({
                            "plano": "fundo_longe",
                            "x": float((config.get("composicao") or {}).get(
                                "monstro_silhueta_x", 0.84)),
                            "y": 0.98,
                            "altura": float((ritmo.get("altura_por_papel") or {}).get(
                                "monstro_silhueta", 0.9)),
                            "entrada": "surge" if pid not in anteriores else "nenhuma",
                            "anim": "respira",
                            "silhueta": True,
                            "z": -1,
                            "chao": False,
                        })
                    else:
                        restante.update({
                            "plano": "frente" if indice == idx_revelacao else "meio",
                            "x": 0.8,
                            "y": 0.98,
                            "altura": float((ritmo.get("altura_por_papel") or {}).get(
                                "monstro", 1.05)),
                            "entrada": "pop" if pid not in anteriores else "nenhuma",
                            "anim": "respira",
                            "olhos": {"x": 0.5, "y": 0.18},
                        })
                    if pid not in anteriores and detalhe is not None:
                        restante["aparece_na_palavra"] = mencao
                        if occ_mencao > 1:
                            restante["ocorrencia"] = occ_mencao
                    camadas.append(restante)
                    emitidos.add(pid)
                    ja_apareceu.add(pid)
                    continue
                # Outro asset de monstro em episódio de monstro único (ex.:
                # recorte auxiliar): segue o mesmo caminho das figuras comuns.

            camada = _camada_base(asset, config, fala)
            poses_fig = poses_da_figura(asset, fala, momento, config)
            if poses_fig:
                camada["pose"] = poses_fig["pose"]
                if poses_fig["trocas"]:
                    camada["trocas"] = poses_fig["trocas"]
            if pid in anteriores:
                camada["entrada"] = "nenhuma"
            else:
                if asset["papel"] == "objeto" and _tem_verbo_queda(fala, config):
                    camada["entrada"] = "cai"
                else:
                    camada["entrada"] = entrada_por_tipo.get(asset["papel"], "pop")
                mencao = _primeira_mencao(fala, _nomes_do_asset(asset, config))
                if mencao:
                    camada["aparece_na_palavra"] = mencao
            camadas.append(camada)
            emitidos.add(pid)

        # mascote: fixo da série; a cena pode trocar pose/expressão ou esconder
        mascote = None
        mascote_bruto = cena.get("mascote", "ausente")
        if ocultou_monstro and not camadas and mascote_bruto in ("ausente", None):
            mascote_bruto = {"pose": "parado", "expressao": "medo"}
        if mascote_bruto != "ausente" and mascote_bruto is not None:
            mascote_bruto = mascote_bruto if isinstance(mascote_bruto, dict) else {}
            expressao = (mascote_bruto.get("expressao")
                         or (mascote_cfg.get("expressao_por_momento") or {}).get(momento)
                         or "neutro")
            pose = (mascote_bruto.get("pose")
                    or (mascote_cfg.get("pose_por_momento") or {}).get(momento)
                    or "parado")
            mascote = {
                "x": 0.5,
                "y": float(mascote_cfg.get("y", 0.9)),
                "altura": float(mascote_cfg.get("altura", 0.32)),
                "expressao": expressao,
                "pose": pose,
                "olhando": mascote_bruto.get("olhando") or "frente",
            }
            if momento == "fim":
                # Fim fixo: o menino embaixo, base a 0,96 e altura 0,34, para a
                # caveira caber em cima sem encostar (respiro de 4% da altura).
                mascote["y"] = float(fim_cfg.get("menino_y", 0.96))
                mascote["altura"] = float(fim_cfg.get("menino_altura", 0.34))
            if momento == "gancho":
                # O 1º quadro é o close de pavor do mascote: sem tela preta.
                mascote["expressao"] = str(
                    (config.get("gancho") or {}).get("expressao") or expressao)
            if pose in ("andando", "correndo"):
                lado = ("entra_esq" if mascote["olhando"] == "dir" else "entra_dir")
                mascote["entrada"] = lado

        figuras = [dict(c) for c in camadas if not c.get("silhueta")
                   and c.get("plano") != "fundo_longe"
                   and c.get("papel") != "monstro"]
        figuras, mascote = _posicionar_figuras(figuras, mascote, config)
        por_id_composicao = {f["id"]: f for f in figuras}
        for camada in camadas:
            if camada["id"] in por_id_composicao:
                camada["x"] = por_id_composicao[camada["id"]]["x"]
                camada["z"] = por_id_composicao[camada["id"]].get("z", camada.get("z", 0))

        # SFX da fala + efeitos visuais dos gatilhos
        sfx = _gatilhos_da_cena(fala, config)
        efeitos: list[dict] = []
        volumes = (config.get("sfx") or {}).get("volumes_db") or {}
        for entrada in sfx:
            som = entrada["som"]
            canon = entrada.get("gatilho") or som
            dono = None
            if canon == "whip":
                objeto = som_do_objeto.get("whip")
                dono = next((pid for pid in presentes
                             if assets[pid].get("segura") == objeto), None)
            elif canon == "bark":
                dono = next((pid for pid in presentes
                             if assets[pid]["papel"] == "animal"), None)
            if canon == "whip" and dono:
                efeitos.append({"tipo": "rastro_chicote", "na_palavra": entrada["na_palavra"],
                                "alvo": dono})
                efeitos.append({"tipo": "flash", "na_palavra": entrada["na_palavra"],
                                "ocorrencia": entrada["ocorrencia"]})
            elif canon == "bark" and dono:
                for camada in camadas:
                    if camada["id"] == dono:
                        camada["anim"] = "treme"
            elif canon == "thump":
                efeitos.append({"tipo": "tremor", "na_palavra": entrada["na_palavra"],
                                "ocorrencia": entrada["ocorrencia"]})
            elif canon == "whistle":
                visivel = next((c for c in camadas if c["id"] == corpo["id"]
                                and not c.get("silhueta")), None)
                if visivel is not None:
                    efeitos.append({"tipo": "pulsa_olhos",
                                    "na_palavra": entrada["na_palavra"],
                                    "ocorrencia": entrada["ocorrencia"],
                                    "alvo": corpo["id"]})
            if volumes.get(canon) is not None:
                entrada["volume_db"] = volumes[canon]

        if indice == idx_revelacao:
            efeitos.insert(0, {"tipo": "tremor", "em": 0.0})
            alvo_pulso = None
            for entrada in sfx:
                if (entrada.get("gatilho") or entrada["som"]) == "whistle":
                    alvo_pulso = entrada["na_palavra"]
                    break
            if alvo_pulso is None:
                alvo_pulso = _primeira_mencao(fala, nomes_monstro)
            if alvo_pulso and any(c["id"] == corpo["id"] for c in camadas) and not any(
                    e["tipo"] == "pulsa_olhos" and e.get("alvo") == corpo["id"]
                    for e in efeitos):
                efeitos.append({"tipo": "pulsa_olhos", "na_palavra": alvo_pulso,
                                "alvo": corpo["id"]})

        # ficha do monstro na 1ª menção específica (fora do último terço da
        # fala), até 3,5 s e 60% de largura. O T5 tem cartão próprio na
        # abertura, então a ficha não entra antes do giro completo.
        insercao = None
        abertura = em_gancho and (cena.get("momento") == "gancho"
                                  or len(cenas_min) > 1)
        if titulo_ficha and not ficha_feita and not abertura and not (tem_roleta and indice == 0):
            detalhe_ficha = _primeira_mencao_detalhe(fala, nomes_monstro)
            if detalhe_ficha is not None:
                mencao, occ_ficha, pos = detalhe_ficha
                palavras = fala.split()
                if pos <= 0.7 * len(palavras):
                    janela = int(insercao_cfg.get("ficha_palavras_janela") or 9)
                    sai = palavras[pos + janela] if pos + janela < len(palavras) else None
                    occ_sai = None
                    if sai:
                        alvo_sai = _normalizar_palavra(sai)
                        occ_sai = sum(
                            1 for p in palavras[:pos + janela + 1]
                            if _normalizar_palavra(p) == alvo_sai)
                    insercao = {
                        "tipo": "ficha",
                        "titulo": titulo_ficha.upper(),
                        "subtitulo": subtitulo,
                        "linhas": linhas_ficha,
                        "imagem": (rosto or corpo)["id"],
                        "ini": 0.3,
                        "fim": float(insercao_cfg.get("ficha_duracao_s") or 3.5),
                        "aparece_na_palavra": mencao,
                        "largura": float(insercao_cfg.get("ficha_largura") or 0.6),
                    }
                    if occ_ficha > 1:
                        insercao["ocorrencia"] = occ_ficha
                    if sai:
                        insercao["sai_na_palavra"] = sai
                        if occ_sai and occ_sai > 1:
                            insercao["sai_ocorrencia"] = occ_sai
                    ficha_feita = True

        # gancho: quadro escuro com o whistle + snap zoom no close do mascote
        planos = None
        gancho = None
        if indice == 0 and mascote is not None:
            gancho_cfg = {**(config.get("gancho") or {}),
                          **((ritmo.get("gancho") or {}) if isinstance(
                              ritmo.get("gancho"), dict) else {})}
            planos = [{
                "enquadramento": gancho_cfg.get("enquadramento", "close"),
                "alvo": gancho_cfg.get("alvo", "mascote"),
                "mov": gancho_cfg.get("mov", "push_in"),
            }]
            palavras = fala.split()
            if len(palavras) > 2:
                corte = palavras[len(palavras) // 2]
                planos.append({"na_palavra": corte, "enquadramento": "geral",
                               "alvo": None, "mov": camera_mov})
            gancho = {
                "escuro_s": float(gancho_cfg.get("escuro_s", 0.0)),
                "zoom_ini": float(gancho_cfg.get("zoom_ini", 1.35)),
                "zoom_fim": float(gancho_cfg.get("zoom_fim", 1.0)),
                "frames": int(gancho_cfg.get("frames", 10)),
                "tremor": bool(gancho_cfg.get("tremor", True)),
            }
            # O primeiro SFX do gatilho do monstro: assobio perto, alto, no instante 0.
            sfx.insert(0, {"som": "whistle", "em": 0.0,
                           "volume_db": float(gancho_cfg.get("volume_db", 0))})
            if gancho["tremor"]:
                efeitos.append({"tipo": "tremor", "em": gancho["escuro_s"]})

        # Pegadas (objeto `deitado`): um plano `detalhe` nelas na palavra do nome.
        if planos is None:
            for pid in presentes:
                alvo_asset = assets[pid]
                if not alvo_asset.get("deitado"):
                    continue
                mencao = _primeira_mencao(fala, _nomes_do_asset(alvo_asset, config))
                if not mencao:
                    continue
                planos = [
                    {"enquadramento": "geral", "alvo": None, "mov": camera_mov},
                    {"na_palavra": mencao, "enquadramento": "detalhe",
                     "alvo": pid, "mov": "parada"},
                ]
                break

        ambiente = cena.get("ambiente")
        if ambiente == "nenhum":
            ambiente = None
        elif ambiente is None and momento != "pausa":
            tipo_fundo = fundo.get("tipo_fundo")
            ambiente = ambientes_por_fundo.get(tipo_fundo)
            ambiente = _ambiente_de_biblioteca(ambiente, biblioteca)
            if not _ambiente_valido(ambiente) and tipo_fundo:
                # Tipo de fundo sem entrada no mapa: tenta o próprio nome no catálogo.
                ambiente = _ambiente_de_biblioteca(tipo_fundo, biblioteca)
        particulas = cena.get("particulas")
        if particulas is None:
            particulas = particulas_por_fundo.get(fundo.get("tipo_fundo"), "nenhuma")

        brilho = None
        luz = fundo.get("luz")
        if luz:
            brilho = {
                "x": float(luz.get("x", 0.5)),
                "y": float(luz.get("y", 0.5)),
                "cor": luz.get("cor") or (luz_cfg.get("cor_por_fundo") or {}).get(
                    fundo.get("tipo_fundo"), luz_cfg.get("cor", "#ffb347")),
                "raio": float(luz.get("raio", luz_cfg.get("raio", 0.12))),
                "pisca": bool(luz.get("pisca", False)),
            }

        nova = {
            "id": cid,
            "fala": fala,
            "fundo": cena["fundo"],
            "momento": momento,
            "composicao_auto": True,
            "camadas": camadas,
            "mascote": mascote,
            "camera": {
                "mov": camera_mov,
                "intensidade": float(intensidades.get(momento, 0.5)),
            },
            "particulas": particulas,
            "ambiente": ambiente if _ambiente_valido(ambiente) else None,
            "brilho": brilho,
            "insercao": insercao,
            "transicao_entrada": transicao,
            "sfx": sfx,
            "efeitos": efeitos,
            "palavras_chave": sorted({
                *(_normalizar_palavra(t) for t in fala.split()
                  if _forma_casa(t, nomes_monstro)),
                *(entrada["na_palavra"] for entrada in sfx if entrada.get("na_palavra")),
            }),
        }
        if momento == "pausa":
            nova["musica"] = 0
            if not cena.get("ambiente"):
                nova["ambiente"] = None
        if planos:
            nova["planos"] = planos
        if gancho:
            nova["gancho"] = gancho
        tipo_fundo = fundo.get("tipo_fundo")
        objeto_no_chao = any(c.get("chao") and c.get("papel") == "objeto"
                             for c in camadas)
        if (cena.get("grama_frente") or tipo_fundo in GRAMAS_AUTOMATICAS
                or objeto_no_chao):
            # Objeto no chão: a grama da frente cobre a base (o saco não flutua).
            nova["grama_frente"] = True
            nova["cor_grama"] = cena.get("cor_grama") or "#1f3324"
        if tipo_fundo in REFLEXOS_AUTOMATICOS:
            # Asfalto molhado: sombra de contato forte + reflexo em vez de grama.
            nova["reflexo_chao"] = True
        if momento == "tensao" and mascote is not None and mascote.get("pose") == "lanterna":
            # Feixe da lanterna pisca e o mascote treme (determinístico).
            nova["lanterna_tensao"] = True
        if momento == "fim":
            nova["fim_fixo"] = True
            # Câmera só em geral, com push_in leve: nada de close na caveira.
            nova["camera"]["mov"] = str(fim_cfg.get("camera_mov", "push_in"))
            nova["camera"]["intensidade"] = float(
                fim_cfg.get("camera_intensidade", 0.35))
            nova["planos"] = [{"enquadramento": "geral", "alvo": None,
                               "mov": nova["camera"]["mov"]}]
            nova["vinheta_fecha"] = bool(fim_cfg.get("vinheta_fecha", True))
            nova["loop_s"] = float(fim_cfg.get("loop_s", 0.4))
            if particulas == "chuva":
                # A chuva passa na frente da caveira.
                nova["chuva_no_fim"] = True
            if rosto is not None:
                face = _camada_base(rosto, config)
                altura_rosto = float(fim_cfg.get("rosto_altura", 0.40))
                centro_y = float(fim_cfg.get("rosto_centro_y", 0.30))
                face.update({
                    "plano": "fundo_longe",
                    "x": 0.5,
                    "y": round(centro_y + altura_rosto / 2, 4),
                    "altura": altura_rosto,
                    "entrada": "surge",
                    "anim": "respira",
                    "z": 1,
                    "chao": False,
                    "sobre_escuro": True,
                })
                nova["camadas"].append(face)
                alvo = None
                for entrada in sfx:
                    if (entrada.get("gatilho") or entrada["som"]) == "whistle":
                        alvo = entrada["na_palavra"]
                        break
                if alvo:
                    nova["efeitos"].append({"tipo": "pulsa_olhos",
                                            "na_palavra": alvo,
                                            "alvo": rosto["id"]})
                else:
                    nova["efeitos"].append({"tipo": "pulsa_olhos", "em": 0.6,
                                            "alvo": rosto["id"]})
        rich_cenas.append(nova)
        anteriores = emitidos

    rich = {
        "titulo": minimo.get("titulo") or "T2 Animado",
        "perfil": minimo.get("perfil") or "en_folclore",
        "formato": "rico",
        "assets": [dict(asset) for asset in minimo["assets"]],
        "cenas": rich_cenas,
    }
    if minimo.get("musica_faixa"):
        rich["musica_faixa"] = minimo["musica_faixa"]
    return rich


def metricas_do_diretor(props: dict, roteiro: dict) -> dict:
    """Números que a conversão e a prova comparam com a v4."""
    from collections import Counter

    cenas_rico = {c["id"]: c for c in roteiro["cenas"]}
    monstros = {a["id"] for a in roteiro["assets"] if a.get("papel") == "monstro"}
    monstros_corpo = {m for m in monstros if not m.endswith("_rosto")}
    ordem = [c["id"] for c in roteiro["cenas"]]
    idx_rev = next((i for i, cid in enumerate(ordem)
                    if cenas_rico[cid].get("momento") == "revelacao"), len(ordem))
    antes = 0
    for pos in range(idx_rev):
        for camada in props["cenas"][pos]["camadas"]:
            if camada["id"] in monstros_corpo and not camada.get("silhueta"):
                antes += 1
                break
    stats = estatisticas_planos(props)
    return {
        "planos": stats["total"],
        "media_plano_s": stats["media"],
        "monstro_antes_da_revelacao": antes,
        "cruzamentos": sum(len(avisos_cruzamento(c)) for c in props["cenas"]),
        "sfx": sum(len(c.get("sfx") or []) for c in roteiro["cenas"]),
        "transicoes": dict(Counter(c["transicao"] for c in props["cenas"])),
    }


# --------------------------------------------------------------------------
# áudio / narração
# --------------------------------------------------------------------------
def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]


def _status_http(erro: Exception) -> int | None:
    """Status HTTP de um `requests.HTTPError` (ou None se não for HTTP)."""
    resposta = getattr(erro, "response", None)
    status = getattr(resposta, "status_code", None)
    return status if isinstance(status, int) else None


def _sintetizar_gemini(fala: str, destino: Path, estilo: str | None,
                       voz: str | None, *,
                       orcamento: list[float] | None = None) -> None:
    """Chama o Gemini com retry nos 429/500/503; outros erros sobem na hora.

    `tts_gemini.sintetizar` faz uma tentativa só de propósito: o retry mora
    aqui. O log da espera não repete a chave nem o corpo do pedido.
    `orcamento` (lista de 1 posição) é o tempo de espera do episódio: sem saldo
    para a próxima espera, o erro sobe e o chamador cai para o Edge."""
    from dramamuse import tts_gemini

    ultimo: Exception | None = None
    status: int | None = None
    for tentativa, espera in enumerate((0, *ESPERAS_GEMINI_S)):
        if espera:
            if orcamento is not None:
                if espera > orcamento[0]:
                    break
                orcamento[0] -= espera
            print(f"tts gemini: HTTP {status} na fala; aguardando {espera} s "
                  f"antes da tentativa {tentativa + 1}", flush=True)
            time.sleep(espera)
        try:
            tts_gemini.sintetizar(fala, str(destino), estilo=estilo, voz=voz)
            return
        except Exception as erro:  # noqa: BLE001 - só os status transitórios repetem
            status = _status_http(erro)
            ultimo = erro
            if status not in STATUS_GEMINI_TRANSITORIOS:
                raise
    assert ultimo is not None
    raise ultimo


def _voz_gemini(voz_cfg: dict) -> str:
    from dramamuse import tts_gemini

    return str((voz_cfg.get("gemini") or {}).get("voz") or tts_gemini.voz_ativa())


def _ritmo_edge(voz_cfg: dict) -> int:
    ritmo = voz_cfg.get("ritmo")
    return int(ritmo) if _numero(ritmo) else RITMO_PILOTO


def _assinatura_da_fala(fala: str, template: dict, voz_edge: str = "",
                        *, dry_run: bool = False) -> str:
    """Hash do insumo da fala: provedor, voz, estilo, modelo e texto.

    Trocar voz, estilo, modelo ou o texto muda a assinatura e, com ela, a chave
    do cache e o nome do `fala-NN`: a fala antiga deixa de ser reaproveitada."""
    voz_cfg = template.get("voz") or {}
    provedor = str(voz_cfg.get("provedor") or "edge")
    modelo = str(voz_cfg.get("modelo") or "")
    if provedor == "gemini":
        from dramamuse import tts_gemini

        voz = _voz_gemini(voz_cfg)
        modelo = tts_gemini.modelo_ativo()
    else:
        voz = voz_edge or str(voz_cfg.get("voz") or "")
    insumos = {
        "provedor": provedor,
        "voz": voz,
        "estilo": str(voz_cfg.get("estilo") or ""),
        "modelo": modelo,
        "texto": fala,
        "dry_run": dry_run,
    }
    if provedor != "gemini" and not dry_run:
        insumos.update(boundary="WordBoundary", ritmo=_ritmo_edge(voz_cfg),
                       ritmo_alvo_ppm=voz_cfg.get("ritmo_alvo_ppm"),
                       calibracao=CALIBRACAO_RITMO)
    return _hash(json.dumps(insumos, ensure_ascii=False, sort_keys=True))


def _duracao(caminho: str | Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(caminho)],
        capture_output=True, text=True, check=True,
    )
    return round(float(proc.stdout.strip()), 3)


def _duracao_decodificada(caminho: str | Path) -> float:
    """Duração do áudio como ele é decodificado (sem a borda do encoder MP3).

    O `format=duration` do MP3 soma o padding de cada arquivo; a concatenação
    usa o áudio decodificado (gapless). Medir a fala assim faz a soma das
    falas bater com a narração, como o `atempo` e o alinhamento a enxergam."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(caminho), "-f", "null", "-",
         "-progress", "pipe:1"],
        capture_output=True, text=True, check=False,
    )
    ultimo = 0.0
    for linha in proc.stdout.splitlines():
        if linha.startswith("out_time_us="):
            try:
                ultimo = max(ultimo, float(linha.split("=", 1)[1]))
            except ValueError:
                continue
    if proc.returncode != 0 or ultimo <= 0:
        return _duracao(caminho)
    return round(ultimo / 1_000_000, 3)


def _silencio_mp3(destino: str | Path, dur: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"anullsrc=r={SR}:cl=mono:d={dur:.3f}",
         "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
        check=True,
    )


def _padronizar_fala(origem: str | Path, destino: str | Path | None = None) -> Path:
    """Converte a fala para o formato único da série (MP3 mono 44,1 kHz 128k).

    Vale para todos os provedores: Gemini entrega WAV 24 kHz e o Edge um MP3 de
    outra taxa. A conversão é sempre com reencode; o nome final do arquivo
    (`fala-NN-<hash>.mp3`) passa a ser um MP3 de verdade. `origem` pode ser o
    próprio `destino`: o ffmpeg escreve num temporário e só depois troca."""
    origem = Path(origem)
    destino = Path(destino) if destino is not None else origem
    temporario = destino.with_name(f".{destino.stem}.tmp{destino.suffix}")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(origem),
             "-ac", "1", "-ar", str(SR), "-c:a", "libmp3lame",
             "-b:a", BITRATE_FALA, str(temporario)],
            check=True, timeout=180,
        )
        os.replace(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)
    return destino


def _duracao_sem_borda(caminho: str | Path) -> float:
    """Duração do áudio sem o silêncio de borda (o que conta como fala)."""
    caminho = Path(caminho)
    temporario = caminho.with_name(f".{caminho.stem}.sem-borda.wav")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(caminho), "-af",
             "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
             "areverse,"
             "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
             "areverse",
             str(temporario)],
            check=True, timeout=180,
        )
        return _duracao(temporario)
    finally:
        temporario.unlink(missing_ok=True)


def _medir_ppm(fala: str, caminho: str | Path) -> float:
    """Palavras por minuto: palavras ÷ duração sem silêncio de borda."""
    palavras = len(fala.split())
    dur = _duracao_sem_borda(caminho)
    if dur <= 0:
        dur = _duracao(caminho)
    return palavras * 60.0 / dur if dur > 0 else 0.0


def _fator_atempo(ppm: float, meta, *, desacelerar: bool = False) -> float:
    """Fator de `atempo` necessário para chegar à meta, limitado ao teto/piso.

    Abaixo da meta acelera até o meio da faixa (preserva o tom via `atempo`).
    Acima da meta só desacelera quando `desacelerar` está ligado (voz Edge,
    depois da ressíntese); o Gemini segue sem mexer. Dentro da faixa devolve 1,0."""
    try:
        lo, hi = float(meta[0]), float(meta[1])
    except (TypeError, ValueError, IndexError):
        lo, hi = 145.0, 155.0
    if ppm <= 0:
        return 1.0
    if ppm < lo:
        alvo = (lo + hi) / 2
        return round(max(1.0, min(ATEMPO_MAX, alvo / ppm)), 4)
    if ppm > hi and desacelerar:
        alvo = (lo + hi) / 2
        return round(max(ATEMPO_MIN, min(1.0, alvo / ppm)), 4)
    return 1.0


def _rate_para_meta(ppm: float, rate: int, meta) -> int:
    """Rate mais lento do Edge que leva a fala medida ao meio da meta.

    O Edge escala a duração com a velocidade (1 + rate/100), então o ppm é
    proporcional a essa velocidade. Clampa em `RATE_MIN` e no próprio rate
    (só desacelera até o piso)."""
    try:
        lo, hi = float(meta[0]), float(meta[1])
    except (TypeError, ValueError, IndexError):
        lo, hi = 145.0, 155.0
    if ppm <= hi or ppm <= 0:
        return rate
    base = ppm / (1 + rate / 100.0)  # ppm estimado a rate 0
    if base <= 0:
        return rate
    alvo = (lo + hi) / 2
    novo = round((alvo / base - 1) * 100)
    return max(RATE_MIN, min(rate, novo))


def _aplicar_atempo(caminho: str | Path, fator: float) -> None:
    """Aplica `atempo` com reencode no formato padrão; tom preservado."""
    if abs(fator - 1.0) < 1e-9:
        return
    caminho = Path(caminho)
    temporario = caminho.with_name(f".{caminho.stem}.atempo{caminho.suffix}")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(caminho), "-filter:a",
             f"atempo={fator:.4f}", "-ac", "1", "-ar", str(SR),
             "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(temporario)],
            check=True, timeout=180,
        )
        os.replace(temporario, caminho)
    finally:
        temporario.unlink(missing_ok=True)


def _calibrar_ritmo(fala: str, caminho: str | Path, template: dict, *,
                    desacelerar: bool = False) -> float:
    """Ajusta a fala à meta de palavras/min; devolve o atempo usado.

    Abaixo da meta acelera (como sempre); acima só desacelera quando
    `desacelerar` está ligado (fala Edge já ressintetizada mais devagar).
    A medição usa a duração sem silêncio de borda. O `atempo` roda antes do
    alinhamento (Whisper) para as marcas baterem com o áudio final."""
    meta = (template.get("voz") or {}).get("ritmo_alvo_ppm") or [145, 155]
    try:
        lo, hi = float(meta[0]), float(meta[1])
    except (TypeError, ValueError, IndexError):
        lo, hi = 145.0, 155.0
    antes = _medir_ppm(fala, caminho)
    if antes <= 0:
        return 1.0
    atempo = _fator_atempo(antes, (lo, hi), desacelerar=desacelerar)
    if abs(atempo - 1.0) > 1e-9:
        _aplicar_atempo(caminho, atempo)
        depois = _medir_ppm(fala, caminho)
        sentido = "acelera" if atempo > 1.0 else "desacelera"
        print(f"ritmo: {antes:.0f} palavras/min antes; atempo {atempo:.3f} "
              f"({sentido}); {depois:.0f} depois (meta {lo:.0f}-{hi:.0f})",
              flush=True)
    elif antes > hi and desacelerar:
        print(f"ritmo: {antes:.0f} palavras/min acima da meta "
              f"{lo:.0f}-{hi:.0f}; no piso do atempo {ATEMPO_MIN:.2f}", flush=True)
    elif antes > hi:
        print(f"ritmo: {antes:.0f} palavras/min acima da meta "
              f"{lo:.0f}-{hi:.0f}; não desacelera", flush=True)
    else:
        print(f"ritmo: {antes:.0f} palavras/min dentro da meta "
              f"{lo:.0f}-{hi:.0f}", flush=True)
    return atempo


def distribuir_palavras(fala: str, dur_s: float) -> list[dict]:
    """Divide a duração entre as palavras, proporcional ao tamanho (dry-run)."""
    palavras = fala.split()
    if not palavras:
        return []
    pesos = [max(1, len(p)) for p in palavras]
    total = sum(pesos)
    dur_ms = max(1, int(dur_s * 1000))
    marcas, t = [], 0
    for i, (palavra, peso) in enumerate(zip(palavras, pesos, strict=True)):
        fim = dur_ms if i == len(palavras) - 1 else t + dur_ms * peso // total
        marcas.append({"word": palavra, "start_ms": t, "end_ms": max(t + 1, fim)})
        t = fim
    return marcas


def _sintetizar_cena(fala: str, destino: Path, voz: str,
                     template: dict | None = None, *,
                     orcamento: list[float] | None = None) -> tuple[list[dict], float, float]:
    """Uma fala na voz do template (Edge com ritmo ou Gemini + alinhamento).

    Todo provedor entrega a fala no formato padrão (MP3 mono 44,1 kHz 128k) e
    passa pela calibração de ritmo antes do alinhamento. Devolve as marcas, a
    duração final e o atempo usado (1,0 quando não acelerou).

    No Edge, `tts.sintetizar` não expõe o ritmo, então chamamos
    `_sintetizar_um` direto com o ritmo da config (mais lento que o padrão)."""
    template = template if template is not None else template_atual()
    voz_cfg = template.get("voz") or {}
    if voz_cfg.get("provedor") == "gemini":
        from dramamuse import alinhamento

        gemini = voz_cfg.get("gemini") or {}
        bruto = destino.with_name(f"{destino.stem}.bruto.wav")
        try:
            _sintetizar_gemini(
                fala, bruto,
                estilo=voz_cfg.get("estilo") or None,
                voz=gemini.get("voz") or None,
                orcamento=orcamento,
            )
            _padronizar_fala(bruto, destino)
        finally:
            bruto.unlink(missing_ok=True)
        atempo = _calibrar_ritmo(fala, destino, template)
        dur = _duracao(destino)
        palavras = alinhamento.alinhar_palavras(fala, destino)
        if not palavras:
            palavras = distribuir_palavras(fala, dur)
        return palavras, float(dur), atempo

    from dramamuse import tts

    rate = _ritmo_edge(voz_cfg)
    sentencas, _ = tts._sintetizar_um(  # noqa: SLF001 - helper sem wrapper com ritmo
        fala, str(destino), voz, False, rate, boundary="WordBoundary",
    )
    _padronizar_fala(destino)
    # O rate do template (ex.: -15) sozinho não garante a meta: nestas falas de
    # 30-44 palavras o Edge saiu a 165-195 ppm. Se passou da meta, ressintetiza
    # UMA vez no rate mais lento calculado pela medida. Tom preservado (edge-tts).
    meta = voz_cfg.get("ritmo_alvo_ppm") or [145, 155]
    antes = _medir_ppm(fala, destino)
    novo_rate = _rate_para_meta(antes, rate, meta)
    if novo_rate < rate:
        print(f"ritmo: {antes:.0f} palavras/min acima da meta; "
              f"ressintetizando no Edge a {novo_rate:+d}% (era {rate:+d}%)",
              flush=True)
        sentencas, _ = tts._sintetizar_um(  # noqa: SLF001
            fala, str(destino), voz, False, novo_rate, boundary="WordBoundary",
        )
        _padronizar_fala(destino)
    atempo = _calibrar_ritmo(fala, destino, template, desacelerar=True)
    dur = _duracao(destino)
    palavras = [p for sentenca in sentencas for p in sentenca["palavras"]]
    if atempo != 1.0:
        palavras = [
            {**p, "start_ms": round(p["start_ms"] / atempo),
             "end_ms": round(p["end_ms"] / atempo)}
            for p in palavras
        ]
    return palavras, float(dur), atempo


def _voz_do_roteiro(roteiro: dict, template: dict | None = None) -> str:
    template = template if template is not None else template_atual()
    voz = (template.get("voz") or {}).get("voz")
    if isinstance(voz, str) and voz.strip():
        return voz
    from dramamuse import contrato, tts

    try:
        perfil = contrato.perfil(roteiro.get("perfil") or "en_folclore")
    except (KeyError, ValueError):
        perfil = contrato.perfil("en_folclore")
    return tts.voz_padrao(perfil)


def _carregar_cache(caminho: Path) -> dict:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _concatenar_narracao(lista: Path, destino: Path) -> None:
    """Concatena as falas já no formato padrão, com reencode explícito.

    Nunca usa `-c copy`: as falas vêm de provedores e taxas diferentes, e o
    `-c copy` entre formatos diferentes cortaria a narração na 1ª fala."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-xerror", "-f", "concat", "-safe", "0",
         "-i", str(lista), "-ac", "1", "-ar", str(SR),
         "-c:a", "libmp3lame", "-b:a", BITRATE_FALA, str(destino)],
        check=True, timeout=180,
    )


class _FalhaSintese(RuntimeError):
    """Erro do provedor de voz numa cena; dispara o fallback para o Edge."""

    def __init__(self, erro: Exception):
        super().__init__(str(erro))
        self.erro = erro


def _template_para_provedor(template: dict, provedor: str) -> dict:
    """Cópia do template com a voz do provedor efetivo (gemini ou edge).

    A troca vale só para a narração deste episódio: o template em disco e a voz
    padrão continuam os mesmos. Provedor fora de gemini/edge (dry-run) devolve
    o template intacto."""
    if provedor not in ("gemini", "edge"):
        return template
    atual = str((template.get("voz") or {}).get("provedor") or "edge")
    if atual == provedor:
        return template
    novo = json.loads(json.dumps(template))
    novo.setdefault("voz", {})["provedor"] = provedor
    return novo


def preparar_narracao(roteiro: dict, saida: Path, dry_run: bool,
                      template: dict | None = None) -> dict:
    template = template if template is not None else template_atual()
    pasta = saida / "audio"
    pasta.mkdir(parents=True, exist_ok=True)
    cache_path = pasta / ("tempos-dry.json" if dry_run else "tempos.json")
    cache = _carregar_cache(cache_path)
    voz = "" if dry_run else _voz_do_roteiro(roteiro, template)
    voz_cfg = template.get("voz") or {}
    provedor = str(voz_cfg.get("provedor") or "edge")
    pausa_entre_falas = 0.0
    if provedor == "gemini":
        valor = (voz_cfg.get("gemini") or {}).get(
            "pausa_entre_falas_s", PAUSA_ENTRE_FALAS_GEMINI_S)
        if _numero(valor) and valor >= 0:
            pausa_entre_falas = float(valor)
    # Orçamento de espera do Gemini no episódio inteiro; sem saldo, cai no Edge.
    orcamento_espera = [float(ESPERA_GEMINI_MAX_S)]

    def _rodar(provedor_efetivo: str,
               novos: list[Path] | None = None) -> dict:
        """Sintetiza todas as cenas na voz de um provedor só.

        Chamado de novo em `edge` quando o Gemini falha: as falas do provedor
        anterior não entram no cache nem na narração. `novos` (opcional) recebe
        os arquivos criados nesta rodada para o chamador descartá-los."""
        template_uso = _template_para_provedor(template, provedor_efetivo)
        pausa = pausa_entre_falas if provedor_efetivo == "gemini" else 0.0
        ja_sintetizou_gemini = False
        durs: list[float] = []
        durs_validacao: list[float] = []
        marcas_por_cena: list[list[dict]] = []
        arquivos: list[Path] = []
        novos = novos if novos is not None else []
        novo_cache: dict = {}
        for i, cena in enumerate(roteiro["cenas"], 1):
            cid = cena["id"]
            fala = cena["fala"]
            assinatura = _assinatura_da_fala(fala, template_uso, voz, dry_run=dry_run)
            destino = pasta / f"fala-{i:02d}-{assinatura}.mp3"
            entrada = (cache.get(assinatura)
                       if isinstance(cache.get(assinatura), dict) else None)

            if destino.is_file() and entrada and entrada.get("palavras"):
                palavras = [dict(p) for p in entrada["palavras"]]
                atempo = float(entrada.get("atempo") or 1.0)
                print(f"áudio {cid}: reaproveitado ({destino.name})", flush=True)
            elif destino.is_file():
                # Áudio já existe mas o cache de tempos sumiu: reaproveita o arquivo
                # e estima as marcas pela duração medida (sem rede).
                dur = _duracao(destino)
                palavras = distribuir_palavras(fala, dur)
                atempo = 1.0
                print(f"áudio {cid}: reaproveitado sem tempos; marcas estimadas", flush=True)
            else:
                if dry_run:
                    dur_estimada = max(1.0, len(fala.split()) * 60.0 / PALAVRAS_POR_MINUTO_DRY)
                    _silencio_mp3(destino, dur_estimada)
                    palavras = distribuir_palavras(fala, dur_estimada)
                    atempo = 1.0
                else:
                    if provedor_efetivo == "gemini" and ja_sintetizou_gemini and pausa > 0:
                        time.sleep(pausa)
                    # Só o áudio calibrado e alinhado pode ser reutilizado.
                    with tempfile.TemporaryDirectory(dir=pasta, prefix=".sintese-") as temp:
                        parcial = Path(temp) / destino.name
                        try:
                            palavras, _, atempo = _sintetizar_cena(
                                fala, parcial, voz, template_uso,
                                orcamento=orcamento_espera)
                        except Exception as erro:  # noqa: BLE001 - só a síntese dispara o fallback
                            raise _FalhaSintese(erro) from erro
                        parcial.replace(destino)
                    if provedor_efetivo == "gemini":
                        ja_sintetizou_gemini = True
                    novos.append(destino)
                print(f"áudio {cid}: sintetizado", flush=True)

            dur = _duracao(destino)
            # Marcas presas dentro do arquivo, nunca sobrepostas.
            anterior = 0
            normalizadas = []
            for marca in palavras:
                ini = max(0, min(int(marca["start_ms"]), int(dur * 1000) - 1))
                fim = min(max(int(marca["end_ms"]), ini + 1), int(dur * 1000))
                ini = max(ini, anterior)
                if ini >= int(dur * 1000):
                    ini = max(0, int(dur * 1000) - 1)
                fim = max(fim, ini + 1)
                normalizadas.append({"word": marca["word"], "start_ms": ini, "end_ms": fim})
                anterior = fim
            durs.append(dur)
            durs_validacao.append(_duracao_decodificada(destino))
            arquivos.append(destino)
            marcas_por_cena.append(normalizadas)
            novo_cache[assinatura] = {
                "fala_sha": assinatura,
                "dur": dur,
                "atempo": atempo,
                "palavras": normalizadas,
            }
        return {
            "durs": durs, "durs_validacao": durs_validacao,
            "marcas_por_cena": marcas_por_cena, "arquivos": arquivos,
            "novo_cache": novo_cache,
        }

    fallback_tts: str | None = None
    def fallback_em_cache() -> bool:
        meta = cache.get("_meta")
        if not isinstance(meta, dict) or not meta.get("fallback_tts") or meta.get("provedor_tts") != "edge":
            return False
        edge = _template_para_provedor(template, "edge")
        for i, cena in enumerate(roteiro["cenas"], 1):
            chave = _assinatura_da_fala(cena["fala"], edge, voz, dry_run=False)
            item = cache.get(chave)
            if (not isinstance(item, dict) or not item.get("palavras")
                    or not (pasta / f"fala-{i:02d}-{chave}.mp3").is_file()):
                return False
        return True

    if dry_run:
        provedor_efetivo = "dry"
        estado = _rodar("dry")
    elif provedor == "gemini" and fallback_em_cache():
        provedor_efetivo = "edge"
        fallback_tts = cache["_meta"]["fallback_tts"]
        estado = _rodar("edge")
    elif provedor == "gemini":
        novos_gemini: list[Path] = []
        try:
            estado = _rodar("gemini", novos_gemini)
            provedor_efetivo = "gemini"
        except _FalhaSintese as falha:
            from dramamuse import tts as _tts

            erro = falha.erro
            status = _status_http(erro)
            fallback_tts = f"gemini {status}" if status else type(erro).__name__
            print(f"Aviso: Gemini TTS falhou ({type(erro).__name__}: "
                  f"{_tts.redigir(str(erro))[:120]}); "
                  "episodio inteiro no fallback edge", flush=True)
            try:
                estado = _rodar("edge")
            except _FalhaSintese as falha_edge:
                raise falha_edge.erro from None
            # Preserva as falas completas do Gemini se o Edge também falhar.
            for arquivo in novos_gemini:
                arquivo.unlink(missing_ok=True)
            print(f"narração: {len(novos_gemini)} fala(s) Gemini descartada(s); "
                  f"todas refeitas no Edge ({voz})", flush=True)
            provedor_efetivo = "edge"
    else:
        provedor_efetivo = provedor
        try:
            estado = _rodar(provedor_efetivo)
        except _FalhaSintese as falha:
            raise falha.erro from None

    durs = estado["durs"]
    durs_validacao = estado["durs_validacao"]
    marcas_por_cena = estado["marcas_por_cena"]
    arquivos = estado["arquivos"]
    novo_cache = estado["novo_cache"]

    silencio = pasta / "silencio-0.35.mp3"
    if not silencio.is_file():
        _silencio_mp3(silencio, PAUSA_CENAS_S)

    lista = pasta / ".concat.txt"
    linhas: list[str] = []
    for i, arquivo in enumerate(arquivos):
        linhas.append(str(arquivo.resolve()))
        if i < len(arquivos) - 1:
            linhas.append(str(silencio.resolve()))
    lista.write_text("".join(linha_concat(p) for p in linhas), encoding="utf-8")

    final = pasta / "narracao.mp3"
    _concatenar_narracao(lista, final)
    total = _duracao(final)

    calculado = sum(durs) + PAUSA_CENAS_S * max(0, len(durs) - 1)
    # A soma das falas é medida no áudio decodificado (gapless), como a concat.
    calculado_val = sum(durs_validacao) + PAUSA_CENAS_S * max(0, len(durs_validacao) - 1)
    decodificado = _duracao_decodificada(final)
    if abs(decodificado - calculado_val) > TOLERANCIA_NARRACAO_S:
        raise RuntimeError(
            f"narração com {decodificado:.2f}s não bate com a soma das falas e pausas "
            f"({calculado_val:.2f}s, tolerância {TOLERANCIA_NARRACAO_S:.1f}s): "
            "a concatenação perdeu fala")
    # As marcas no cache continuam nas falas originais. Só a faixa concatenada
    # é ajustada, antes de calcular as marcas absolutas, efeitos e movimentos.
    alvo = template.get("janela_narracao_s")
    if alvo and not dry_run and not alvo[0] <= total <= alvo[1]:
        fator = total / min(max(total, alvo[0] + 0.25), alvo[1] - 0.25)
        if not ATEMPO_MIN <= fator <= ATEMPO_MAX:
            raise ValueError(f"narração de {total:.2f}s exige ajuste de ritmo excessivo")
        _aplicar_atempo(final, fator)
        total = _duracao(final)
        if not alvo[0] <= total <= alvo[1]:
            raise ValueError(f"narração ajustada de {total:.2f}s fora da janela {alvo}")
    escala = total / calculado if calculado > 0 else 1.0
    bounds = [0.0]
    for i, dur in enumerate(durs):
        passo = dur + (PAUSA_CENAS_S if i < len(durs) - 1 else 0.0)
        bounds.append(bounds[-1] + passo * escala)
    bounds[-1] = total  # a medida real manda; cobre 0..duracao_s

    cenas: list[dict] = []
    palavras_absolutas: list[dict] = []
    for i, (cena, marcas) in enumerate(zip(roteiro["cenas"], marcas_por_cena, strict=True)):
        ini = bounds[i]
        palavras_cena = [
            {"t": m["word"],
             "ini": round(ini + m["start_ms"] / 1000.0 * escala, 3),
             "fim": round(ini + m["end_ms"] / 1000.0 * escala, 3)}
            for m in marcas
        ]
        cenas.append({"id": cena["id"], "ini": ini, "fim": bounds[i + 1],
                      "palavras": palavras_cena})
        palavras_absolutas.extend(palavras_cena)

    # Telemetria: provedor efetivo e ritmo final (ppm) auditáveis no mesmo
    # arquivo dos tempos. A chave `_meta` não é assinatura de fala.
    ppm = round(len(palavras_absolutas) * 60.0 / total, 1) if total > 0 else 0.0
    voz_efetiva = None if dry_run else voz
    if provedor_efetivo == "gemini":
        voz_efetiva = _voz_gemini(voz_cfg)
    novo_cache["_meta"] = {
        "provedor_tts": provedor_efetivo,
        "voz": voz_efetiva,
        "fallback_tts": fallback_tts,
        "ppm": ppm,
    }
    cache_path.write_text(
        json.dumps(novo_cache, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return {
        "audio": final,
        "duracao_s": total,
        "palavras": palavras_absolutas,
        "cenas": cenas,
        "provedor_tts": provedor_efetivo,
        "voz_tts": voz_efetiva,
        "fallback_tts": fallback_tts,
        "ppm": ppm,
    }


# --------------------------------------------------------------------------
# mix: música + ambientes + sfx
# --------------------------------------------------------------------------
def _rodar(cmd: list[str], o_que: str, timeout: int = 600) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{o_que} falhou:\n{(proc.stderr or '')[-1500:]}")


def _silencio_wav(destino: str | Path, dur: float) -> None:
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"anullsrc=r={SR}:cl=mono:d={dur:.3f}", "-c:a", "pcm_s16le", str(destino)],
        f"silêncio {Path(destino).name}",
    )


def _concatenar_wav(partes: list[Path], destino: Path) -> None:
    lista = destino.with_suffix(".concat.txt")
    lista.write_text("".join(linha_concat(p) for p in partes), encoding="utf-8")
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(lista), "-c:a", "pcm_s16le", str(destino)],
        f"concat {destino.name}",
    )
    lista.unlink(missing_ok=True)


def _preparar_sfx(origem: Path, destino: Path, max_s: float, nome: str) -> None:
    """Silêncio inicial fora, corte no máximo, fade-out e loudness da config."""
    norm = (template_atual().get("sfx") or {}).get("normalizacao") or {}
    lufs = float(norm.get("lufs", -16))
    tp = float(norm.get("tp", -1.5))
    lra = float(norm.get("lra", 11))
    silencio_db = float(norm.get("silencio_db", -40))
    fade = float(norm.get("fade_out_s", 0.15))
    temporario = destino.with_name(f"_{nome}.tmp.wav")
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-i", str(origem), "-af",
         f"silenceremove=start_periods=1:start_threshold={silencio_db:g}dB,"
         f"loudnorm=I={lufs:g}:TP={tp:g}:LRA={lra:g},aresample={SR}",
         "-c:a", "pcm_s16le", str(temporario)],
        f"sfx real {nome} (normalização)",
    )
    dur = _duracao(temporario)
    usado = min(dur, max_s)
    if usado > fade + 0.01:
        filtro = (f"atrim=0:{usado:.3f},"
                  f"afade=t=out:st={max(0.0, usado - fade):.3f}:d={fade:.3f}")
    else:
        filtro = f"atrim=0:{max(0.01, usado):.3f}"
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-i", str(temporario), "-af", filtro,
         "-c:a", "pcm_s16le", str(destino)],
        f"sfx real {nome} (corte)",
    )
    temporario.unlink(missing_ok=True)


def _fontes_legado_do_diretorio(sfx_dir: str | Path | None) -> dict[str, dict]:
    """Crédito conferido pelo adaptador (`<sfx_dir>.fontes.json`), se existir.

    O adaptador grava ao lado da pasta licenciada o mapa arquivo → página/
    autor/licença; o piloto usa esses campos em `fontes_audio.txt`. Pasta
    usada direto na CLI não tem o mapa e cai na licença do template.
    """
    if not sfx_dir:
        return {}
    lado = Path(str(sfx_dir) + ".fontes.json")
    try:
        dados = json.loads(lado.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    arquivos = dados.get("arquivos") if isinstance(dados.get("arquivos"), dict) else dados
    saida: dict[str, dict] = {}
    for nome, info in arquivos.items():
        if not isinstance(nome, str) or not isinstance(info, dict):
            continue
        campos = {campo: str(info.get(campo) or "").strip()
                  for campo in ("pagina", "autor", "licenca")}
        if all(campos.values()):
            saida[nome] = campos
    return saida


def _fonte_de_arquivo(nome: str, meta: dict[str, dict]) -> dict:
    info = meta.get(nome) or {}
    fonte = {"nome": nome, "licenca": info.get("licenca") or LICENCA_PIXABAY}
    for campo in ("pagina", "autor"):
        if info.get(campo):
            fonte[campo] = info[campo]
    return fonte


def _resolver_arquivo_audio(sfx_dir: Path | None, nome_logico: str,
                            arquivo_cfg: str) -> Path | None:
    """Arquivo real do som lógico: nome do template ou alias `<som>.<ext>`.

    O acervo licenciado pode ser MP3 (nome do template) ou WAV processado com
    o nome lógico (`bark.wav` para `bark_4.mp3`); tenta os dois, sem inventar
    arquivo nenhum.
    """
    if sfx_dir is None:
        return None
    candidatos: list[Path] = [sfx_dir / arquivo_cfg]
    for ext in EXTENSOES_AUDIO:
        candidatos.append(sfx_dir / f"{nome_logico}{ext}")
    base = Path(arquivo_cfg).stem
    for ext in EXTENSOES_AUDIO:
        candidatos.append(sfx_dir / f"{base}{ext}")
    vistos: set[Path] = set()
    for caminho in candidatos:
        if caminho in vistos:
            continue
        vistos.add(caminho)
        if _existe(caminho):
            return caminho
    return None


def _preparar_sfx_reais(sfx_dir: Path | None, pasta: Path, *,
                        dry_run: bool = False,
                        ) -> tuple[dict[str, Path], list[dict]]:
    """Prepara os SFX reais licenciados; devolve também as fontes usadas.

    Em produção exige o crédito conferido pelo adaptador no sidecar irmão
    (`<sfx_dir>.fontes.json`); arquivo sem crédito é ignorado. O dry-run aceita
    a pasta legada para não quebrar a simulação offline.
    """
    banco: dict[str, Path] = {}
    fontes: list[dict] = []
    if not sfx_dir:
        return banco, fontes
    pasta.mkdir(parents=True, exist_ok=True)
    meta = _fontes_legado_do_diretorio(sfx_dir)
    nomes_fontes: set[str] = set()

    def _permitido(origem: Path) -> bool:
        return dry_run or origem.name in meta

    def _registrar(origem: Path) -> None:
        if origem.name in nomes_fontes:
            return
        nomes_fontes.add(origem.name)
        fontes.append(_fonte_de_arquivo(origem.name, meta))

    for som, (arquivo, max_s) in SFX_ARQUIVOS.items():
        origem = _resolver_arquivo_audio(sfx_dir, som, arquivo)
        if origem is None or not _permitido(origem):
            continue
        destino = pasta / f"{som}.wav"
        _preparar_sfx(origem, destino, max_s, som)
        banco[som] = destino
        _registrar(origem)
    if "whistle_far" not in banco:
        max_far = float(SFX_ARQUIVOS.get("whistle", ("", 3.5))[1])
        origem_far = _resolver_arquivo_audio(sfx_dir, "whistle_far",
                                             "whistle_far.wav")
        if origem_far is not None and _permitido(origem_far):
            destino = pasta / "whistle_far.wav"
            _preparar_sfx(origem_far, destino, max_far, "whistle_far")
            banco["whistle_far"] = destino
            _registrar(origem_far)
    if "whistle_far" not in banco and "whistle" in banco:
        destino = pasta / "whistle_far.wav"
        _rodar(
            ["ffmpeg", "-y", "-v", "error", "-i", str(banco["whistle"]), "-af",
             "lowpass=f=1800,aecho=0.8:0.7:120|260:0.4|0.25,volume=-14dB",
             "-c:a", "pcm_s16le", str(destino)],
            "sfx whistle_far",
        )
        banco["whistle_far"] = destino
    return banco, fontes


def _substituto_de_biblioteca(som: str, entrada: dict, biblioteca) -> dict | None:
    """Próximo SFX válido com as mesmas tags (arquivo em falta já é descartado)."""
    termos = [str(t) for t in entrada.get("tags") or [] if str(t).strip()]
    if not termos:
        return None
    try:
        achados = biblioteca.buscar("sfx", termos, template="animado")
    except Exception:  # noqa: BLE001 - catálogo ilegível: só o fallback
        return None
    for candidato in achados:
        if candidato.get("id") != som and candidato.get("tipo") == "sfx":
            return candidato
    return None


def _fallback_sintetico(entrada: dict, sinteticos: dict[str, Path]) -> Path | None:
    """Som sintético mais próximo pelas tags (`whip`→whip, `dog`→bark); senão thump."""
    tags = {str(t).strip().lower() for t in entrada.get("tags") or []}
    for nome in SFX_VALIDOS:
        if nome in tags and nome in sinteticos:
            return sinteticos[nome]
    return sinteticos.get("thump") or next(iter(sinteticos.values()), None)


def _credito_conferido(entrada: dict) -> bool:
    """Página, autor e licença preenchidos: o crédito foi conferido."""
    origem = entrada.get("origem") if isinstance(entrada, dict) else None
    if not isinstance(origem, dict):
        return False
    return all(isinstance(origem.get(campo), str) and origem[campo].strip()
               for campo in ("pagina", "autor", "licenca"))


def _preparar_sfx_biblioteca(roteiro: dict, pasta: Path,
                             biblioteca, *, dry_run: bool = False,
                             ) -> tuple[dict[str, Path], list[dict]]:
    """SFX pedidos pelas cenas que existem na biblioteca (normalizados como os reais).

    Se o arquivo do catálogo sumiu (ou o sha mudou) entre o roteiro e o mix, a
    cena não fica muda em produção se houver o próximo candidato real válido
    com crédito conferido; sem candidato, o som é omitido. Só o dry-run
    preserva o banco sintético legado para exercitar o fluxo offline.
    """  # noqa: D401
    banco: dict[str, Path] = {}
    fontes: list[dict] = []
    if biblioteca is None:
        return banco, fontes
    sinteticos: dict[str, Path] | None = None
    pedidos = {
        entrada.get("som")
        for cena in roteiro.get("cenas") or []
        for entrada in cena.get("sfx") or []
    }
    for som in sorted(pedido for pedido in pedidos if isinstance(pedido, str)):
        try:
            entrada = biblioteca.obter(som)
        except Exception:  # noqa: BLE001 - catálogo ilegível cai no fallback
            continue
        if not entrada or entrada.get("tipo") != "sfx":
            continue
        try:
            valido = biblioteca.arquivo_ok(entrada)
        except AttributeError:  # stub antigo: confere só a existência
            alvo = biblioteca.caminho(entrada)
            valido = bool(alvo and _existe(alvo))
        if not _credito_conferido(entrada):
            valido = False
        origem = biblioteca.caminho(entrada)
        if not valido or origem is None or not _existe(origem):
            substituto = _substituto_de_biblioteca(som, entrada, biblioteca)
            origem_sub = biblioteca.caminho(substituto) if substituto else None
            if (substituto is not None and origem_sub is not None
                    and _existe(origem_sub)
                    and _credito_conferido(substituto)):
                pasta.mkdir(parents=True, exist_ok=True)
                destino = pasta / f"{som}.wav"
                _preparar_sfx(origem_sub, destino,
                              float(substituto.get("duracao_s") or 6.0), som)
                banco[som] = destino
                fonte = _fonte_do_catalogo(substituto, Path(origem_sub).name)
                fonte["licenca"] = (
                    f"{fonte.get('licenca') or LICENCA_PIXABAY} — substituto de "
                    f"{som} (arquivo original ausente ou com sha diferente)")
                fontes.append(fonte)
                continue
            if not dry_run:
                continue
            if sinteticos is None:
                sinteticos = _gerar_sfx_banco(pasta.parent / "sfx_procedural")
            escolha = _fallback_sintetico(entrada, sinteticos)
            if escolha is not None:
                pasta.mkdir(parents=True, exist_ok=True)
                destino = pasta / f"{som}.wav"
                shutil.copy2(escolha, destino)
                banco[som] = destino
                fontes.append({
                    "nome": f"{som}.wav",
                    "licenca": "fallback sintetizado localmente (catálogo sem "
                               "arquivo válido)",
                })
            continue
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / f"{som}.wav"
        max_s = float(entrada.get("duracao_s") or 6.0)
        _preparar_sfx(origem, destino, max_s, som)
        banco[som] = destino
        fontes.append(_fonte_do_catalogo(entrada, Path(origem).name))
    return banco, fontes


def _gerar_sfx_banco(sfx_dir: Path) -> dict[str, Path]:
    """Banco próprio de SFX procedurais (só ffmpeg, sem rede nem custo)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)

    def destino(nome: str) -> Path:
        return sfx_dir / f"{nome}.wav"

    # whistle: 7 notas subindo (C D E F G A B), ~0,22 s cada, vibrato leve.
    notas = (523.25, 587.33, 659.25, 698.46, 783.99, 880.0, 987.77)
    comando = ["ffmpeg", "-y", "-v", "error"]
    for freq in notas:
        comando += ["-f", "lavfi", "-i", f"sine=frequency={freq:.2f}:duration=0.22"]
    entradas = "".join(f"[{i}:a]" for i in range(len(notas)))
    comando += [
        "-filter_complex",
        f"{entradas}concat=n={len(notas)}:v=0:a=1,vibrato=f=6:d=0.12,"
        "afade=t=in:st=0:d=0.03,afade=t=out:st=1.40:d=0.14,volume=0.55",
        "-c:a", "pcm_s16le", str(destino("whistle")),
    ]
    _rodar(comando, "sfx whistle")

    # whistle_far: o mesmo assobio, abafado, com eco e -16 dB.
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-i", str(destino("whistle")),
         "-af", "lowpass=f=1500,aecho=0.8:0.9:120|240:0.35|0.2,volume=-16dB",
         "-c:a", "pcm_s16le", str(destino("whistle_far"))],
        "sfx whistle_far",
    )

    # thump: grave seco (seno + ruído marrom curtíssimo).
    _rodar(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "sine=frequency=58:duration=0.5",
         "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.5:amplitude=0.6",
         "-filter_complex",
         "[0:a]afade=t=out:st=0.03:d=0.45,volume=1.0[a];"
         "[1:a]lowpass=f=200,afade=t=out:st=0.01:d=0.2,volume=0.6[b];"
         "[a][b]amix=inputs=2:normalize=0",
         "-c:a", "pcm_s16le", str(destino("thump"))],
        "sfx thump",
    )

    # bones: 5-7 cliques curtos de madeira oca, ritmo irregular.
    cliques: list[Path] = []
    for i in range(6):
        clique = sfx_dir / f"_osso-{i}.wav"
        _rodar(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
             "anoisesrc=color=white:duration=0.035:amplitude=0.8", "-af",
             f"bandpass=f={780 + i * 90}:w=700,afade=t=in:st=0:d=0.002,"
             "afade=t=out:st=0.006:d=0.028,volume=0.9",
             "-c:a", "pcm_s16le", str(clique)],
            "sfx clique de osso",
        )
        cliques.append(clique)
    partes: list[Path] = []
    for i, clique in enumerate(cliques):
        partes.append(clique)
        if i < len(cliques) - 1:
            pausa = sfx_dir / f"_osso-gap-{i}.wav"
            _silencio_wav(pausa, (0.16, 0.27, 0.12, 0.31, 0.19)[i])
            partes.append(pausa)
    _concatenar_wav(partes, destino("bones"))
    for arquivo in partes:
        arquivo.unlink(missing_ok=True)

    # bark: 2 latidos (ruído em passa-banda + seno descendo 600→300 Hz).
    unidade = sfx_dir / "_bark-unit.wav"
    _rodar(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         "aevalsrc='0.5*sin(2*PI*(600-2600*t)*t)*exp(-13*t)':s=44100:d=0.16",
         "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.16:amplitude=0.8",
         "-filter_complex",
         "[0:a]afade=t=in:st=0:d=0.005,afade=t=out:st=0.05:d=0.11,volume=0.5[a];"
         "[1:a]bandpass=f=1200:w=900,afade=t=in:st=0:d=0.005,"
         "afade=t=out:st=0.05:d=0.11,volume=0.9[b];"
         "[a][b]amix=inputs=2:normalize=0",
         "-c:a", "pcm_s16le", str(unidade)],
        "sfx latido (unidade)",
    )
    gap_latido = sfx_dir / "_bark-gap.wav"
    _silencio_wav(gap_latido, 0.18)
    _concatenar_wav([unidade, gap_latido, unidade], destino("bark"))
    unidade.unlink(missing_ok=True)
    gap_latido.unlink(missing_ok=True)

    # whip: estalo de 25 ms (ruído branco passa-alta + clique agudo).
    estalo = sfx_dir / "_whip-tail.wav"
    _rodar(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.025:amplitude=1",
         "-f", "lavfi", "-i", "sine=frequency=3200:duration=0.012",
         "-filter_complex",
         "[0:a]highpass=f=2000,afade=t=out:st=0.002:d=0.023,volume=0.9[a];"
         "[1:a]afade=t=out:st=0.002:d=0.01,volume=0.5[b];"
         "[a][b]amix=inputs=2:normalize=0",
         "-c:a", "pcm_s16le", str(estalo)],
        "sfx chicote",
    )
    _silencio_wav(sfx_dir / "_whip-gap.wav", 0.25)
    _concatenar_wav([estalo, sfx_dir / "_whip-gap.wav"], destino("whip"))
    estalo.unlink(missing_ok=True)
    (sfx_dir / "_whip-gap.wav").unlink(missing_ok=True)

    # heartbeat: duas batidas graves, repetidas 3x.
    primeira = sfx_dir / "_hb-1.wav"
    segunda = sfx_dir / "_hb-2.wav"
    _silencio_wav(sfx_dir / "_hb-12.wav", 0.12)
    _silencio_wav(sfx_dir / "_hb-56.wav", 0.22)
    for arquivo, freq, dur in ((primeira, 52, 0.18), (segunda, 45, 0.14)):
        _rodar(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
             f"sine=frequency={freq}:duration={dur}",
             "-af", f"afade=t=out:st=0.01:d={dur - 0.01:.2f},volume=0.9",
             "-c:a", "pcm_s16le", str(arquivo)],
            "sfx batida",
        )
    batida = sfx_dir / "_hb-unit.wav"
    _concatenar_wav([primeira, sfx_dir / "_hb-12.wav", segunda], batida)
    _concatenar_wav(
        [batida, sfx_dir / "_hb-56.wav", batida, sfx_dir / "_hb-56.wav", batida],
        destino("heartbeat"),
    )
    for arquivo in ("_hb-1.wav", "_hb-2.wav", "_hb-12.wav", "_hb-56.wav", "_hb-unit.wav"):
        (sfx_dir / arquivo).unlink(missing_ok=True)

    return {nome: destino(nome) for nome in SFX_VALIDOS}


def _gerar_ambiente(nome: str, dur: float, destino: Path,
                    sfx_dir: Path | None = None,
                    biblioteca=None, *, dry_run: bool = False) -> dict | None:
    """Ambiente real (Pixabay ou biblioteca) em loop.

    Em produção só entra ambiente real com crédito conferido; sem arquivo o
    ambiente é omitido (devolve None e não cria o WAV). O dry-run preserva o
    ruído procedural legado para exercitar o fluxo offline sem assets.
    """
    dur = max(0.6, dur)

    def _loop(fonte: Path, ganho: float) -> dict:
        fade_out = max(0.0, dur - 0.5)
        _rodar(
            ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1",
             "-i", str(fonte), "-af",
             f"atrim=0:{dur:.3f},asetpts=N/SR/TB,aresample={SR},"
             f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out:.3f}:d=0.5,"
             f"volume={ganho:.4f}",
             "-c:a", "pcm_s16le", str(destino)],
            f"ambiente {nome}",
        )
        return {"nome": fonte.name}

    arquivo = AMBIENTES_ARQUIVOS.get(nome)
    origem = _resolver_arquivo_audio(sfx_dir, nome, arquivo) if arquivo else None
    meta = _fontes_legado_do_diretorio(sfx_dir)
    if origem is not None and (dry_run or origem.name in meta):
        fonte = _loop(origem, GANHO_AMBIENTE_REAL)
        fonte.update({k: v for k, v in _fonte_de_arquivo(origem.name, meta).items()
                      if k != "nome"})
        return fonte
    if biblioteca is not None:
        try:
            entrada = biblioteca.obter(nome)
        except Exception:  # noqa: BLE001
            entrada = None
        if entrada and entrada.get("tipo") == "ambiente":
            caminho = biblioteca.caminho(entrada)
            try:
                valido = biblioteca.arquivo_ok(entrada)
            except AttributeError:
                valido = True
            except Exception:  # noqa: BLE001
                valido = False
            if (valido and _credito_conferido(entrada)
                    and caminho is not None and _existe(caminho)):
                _loop(caminho, GANHO_AMBIENTE_REAL)
                return _fonte_do_catalogo(entrada, Path(caminho).name)
    if not dry_run:
        return None
    if nome == "grilos":
        expr = (
            "0.10*sin(2*PI*4200*t)*pow(abs(sin(2*PI*6.5*t)),8)"
            "+0.07*sin(2*PI*3900*t)*pow(abs(sin(2*PI*5.3*t+1.1)),8)"
            "+0.04*sin(2*PI*4800*t)*pow(abs(sin(2*PI*8.1*t+2.3)),10)"
        )
        filtro = f"aevalsrc='{expr}':s={SR}:d={dur:.3f},highpass=f=2500"
    elif nome == "chuva":
        filtro = (
            f"anoisesrc=color=white:duration={dur:.3f}:amplitude=0.7,"
            "lowpass=f=5200,highpass=f=350,volume=0.45"
        )
    else:  # vento
        filtro = (
            f"anoisesrc=color=brown:duration={dur:.3f}:amplitude=0.9,"
            "lowpass=f=800,tremolo=f=0.18:d=0.65,volume=0.9"
        )
    fade_out = max(0.0, dur - 0.5)
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", filtro,
         "-af", f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out:.3f}:d=0.5,"
                f"volume={GANHO_AMBIENTE}",
         "-c:a", "pcm_s16le", str(destino)],
        f"ambiente {nome}",
    )
    return None


def _montar_ambientes(roteiro: dict, narracao: dict, pasta: Path, total: float,
                      sfx_dir: Path | None = None,
                      biblioteca=None, *, dry_run: bool = False,
                      ) -> tuple[Path, list[dict]]:
    por_id = {cena["id"]: cena for cena in roteiro["cenas"]}
    itens: list[tuple[Path, float]] = []
    fontes: list[dict] = []
    for tempo in narracao["cenas"]:
        nome = por_id[tempo["id"]].get("ambiente")
        if not nome:
            continue
        arquivo = pasta / f"amb-{tempo['id']}.wav"
        fonte = _gerar_ambiente(nome, tempo["fim"] - tempo["ini"], arquivo,
                                sfx_dir, biblioteca, dry_run=dry_run)
        if not arquivo.is_file():
            continue
        if fonte and fonte["nome"] not in {f["nome"] for f in fontes}:
            fontes.append(fonte)
        itens.append((arquivo, tempo["ini"]))

    saida = pasta / "ambientes.wav"
    if not itens:
        _silencio_wav(saida, total)
        return saida, fontes

    comando = ["ffmpeg", "-y", "-v", "error"]
    for arquivo, _ in itens:
        comando += ["-i", str(arquivo)]
    filtros = []
    for i, (_, ini) in enumerate(itens):
        ms = max(0, int(round(ini * 1000)))
        filtros.append(
            f"[{i}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
            f"adelay={ms}|{ms}[a{i}]"
        )
    entradas = "".join(f"[a{i}]" for i in range(len(itens)))
    filtros.append(
        f"{entradas}amix=inputs={len(itens)}:normalize=0,atrim=0:{total:.3f}[out]"
    )
    comando += ["-filter_complex", ";".join(filtros), "-map", "[out]",
                "-c:a", "pcm_s16le", str(saida)]
    _rodar(comando, "mix de ambientes")
    for arquivo, _ in itens:
        arquivo.unlink(missing_ok=True)
    return saida, fontes


def _posicoes_sfx(roteiro: dict, narracao: dict) -> list[tuple[str, float, float]]:
    """(som, tempo absoluto, volume_db) a partir da palavra marcada na cena."""
    por_id = {cena["id"]: cena for cena in roteiro["cenas"]}
    posicoes: list[tuple[str, float, float]] = []
    for tempo in narracao["cenas"]:
        cena = por_id[tempo["id"]]
        for entrada in cena.get("sfx") or []:
            if entrada.get("em") is not None:
                posicoes.append((entrada["som"],
                                 round(float(tempo["ini"]) + float(entrada["em"]), 3),
                                 float(entrada.get("volume_db", -4))))
                continue
            alvo = _normalizar_palavra(entrada["na_palavra"])
            achados = [p for p in tempo["palavras"] if _normalizar_palavra(p["t"]) == alvo]
            ocorrencia = int(entrada.get("ocorrencia") or 1)
            if len(achados) < ocorrencia:
                raise ValueError(
                    f"cena {cena['id']}: SFX {entrada['som']!r} aponta para "
                    f"{entrada['na_palavra']!r}, mas a palavra não existe na fala "
                    f"(ocorrência {ocorrencia})"
                )
            inicio = float(achados[ocorrencia - 1]["ini"])
            repeticoes = max(1, int(entrada.get("repetir") or 1))
            intervalo = float(entrada.get("intervalo_s") or 0.4)
            volume = float(entrada.get("volume_db", -4))
            for r in range(repeticoes):
                posicoes.append((entrada["som"], round(inicio + r * intervalo, 3), volume))
    return posicoes


def _montar_sfx(posicoes: list[tuple[str, float, float]], banco: dict[str, Path],
                total: float, pasta: Path) -> Path:
    saida = pasta / "sfx.wav"
    if not posicoes:
        _silencio_wav(saida, total)
        return saida
    comando = ["ffmpeg", "-y", "-v", "error"]
    for som, _, _ in posicoes:
        comando += ["-i", str(banco[som])]
    filtros = []
    for i, (_, inicio, volume) in enumerate(posicoes):
        ms = max(0, int(round(inicio * 1000)))
        filtros.append(
            f"[{i}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
            f"volume={volume}dB,adelay={ms}|{ms}[s{i}]"
        )
    entradas = "".join(f"[s{i}]" for i in range(len(posicoes)))
    filtros.append(
        f"{entradas}amix=inputs={len(posicoes)}:normalize=0,atrim=0:{total:.3f}[out]"
    )
    comando += ["-filter_complex", ";".join(filtros), "-map", "[out]",
                "-c:a", "pcm_s16le", str(saida)]
    _rodar(comando, "mix de sfx")
    return saida


def _escolher_musica(roteiro: dict, template: dict | None = None) -> str | None:
    from dramamuse import musica

    template = template if template is not None else template_atual()
    musica_cfg = template.get("musica") or {}
    pasta = os.environ.get("DRAMAMUSE_MUSICA", PASTA_MUSICA_PADRAO)
    forcada = roteiro.get("musica_faixa")
    if isinstance(forcada, str) and forcada.strip():
        caminho = Path(pasta) / forcada
        if _existe(caminho):
            return str(caminho)
        print(f"música: faixa {forcada!r} não encontrada em {pasta}", flush=True)
    padrao_nome = musica_cfg.get("faixa")
    if isinstance(padrao_nome, str) and padrao_nome.strip():
        padrao = Path(pasta) / padrao_nome
        if _existe(padrao):
            return str(padrao)
    faixa: str | None = None
    try:
        faixa = musica.escolher(
            pasta=pasta,
            slug=str(roteiro.get("titulo") or "piloto"),
            humor="terror_psicologico",
        )
    except Exception:  # noqa: BLE001 - pasta ausente ou sidecar inválido: cai no padrão
        faixa = None
    padrao = Path(pasta) / "dark-ambient-scp-unseen-presence.mp3"
    if not faixa or not _existe(faixa):
        faixa = str(padrao) if _existe(padrao) else None
    return faixa


def _credito_musica(faixa: str | None) -> str:
    from dramamuse import musica

    if not faixa:
        return "cama musical sintetizada localmente (sem faixa externa)"
    try:
        return musica.credito_para_uso(faixa) or ""
    except Exception:  # noqa: BLE001 - crédito incompleto não impede o piloto
        return musica.credito(faixa) or ""


def _musica_sintetizada(destino: Path, dur: float) -> None:
    expr = "0.15*sin(2*PI*55*t)+0.09*sin(2*PI*82.5*t)+0.05*sin(2*PI*110*t)"
    fade_out = max(0.0, dur - 3.0)
    _rodar(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"aevalsrc='{expr}':s={SR}:d={dur:.3f}", "-af",
         f"tremolo=f=0.12:d=0.4,afade=t=in:st=0:d=2,"
         f"afade=t=out:st={fade_out:.3f}:d=3",
         "-c:a", "pcm_s16le", str(destino)],
        "música sintetizada",
    )


def _expr_volume_cenas(cenas: list[dict], valores: list[float]) -> str:
    """Ganho por cena com transição de 0,6 s entre valores vizinhos."""
    expr = f"{valores[-1]:.4f}"
    for i in range(len(valores) - 1, 0, -1):
        ini = max(0.0, cenas[i]["ini"] - TRANSAO_MUSICA_S / 2)
        fim = ini + TRANSAO_MUSICA_S
        v0, v1 = valores[i - 1], valores[i]
        expr = (
            f"if(lt(t,{ini:.3f}),{v0:.4f},"
            f"if(lt(t,{fim:.3f}),{v0:.4f}+({v1:.4f}-{v0:.4f})*"
            f"(t-{ini:.3f})/{TRANSAO_MUSICA_S},{expr}))"
        )
    return expr


def _linha_fonte(pref: str, fonte) -> str:
    if isinstance(fonte, dict):
        nome = fonte.get("nome") or "?"
        licenca = fonte.get("licenca") or LICENCA_PIXABAY
        detalhes = [f"{rotulo}: {fonte[campo]}"
                    for rotulo, campo in (("autor", "autor"), ("página", "pagina"))
                    if str(fonte.get(campo) or "").strip()]
        extra = f" ({'; '.join(detalhes)})" if detalhes else ""
        return f"{pref}: {nome} — {licenca}{extra}"
    return f"{pref}: {fonte} — {LICENCA_PIXABAY}"


def _escrever_fontes_audio(saida: Path, fontes_sfx: list, fontes_amb: list,
                           faixa: str | None, credito: str,
                           *, dry_run: bool = False) -> None:
    linhas = ["# Fontes de áudio do piloto", ""]
    for fonte in fontes_sfx:
        linhas.append(_linha_fonte("SFX", fonte))
    for fonte in fontes_amb:
        linhas.append(_linha_fonte("AMBIENTE", fonte))
    if faixa:
        linhas.append(f"MÚSICA: {Path(faixa).name} — {credito or 'crédito indisponível'}")
    elif dry_run:
        linhas.append("MÚSICA: cama musical sintetizada localmente (sem faixa externa)")
    else:
        linhas.append("MÚSICA: nenhuma (sem faixa externa)")
    (saida / "fontes_audio.txt").write_text("\n".join(linhas) + "\n", encoding="utf-8")


def preparar_mix(roteiro: dict, narracao: dict, saida: Path,
                 sfx_dir: str | Path | None = None,
                 template: dict | None = None,
                 cauda_s: float = 0.0, *, dry_run: bool = False) -> dict:
    """Camada de som contínua: música com ducking, ambientes e SFX reais.

    Em produção (dry_run=False) só entram efeitos/ambientes reais com crédito
    conferido; o que faltar é omitido, sem banco sintético, ruído procedural
    nem assobio final universal. O dry-run preserva esses fallbacks offline.
    """
    template = template if template is not None else template_atual()
    duck = (template.get("musica") or {}).get("ducking") or {}
    pasta = saida / "audio"
    pasta.mkdir(parents=True, exist_ok=True)
    total = float(narracao["duracao_s"]) + max(0.0, float(cauda_s))
    fontes_sfx_dir = Path(sfx_dir) if sfx_dir else None

    banco, fontes_sfx = _preparar_sfx_reais(
        fontes_sfx_dir, pasta / "sfx", dry_run=dry_run)
    biblioteca = _biblioteca_ativa()
    banco_lib, fontes_lib = _preparar_sfx_biblioteca(
        roteiro, pasta / "sfx_biblioteca", biblioteca, dry_run=dry_run)
    for som, arquivo in banco_lib.items():
        if som not in banco:
            banco[som] = arquivo
    for fonte in fontes_lib:
        if fonte["nome"] not in {f["nome"] for f in fontes_sfx}:
            fontes_sfx.append(fonte)
    faltando = [nome for nome in SFX_VALIDOS if nome not in banco]
    if faltando and dry_run:
        print(f"sfx: sem arquivo real para {', '.join(faltando)}; "
              "caindo no banco procedural (dry-run)", flush=True)
        banco.update({nome: arquivo for nome, arquivo
                      in _gerar_sfx_banco(pasta / "sfx_procedural").items()
                      if nome not in banco})
    ambientes, fontes_amb = _montar_ambientes(
        roteiro, narracao, pasta, total, fontes_sfx_dir, biblioteca,
        dry_run=dry_run,
    )
    posicoes = _posicoes_sfx(roteiro, narracao)
    sem_banco = sorted({som for som, _, _ in posicoes if som not in banco})
    if sem_banco:
        print(f"sfx: {', '.join(sem_banco)} fora do banco; sem som na cena",
              flush=True)
        posicoes = [item for item in posicoes if item[0] in banco]
    sfx = _montar_sfx(posicoes, banco, total, pasta)

    faixa = _escolher_musica(roteiro, template)
    if faixa:
        musica: Path | None = Path(faixa)
        loop = True
    elif dry_run:
        musica = pasta / "musica_sintetizada.wav"
        _musica_sintetizada(musica, total)
        loop = False
    else:
        musica = None
        loop = False
    credito = (_credito_musica(faixa) if faixa else
               ("cama musical sintetizada localmente (sem faixa externa)"
                if dry_run else ""))
    (saida / "credito_musica.txt").write_text(credito + "\n", encoding="utf-8")
    _escrever_fontes_audio(saida, fontes_sfx, fontes_amb, faixa, credito,
                           dry_run=dry_run)

    por_id = {cena["id"]: cena for cena in roteiro["cenas"]}
    valores = [float(por_id[t["id"]].get("musica", 1.0)) for t in narracao["cenas"]]
    expr = _expr_volume_cenas(narracao["cenas"], valores)
    ganho = f"{GANHO_MUSICA}*({expr})"
    fade_out = max(0.0, total - FADE_MUSICA_OUT_S)

    destino = pasta / "mix.mp3"
    comando = ["ffmpeg", "-y", "-v", "error", "-i", str(narracao["audio"])]
    indice = 1
    indice_mus = None
    if musica is not None:
        indice_mus = indice
        indice += 1
        if loop:
            comando += ["-stream_loop", "-1", "-i", str(musica)]
        else:
            comando += ["-i", str(musica)]
    indice_amb = indice
    indice += 1
    comando += ["-i", str(ambientes)]
    indice_sfx = indice
    comando += ["-i", str(sfx)]

    cadeia_voz = (f"aformat=sample_rates={SR}:channel_layouts=stereo,"
                  f"apad,atrim=0:{total:.3f},asetpts=N/SR/TB")
    if indice_mus is not None:
        filtros = [
            f"[0:a]{cadeia_voz},asplit=2[voz][chave0]",
            f"[chave0]aformat=sample_rates={SR}:channel_layouts=mono[chave]",
        ]
    else:
        filtros = [f"[0:a]{cadeia_voz}[voz]"]
    if indice_mus is not None:
        filtros += [
            (f"[{indice_mus}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
             f"atrim=0:{total:.3f},asetpts=N/SR/TB,volume='{ganho}':eval=frame,"
             f"afade=t=in:st=0:d={FADE_MUSICA_IN_S},"
             f"afade=t=out:st={fade_out:.3f}:d={FADE_MUSICA_OUT_S}[mus0]"),
            ("[mus0][chave]sidechaincompress="
             f"threshold={float(duck.get('threshold', 0.03)):g}:"
             f"ratio={float(duck.get('ratio', 20)):g}:"
             f"attack={float(duck.get('attack', 20)):g}:"
             f"release={float(duck.get('release', 400)):g}[mus]"),
        ]
    filtros += [
        (f"[{indice_amb}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
         f"atrim=0:{total:.3f},asetpts=N/SR/TB[amb]"),
        (f"[{indice_sfx}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
         f"atrim=0:{total:.3f},asetpts=N/SR/TB[efx]"),
    ]
    if indice_mus is not None:
        filtros.append(
            ("[voz][mus][amb][efx]amix=inputs=4:duration=first:normalize=0,"
             "alimiter=limit=0.95[out]"))
    else:
        filtros.append(
            ("[voz][amb][efx]amix=inputs=3:duration=first:normalize=0,"
             "alimiter=limit=0.95[out]"))
    comando += [
        "-filter_complex", ";".join(filtros), "-map", "[out]",
        "-t", f"{total:.3f}", "-c:a", "libmp3lame", "-b:a", "192k", str(destino),
    ]
    _rodar(comando, "mix final")

    n_palavras = sum(len(tempo["palavras"]) for tempo in narracao["cenas"])
    dur_narracao = float(narracao["duracao_s"])
    wpm = n_palavras / dur_narracao * 60.0 if dur_narracao > 0 else 0.0
    nome_musica = (Path(faixa).name if faixa else
                   ("sintetizada" if dry_run else "nenhuma"))
    print(f"mix: {destino} ({_duracao(destino):.2f}s; música "
          f"{nome_musica}; {len(posicoes)} sfx)", flush=True)
    print(f"ritmo: {wpm:.1f} palavras/min ({n_palavras} palavras)", flush=True)
    return {
        "audio": destino,
        "duracao_s": _duracao(destino),
        "musica": faixa,
        "credito": credito,
        "sfx": len(posicoes),
        "palavras_por_minuto": round(wpm, 1),
    }


# --------------------------------------------------------------------------
# imagens
# --------------------------------------------------------------------------
def _prefixo_do_asset(asset: dict) -> str:
    """Prefixo de imagem por papel: o mascote define o traço dos recortes."""
    if asset["tipo"] == "fundo":
        return PREFIXO_FUNDO
    papel = asset.get("papel")
    if papel == "animal":
        return PREFIXO_RECORTE_ANIMAL
    if papel == "monstro":
        return PREFIXO_RECORTE_MONSTRO
    if papel == "objeto":
        return PREFIXO_RECORTE_OBJETO
    return PREFIXO_RECORTE


def _reforco_estilo(asset: dict) -> str:
    """Reforço do prompt quando o juiz reprova o estilo do recorte."""
    papel = asset.get("papel")
    if papel == "animal":
        return ("preserve natural animal anatomy and proportions, thick uniform "
                "black outline, cel shading, no shadows, no base, no ground")
    if papel == "monstro":
        return REFORCO_ESTILO_MONSTRO
    if papel == "objeto":
        return REFORCO_ESTILO_OBJETO
    return REFORCO_ESTILO


def prompt_do_asset(asset: dict, pose: str | None = None,
                    reforco: str = "") -> str:
    prefixo = _prefixo_do_asset(asset)
    sujeito = asset["sujeito"].strip()
    if pose:
        sufixo = (asset.get("poses") or {}).get(pose)
        if isinstance(sufixo, str) and sufixo.strip():
            # Mesmo sujeito base + o sufixo da pose.
            sujeito = f"{sujeito}, {sufixo.strip()}"
    if reforco:
        sujeito = f"{sujeito}, {reforco.strip()}"
    negativo = NEGATIVO
    if asset["tipo"] == "fundo":
        negativo = negativo.replace("fully clothed", "no humans, no human silhouettes")
    elif asset.get("papel") == "objeto":
        negativo = negativo.replace(
            "fully clothed",
            "no humans, no human silhouettes, not anthropomorphized, no face, "
            "no eyes, no arms, no legs")
        negativo = f"{negativo}, {NEGATIVO_RECORTE}"
    elif asset.get("papel") == "animal":
        negativo = negativo.replace("fully clothed", "no humans, no clothing")
        negativo = f"{negativo}, {NEGATIVO_RECORTE}"
    else:
        negativo = f"{negativo}, {NEGATIVO_RECORTE}"
    return f"{prefixo}, {sujeito}, {negativo}"


def _aspecto_do_asset(asset: dict) -> str:
    return "9:16" if asset["tipo"] == "fundo" else "1:1"


def _fonte(tamanho: int):
    try:
        return ImageFont.load_default(size=tamanho)
    except (TypeError, ValueError, OSError):
        return ImageFont.load_default()


_PALETA_DRY = ("#2b3a55", "#36524a", "#4a3b5a", "#553a35", "#2f4a5a", "#4f4a2f")


def _cor_do_id(asset_id: str) -> str:
    return _PALETA_DRY[int(hashlib.sha256(asset_id.encode()).hexdigest(), 16) % len(_PALETA_DRY)]


def _placeholder(asset: dict, destino: Path) -> None:
    """Imagem chapada com rótulo; só para exercitar o fluxo sem gasto/rede."""
    cor = _cor_do_id(asset["id"])
    if asset["tipo"] == "fundo":
        largura, altura = 540, 960
        img = Image.new("RGB", (largura, altura), cor)
        desenho = ImageDraw.Draw(img)
        desenho.rectangle([0, int(altura * 0.62), largura, altura], fill="#1c2a22")
        # Textura determinística no chão e na linha do horizonte: o respiro mede
        # o desvio-padrão da região e o placeholder precisa ter conteúdo.
        semente = int(hashlib.sha256(asset["id"].encode()).hexdigest()[:8], 16)
        for i in range(700):
            s = (semente + i * 2654435761 + 12345) % 4294967296
            gx = (s % 1000) / 1000 * largura
            gy = int(altura * (0.58 + (((s >> 10) % 1000) / 1000) * 0.42))
            tom = 16 + (s >> 20) % 150
            comprimento = 6 + (s >> 4) % 40
            desenho.line([gx, gy, gx + comprimento, gy - 4 - (s % 12)],
                         fill=(tom, min(255, tom + 18), tom), width=2 + (s % 4))
        for i in range(40):
            s = (semente + i * 40503 + 999) % 4294967296
            gx = (s % 1000) / 1000 * largura
            topo = int(altura * (0.52 + ((s >> 12) % 1000) / 1000 * 0.1))
            desenho.line([gx, topo, gx, int(altura * 0.7)],
                         fill=(25 + (s >> 8) % 100,) * 3, width=3 + (s % 5))
        for i in range(30):
            s = (semente + i * 97 + 3) % 4294967296
            x = (s % 1000) / 1000 * largura
            y = int(altura * (0.6 + ((s >> 10) % 1000) / 1000 * 0.35))
            desenho.rectangle([x, y, x + 8 + (s % 30), y + 5 + (s % 14)],
                              fill=(40 + (s >> 16) % 120,) * 3)
        desenho.ellipse([int(largura * 0.7), int(altura * 0.12),
                         int(largura * 0.7) + 70, int(altura * 0.12) + 70],
                        fill="#ffb347")
        desenho.line([0, int(altura * 0.7), largura, int(altura * 0.55)],
                     fill="#6b5a3a", width=6)
    else:
        # Recorte dry-run com proporção de gente/animal: o placeholder quadrado
        # escondia os problemas de composição e de enquadramento.
        papel = asset.get("papel")
        if papel == "animal":
            largura, altura = 640, 480
        elif papel in ("personagem", "monstro"):
            largura, altura = 512, 920
        else:
            largura, altura = 512, 512
        img = Image.new("RGB", (largura, altura), (255, 255, 255))
        desenho = ImageDraw.Draw(img)
        desenho.rounded_rectangle(
            [int(largura * 0.33), int(altura * 0.12), int(largura * 0.67), int(altura * 0.78)],
            radius=40, fill=cor, outline=(25, 25, 25), width=8,
        )
        desenho.ellipse([int(largura * 0.4), int(altura * 0.17), int(largura * 0.6), int(altura * 0.36)],
                        fill=(20, 20, 20))
        desenho.ellipse([int(largura * 0.445), int(altura * 0.225),
                         int(largura * 0.485), int(altura * 0.265)], fill=(255, 200, 60))
        desenho.ellipse([int(largura * 0.515), int(altura * 0.225),
                         int(largura * 0.555), int(altura * 0.265)], fill=(255, 200, 60))
    desenho = ImageDraw.Draw(img)
    fonte = _fonte(max(16, largura // 18))
    texto = f"{asset['id']}\n({asset['tipo']})"
    caixa = desenho.multiline_textbbox((0, 0), texto, font=fonte, align="center")
    x = (largura - (caixa[2] - caixa[0])) / 2
    y = altura - (caixa[3] - caixa[1]) - 24
    desenho.multiline_text((x, y), texto, font=fonte, fill="#111111", align="center")
    img.save(destino, "PNG")


def _gerar_imagem_real(asset: dict, destino: Path, raws: Path,
                       pose: str | None = None, *,
                       gerar_imagem: Callable[[str, Path, str], bool] | None = None,
                       reforco: str = "") -> None:
    from dramamuse import remotion_m4

    gerar = gerar_imagem if gerar_imagem is not None else remotion_m4._tentar_gerar_imagem
    raw = raws / f"{destino.stem}.png"
    if not gerar(prompt_do_asset(asset, pose, reforco), raw, _aspecto_do_asset(asset)):
        raise RuntimeError(f"provedor de imagem recusou o asset {asset['id']!r}")
    if asset["tipo"] == "fundo":
        with Image.open(raw) as imagem:
            imagem.convert("RGB").save(destino, "PNG")
    else:
        remotion_m4.recortar_sticker(raw, destino, borda_px=1)
    raw.unlink(missing_ok=True)


def nomes_das_imagens(asset: dict) -> list[tuple[str, str | None]]:
    """(nome do PNG, pose) de cada imagem do asset; poses geram 3 variantes."""
    poses = asset.get("poses") or {}
    if not poses:
        return [(asset["id"], None)]
    return [(f"{asset['id']}__{pose}", pose) for pose in POSES_ASSET if pose in poses]


def _arquivo_da_biblioteca(entrada: dict, pose: str | None) -> Path | None:
    """Arquivo da pose na biblioteca (`base` quando o asset não tem poses).

    Só aceita o caminho seguro de `biblioteca.caminho` e exige o sha256 do
    catálogo (`arquivo_ok`): arquivo ausente, fora da raiz ou alterado devolve
    None com aviso. O reuso só acontece com a entrada completa
    (`_biblioteca_valida`): pose faltando já barra o asset antes daqui.
    """
    from dramamuse import biblioteca
    try:
        relativo = (entrada.get("arquivos") or {}).get(pose or "base")
    except Exception:  # noqa: BLE001
        return None
    if not relativo:
        return None
    try:
        alvo = biblioteca.caminho(entrada, pose or "base")
        if alvo is None:
            raise ValueError(f"caminho fora da biblioteca: {relativo}")
        if not biblioteca.arquivo_ok(entrada, pose or "base"):
            raise ValueError(f"{relativo}: ausente ou sha256 diferente")
    except Exception as erro:  # noqa: BLE001 - gera normalmente com aviso
        print(f"aviso: biblioteca {entrada.get('id')}: {erro}; "
              "imagem gerada normalmente", file=sys.stderr, flush=True)
        return None
    return alvo


def _nota_do_juiz(resultado) -> float | None:
    valor = resultado.get("nota") if isinstance(resultado, dict) else resultado
    try:
        nota = float(valor)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(nota):
        return None
    return max(0.0, min(10.0, nota))


def _referencia_mascote(mascote_dir: str | Path | None) -> Path | None:
    pasta = Path(mascote_dir) if mascote_dir else Path(PASTA_MASCOTE_PADRAO)
    for nome in (MASCOTE_REFERENCIA, *MASCOTES_IMAGENS):
        alvo = pasta / f"{nome}.png"
        if _existe(alvo):
            return alvo
    return None


def _carregar_estado_juiz(caminho: Path | None) -> dict:
    """Estado do juiz de estilo gravado na pasta do episódio (retomada)."""
    vazio = {"chamadas": 0, "assets": {}, "regeneradas": 0}
    if caminho is None:
        return vazio
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vazio
    if not isinstance(dados, dict):
        return vazio
    chamadas = dados.get("chamadas")
    if isinstance(chamadas, bool) or not isinstance(chamadas, int) or chamadas < 0:
        chamadas = 0
    regeneradas = dados.get("regeneradas")
    if (isinstance(regeneradas, bool) or not isinstance(regeneradas, int)
            or regeneradas < 0):
        regeneradas = 0
    assets = dados.get("assets")
    return {"chamadas": chamadas,
            "assets": assets if isinstance(assets, dict) else {},
            "regeneradas": regeneradas}


def _salvar_estado_juiz(caminho: Path | None, estado: dict) -> None:
    """Grava o estado (gravação atômica; falha de disco não derruba o render)."""
    if caminho is None:
        return
    corpo = {"chamadas": int(estado.get("chamadas") or 0),
             "regeneradas": int(estado.get("regeneradas") or 0),
             "assets": estado.get("assets") or {}}
    temporario = caminho.with_name(caminho.name + ".tmp")
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario.write_text(
            json.dumps(corpo, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporario, caminho)
    except OSError:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass


_CAMPOS_DEFEITO = (
    "anatomia", "bracos", "sombra", "sem_sombra", "corresponde_ao_sujeito",
    "correspondencia", "corresponde", "estilo", "mesmo_traco", "cor_chapada",
)


def _defeito_concreto(resultado) -> bool:
    """Defeito objetivo apontado pelo juiz (vale mesmo com nota alta).

    Campos booleanos do contrato valem `True` quando a imagem está correta
    (anatomia, braços, sujeito, estilo e ausência de sombra/base/chão). Mocks
    antigos que devolvem só `nota` não têm campo nenhum e não disparam defeito.
    """
    if not isinstance(resultado, dict):
        return False
    for chave in _CAMPOS_DEFEITO:
        if chave in resultado and resultado[chave] is False:
            return True
    for chave in ("tem_sombra", "sombra_visivel", "base_ou_chao"):
        if resultado.get(chave) is True:
            return True
    return resultado.get("defeito") is True


def _chamar_juiz(juiz, imagem: Path, referencia: Path, sujeito: str | None):
    """Passa o sujeito só a juízes que aceitam o argumento (mocks de 2 args)."""
    if sujeito:
        try:
            parametros = inspect.signature(juiz).parameters.values()
            aceita = any(
                p.name == "sujeito" or p.kind is inspect.Parameter.VAR_KEYWORD
                for p in parametros)
        except (TypeError, ValueError):
            aceita = False
        if aceita:
            return juiz(imagem, referencia, sujeito=sujeito)
    return juiz(imagem, referencia)


def _consultar_juiz_estilo(juiz, imagem: Path, referencia: Path,
                           estado: dict, caminho_estado: Path | None = None,
                           sujeito: str | None = None):
    """Uma chamada do juiz, com o teto do episódio e a falha nunca derrubando."""
    if estado["indisponivel"]:
        return None
    if estado["chamadas"] >= TETO_QA_ESTILO:
        if not estado["teto_avisado"]:
            estado["avisos"].append(
                f"teto de {TETO_QA_ESTILO} chamadas do juiz de estilo atingido; "
                "recortes restantes sem checagem")
            estado["teto_avisado"] = True
        return None
    estado["chamadas"] += 1
    try:
        return _chamar_juiz(juiz, imagem, referencia, sujeito)
    except Exception as erro:  # noqa: BLE001 - juiz indisponível nunca derruba
        estado["indisponivel"] = True
        estado["avisos"].append(
            f"juiz de estilo indisponível ({type(erro).__name__}); "
            "recortes sem checagem de estilo")
        return None
    finally:
        _salvar_estado_juiz(caminho_estado, estado)


def _teto_usd_imagens(custo: dict | None) -> float:
    """Teto em dólares do episódio: o acumulador do pipeline ou o env do T2."""
    if isinstance(custo, dict):
        teto = custo.get("teto_usd")
        if (isinstance(teto, (int, float)) and not isinstance(teto, bool)
                and math.isfinite(teto) and teto >= 0):
            return float(teto)
    try:
        return float(os.getenv("DRAMAMUSE_T2_TETO_USD", "1.00"))
    except ValueError:
        return 1.00


def _gasto_usd_imagens(orcamento: dict) -> tuple[float, float]:
    """(gasto até agora, previsão da próxima imagem) em dólares."""
    custo = orcamento.get("custo")
    if isinstance(custo, dict):
        def _num(valor) -> float:
            return (float(valor) if isinstance(valor, (int, float))
                    and not isinstance(valor, bool) and math.isfinite(valor)
                    and valor >= 0 else 0.0)
        gasto = _num(custo.get("real_usd")) + _num(custo.get("estimado_usd"))
        previsao = max(CUSTO_IMAGEM_ESTIMADO_USD, _num(custo.get("maior_custo_usd")))
        return gasto, previsao
    return float(orcamento.get("gasto_estimado_usd") or 0.0), CUSTO_IMAGEM_ESTIMADO_USD


def _cabe_reforco(orcamento: dict | None) -> bool:
    """O reforço de estilo cabe no teto de imagens e no de dólares do episódio.

    As imagens obrigatórias (uma por asset/pose do roteiro) são descontadas
    antes: o reforço só acontece se, além de sobrar cota, o custo dele mais o
    custo das obrigatórias que ainda faltam couber na verba restante. Reservar
    só a próxima geração deixava o reforço gastar a verba da obrigatória
    seguinte (caso do revisor: US$ 0,0016 para duas obrigatórias de US$ 0,0008).
    """
    if not isinstance(orcamento, dict):
        return True
    obrigatorias = int(orcamento.get("obrigatorias") or 0)
    regeneradas = int(orcamento.get("regeneradas") or 0)
    teto_imagens = int(orcamento.get("teto_imagens") or MAX_IMAGENS)
    if obrigatorias + regeneradas + 1 > teto_imagens:
        return False
    gasto, previsao = _gasto_usd_imagens(orcamento)
    verba_restante = _teto_usd_imagens(orcamento.get("custo")) - gasto
    obrigatorias_restantes = max(0, int(orcamento.get("obrigatorias_restantes") or 0))
    return previsao * (1 + obrigatorias_restantes) <= verba_restante + 1e-12


def _qa_estilo_do_recorte(asset: dict, caminho: Path, raws: Path,
                          pose: str | None, gerar_imagem, juiz,
                          estado: dict, mascote_dir: str | Path | None,
                          *, orcamento: dict | None = None,
                          caminho_estado: Path | None = None) -> dict:
    """Compara o recorte novo com o mascote; reprovação gera de novo uma vez.

    O reforço nunca derruba o episódio: recusa do provedor, erro ou orçamento
    insuficiente mantêm a primeira imagem com aviso. Devolve o veredito
    (`nota`, `regenerado`, `mantido`) para a pasta do episódio.
    """
    veredito = {"nota": None, "regenerado": False, "mantido": False}
    if juiz is None:
        return veredito
    referencia = _referencia_mascote(mascote_dir)
    if referencia is None:
        if not estado["referencia_avisada"]:
            estado["referencia_avisada"] = True
            estado["avisos"].append(
                f"mascote de referência ausente em {mascote_dir or PASTA_MASCOTE_PADRAO}; "
                "recortes sem checagem de estilo")
            estado["indisponivel"] = True
        return veredito
    sujeito = str(asset.get("sujeito") or "").strip() or None
    primeira = _consultar_juiz_estilo(juiz, caminho, referencia, estado,
                                      caminho_estado, sujeito=sujeito)
    if primeira is None:
        return veredito
    nota = _nota_do_juiz(primeira)
    if nota is None:
        estado["avisos"].append(
            f"recorte {asset['id']}: juiz de estilo devolveu nota inválida; "
            "mantido sem checagem")
        veredito["mantido"] = True
        return veredito
    defeito = _defeito_concreto(primeira)
    if nota >= NOTA_MINIMA_ESTILO and not defeito:
        return {"nota": nota, "regenerado": False, "mantido": True,
                "defeito": False}
    if not _cabe_reforco(orcamento):
        detalhe = f" estilo {nota:g}/10" if nota < NOTA_MINIMA_ESTILO else " defeito concreto"
        estado["avisos"].append(
            f"recorte {asset['id']}:{detalhe}, mas o reforço não cabe "
            "no orçamento (imagens/dólares); primeira imagem mantida")
        return {"nota": nota, "regenerado": False, "mantido": True,
                "defeito": defeito}
    # Uma segunda geração com o prompt reforçado; a checagem seguinte conta
    # no mesmo teto de chamadas. Só troca a imagem definitiva se o juiz
    # aprovar a regeneração sem defeito concreto; senão restaura a primeira.
    temporario = caminho.with_name(f"{caminho.stem}.reforco.png")
    try:
        _gerar_imagem_real(asset, temporario, raws, pose,
                           gerar_imagem=gerar_imagem,
                           reforco=_reforco_estilo(asset))
    except Exception as erro:  # noqa: BLE001 - recusa/erro no reforço não derruba
        temporario.unlink(missing_ok=True)
        estado["avisos"].append(
            f"recorte {asset['id']}: reforço de estilo falhou "
            f"({type(erro).__name__}); primeira imagem mantida")
        return {"nota": nota, "regenerado": False, "mantido": True,
                "defeito": defeito}
    try:
        original = caminho.read_bytes()
    except OSError:
        original = None
    temporario.replace(caminho)
    estado["regeneradas"] = int(estado.get("regeneradas") or 0) + 1
    if isinstance(orcamento, dict):
        orcamento["regeneradas"] = int(orcamento.get("regeneradas") or 0) + 1
        if not isinstance(orcamento.get("custo"), dict):
            orcamento["gasto_estimado_usd"] = (
                float(orcamento.get("gasto_estimado_usd") or 0.0)
                + CUSTO_IMAGEM_ESTIMADO_USD)
    _salvar_estado_juiz(caminho_estado, estado)
    segunda = _consultar_juiz_estilo(juiz, caminho, referencia, estado,
                                     caminho_estado, sujeito=sujeito)

    def _restaurar_primeira() -> None:
        if original is not None:
            caminho.write_bytes(original)

    if segunda is None:
        _restaurar_primeira()
        estado["avisos"].append(
            f"recorte {asset['id']}: gerado de novo com estilo reforçado, "
            "mas sem nova checagem do juiz; primeira imagem mantida")
        return {"nota": nota, "regenerado": True, "mantido": True,
                "defeito": defeito}
    nota_final = _nota_do_juiz(segunda)
    defeito_final = _defeito_concreto(segunda)
    if (nota_final is None or nota_final < NOTA_MINIMA_ESTILO
            or defeito_final):
        if nota_final is None:
            detalhe = "nota inválida"
        elif nota_final < NOTA_MINIMA_ESTILO:
            detalhe = f"nota {nota_final:g}/10"
        else:
            detalhe = f"defeito concreto com nota {nota_final:g}/10"
        _restaurar_primeira()
        estado["avisos"].append(
            f"recorte {asset['id']}: estilo abaixo do mínimo após reforço "
            f"({detalhe}, mínimo {NOTA_MINIMA_ESTILO:g}); primeira imagem mantida")
        return {"nota": nota, "regenerado": True, "mantido": True,
                "defeito": defeito}
    return {"nota": nota_final, "regenerado": True, "mantido": True,
            "defeito": False}


MARCADOR_ORIGEM_SUFIXO = ".origem.json"


def _marcar_origem_biblioteca(cache: Path, nome: str, id_biblioteca: str) -> None:
    """Grava ao lado do PNG do cache de onde ele veio (retomada)."""
    alvo = cache / f"{nome}{MARCADOR_ORIGEM_SUFIXO}"
    try:
        alvo.write_text(json.dumps({"biblioteca": id_biblioteca}), encoding="utf-8")
    except OSError:
        pass


def _origem_biblioteca_do_cache(cache: Path, nome: str) -> str | None:
    """Id da biblioteca anotado ao lado do PNG do cache (ou None)."""
    alvo = cache / f"{nome}{MARCADOR_ORIGEM_SUFIXO}"
    try:
        dados = json.loads(alvo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    valor = dados.get("biblioteca") if isinstance(dados, dict) else None
    return valor if isinstance(valor, str) and valor.strip() else None


def preparar_imagens(roteiro: dict, saida: Path, dry_run: bool, *,
                     gerar_imagem: Callable[[str, Path, str], bool] | None = None,
                     juiz_estilo=None,
                     mascote_dir: str | Path | None = None,
                     custo: dict | None = None) -> dict:
    """Gera/reaproveita as imagens do episódio e aplica o juiz de estilo.

    Reuso da biblioteca só vale por inteiro (`_biblioteca_valida`): a entrada
    precisa ter todas as imagens que o asset pede; faltando uma, o asset é
    gerado como novo. A origem da imagem vinda da biblioteca fica anotada ao
    lado do PNG do cache: na retomada ela conta como reutilizada, registra o
    uso e nunca é importada como nova. Imagem gerada pelo próprio episódio e
    recuperada do cache continua indo para a importação no fim.

    O estado do juiz (`qa_estilo.json` na pasta do episódio) guarda a nota por
    asset, se o recorte foi regenerado e quantas chamadas já foram usadas; a
    retomada reusa as imagens com veredito e soma as chamadas das execuções
    anteriores no mesmo teto de `TETO_QA_ESTILO`. O reforço de estilo checa o
    orçamento (`custo`, o acumulador Runware do pipeline) antes de gastar e
    nunca derruba o episódio: sem verba/cota ou com recusa do provedor, a
    primeira imagem fica. `custo` também recebe o gasto das regenerações.
    """
    pasta = saida / "img"
    pasta.mkdir(parents=True, exist_ok=True)
    cache = pasta / ("_cache_dry" if dry_run else "_cache_real")
    raws = cache / "_raw"
    raws.mkdir(parents=True, exist_ok=True)
    caminho_estado = None if dry_run else saida / ESTADO_JUIZ_NOME
    salvo = _carregar_estado_juiz(caminho_estado)
    estado = {"chamadas": int(salvo["chamadas"]), "assets": dict(salvo["assets"]),
              "regeneradas": int(salvo["regeneradas"]),
              "avisos": [], "indisponivel": dry_run,
              "teto_avisado": False, "referencia_avisada": False}
    if dry_run:
        estado["avisos"].append(
            "juiz de estilo indisponível no dry-run; recortes sem checagem")
    plano = [(asset, nome, pose)
             for asset in roteiro["assets"]
             for nome, pose in nomes_das_imagens(asset)]
    # Biblioteca: entrada e arquivo de cada pose resolvidos uma vez. O reuso
    # só vale por INTEIRO: `_biblioteca_valida` exige todas as imagens que o
    # asset pede. Faltando uma, o asset é gerado como novo (nada é anexado à
    # entrada). A imagem reaproveitada já foi aprovada no catálogo: não passa
    # pelo juiz nem conta como gerada/regenerada no orçamento.
    entradas_bib: dict[int, dict | None] = {}
    arquivos_bib: dict[str, Path | None] = {}
    for asset in roteiro["assets"]:
        chave = id(asset)
        if chave not in entradas_bib:
            entradas_bib[chave] = None if dry_run else _biblioteca_valida(asset)
        entrada_bib = entradas_bib[chave]
        caminhos: dict[str, Path | None] = {}
        for nome, pose in nomes_das_imagens(asset):
            caminhos[nome] = (_arquivo_da_biblioteca(entrada_bib, pose)
                              if entrada_bib is not None else None)
        if entrada_bib is not None and any(c is None for c in caminhos.values()):
            # Segurança: caminho/sha falhou depois da checagem; gera tudo novo.
            print(f"aviso: biblioteca {entrada_bib.get('id')}: imagem ilegível; "
                  f"asset {asset.get('id')} gerado como novo, nada anexado",
                  file=sys.stderr, flush=True)
            entradas_bib[chave] = None
            caminhos = {nome: None for nome in caminhos}
        arquivos_bib.update(caminhos)
    # As imagens obrigatórias (uma por asset/pose) são descontadas do teto
    # antes de qualquer reforço de estilo. `regeneradas` vem do qa_estilo.json
    # para a retomada somar os reforços já feitos no mesmo teto.
    regeneradas_total = int(estado.get("regeneradas") or 0)
    orcamento = {"teto_imagens": MAX_IMAGENS,
                 "obrigatorias": sum(1 for _, nome, _ in plano
                                     if arquivos_bib.get(nome) is None),
                 "regeneradas": regeneradas_total, "gasto_estimado_usd": 0.0,
                 "custo": custo}
    geradas = reusadas = regeneradas = da_biblioteca = 0
    novas: list[dict] = []
    usados: set[str] = set()

    def _precisa_gerar(nome: str) -> bool:
        if arquivos_bib.get(nome) is not None:
            return False
        return not ((cache / f"{nome}.png").is_file()
                    or (cache / f"{nome}.parcial.png").is_file())

    def _item_novo(asset: dict, nome: str, pose: str | None,
                   arquivo: Path, qa: bool) -> dict:
        item = {"asset": asset, "pose": pose, "arquivo": arquivo}
        if qa:
            veredito = estado["assets"].get(nome) or {}
            item["qa_estilo"] = {"nota": veredito.get("nota"),
                                 "defeito": bool(veredito.get("defeito"))}
        return item

    for posicao, (asset, nome, pose) in enumerate(plano):
        # Obrigatórias que ainda faltam gerar: o reforço não pode consumir a
        # verba delas (só reservar a próxima geração era insuficiente).
        orcamento["obrigatorias_restantes"] = sum(
            1 for _, nome_restante, _ in plano[posicao + 1:]
            if _precisa_gerar(nome_restante))
        nome_png = f"{nome}.png"
        caminho = cache / nome_png
        arquivo_bib = arquivos_bib.get(nome)
        entrada_bib = entradas_bib.get(id(asset))
        qa = (not dry_run and asset.get("papel") in PAPEIS_QA_ESTILO
              and juiz_estilo is not None)
        origem_cache = (_origem_biblioteca_do_cache(cache, nome)
                        if caminho.is_file() else None)
        if (caminho.is_file()
                and (origem_cache is not None or not qa
                     or nome in estado["assets"] or arquivo_bib is not None)):
            if origem_cache is None and arquivo_bib is not None:
                origem_cache = str(entrada_bib["id"])
                if not dry_run:
                    _marcar_origem_biblioteca(cache, nome, origem_cache)
            if origem_cache is not None:
                # Veio da biblioteca numa execução anterior: nunca é importada
                # como nova; conta como reutilizada e registra o uso.
                da_biblioteca += 1
                usados.add(origem_cache)
                print(f"imagem {nome}: reutilizada da biblioteca "
                      f"({origem_cache})", flush=True)
            else:
                reusadas += 1
                print(f"imagem {nome}: reaproveitada", flush=True)
                if not dry_run:
                    # Gerada numa execução anterior ainda não importada: a
                    # retomada devolve para a importação com o veredito salvo.
                    novas.append(_item_novo(asset, nome, pose, caminho, qa))
        elif arquivo_bib is not None:
            # Reuso da biblioteca: a imagem já foi aprovada no catálogo.
            candidato = cache / f"{nome}.parcial.png"
            shutil.copyfile(arquivo_bib, candidato)
            candidato.replace(caminho)
            da_biblioteca += 1
            usados.add(str(entrada_bib["id"]))
            if not dry_run:
                _marcar_origem_biblioteca(cache, nome, str(entrada_bib["id"]))
            print(f"imagem {nome}: reutilizada da biblioteca "
                  f"({entrada_bib['id']})", flush=True)
        else:
            candidato = cache / f"{nome}.parcial.png"
            gerada_agora = False
            if caminho.is_file():
                # Imagem no cache sem veredito (execução interrompida): valida a
                # existente em vez de pagar outra igual.
                shutil.copyfile(caminho, candidato)
            elif not candidato.is_file():
                if dry_run:
                    _placeholder(asset, candidato)
                else:
                    _gerar_imagem_real(asset, candidato, raws, pose,
                                       gerar_imagem=gerar_imagem)
                geradas += 1
                gerada_agora = True
                if custo is None:
                    orcamento["gasto_estimado_usd"] += CUSTO_IMAGEM_ESTIMADO_USD
            veredito = None
            if qa:
                veredito = _qa_estilo_do_recorte(
                    asset, candidato, raws, pose, gerar_imagem, juiz_estilo,
                    estado, mascote_dir, orcamento=orcamento,
                    caminho_estado=caminho_estado)
                if veredito.get("regenerado"):
                    regeneradas += 1
                    geradas += 1
            # Troca o PNG definitivo ANTES de gravar o veredito: uma
            # interrupção entre os dois passos não deixa a retomada reusar uma
            # imagem antiga com a nota da substituta (sem veredito, ela refaz).
            if candidato != caminho:
                candidato.replace(caminho)
            if qa and (veredito.get("mantido") or veredito.get("nota") is not None):
                estado["assets"][nome] = {
                    "nota": veredito.get("nota"),
                    "regenerado": bool(veredito.get("regenerado")),
                    "mantido": True,
                    "defeito": bool(veredito.get("defeito")),
                }
                _salvar_estado_juiz(caminho_estado, estado)
            if gerada_agora:
                print(f"imagem {nome}: "
                      f"{'placeholder' if dry_run else 'gerada'}", flush=True)
            else:
                print(f"imagem {nome}: reaproveitada", flush=True)
            if not dry_run:
                novas.append(_item_novo(asset, nome, pose, caminho, qa))
        shutil.copyfile(caminho, pasta / nome_png)
    qa_estilo = {"chamadas": estado["chamadas"],
                 "regeneradas": int(estado.get("regeneradas") or 0),
                 "avisos": list(estado["avisos"]),
                 "indisponivel": estado["indisponivel"],
                 "sem_nota": sorted(
                     item["arquivo"].stem for item in novas
                     if item["asset"].get("papel") in PAPEIS_QA_ESTILO
                     and (item.get("qa_estilo") or {}).get("nota") is None),
                 "reprovados": sorted(
                     nome for nome, veredito in estado["assets"].items()
                     if nome in {nome_plano for _, nome_plano, _ in plano}
                     and isinstance(veredito, dict)
                     and ((isinstance(veredito.get("nota"), (int, float))
                           and not isinstance(veredito["nota"], bool)
                           and veredito["nota"] < NOTA_MINIMA_ESTILO)
                          or veredito.get("defeito") is True))}
    for aviso in qa_estilo["avisos"]:
        print(f"qa: aviso [estilo] {aviso}", flush=True)
    return {"geradas": geradas, "reusadas": reusadas,
            "reutilizadas": da_biblioteca, "regeneradas": regeneradas,
            "novos": novas, "usados": sorted(usados), "qa_estilo": qa_estilo}


def _existe(caminho: str | Path) -> bool:
    """`is_file` tolerante a pastas sem permissão (sandbox de teste)."""
    try:
        return Path(caminho).is_file()
    except OSError:
        return False


def _aspecto_png(caminho: str | Path) -> float:
    try:
        with Image.open(caminho) as imagem:
            largura, altura = imagem.size
        if altura <= 0:
            return 1.0
        return round(largura / altura, 4)
    except (OSError, ValueError):
        return 1.0


def _aspectos_assets(roteiro: dict, saida: Path) -> dict[str, float]:
    pasta = saida / "img"
    aspectos: dict[str, float] = {}
    for asset in roteiro["assets"]:
        for nome, _ in nomes_das_imagens(asset):
            aspectos[nome] = _aspecto_png(pasta / f"{nome}.png")
        if asset.get("poses"):
            aspectos.setdefault(asset["id"], aspectos.get(f"{asset['id']}__parada", 1.0))
    return aspectos


def _placeholder_mascote(nome: str, destino: Path) -> None:
    """Silhueta chapada com fundo transparente; só para exercitar sem as poses."""
    largura, altura = 400, 1100
    img = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(img)
    cor = _cor_do_id(nome)
    desenho.rounded_rectangle([140, 330, 260, 860], radius=58, fill=cor,
                              outline=(25, 25, 25, 255), width=9)
    desenho.ellipse([142, 190, 258, 386], fill=(201, 141, 99, 255),
                    outline=(25, 25, 25, 255), width=9)
    desenho.rectangle([120, 850, 178, 1030], fill=cor,
                      outline=(25, 25, 25, 255), width=8)
    desenho.rectangle([222, 850, 280, 1030], fill=cor,
                      outline=(25, 25, 25, 255), width=8)
    fonte = _fonte(28)
    texto = f"mascote\n{nome}"
    caixa = desenho.multiline_textbbox((0, 0), texto, font=fonte, align="center")
    desenho.multiline_text(((largura - (caixa[2] - caixa[0])) / 2, 120),
                           texto, font=fonte, fill=(20, 20, 20, 255), align="center")
    img.save(destino, "PNG")


def _slug_episodio(episodio: str | None, saida: Path) -> str:
    base = str(episodio or saida.name or "episodio")
    try:
        from dramamuse import biblioteca
        return biblioteca.slug_episodio(base)
    except Exception:  # noqa: BLE001
        return re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_") or "episodio"


def _tipo_de_biblioteca(asset: dict) -> str:
    if asset.get("tipo") == "fundo":
        return "fundo"
    return "objeto" if asset.get("papel") == "objeto" else "personagem"


def _tags_de_biblioteca(asset: dict) -> list[str]:
    tags: list[str] = []
    if asset.get("tipo") == "fundo" and asset.get("tipo_fundo"):
        tags.append(str(asset["tipo_fundo"]))
    tags.extend(str(nome) for nome in (asset.get("nomes") or []))
    if asset.get("papel"):
        tags.append(str(asset["papel"]))
    try:
        from dramamuse import biblioteca
        saida: list[str] = []
        for tag in tags:
            normalizado = biblioteca.slug(tag)
            if normalizado and normalizado not in saida:
                saida.append(normalizado)
        return saida
    except Exception:  # noqa: BLE001
        return tags


def _registrar_usos_da_biblioteca(usados, episodio: str) -> None:
    """Uma linha em `usos.jsonl` por asset reutilizado (nunca derruba)."""
    biblioteca = _biblioteca_ativa()
    if biblioteca is None or not usados:
        return
    for id_ in sorted(set(usados)):
        try:
            biblioteca.registrar_uso(id_, episodio, "animado")
        except Exception as erro:  # noqa: BLE001
            print(f"aviso: usos.jsonl: {id_}: {erro}", file=sys.stderr, flush=True)


def _juiz_aprovou(qa_estilo) -> bool:
    """O juiz de estilo não reprovou o recorte (sem juiz conta como aprovado)."""
    if not isinstance(qa_estilo, dict):
        return True
    if _defeito_concreto(qa_estilo):
        return False
    nota = _nota_do_juiz(qa_estilo)
    return nota is None or nota >= NOTA_MINIMA_ESTILO


def _qa_estilo_aprovado(qa_estilo) -> bool:
    """Nenhum recorte ficou abaixo do mínimo de estilo (sem juiz = aprovado)."""
    if not isinstance(qa_estilo, dict):
        return True
    if qa_estilo.get("indisponivel") or qa_estilo.get("sem_nota"):
        return False
    return not qa_estilo.get("reprovados")


def _biblioteca_apos_qa(roteiro: dict, imagens: dict, saida: Path, episodio: str,
                        *, problemas, falha_frames) -> bool:
    """Importa os novos e registra usos só com TODOS os QAs do episódio ok."""
    if problemas or falha_frames or not _qa_estilo_aprovado(
            imagens.get("qa_estilo")):
        print("biblioteca: importação e usos adiados; o QA do episódio não "
              "aprovou tudo", flush=True)
        return False
    usados = set(imagens.get("usados") or [])
    usados.update(_importar_novos_na_biblioteca(
        roteiro, imagens.get("novos") or [], episodio, saida=saida))
    _registrar_usos_da_biblioteca(usados, episodio)
    return True


def _qa_da_importacao(qa_por_pose: dict, tipo: str) -> dict:
    """`qa` do catálogo a partir do veredito do juiz (sem juiz vira aviso)."""
    julgados = [qa for qa in qa_por_pose.values() if isinstance(qa, dict)]
    if tipo == "fundo" or not julgados:
        return {"aprovado": True,
                "nota": "recorte novo do T2 com QA de enquadramento ok"}
    notas = [nota for nota in (_nota_do_juiz(qa) for qa in julgados)
             if nota is not None]
    if len(notas) < len(julgados) or not notas:
        return {"aprovado": True, "nota": "sem juiz"}
    return {"aprovado": True,
            "nota": f"recorte novo do T2 com juiz de estilo {min(notas):g}/10"}


def _importar_novos_na_biblioteca(roteiro: dict, novas, episodio: str,
                                  saida: Path | None = None) -> list[str]:
    """Recortes/fundos NOVOS aprovados no QA entram no catálogo (falha = aviso).

    Passa pela mesma validação da importação normal (`biblioteca.importar`):
    id, tipo e estilo conferidos por `_validar_entrada`, nunca sobrescreve sha
    diferente e a cópia é atômica. O id é sempre o do episódio
    (`<slug do asset>__<slug do episódio>`), para ids genéricos (`monstro`,
    `menina`) não ficarem presos ao primeiro episódio; `nomes`/tags continuam
    alimentando a busca. Nada é anexado a uma entrada da biblioteca: reuso
    incompleto gera asset novo, com id próprio.
    Com `saida`, o arquivo gerado precisa estar dentro de `<saida>/img` (mesma
    regra de caminho seguro da leitura): caminho fora da pasta do episódio vira
    aviso e o asset não é importado. Recorte novo só entra se o juiz de estilo
    não reprovou no fim (nota final >= `NOTA_MINIMA_ESTILO`); sem juiz, entra
    com aviso e `qa.nota` = "sem juiz".
    """
    biblioteca = _biblioteca_ativa()
    if biblioteca is None or not novas:
        return []
    pasta_img = (Path(saida) / "img").resolve() if saida is not None else None
    por_asset: dict[str, dict] = {}
    for item in novas:
        asset = item.get("asset") or {}
        aid = asset.get("id")
        arquivo = Path(item.get("arquivo") or "")
        if not aid or not _existe(arquivo):
            continue
        if pasta_img is not None:
            try:
                arquivo.resolve().relative_to(pasta_img)
            except (OSError, ValueError):
                print(f"aviso: biblioteca: {aid}: {arquivo} fora de {pasta_img}; "
                      "não importado", file=sys.stderr, flush=True)
                continue
        pose = item.get("pose") or "base"
        dados = por_asset.setdefault(str(aid),
                                     {"asset": asset, "poses": {}, "qa": {}})
        dados["poses"][pose] = arquivo
        dados["qa"][pose] = item.get("qa_estilo")
    importados: list[str] = []
    for aid, dados in por_asset.items():
        asset = dados["asset"]
        qa_por_pose = dados.get("qa") or {}
        poses = {}
        for pose, arquivo in dados["poses"].items():
            if _juiz_aprovou(qa_por_pose.get(pose)):
                poses[pose] = arquivo
                continue
            resultado_qa = qa_por_pose.get(pose)
            nota = _nota_do_juiz(resultado_qa)
            if isinstance(resultado_qa, dict) and resultado_qa.get("defeito") is True:
                motivo = "defeito concreto"
            elif nota is None:
                motivo = "nota ausente ou inválida"
            else:
                motivo = f"nota {nota:g} < {NOTA_MINIMA_ESTILO:g}"
            print(f"aviso: biblioteca: {aid}: pose {pose} reprovada no juiz de "
                  f"estilo ({motivo}); não importada", file=sys.stderr, flush=True)
        if not poses:
            continue
        tipo_bib = _tipo_de_biblioteca(asset)
        entrada = {
            "id": f"{biblioteca.slug(aid)}__{biblioteca.slug(episodio)}",
            "tipo": tipo_bib,
            "estilo": "t2_recorte",
            "templates": ["animado"],
            "tags": _tags_de_biblioteca(asset),
            "nomes": list(asset.get("nomes") or []),
            "descricao": str(asset.get("sujeito") or aid),
            "origem": {
                "fonte": "runware",
                "prompt": prompt_do_asset(asset),
                "modelo": os.getenv("RUNWARE_MODEL", "runware:400@2"),
            },
            "criado_por": episodio,
            "qa": _qa_da_importacao(qa_por_pose, tipo_bib),
        }
        try:
            # Mesma validação da importação normal, antes de copiar qualquer coisa.
            biblioteca._validar_entrada(entrada)
            biblioteca.importar(poses, entrada)
            importados.append(entrada["id"])
        except Exception as erro:  # noqa: BLE001 - biblioteca nunca derruba o episódio
            print(f"aviso: biblioteca: {aid}: não importou ({erro})",
                  file=sys.stderr, flush=True)
    return importados


def preparar_mascotes(saida: Path, mascote_dir: str | Path | None,
                      dry_run: bool) -> dict[str, float]:
    """Copia as 9 poses do mascote para `<saida>/img` e devolve os aspectos."""
    pasta = saida / "img"
    pasta.mkdir(parents=True, exist_ok=True)
    origem = Path(mascote_dir) if mascote_dir else None
    aspectos: dict[str, float] = {}
    for nome in MASCOTES_IMAGENS:
        destino = pasta / f"mascote_{nome}.png"
        arquivo_origem = origem / f"{nome}.png" if origem else None
        if arquivo_origem and _existe(arquivo_origem):
            shutil.copy2(arquivo_origem, destino)
        else:
            if not dry_run:
                print(f"mascote {nome}: imagem ausente em {origem}; placeholder",
                      flush=True)
            _placeholder_mascote(nome, destino)
        aspectos[nome] = _aspecto_png(destino)
    return aspectos


# --------------------------------------------------------------------------
# planos
# --------------------------------------------------------------------------
_PONTUACAO_PLANO = (".", ",", "?", "!", "…", ";", ":")


def _termina_pontuacao(texto: str) -> bool:
    return str(texto).rstrip().endswith(_PONTUACAO_PLANO)


def _alvos_do_plano(cena: dict) -> tuple[list[str], list[str]]:
    """(personagens, objetos) na ordem em que aparecem na cena."""
    personagens: list[str] = []
    objetos: list[str] = []
    for camada in cena.get("camadas") or []:
        alvo = camada.get("id") or camada.get("asset")
        if camada.get("plano") in ("meio", "frente"):
            personagens.append(alvo)
        else:
            objetos.append(alvo)
    if cena.get("mascote"):
        personagens.insert(0, "mascote")
    if not objetos:
        objetos = list(personagens)
    return personagens, objetos


def _cortes_automaticos(palavras: list[dict], ini: float, fim: float) -> list[float]:
    """Cortes de 2,5–4,5 s, preferindo início de palavra logo após pontuação."""
    cortes = [ini]
    prev = ini
    while fim - prev > DURACAO_PLANO_MAX_S:
        baixo, alto = prev + DURACAO_PLANO_MIN_S, prev + DURACAO_PLANO_MAX_S
        preferidos = [
            palavras[i]["ini"] for i in range(1, len(palavras))
            if baixo <= palavras[i]["ini"] <= alto and _termina_pontuacao(palavras[i - 1]["t"])
        ]
        candidatos = preferidos or [
            p["ini"] for p in palavras if baixo <= p["ini"] <= alto
        ]
        if candidatos:
            alvo = prev + 3.4
            nxt = min(candidatos, key=lambda t: abs(t - alvo))
        else:
            nxt = prev + 3.4
        # não deixa o último plano curto demais
        if fim - nxt < 2.0:
            nxt = max(baixo, fim - DURACAO_PLANO_MIN_S)
        if nxt <= prev + 1.0:
            nxt = min(alto, prev + 3.4)
        cortes.append(round(nxt, 3))
        prev = nxt
    # um resto minúsculo se funde ao plano anterior, se ainda couber no teto
    if len(cortes) > 1 and fim - cortes[-1] < 1.2 and \
            cortes[-1] - cortes[-2] + (fim - cortes[-1]) <= DURACAO_PLANO_MAX_S:
        cortes.pop()
    cortes.append(round(fim, 3))
    return cortes


def _eventos_da_cena(cena: dict, palavras: list[dict], ini: float) -> list[float]:
    """Instantes (absolutos) de SFX, efeitos, trocas de pose e aparições."""
    tempos: set[float] = set()
    for entrada in cena.get("sfx") or []:
        if entrada.get("em") is not None:
            tempos.add(round(ini + float(entrada["em"]), 3))
        t = _tempo_palavra(palavras, entrada.get("na_palavra"),
                           int(entrada.get("ocorrencia") or 1))
        if t is not None:
            tempos.add(round(t, 3))
    for efeito in cena.get("efeitos") or []:
        if efeito.get("em") is not None:
            tempos.add(round(ini + float(efeito["em"]), 3))
            continue
        t = _tempo_palavra(palavras, efeito.get("na_palavra"),
                           int(efeito.get("ocorrencia") or 1))
        if t is not None:
            tempos.add(round(t, 3))
    itens = list(cena.get("camadas") or [])
    if cena.get("mascote"):
        itens.append(cena["mascote"])
    for item in itens:
        t = _tempo_palavra(palavras, item.get("aparece_na_palavra"),
                           int(item.get("ocorrencia") or 1))
        if t is not None:
            tempos.add(round(t, 3))
        for troca in item.get("trocas") or []:
            t = _tempo_palavra(palavras, troca.get("na_palavra"),
                               int(troca.get("ocorrencia") or 1))
            if t is not None:
                tempos.add(round(t, 3))
    return sorted(tempos)


def _alvo_do_respiro(cena: dict,
                     fundo_png: str | Path | None) -> tuple[float, float] | None:
    """Ponto do fundo com conteúdo (desvio > 25): luz, chão, cerca, árvores."""
    candidatos: list[tuple[float, float]] = []
    brilho = cena.get("brilho")
    if isinstance(brilho, dict) and _numero(brilho.get("x")) and _numero(brilho.get("y")):
        candidatos.append((float(brilho["x"]), float(brilho["y"])))
    for gy in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        for gx in (0.12, 0.3, 0.5, 0.7, 0.88):
            candidatos.append((gx, gy))
    if fundo_png is None:
        return None
    brilho_ok = False
    melhor: tuple[float, float, float] | None = None
    for pos, (cx, cy) in enumerate(candidatos):
        desvio = _desvio_regiao(fundo_png, cx, cy)
        if desvio < DESVIO_MINIMO_RESPIRO:
            continue
        if pos == 0 and brilho:
            brilho_ok = True
            continue  # a luz do fundo é o alvo mais bonito, se tiver conteúdo
        if melhor is None or desvio > melhor[0]:
            melhor = (desvio, cx, cy)
    if brilho_ok:
        return (float(brilho["x"]), float(brilho["y"]))
    if melhor is None:
        return None
    return (melhor[1], melhor[2])


def _aplicar_respiro(planos: list[dict], cena: dict, palavras: list[dict],
                     ini: float, config: dict | None,
                     fundo_png: str | Path | None) -> None:
    """Respiro de até 2 s, longe de eventos e só sobre área com conteúdo."""
    alvo = _alvo_do_respiro(cena, fundo_png)
    if alvo is None:
        return  # sem alvo bom não há respiro: seguem os planos sobre as figuras
    eventos = _eventos_da_cena(cena, palavras, ini)
    ordem = sorted(range(1, len(planos) - 1),
                   key=lambda i: abs(i - len(planos) / 2))
    for indice in ordem:
        plano = planos[indice]
        inicio, fim = float(plano["ini"]), float(plano["fim"])
        comprimento = min(RESPIRO_MAX_S, fim - inicio)
        if comprimento < RESPIRO_MIN_S:
            continue
        passos = int(round((fim - inicio - comprimento) / 0.1))
        melhor: tuple[tuple, float, float] | None = None
        for k in range(passos + 1):
            a = round(inicio + k * 0.1, 3)
            b = round(a + comprimento, 3)
            if any(a - EVENTO_MARGEM_S < t < b + EVENTO_MARGEM_S for t in eventos):
                continue
            folga = min((abs(t - a) if t <= a else abs(t - b)) for t in eventos) \
                if eventos else 9.0
            alinhado = 1 if (abs(a - inicio) < 1e-6 or abs(b - fim) < 1e-6) else 0
            chave = (alinhado, round(folga, 2))
            if melhor is None or chave > melhor[0]:
                melhor = (chave, a, b)
        if melhor is None:
            continue
        _, a, b = melhor
        janela = {"ini": a, "fim": b, "enquadramento": "detalhe", "alvo": None,
                  "mov": "parada", "respiro": True,
                  "foco": {"x": alvo[0], "y": alvo[1]}}
        novo: list[dict] = list(planos[:indice])
        if a > inicio + 1e-6:
            if novo and a - float(novo[-1]["ini"]) <= DURACAO_PLANO_MAX_S:
                novo[-1] = {**novo[-1], "fim": a}  # absorve o fragmento
            else:
                novo.append({**plano, "ini": inicio, "fim": a})
        novo.append(janela)
        resto = [{**p} for p in planos[indice + 1:]]
        if b < fim - 1e-6:
            if (fim - b < 1.2 and resto
                    and float(resto[0]["fim"]) - b <= DURACAO_PLANO_MAX_S):
                resto[0]["ini"] = b
            else:
                novo.append({**plano, "ini": b, "fim": fim})
        novo.extend(resto)
        planos[:] = novo
        return


def gerar_planos_automaticos(cena: dict, palavras: list[dict], ini: float,
                             fim: float, config: dict | None = None,
                             fundo_png: str | Path | None = None) -> list[dict]:
    """Planos automáticos (sem zoom/foco) para cenas com mais de 4 s."""
    duracao = fim - ini
    if duracao <= 4.0:
        return [{"ini": round(ini, 3), "fim": round(fim, 3),
                 "enquadramento": "geral", "alvo": None,
                 "mov": (cena.get("camera") or {}).get("mov", "parada")}]
    personagens, objetos = _alvos_do_plano(cena)
    cortes = _cortes_automaticos(palavras, ini, fim)
    planos: list[dict] = []
    for i, (a, b) in enumerate(itertools.pairwise(cortes)):
        if i == 0:
            enq, alvo = "geral", None
        elif i % 4 == 1:
            enq, alvo = "close", personagens[(i // 4) % len(personagens)] if personagens else None
        elif i % 4 == 2:
            enq, alvo = "medio", personagens[(i // 4 + 1) % len(personagens)] if personagens else None
        else:
            enq, alvo = "detalhe", objetos[(i // 4) % len(objetos)] if objetos else None
        if enq != "geral" and alvo is None:
            enq = "geral"
        planos.append({
            "ini": round(a, 3),
            "fim": round(b, 3),
            "enquadramento": enq,
            "alvo": alvo,
            "mov": (cena.get("camera") or {}).get("mov", "parada"),
        })
    # Plano de respiro: cena longa ganha um detalhe com conteúdo do fundo, longe
    # dos eventos e com no máximo 2 s. Só no diretor (composição automática).
    if duracao > 8.0 and len(planos) >= 3 and cena.get("composicao_auto"):
        _aplicar_respiro(planos, cena, palavras, ini, config, fundo_png)
    return planos


def _subdividir_planos(planos: list[dict], cena: dict,
                       palavras: list[dict]) -> list[dict]:
    """Nenhum plano manual passa de 4,5 s: o excesso vira planos de apoio."""
    personagens, _ = _alvos_do_plano(cena)
    saida: list[dict] = []
    for plano in planos:
        if plano["fim"] - plano["ini"] <= DURACAO_PLANO_MAX_S:
            saida.append(plano)
            continue
        cortes = _cortes_automaticos(palavras, plano["ini"], plano["fim"])
        for k, (a, b) in enumerate(itertools.pairwise(cortes)):
            if k == 0:
                novo = dict(plano)
                novo["ini"], novo["fim"] = round(a, 3), round(b, 3)
            else:
                enq = "medio" if k % 2 else "geral"
                alvo = personagens[(k // 2) % len(personagens)] \
                    if enq == "medio" and personagens else None
                if enq == "medio" and alvo is None:
                    enq = "geral"
                if cena.get("fim_fixo"):
                    # Cena do fim: nunca sai do geral (a caveira manda no quadro).
                    enq, alvo = "geral", None
                novo = {"ini": round(a, 3), "fim": round(b, 3),
                        "enquadramento": enq, "alvo": alvo, "mov": plano["mov"]}
            saida.append(novo)
    return saida


def _planos_manuais(cena: dict, palavras: list[dict], ini: float,
                    fim: float) -> list[dict]:
    planos: list[dict] = []
    for i, bruto in enumerate(cena["planos"]):
        if i == 0:
            a = ini
        else:
            indice = _indice_palavra(palavras, bruto["na_palavra"],
                                     int(bruto.get("ocorrencia") or 1))
            if indice is None:
                raise ValueError(
                    f"cena {cena['id']}: plano {i} aponta para "
                    f"{bruto['na_palavra']!r}, fora da fala"
                )
            a = float(palavras[indice]["ini"])
        planos.append({
            "ini": round(a, 3),
            "fim": round(fim, 3),
            "enquadramento": bruto["enquadramento"],
            "alvo": bruto.get("alvo"),
            "mov": bruto.get("mov") or (cena.get("camera") or {}).get("mov", "parada"),
        })
    planos[-1]["fim"] = round(fim, 3)
    for atual, seguinte in zip(planos, planos[1:], strict=False):
        seguinte["ini"] = max(seguinte["ini"], atual["ini"] + 0.1)
    for i, plano in enumerate(planos):
        if i > 0:
            planos[i - 1]["fim"] = plano["ini"]
    return _subdividir_planos(planos, cena, palavras)


def planos_da_cena(cena: dict, palavras: list[dict], ini: float, fim: float,
                   aspectos: dict[str, float], aspectos_mascote: dict[str, float],
                   config: dict | None = None,
                   fundo_png: str | Path | None = None) -> list[dict]:
    """Planos manuais (se houver) ou automáticos, ainda sem zoom/foco.

    O enquadramento é resolvido depois, com as caixas reais das props, pela
    função única de `piloto/enquadramento.py` (a mesma validada pelo QA).
    """
    if cena.get("planos"):
        return _planos_manuais(cena, palavras, ini, fim)
    if cena.get("lenta"):
        return [{"ini": round(ini, 3), "fim": round(fim, 3),
                 "enquadramento": "geral", "alvo": None,
                 "mov": (cena.get("camera") or {}).get("mov", "parada")}]
    return gerar_planos_automaticos(cena, palavras, ini, fim,
                                    config=config, fundo_png=fundo_png)


def estatisticas_planos(props: dict, cenas: tuple[str, ...] | None = None) -> dict:
    """Número de planos e durações (s) para a meta de ritmo."""
    duracoes = [
        plano["fim"] - plano["ini"]
        for cena in props["cenas"]
        if cenas is None or cena["id"] in cenas
        for plano in cena.get("planos") or []
    ]
    if not duracoes:
        return {"total": 0, "media": 0.0, "maior": 0.0}
    return {
        "total": len(duracoes),
        "media": round(sum(duracoes) / len(duracoes), 3),
        "maior": round(max(duracoes), 3),
    }


def _area_caixa(item: dict, aspecto: float) -> tuple[float, float, float, float]:
    return _caixa(item, aspecto)


def avisos_cruzamento(cena_props: dict) -> list[str]:
    """Avisa quando uma camada da frente cobre a zona de rosto de outra figura."""
    avisos: list[str] = []
    mascote = cena_props.get("mascote")
    camadas = cena_props.get("camadas") or []
    zonas: list[tuple[str, float, tuple[float, float, float, float]]] = []
    if mascote:
        zonas.append(("mascote", float(mascote.get("z", 0)),
                      zona_rosto(mascote, mascote.get("aspecto", 1.0))))
    for camada in camadas:
        zonas.append((camada.get("id") or camada["src"], float(camada.get("z", 0)),
                      zona_rosto(camada, camada.get("aspecto", 1.0))))

    for camada in camadas:
        z = float(camada.get("z", 0))
        if z < 0:
            continue  # atrás do mascote: não cobre rosto
        caixa = _area_caixa(camada, camada.get("aspecto", 1.0))
        nome = camada.get("id") or camada["src"]
        for outro, z_outro, zona in zonas:
            if outro == nome or z < z_outro:
                continue
            if _area_intersecao(caixa, zona) > 0:
                avisos.append(
                    f"cena {cena_props['id']}: {nome!r} (z={z:g}) cruza a zona "
                    f"de rosto de {outro!r}"
                )
    return avisos


def _legenda_alta_props(cena_props: dict) -> bool:
    """Como `legenda_alta`, mas a partir das props já posicionadas."""
    for camada in cena_props.get("camadas") or []:
        if camada["plano"] not in ("meio", "frente"):
            continue
        if _cruza_faixa_legenda(zona_rosto(camada, camada.get("aspecto", 1.0))):
            return True
    mascote = cena_props.get("mascote")
    if mascote and _cruza_faixa_legenda(zona_rosto(mascote, mascote.get("aspecto", 1.0))):
        return True
    return False


def _largura_no_quadro(item: dict) -> float:
    """Largura da figura em fração do quadro (a mesma caixa do kit)."""
    x0, _, x1, _ = _enq.caixa_no_quadro(item)
    return x1 - x0


def _altura_minima(item: dict, mascote: bool,
                   comp: dict | None = None) -> float:
    """Altura mínima do papel (a config pode sobrescrever os padrões)."""
    minimos = (comp or {}).get("altura_minima") or {}
    if mascote:
        return float(minimos.get("mascote") or ALTURA_MINIMA_MASCOTE)
    if item.get("papel") == "animal":
        return float(minimos.get("animal") or ALTURA_MINIMA_ANIMAL)
    return float(minimos.get("adulto") or ALTURA_MINIMA_ADULTO)


def _figuras_de_pessoa(cena_props: dict) -> list[tuple[dict, bool]]:
    """(item, é_mascote) das figuras de pessoa/animal em quadro."""
    itens: list[tuple[dict, bool]] = []
    for camada in cena_props.get("camadas") or []:
        if camada.get("silhueta") or camada.get("deitado"):
            continue
        if camada.get("plano") not in ("meio", "frente"):
            continue
        if camada.get("papel") not in ("personagem", "animal"):
            continue
        itens.append((camada, False))
    if cena_props.get("mascote"):
        itens.append((cena_props["mascote"], True))
    return itens


def _largura_com_folgas(itens: list[tuple[dict, bool]], folga: float) -> float:
    return (sum(_largura_no_quadro(item) for item, _ in itens)
            + folga * max(0, len(itens) - 1))


def _desafogar_escala(itens: list[tuple[dict, bool]], util: float,
                      folga: float, comp: dict | None = None) -> bool:
    """Reduz primeiro a maior figura até tudo caber em `util`; False se não cabe.

    A largura cresce com a altura (largura = altura × aspecto × ALTURA/LARGURA),
    então baixar a altura da maior é o caminho mais curto. Se nem todas no
    mínimo couberem, as alturas voltam ao que eram (não vale mutilar a cena).
    """
    original = [float(item.get("altura", 0.3)) for item, _ in itens]
    for _ in range(600):
        excesso = _largura_com_folgas(itens, folga) - util
        if excesso <= 1e-9:
            return True
        candidatos = [(item, masc) for item, masc in itens
                      if float(item.get("altura", 0.3))
                      > _altura_minima(item, masc, comp) + 1e-6]
        if not candidatos:
            break
        item, masc = max(candidatos, key=lambda par: _largura_no_quadro(par[0]))
        passo = min(0.25, max(0.02, excesso / max(1e-6, _largura_no_quadro(item))))
        item["altura"] = round(
            max(_altura_minima(item, masc, comp),
                float(item["altura"]) * (1 - passo)), 4)
    if _largura_com_folgas(itens, folga) > util + 1e-9:
        for (item, _), altura in zip(itens, original, strict=True):
            item["altura"] = altura
        return False
    return True


def _ordem_das_pessoas(pessoas: list[tuple[dict, bool]]) -> list[dict]:
    """Da esquerda para a direita, com o mascote no lado oposto ao maior adulto."""
    adultos = [item for item, masc in pessoas if not masc]
    mascotes = [item for item, masc in pessoas if masc]
    adultos.sort(key=lambda item: float(item.get("x", 0.5)))
    if len(mascotes) != 1:
        return [*adultos, *mascotes]
    mascote = mascotes[0]
    maior = max(adultos, key=_largura_no_quadro, default=None)
    mascote_esquerda = maior is None or float(maior.get("x", 0.5)) >= 0.5
    if mascote_esquerda:
        return [mascote, *adultos]
    return [*adultos, mascote]


def _distribuir_lado_a_lado(ordem: list[dict], util: float, folga: float) -> None:
    total = (sum(_largura_no_quadro(item) for item in ordem)
             + folga * max(0, len(ordem) - 1))
    cursor = max(0.0, (1.0 - total) / 2)
    for item in ordem:
        largura = _largura_no_quadro(item)
        item["x"] = round(cursor + largura / 2, 4)
        cursor += largura + folga


def _caixa_do_item(item: dict) -> tuple[float, float, float, float]:
    return _enq.caixa_no_quadro(item)


def _cobre_rosto(caixa: tuple[float, ...], outro: dict,
                 aspecto: float | None = None) -> bool:
    x0, y0, x1, y1 = caixa
    base = outro.get("y", 0.9)
    altura = outro.get("altura", 0.3)
    topo = base - altura
    fundo = topo + 0.3 * altura
    ox0, _, ox1, _ = _enq.caixa_no_quadro({**outro, "aspecto": aspecto or
                                           outro.get("aspecto", 1.0)})
    return min(x1, ox1) > max(x0, ox0) and min(y1, fundo) > max(y0, topo)


def _encaixar_animal(animal: dict, pessoas: list[dict]) -> None:
    """Animal entra no vão que sobra e nunca na frente de um rosto."""
    largura = _largura_no_quadro(animal)
    if largura >= 0.96:
        animal["x"] = 0.5
    else:
        xmin, xmax = 0.02 + largura / 2, 0.98 - largura / 2
        original = float(animal.get("x", 0.5))
        candidatos = [min(xmax, max(xmin, float(x))) for x in (
            0.06, 0.18, 0.3, 0.42, 0.5, 0.58, 0.7, 0.82, 0.94, original)]
        melhor: tuple[tuple, float] | None = None
        for x in candidatos:
            animal["x"] = round(x, 4)
            caixa = _caixa_do_item(animal)
            rostos = sum(1 for pessoa in pessoas if _cobre_rosto(caixa, pessoa))
            corpo = sum(_area_intersecao(caixa, _caixa_do_item(pessoa))
                        for pessoa in pessoas)
            chave = (rostos, round(corpo, 4), abs(x - original))
            if melhor is None or chave < melhor[0]:
                melhor = (chave, x)
        animal["x"] = round(melhor[1] if melhor else original, 4)
    caixa = _caixa_do_item(animal)
    if any(_cobre_rosto(caixa, pessoa) for pessoa in pessoas):
        # Ainda cobre rosto: vai para trás de todo mundo (o corpo pode cruzar).
        animal["z"] = min(float(animal.get("z", 0)), -1.0)


def _ajustar_composicao(cena_props: dict, config: dict | None = None) -> None:
    """Põe as figuras lado a lado dentro do 9:16, com o aspecto real dos PNGs.

    Substitui a escolha por vagas: a soma das larguras (caixa única do kit) tem
    de caber em 92% do quadro, com folga de 4% entre as figuras. Não cabendo,
    a maior reduz a altura (até o mínimo do papel). Mascote e adultos são
    distribuídos primeiro; animal entra no vão e nunca cobre rosto.
    """
    config = config if config is not None else template_atual()
    comp = config.get("composicao") or {}
    util = float(comp.get("largura_util") or LARGURA_UTIL)
    folga = float(comp.get("folga") or FOLGA_FIGURAS)
    itens = _figuras_de_pessoa(cena_props)
    if not itens:
        return
    pessoas = [(item, masc) for item, masc in itens
               if masc or item.get("papel") == "personagem"]
    ids_pessoas = {id(item) for item, _ in pessoas}
    animais = [(item, masc) for item, masc in itens if id(item) not in ids_pessoas]
    if not _desafogar_escala(itens, util, folga, comp):
        # Com todos no mínimo ainda não cabe (animal panorâmico): o quadro é das
        # pessoas; o animal entra no vão/atrás.
        _desafogar_escala(pessoas, util, folga, comp)
    if len(pessoas) >= 2:
        _distribuir_lado_a_lado(_ordem_das_pessoas(pessoas), util, folga)
    elif pessoas:
        # Figura sozinha: nunca com a caixa para fora do quadro.
        item = pessoas[0][0]
        largura = _largura_no_quadro(item)
        if largura < 0.96:
            item["x"] = round(min(0.98 - largura / 2,
                                  max(0.02 + largura / 2,
                                      float(item.get("x", 0.5)))), 4)
    for animal, _ in animais:
        _encaixar_animal(animal, [item for item, _ in pessoas])
    # O plano `frente` desenha por cima do que está no meio.
    for camada in cena_props.get("camadas") or []:
        if camada.get("plano") == "frente" and not camada.get("silhueta"):
            camada["z"] = max(float(camada.get("z", 0)), 1.0)
    mascote = cena_props.get("mascote")
    if mascote:
        adultos = [item for item, masc in pessoas if not masc and item is not mascote]
        _resolver_mascote(adultos, mascote, config)


# --------------------------------------------------------------------------
# props
# --------------------------------------------------------------------------
def imagem_do_mascote(pose: str, expressao: str) -> str:
    """PNG da pose; `parado` escolhe a imagem pela expressão."""
    if pose in MASCOTES_POR_POSE:
        return pose
    return MASCOTES_POR_EXPRESSAO.get(expressao, "parado_curioso")


def _caixa(item: dict, aspecto: float) -> tuple[float, float, float, float]:
    """Caixa da camada/mascote em px, pela função única do kit (fração do quadro)."""
    x0, y0, x1, y1 = _enq.caixa_no_quadro({**item, "aspecto": aspecto})
    return (x0 * LARGURA, y0 * ALTURA, x1 * LARGURA, y1 * ALTURA)


def zona_rosto(item: dict, aspecto: float) -> tuple[float, float, float, float]:
    """Os 30% de cima da caixa da camada/mascote."""
    x0, y0, x1, y1 = _caixa(item, aspecto)
    return (x0, y0, x1, y0 + 0.3 * (y1 - y0))


def _cruza_faixa_legenda(zona: tuple[float, float, float, float]) -> bool:
    inicio, fim = FAIXA_LEGENDA[0] * ALTURA, FAIXA_LEGENDA[1] * ALTURA
    return zona[1] < fim and zona[3] > inicio


def legenda_alta(cena: dict, aspectos: dict[str, float],
                 aspectos_mascote: dict[str, float]) -> bool:
    """True quando algum rosto (meio/frente ou mascote) cruza a faixa da legenda."""
    for camada in cena.get("camadas") or []:
        if camada.get("plano") not in ("meio", "frente"):
            continue
        if _cruza_faixa_legenda(zona_rosto(camada, aspectos.get(camada["asset"], 1.0))):
            return True
    mascote = cena.get("mascote")
    if mascote:
        nome = imagem_do_mascote(mascote.get("pose", "parado"),
                                 mascote.get("expressao", "neutro"))
        aspecto = aspectos_mascote.get(nome, 1.0)
        if _cruza_faixa_legenda(zona_rosto(mascote, aspecto)):
            return True
    return False


def _largura_cartao(insercao: dict) -> float:
    """Começa na largura padrão e cresce até 80% antes de qualquer fonte menor."""
    if insercao.get("largura"):
        return float(insercao["largura"])
    if insercao.get("tipo") == "bilhete":
        # Bilhete: a fonte é fixa (40 px); a largura cresce até caber cada linha.
        linhas = [str(linha) for linha in (insercao.get("linhas") or [])]
        precisa = max((len(t) * FONTE_MINIMA_INSERCAO * 0.58 for t in linhas),
                      default=0) + 2 * PADDING_BILHETE
        return round(min(0.94, max(LARGURA_INSERCAO, precisa / LARGURA)), 4)
    base = LARGURA_INSERCAO
    textos = [str(insercao.get("titulo") or "")] + [
        str(linha) for linha in (insercao.get("linhas") or [])
    ]
    precisa = max((len(t) * 40 * 0.58 for t in textos), default=0) + 90
    if precisa > base * LARGURA:
        base = min(0.8, precisa / LARGURA)
    return round(base, 4)


def _medidas_insercao(insercao: dict) -> tuple[float, float]:
    """Largura e altura do cartão em px, como o kit desenha (px fixos)."""
    tipo = insercao.get("tipo", "ficha")
    linhas = len(insercao.get("linhas") or [])
    largura_px = _largura_cartao(insercao) * LARGURA
    if tipo == "bilhete":
        # padding 40/34 + 12 de folga + linhas a 40 px com 1,55 de entrelinha
        altura_px = 40 + 34 + 12 + linhas * FONTE_MINIMA_INSERCAO * 1.55
        return largura_px, altura_px
    design_w = 760.0
    design_h = 20 + 84 + 90 + (46 if insercao.get("subtitulo") else 0)
    design_h += 346 if insercao.get("imagem") else 0
    design_h += linhas * 30 * 1.35 + 22 + 110
    return largura_px, design_h * (largura_px / design_w)


def bilhete_cabe(insercao: dict, x: float, y: float) -> tuple[bool, str]:
    """O bilhete só é desenhado se couber inteiro na área segura."""
    largura_px, altura_px = _medidas_insercao(insercao)
    interna = largura_px - 2 * PADDING_BILHETE
    for linha in insercao.get("linhas") or []:
        if len(str(linha)) * FONTE_MINIMA_INSERCAO * 0.58 > interna:
            return False, "linha mais larga que o cartão"
    x0 = x * LARGURA - largura_px / 2
    x1 = x * LARGURA + largura_px / 2
    y0 = y * ALTURA - altura_px / 2
    y1 = y * ALTURA + altura_px / 2
    margem = MARGEM_SEGURA * LARGURA
    if (x0 < margem or x1 > LARGURA - margem
            or y0 < MARGEM_SEGURA * ALTURA or y1 > ALTURA - MARGEM_SEGURA * ALTURA):
        return False, "cartão fora da área segura"
    return True, ""


def _area_intersecao(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    largura = min(a[2], b[2]) - max(a[0], b[0])
    altura = min(a[3], b[3]) - max(a[1], b[1])
    if largura <= 0 or altura <= 0:
        return 0.0
    return largura * altura


def vagas_por_sobreposicao(cena: dict, insercao: dict,
                           aspectos: dict[str, float],
                           aspectos_mascote: dict[str, float],
                           ) -> list[tuple[float, str, float, float]]:
    """Todas as vagas ordenadas pela sobreposição das zonas de rosto visíveis."""
    largura, altura = _medidas_insercao(insercao)
    zonas: list[tuple[float, ...]] = []
    for camada in cena.get("camadas") or []:
        zonas.append(zona_rosto(camada, aspectos.get(camada["asset"], 1.0)))
    mascote = cena.get("mascote")
    if mascote:
        nome = imagem_do_mascote(mascote.get("pose", "parado"),
                                 mascote.get("expressao", "neutro"))
        zonas.append(zona_rosto(mascote, aspectos_mascote.get(nome, 1.0)))
    vagas: list[tuple[float, str, float, float]] = []
    for nome, cx, cy in VAGAS_INSERCAO:
        px, py = cx * LARGURA, cy * ALTURA
        caixa = (px - largura / 2, py - altura / 2, px + largura / 2, py + altura / 2)
        sobreposicao = sum(_area_intersecao(caixa, zona) for zona in zonas)
        vagas.append((sobreposicao, nome, cx, cy))
    return sorted(vagas, key=lambda v: v[0])


def escolher_vaga_insercao(cena: dict, insercao: dict,
                           aspectos: dict[str, float],
                           aspectos_mascote: dict[str, float]) -> dict:
    """Escolhe, entre as vagas, a que menos cobre zonas de rosto visíveis."""
    _, _, cx, cy = vagas_por_sobreposicao(cena, insercao, aspectos, aspectos_mascote)[0]
    _, altura = _medidas_insercao(insercao)
    return {
        "x": round(cx, 4),
        "y": round(cy, 4),
        "largura": _largura_cartao(insercao),
        "altura": round(altura / ALTURA, 4),
    }


def _tempo_palavra(palavras: list[dict], alvo: str | None,
                   ocorrencia: int = 1) -> float | None:
    if not alvo:
        return None
    indice = _indice_palavra(palavras, alvo, ocorrencia)
    if indice is None:
        return None
    return float(palavras[indice]["ini"])


def _camada_props(camada: dict, aspecto: float, palavras: list[dict] | None = None) -> dict:
    palavras = palavras or []
    plano = camada.get("plano", "meio")
    base = float(camada.get("y", 0.92))
    asset = camada.get("asset") or camada.get("id") or ""
    pose = camada.get("pose")
    nome_src = f"{asset}__{pose}" if pose else asset
    props = {
        "id": camada.get("id") or asset,
        "src": f"piloto/img/{nome_src}.png",
        "plano": plano,
        "x": float(camada.get("x", 0.5)),
        "y": base,
        "altura": float(camada.get("altura", 0.6)),
        "aspecto": round(aspecto, 4),
        "entrada": camada.get("entrada", "pop"),
        "espelhar": bool(camada.get("espelhar", False)),
        "anim": camada.get("anim", "nenhuma"),
        "chao": bool(camada.get("chao")) if camada.get("chao") is not None
        else (plano in ("meio", "frente") and base > 0.9),
        "z": float(camada.get("z", 0)),
    }
    if camada.get("papel"):
        props["papel"] = camada["papel"]
    if camada.get("deitado"):
        props["deitado"] = True
    if camada.get("silhueta"):
        props["silhueta"] = True
    if camada.get("sobre_escuro"):
        props["sobre_escuro"] = True
    if camada.get("atraso_s") is not None:
        props["atraso_s"] = float(camada["atraso_s"])
    aparece = camada.get("aparece_em")
    if aparece is None:
        aparece = _tempo_palavra(palavras, camada.get("aparece_na_palavra"),
                                 int(camada.get("ocorrencia") or 1))
    if aparece is not None:
        props["aparece_em"] = round(float(aparece), 3)
    sai = _tempo_palavra(palavras, camada.get("sai_na_palavra"),
                         int(camada.get("sai_ocorrencia", camada.get("ocorrencia")) or 1))
    if sai is not None:
        props["sai_em"] = round(sai, 3)
    if camada.get("olhos_brilham") is not None:
        props["olhos_brilham"] = bool(camada["olhos_brilham"])
    if camada.get("olhos") is not None:
        props["olhos"] = {
            "x": float(camada["olhos"].get("x", 0.5)),
            "y": float(camada["olhos"].get("y", 0.2)),
        }
    if camada.get("mao") is not None:
        props["mao"] = {
            "x": float(camada["mao"].get("x", 0.8)),
            "y": float(camada["mao"].get("y", 0.55)),
        }
    trocas = []
    for troca in camada.get("trocas") or []:
        em = _tempo_palavra(palavras, troca.get("na_palavra"),
                            int(troca.get("ocorrencia") or 1))
        if em is None:
            continue
        trocas.append({"src": f"piloto/img/{asset}__{troca['pose']}.png",
                       "em": round(em, 3)})
    if trocas:
        props["trocas"] = trocas
    return props


def _entrada_do_mascote(mascote: dict) -> str:
    """Andando/correndo vem do lado de onde vem; parado entra com pop."""
    if mascote.get("entrada"):
        return mascote["entrada"]
    if mascote.get("pose") in ("andando", "correndo"):
        return "entra_esq" if float(mascote.get("x", 0.5)) < 0.5 else "entra_dir"
    return "pop"


def _mascote_props(mascote: dict | None, aspectos_mascote: dict[str, float],
                   palavras: list[dict] | None = None) -> dict | None:
    if not mascote:
        return None
    palavras = palavras or []
    nome = imagem_do_mascote(mascote.get("pose", "parado"),
                             mascote.get("expressao", "neutro"))
    props = {
        "id": "mascote",
        "src": f"piloto/img/mascote_{nome}.png",
        "x": float(mascote.get("x", 0.5)),
        "y": float(mascote.get("y", 0.9)),
        "altura": float(mascote.get("altura", 0.32)),
        "aspecto": round(aspectos_mascote.get(nome, 1.0), 4),
        "expressao": mascote.get("expressao", "neutro"),
        "pose": mascote.get("pose", "parado"),
        "olhando": mascote.get("olhando", "frente"),
        "espelhar": mascote.get("olhando") == "esq",
        "entrada": _entrada_do_mascote(mascote),
        "z": float(mascote.get("z", 0)),
        "chao": True,
    }
    aparece = _tempo_palavra(palavras, mascote.get("aparece_na_palavra"),
                             int(mascote.get("ocorrencia") or 1))
    if aparece is not None:
        props["aparece_em"] = round(aparece, 3)
    sai = _tempo_palavra(palavras, mascote.get("sai_na_palavra"),
                         int(mascote.get("sai_ocorrencia", mascote.get("ocorrencia")) or 1))
    if sai is not None:
        props["sai_em"] = round(sai, 3)
    return props


def _insercao_props(insercao: dict | None, cena: dict,
                    aspectos: dict[str, float],
                    aspectos_mascote: dict[str, float],
                    palavras: list[dict] | None = None,
                    cena_ini: float = 0.0) -> dict | None:
    if not insercao:
        return None
    palavras = palavras or []
    imagem = insercao.get("imagem")
    ini = float(insercao.get("ini", 0.0))
    fim = float(insercao.get("fim", 0.0))
    aparece = _tempo_palavra(palavras, insercao.get("aparece_na_palavra"),
                             int(insercao.get("ocorrencia") or 1))
    if aparece is not None:
        ini = max(0.0, aparece - cena_ini)
    sai_occ = insercao.get("sai_ocorrencia", 1)
    sai = _tempo_palavra(palavras, insercao.get("sai_na_palavra"),
                         int(sai_occ or 1))
    if sai is not None:
        fim = sai - cena_ini
    fim = max(fim, ini + 0.5)
    props = {
        "tipo": insercao.get("tipo", "ficha"),
        "titulo": insercao.get("titulo", ""),
        "subtitulo": insercao.get("subtitulo"),
        "linhas": list(insercao.get("linhas") or []),
        "imagem": f"piloto/img/{imagem}.png" if imagem else None,
        "ini": round(ini, 3),
        "fim": round(fim, 3),
    }
    tempos = [
        _tempo_palavra(palavras, alvo, 1)
        for alvo in (insercao.get("linhas_na_palavra") or [])
    ]
    if tempos:
        props["linhas_tempos"] = [
            round(max(ini, (t if t is not None else cena_ini) - cena_ini), 3)
            for t in tempos
        ]
    props.update(escolher_vaga_insercao(cena, insercao, aspectos, aspectos_mascote))
    if props["tipo"] == "bilhete":
        # O bilhete só entra se couber inteiro, com fonte >= 40 px e sem rosto.
        vaga = None
        for sobreposicao, _, cx, cy in vagas_por_sobreposicao(
                cena, insercao, aspectos, aspectos_mascote):
            if sobreposicao > 0:
                continue
            cabe, _ = bilhete_cabe(insercao, cx, cy)
            if cabe:
                vaga = (cx, cy)
                break
        if vaga is None:
            cabe_alguma, motivo = bilhete_cabe(insercao, 0.5, 0.52)
            if not cabe_alguma:
                motivo = motivo or "sem vaga livre de rosto"
            else:
                motivo = "sem vaga livre de rosto"
            print(f"aviso: bilhete descartado na cena {cena.get('id')}: {motivo}; "
                  "a legenda carrega a fala", flush=True)
            return None
        _, altura_px = _medidas_insercao(insercao)
        props.update({
            "x": round(vaga[0], 4),
            "y": round(vaga[1], 4),
            "altura": round(altura_px / ALTURA, 4),
            "largura": _largura_cartao(insercao),
        })
    return props


def _efeitos_props(cena: dict, palavras: list[dict], cena_ini: float) -> list[dict]:
    """Efeitos resolvidos para tempo absoluto; `repetir` vira cópias espaçadas."""
    efeitos: list[dict] = []
    for bruto in cena.get("efeitos") or []:
        if bruto.get("em") is not None:
            inicio = cena_ini + float(bruto["em"])
        else:
            inicio = _tempo_palavra(palavras, bruto.get("na_palavra"),
                                    int(bruto.get("ocorrencia") or 1))
            if inicio is None:
                continue
        repeticoes = max(1, int(bruto.get("repetir") or 1))
        intervalo = float(bruto.get("intervalo_s") or 0.45)
        for r in range(repeticoes):
            efeitos.append({
                "tipo": bruto["tipo"],
                "t": round(inicio + r * intervalo, 3),
                "alvo": bruto.get("alvo"),
            })
    return efeitos


def _aspecto_da_camada(camada: dict, aspectos: dict[str, float]) -> float:
    asset = camada.get("asset") or camada.get("id") or ""
    pose = camada.get("pose")
    return aspectos.get(f"{asset}__{pose}" if pose else asset, 1.0)


def _avisar_poses_longas(cena_props: dict) -> None:
    """QA (aviso): mais de 6 s com a mesma figura na mesma pose."""
    inicio_cena = float(cena_props.get("ini", 0.0))
    fim_cena = float(cena_props.get("fim", 0.0))
    for camada in cena_props.get("camadas") or []:
        if camada.get("silhueta") or camada.get("papel") not in ("personagem", "animal"):
            continue
        inicio = float(camada.get("aparece_em", inicio_cena))
        marcos = [inicio] + [float(t["em"]) for t in (camada.get("trocas") or [])]
        marcos.append(fim_cena)
        for a, b in itertools.pairwise(marcos):
            if b - a > TROCA_POSE_S + 0.5:
                print(f"aviso: cena {cena_props['id']}: {camada['id']!r} fica "
                      f"{b - a:.1f}s na mesma pose", flush=True)


def _efeitos_no_alvo(efeitos: list[dict], camadas: list[dict],
                     mascote: dict | None, ini: float, fim: float) -> list[dict]:
    """Efeito com alvo só existe a partir do instante em que o alvo entrou."""
    saida: list[dict] = []
    for efeito in efeitos:
        alvo = efeito.get("alvo")
        if not alvo:
            saida.append(efeito)
            continue
        item = mascote if alvo == "mascote" else next(
            (c for c in camadas if (c.get("id") or c.get("src")) == alvo), None)
        if item is None:
            saida.append(efeito)
            continue
        aparece = float(item.get("aparece_em", ini))
        if aparece > float(efeito["t"]) + 0.05:
            if aparece >= fim - 0.05:
                continue  # o alvo não chega a entrar: o efeito cai
            efeito = {**efeito, "t": round(aparece, 3)}
        saida.append(efeito)
    return saida


def _cobertura_alvo(cena_props: dict, plano: dict, item: dict, t: float) -> float:
    """Fração do alvo que a janela mostra: zona de rosto para quem tem rosto."""
    if item.get("papel") in ("personagem", "animal") or not item.get("papel"):
        return _enq.cobertura_zona(cena_props, item, plano, t)
    return _enq.cobertura_item(cena_props, item, plano, t)


def _efeitos_com_alvo(cena_props: dict) -> list[dict]:
    return [e for e in cena_props.get("efeitos") or []
            if e.get("alvo") and e.get("tipo") in (
                "rastro_chicote", "pulsa_olhos", "tremor")]


def _cobertura_maxima(item: dict) -> float:
    """Fração do alvo visível no quadro inteiro, antes do zoom do plano."""
    camera = (1.0, 0.5, _enq.ANCORA_Y)
    if item.get("papel") in ("personagem", "animal") or not item.get("papel"):
        return _enq.visibilidade_rosto(item, *camera)
    return _enq._cobertura_caixa(_enq._caixa(item), *camera)  # noqa: SLF001


def _encaixar_faces_no_quadro(cena_props: dict) -> None:
    """Escala/reposiciona a figura cujo rosto ficaria entre 15% e 85% visível.

    O QA trata esse meio-termo como erro e o diretor não pode emitir quadro que
    ele mesmo reprova. Quando o rosto não cabe inteiro por causa do tamanho ou
    da posição, reduz a altura e puxa a figura para dentro do quadro; a conta é
    a mesma `caixa_no_quadro` do kit e do QA.
    """
    faces = _enq.faces_da_cena(cena_props)
    for _, item in faces:
        vmax = _enq.visibilidade_rosto(item, 1.0, 0.5, _enq.ANCORA_Y)
        if not (_enq.BANDA_ROSTO[0] + 1e-6 < vmax
                < _enq.BANDA_ROSTO[1] - 1e-6):
            continue
        altura = float(item.get("altura", 0.3))
        aspecto = float(item.get("aspecto", 1.0) or 1.0)
        base = float(item.get("y", 0.9))
        fator = aspecto * _enq.ALTURA / _enq.LARGURA
        nova = min(altura,
                   0.98 / max(1e-6, fator),
                   max(0.02, base - 0.002))
        altura = round(max(0.02, nova), 4)
        largura = altura * fator
        item["altura"] = altura
        item["x"] = round(min(1 - largura / 2 - 0.002,
                              max(largura / 2 + 0.002,
                                  float(item.get("x", 0.5)))), 4)
        if item.get("papel") == "monstro" and not item.get("chao"):
            _separar_rosto_do_monstro(cena_props, item)

    # Mesmo com a cabeça da criatura inteira no quadro, o corpo dela pode
    # encobrir o menino. A pista no chão também fica atrás dele até o detalhe.
    mascote = cena_props.get("mascote")
    if mascote:
        for camada in cena_props["camadas"]:
            if (camada.get("papel") == "monstro" or camada.get("deitado")) and _cobre_rosto(
                    _enq.caixa_no_quadro(camada), mascote):
                camada["z"] = min(camada.get("z", 0), mascote.get("z", 0) - 1)


def _separar_rosto_do_monstro(cena: dict, monstro: dict) -> None:
    """Sobrepõe os corpos em profundidade quando a largura toma o quadro."""
    caixa = _enq.caixa_no_quadro(monstro)
    vizinhos = [outro for outro in [*cena["camadas"], cena.get("mascote")]
                if outro and outro is not monstro and not outro.get("silhueta")]
    cruzados = [outro for outro in vizinhos
                if _cobre_rosto(caixa, outro)
                or _cobre_rosto(_enq.caixa_no_quadro(outro), monstro)]
    if not cruzados:
        return
    topo = min(_enq.caixa_no_quadro(outro)[1] for outro in cruzados)
    altura = monstro["altura"]
    base = min(monstro["y"], topo + 0.7 * altura - 0.015)
    if base < altura + 0.002:
        return  # não troca uma sobreposição por um rosto fora do quadro
    monstro["y"] = round(base, 4)
    monstro["z"] = min(monstro["z"], min(float(outro.get("z", 0)) for outro in cruzados) - 1)


def _ajustar_planos_para_efeitos(cena_props: dict, brutos: list[dict],
                                 resolvidos: list[dict],
                                 intensidade: float) -> list[dict]:
    """Ação em quadro: efeito com alvo exige >=60% da caixa do alvo no plano.

    Quando o plano ativo não mostra o alvo, ele é partido no instante do efeito:
    o que vem antes mantém o enquadramento e o que vem depois vira `medio` no
    alvo (que, a partir dali, já está em cena).
    """
    pendentes = {id(e) for e in _efeitos_com_alvo(cena_props)}
    tentativas: dict[int, int] = {}
    for _ in range(16):
        mudou = False
        for efeito in _efeitos_com_alvo(cena_props):
            eid = id(efeito)
            if eid not in pendentes:
                continue
            item = _enq._item_alvo(cena_props, efeito["alvo"])  # noqa: SLF001
            if item is None:
                pendentes.discard(eid)
                continue
            if _cobertura_maxima(item) < 0.60 - 1e-6:
                # Nenhum plano mostra 60% do alvo: remove o efeito em vez de
                # emitir um quadro que o QA reprova.
                cena_props["efeitos"] = [
                    e for e in cena_props.get("efeitos") or [] if e is not efeito]
                pendentes.discard(eid)
                continue
            momento = float(efeito["t"])
            if _enq.inicio_visivel(cena_props, item) > momento + 0.5:
                pendentes.discard(eid)  # o alvo nunca entra a tempo
                continue
            indice = next((i for i, plano in enumerate(resolvidos)
                           if float(plano["ini"]) - 1e-6 <= momento
                           < float(plano["fim"]) - 1e-6), None)
            if indice is None:
                pendentes.discard(eid)
                continue
            plano = resolvidos[indice]
            if _cobertura_alvo(cena_props, plano, item, momento) >= 0.60:
                pendentes.discard(eid)
                continue
            if tentativas.get(eid, 0) >= 2:
                pendentes.discard(eid)  # nem o geral mostra: fica como está
                continue
            bruto = brutos[indice] if indice < len(brutos) else plano
            ini, fim = float(bruto["ini"]), float(bruto["fim"])
            tentativa = tentativas.get(eid, 0)
            if momento <= ini + 0.15 or momento >= fim - 0.15:
                # Só dá para mirar o alvo trocando o plano inteiro; se o medio
                # ainda não mostra >=60%, o plano abre para `geral`.
                if tentativa == 0:
                    bruto["enquadramento"] = "medio"
                    bruto["alvo"] = efeito["alvo"]
                else:
                    bruto["enquadramento"] = "geral"
                    bruto["alvo"] = None
                    bruto["quadro_inteiro"] = True
                bruto["mov"] = "parada"
                bruto.pop("respiro", None)
            else:
                # O punch do corte dura três frames. Abra o plano antes da ação.
                corte = round(momento - 4 / FPS, 3)
                bruto["fim"] = corte
                bruto.pop("respiro", None)
                brutos.insert(indice + 1, {
                    "ini": corte, "fim": round(fim, 3),
                    "enquadramento": "medio", "alvo": efeito["alvo"],
                    "mov": "parada",
                })
            tentativas[eid] = tentativa + 1
            resolvidos = _enq.resolver_planos(cena_props, brutos, intensidade)
            mudou = True
            break
        if not mudou:
            break
    return resolvidos


def _ajustar_planos_para_rostos(cena: dict, planos: list[dict]) -> list[dict]:
    """Reenquadra usando os quadros que o kit vai desenhar, inclusive o corte."""
    automatico = cena.get("composicao_auto")
    ajustados = []
    for plano in planos:
        alvo = _enq._item_alvo(cena, plano.get("alvo"))  # noqa: SLF001
        close = (plano["enquadramento"] in _enq.ENQUADRAMENTOS_COM_ROSTO
                 and alvo is not None and not alvo.get("deitado"))
        if not close and not automatico:
            ajustados.append(plano)
            continue
        tempos = tuple(_enq.tempos_do_plano(cena, plano))

        def rostos_em_quadro(candidato: dict, *, item=alvo, verificar_alvo=close,
                            instantes=tempos) -> bool:
            for t in instantes:
                camera = _enq.camera_no_instante(cena, candidato, t)
                if verificar_alvo and not _enq.rosto_alvo_em_quadro(item, *camera):
                    return False
                if automatico and _enq.rostos_na_banda(cena, *camera):
                    return False
            return True

        if rostos_em_quadro(plano):
            ajustados.append(plano)
            continue

        # Primeiro tenta manter o enquadramento original. Abre aos poucos
        # para compensar o zoom extra e reaplica os limites de foco do fundo.
        fx, fy = _enq.foco_do_alvo(cena, plano.get("alvo"), plano["enquadramento"])
        if plano.get("respiro"):
            fx, fy = plano["foco_x"], plano["foco_y"]
        for escala in (1.0, 0.98, 0.95, 0.90, 0.85, 0.75, 0.65, 0.50):
            candidato = dict(plano)
            for ponta in ("ini", "fim"):
                zoom = max(1.0, plano[f"zoom_{ponta}"] * escala)
                x, y = _enq.limitar_foco(fx, fy, zoom)
                candidato.update({f"zoom_{ponta}": round(zoom, 4),
                                  f"foco_x_{ponta}": round(x, 4),
                                  f"foco_y_{ponta}": round(y, 4)})
            if rostos_em_quadro(candidato):
                plano = candidato
                break
        else:
            if close or plano["enquadramento"] != "geral":
                bruto = {**plano, "enquadramento": "geral", "alvo": None, "mov": "parada"}
                bruto.pop("respiro", None)
                plano = _enq.resolver_planos(cena, [bruto], 0.0)[0]
        ajustados.append(plano)
    return ajustados


def _trechos_ate(ini: float, fim: float, maximo: float) -> list[tuple[float, float]]:
    """Divide [ini, fim] em trechos iguais, nenhum acima de `maximo`."""
    total = fim - ini
    if total <= 1e-6:
        return []
    n = max(1, math.ceil(total / maximo - 1e-9))
    passo = total / n
    trechos: list[tuple[float, float]] = []
    for k in range(n):
        a = ini + k * passo
        b = fim if k == n - 1 else a + passo
        trechos.append((round(a, 3), round(b, 3)))
    return trechos


def _dividir_respiro(plano: dict, cena_props: dict) -> list[dict]:
    """Respiro acima do teto: geral antes e o detalhe final de 1–2 s.

    O detalhe final conserva o zoom no ponto com conteúdo; o que vem antes vira
    geral (um só quando cabe em 4,5 s), sem sobra abaixo de 1 s e sem dois
    gerais seguidos para o mesmo respiro.
    """
    ini, fim = float(plano["ini"]), float(plano["fim"])
    total = round(fim - ini, 3)
    detalhe = min(RESPIRO_MAX_S, max(RESPIRO_MIN_S, round(total - RESPIRO_MAX_S, 3)))
    corte = round(fim - detalhe, 3)
    saida: list[dict] = []
    for a, b in _trechos_ate(ini, corte, DURACAO_PLANO_MAX_S):
        geral = {"ini": a, "fim": b, "mov": "parada",
                 "enquadramento": "geral", "alvo": None}
        saida.append(_enq.resolver_planos(cena_props, [geral], 0.0)[0])
    saida.append({**plano, "ini": corte, "fim": round(fim, 3)})
    return saida


def _limitar_planos(planos: list[dict], cena_props: dict | None = None) -> list[dict]:
    """Nada acima do teto (4,5 s) e respiro acima de 2 s: o excesso vira corte."""
    saida: list[dict] = []
    for plano in planos:
        ini, fim = float(plano["ini"]), float(plano["fim"])
        teto = RESPIRO_MAX_S if plano.get("respiro") else DURACAO_PLANO_MAX_S
        if fim - ini <= teto + 1e-6:
            saida.append(plano)
            continue
        if plano.get("respiro") and cena_props is not None:
            saida.extend(_dividir_respiro(plano, cena_props))
            continue
        atual = ini
        while fim - atual > teto + 1e-6:
            novo = {**plano, "ini": round(atual, 3), "fim": round(atual + teto, 3)}
            novo.pop("respiro", None)
            saida.append(novo)
            atual += teto
        saida.append({**plano, "ini": round(atual, 3), "fim": round(fim, 3)})
    # Sobras minúsculas (corte gerado pelo teto) se fundem ao próximo plano.
    final: list[dict] = []
    i = 0
    while i < len(saida):
        plano = saida[i]
        duracao = float(plano["fim"]) - float(plano["ini"])
        if duracao < 1.0 and i + 1 < len(saida):
            seguinte = saida[i + 1]
            alvo = seguinte.get("alvo")
            item = (_enq._item_alvo(cena_props, alvo)  # noqa: SLF001
                    if cena_props is not None and alvo else None)
            visivel = (item is None or _enq.inicio_visivel(cena_props, item)
                       <= float(plano["ini"]) + 1e-6)
            limite = RESPIRO_MAX_S if seguinte.get("respiro") else DURACAO_PLANO_MAX_S
            if visivel and float(seguinte["fim"]) - float(plano["ini"]) <= limite + 1e-6:
                final.append({**seguinte, "ini": plano["ini"]})
                i += 2
                continue
        final.append(plano)
        i += 1
    return final


def _planos_apos_saida(cena_props: dict, brutos: list[dict],
                       resolvidos: list[dict],
                       intensidade: float) -> list[dict]:
    """Figura que sai: o plano seguinte mira outra figura ou corta em 1,5 s."""
    itens: list[dict] = []
    if cena_props.get("mascote"):
        itens.append(cena_props["mascote"])
    itens.extend(cena_props.get("camadas") or [])
    saidas = [item for item in itens if item.get("sai_em") is not None]
    if not saidas:
        return resolvidos
    mudou = False
    for item in saidas:
        limite = float(item["sai_em"]) + 1.5
        for pos, plano in enumerate(resolvidos):
            if float(plano["fim"]) <= limite + 1e-6:
                continue
            if float(plano["ini"]) >= limite - 1e-6:
                # Planos seguintes já nascem sem a figura: só garante um alvo.
                continue
            outros = [c for c in itens
                      if c is not item
                      and (c.get("sai_em") is None
                           or float(c["sai_em"]) >= float(plano["fim"]) - 1e-6)
                      and _enq.inicio_visivel(cena_props, c) <= limite]
            bruto = brutos[pos]
            if outros:
                escolhido = outros[0]
                alvo = "mascote" if escolhido is cena_props.get("mascote") \
                    else str(escolhido.get("id") or escolhido.get("src"))
                if bruto.get("alvo") == alvo and bruto.get("enquadramento") == "medio":
                    continue
                bruto["enquadramento"] = "medio"
                bruto["alvo"] = alvo
                bruto["mov"] = "parada"
                bruto.pop("respiro", None)
            else:
                # Sem outra figura: o plano fica com no máximo 1,5 s da saída.
                bruto["fim"] = round(limite, 3)
                if pos + 1 < len(brutos):
                    brutos[pos + 1]["ini"] = round(limite, 3)
            mudou = True
            break
    if not mudou:
        return resolvidos
    return _enq.resolver_planos(cena_props, brutos, intensidade)


def montar_props(roteiro: dict, narracao: dict, estilo: str,
                 aspectos: dict[str, float] | None = None,
                 aspectos_mascote: dict[str, float] | None = None,
                 cauda_s: float = 0.0, saida: str | Path | None = None,
                 config: dict | None = None,
                 roleta: dict | None = None) -> dict:
    aspectos = aspectos or {}
    aspectos_mascote = aspectos_mascote or {}
    config = config if config is not None else template_atual()
    pasta_img = Path(saida) / "img" if saida is not None else None
    por_id = {cena["id"]: cena for cena in roteiro["cenas"]}
    com_poses = {asset["id"] for asset in roteiro["assets"] if asset.get("poses")}
    cenas = []
    duracao = round(narracao["duracao_s"] + cauda_s, 3)
    roleta_props = (_props_roleta(roleta, narracao, duracao)
                    if roleta else None)
    limite_roleta = (float(roleta_props["fim"])
                     if roleta_props and _numero(roleta_props.get("fim")) else None)
    for tempo in narracao["cenas"]:
        cena = por_id[tempo["id"]]
        palavras_cena = tempo["palavras"]
        alta = legenda_alta(cena, aspectos, aspectos_mascote)
        camadas_brutas = []
        for camada in cena.get("camadas") or []:
            base = ({**camada, "pose": camada.get("pose") or "parada"}
                    if camada["asset"] in com_poses else dict(camada))
            if (limite_roleta is not None and base.get("papel") == "monstro"
                    and tempo["ini"] < limite_roleta):
                aparece_word = _tempo_palavra(
                    palavras_cena, base.get("aparece_na_palavra"),
                    int(base.get("ocorrencia") or 1))
                if aparece_word is None or aparece_word < limite_roleta:
                    base["aparece_em"] = limite_roleta
                    base.pop("aparece_na_palavra", None)
            camadas_brutas.append((base, camada))
        camadas_props = [
            _camada_props(
                camada,
                _aspecto_da_camada(original, aspectos), palavras_cena,
            )
            for camada, original in camadas_brutas
        ]
        mascote_props = _mascote_props(cena.get("mascote"), aspectos_mascote,
                                       palavras_cena)
        fundo_png = (pasta_img / f"{cena['fundo']}.png"
                     if pasta_img is not None else None)
        if fundo_png is not None and not fundo_png.is_file():
            fundo_png = None
        planos_brutos = planos_da_cena(cena, palavras_cena, tempo["ini"], tempo["fim"],
                                       aspectos, aspectos_mascote,
                                       config=config, fundo_png=fundo_png)
        efeitos = _efeitos_props(cena, palavras_cena, tempo["ini"])
        if cena.get("composicao_auto"):
            efeitos = _efeitos_no_alvo(efeitos, camadas_props, mascote_props,
                                       tempo["ini"], tempo["fim"])
        transicao = cena.get("transicao_entrada", "corte")
        efeitos = _enq.limitar_flashes(efeitos, transicao)
        insercao = _insercao_props(cena.get("insercao"), cena, aspectos,
                                  aspectos_mascote, palavras_cena, tempo["ini"])
        if (insercao is not None and limite_roleta is not None
                and tempo["ini"] < limite_roleta):
            absoluto = tempo["ini"] + float(insercao["ini"])
            fim_absoluto = tempo["ini"] + float(insercao["fim"])
            if absoluto < limite_roleta - 1e-6:
                if fim_absoluto > limite_roleta + 0.05:
                    insercao["ini"] = round(limite_roleta - tempo["ini"], 3)
                else:
                    insercao = None
        if insercao and cena["insercao"].get("imagem") in com_poses:
            insercao["imagem"] = f"piloto/img/{cena['insercao']['imagem']}__parada.png"
        cena_props = {
            "id": tempo["id"],
            "ini": round(tempo["ini"], 3),
            "fim": round(tempo["fim"], 3),
            "fundo": f"piloto/img/{cena['fundo']}.png",
            "composicao_auto": bool(cena.get("composicao_auto")),
            "camadas": camadas_props,
            "mascote": mascote_props,
            "camera": {
                "mov": cena["camera"]["mov"],
                "intensidade": float(cena["camera"]["intensidade"]),
            },
            "planos": [],
            "transicao": transicao,
            "efeitos": efeitos,
            "particulas": cena.get("particulas", "nenhuma"),
            "brilho": cena.get("brilho"),
            "insercao": insercao,
            "legenda": {"y": LEGENDA_ALTA_Y if alta else LEGENDA_BAIXA_Y},
            "palavras_chave": list(cena.get("palavras_chave") or []),
        }
        if cena.get("composicao_auto"):
            _ajustar_composicao(cena_props)
            # Rosto que ficaria cortado entre 15% e 85% é encaixado no quadro
            # antes de resolver os planos (o QA continua igual e bloqueando).
            _encaixar_faces_no_quadro(cena_props)
            cena_props["legenda"] = {
                "y": LEGENDA_ALTA_Y if _legenda_alta_props(cena_props) else LEGENDA_BAIXA_Y}
        if cena.get("gancho"):
            cena_props["gancho"] = dict(cena["gancho"])
        cena_props["planos"] = _enq.resolver_planos(
            cena_props, planos_brutos, float(cena["camera"]["intensidade"]))
        if cena.get("composicao_auto"):
            # Efeito com alvo fora do quadro nunca passa: vira medio no alvo.
            cena_props["planos"] = _ajustar_planos_para_efeitos(
                cena_props, planos_brutos, cena_props["planos"],
                float(cena["camera"]["intensidade"]))
            # Figura que saiu: o plano seguinte mira outra figura ou corta em 1,5 s.
            cena_props["planos"] = _planos_apos_saida(
                cena_props, planos_brutos, cena_props["planos"],
                float(cena["camera"]["intensidade"]))
            # Teto de duração (o ajuste de alvo pode esticar um plano vizinho).
            cena_props["planos"] = _limitar_planos(cena_props["planos"], cena_props)
        cena_props["planos"] = _ajustar_planos_para_rostos(cena_props, cena_props["planos"])
        if cena.get("grama_frente"):
            cena_props["grama_frente"] = True
            cena_props["cor_grama"] = cena.get("cor_grama") or "#1f3324"
        if cena.get("reflexo_chao"):
            cena_props["reflexo_chao"] = True
        if cena.get("lanterna_tensao"):
            cena_props["lanterna_tensao"] = True
        if cena.get("chuva_no_fim"):
            cena_props["chuva_no_fim"] = True
        if cena.get("vinheta_fecha"):
            cena_props["vinheta_fecha"] = True
        if cena.get("loop_s") is not None:
            cena_props["loop_s"] = float(cena["loop_s"])
        for aviso in avisos_cruzamento(cena_props):
            print(f"aviso: {aviso}", flush=True)
        if cena.get("composicao_auto"):
            _avisar_poses_longas(cena_props)
        cenas.append(cena_props)
    if cauda_s > 0 and cenas:
        # A caveira fica 0,4 s além da fala; o loop escuro entra depois.
        caveira_s = cauda_s - float(cenas[-1].get("loop_s") or 0.0)
        cenas[-1]["fim"] = round(cenas[-1]["fim"] + max(0.0, caveira_s), 3)
        cenas[-1]["loop_s"] = float(cenas[-1].get("loop_s") or 0.0)
    props = {
        "estilo": estilo,
        "fps": FPS,
        "largura": LARGURA,
        "altura": ALTURA,
        "duracao_s": duracao,
        "audio": "piloto/mix.mp3",
        "palavras": narracao["palavras"],
        "cenas": cenas,
    }
    if roleta_props:
        props["roleta"] = roleta_props
    if narracao.get("provedor_tts"):
        # Provedor efetivo da narração (o template pedir gemini não basta: um
        # 429 pode ter caído para o Edge). Fica no props para a telemetria.
        props["tts"] = {
            "provedor": narracao["provedor_tts"],
            "voz": narracao.get("voz_tts"),
            "fallback": narracao.get("fallback_tts"),
            "ppm": narracao.get("ppm"),
        }
    if cenas and float(cenas[-1].get("loop_s") or 0.0) > 0:
        # Loop exato: os últimos `loop_s` repetem o 1º quadro do vídeo, congelado
        # (o kit desenha a 1ª cena no frame 0 por cima do fim).
        props["loop"] = {"cena": cenas[0]["id"], "frame": 0}
    return props


def resumo_para_snapshot(props: dict) -> dict:
    """Campos principais das props, para comparar versões do piloto."""
    snap = {
        "duracao_s": props["duracao_s"],
        "palavras_total": len(props["palavras"]),
        "palavras_sha": hashlib.sha256(
            json.dumps(props["palavras"], ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode()).hexdigest()[:16],
        "cenas": [],
    }
    for cena in props["cenas"]:
        snap["cenas"].append({
            "id": cena["id"],
            "fundo": cena["fundo"],
            "transicao": cena["transicao"],
            "camera": cena["camera"],
            "particulas": cena["particulas"],
            "brilho": cena["brilho"] and {k: cena["brilho"][k]
                                          for k in ("x", "y", "raio", "pisca")},
            "legenda_y": cena["legenda"]["y"],
            "grama_frente": cena.get("grama_frente", False),
            "vinheta_fecha": cena.get("vinheta_fecha", False),
            "loop_s": cena.get("loop_s"),
            "planos": [
                [p["enquadramento"], p["alvo"], p["mov"], round(p["zoom"], 3),
                 round(p["ini"], 3), round(p["fim"], 3)]
                for p in cena["planos"]
            ],
            "mascote": cena["mascote"] and {
                "src": cena["mascote"]["src"],
                "pose": cena["mascote"]["pose"],
                "expressao": cena["mascote"]["expressao"],
                "x": cena["mascote"]["x"],
                "olhando": cena["mascote"]["olhando"],
            },
            "camadas": [
                {
                    "id": c["id"], "plano": c["plano"], "x": c["x"], "y": c["y"],
                    "altura": c["altura"], "entrada": c["entrada"],
                    "anim": c["anim"], "z": c["z"],
                    "aparece_em": c.get("aparece_em"),
                    "silhueta": c.get("silhueta", False),
                }
                for c in cena["camadas"]
            ],
            "efeitos": [[e["tipo"], round(e["t"], 3), e["alvo"]]
                        for e in cena["efeitos"]],
            "insercao": cena["insercao"] and {
                "tipo": cena["insercao"]["tipo"],
                "titulo": cena["insercao"]["titulo"],
                "ini": cena["insercao"]["ini"],
                "fim": cena["insercao"]["fim"],
                "largura": cena["insercao"]["largura"],
            },
        })
    return snap


# --------------------------------------------------------------------------
# kit + render
# --------------------------------------------------------------------------
def montar_kit(saida: Path) -> Path:
    """Copia o kit (sem node_modules) e liga o node_modules do worktree."""
    from dramamuse import remotion_m4

    origem = Path(remotion_m4.KIT_DIR)
    if not (origem / "node_modules").is_dir():
        print("kit: npm ci na origem", flush=True)
        subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=origem, check=True)
    destino = saida / "kit"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(
        origem, destino,
        ignore=shutil.ignore_patterns("node_modules", ".remotion"),
    )
    (destino / "node_modules").symlink_to(origem / "node_modules", target_is_directory=True)
    public = destino / "public" / "piloto"
    (public / "img").mkdir(parents=True, exist_ok=True)
    for png in sorted((saida / "img").glob("*.png")):
        shutil.copy2(png, public / "img" / png.name)
    shutil.copy2(saida / "audio" / "mix.mp3", public / "mix.mp3")
    return destino


def _composicao_existe(kit: Path) -> bool:
    pasta = kit / "src" / "piloto"
    if not (pasta / "index.ts").is_file():
        return False
    return any(
        "PilotoRecortes" in arquivo.read_text(encoding="utf-8", errors="ignore")
        for arquivo in pasta.rglob("*") if arquivo.is_file()
    )


def renderizar(kit: Path, saida: Path, props: Path, estilo: str,
               concorrencia: int = 2, browser_executable: str | None = None) -> bool:
    if not _composicao_existe(kit):
        print(f"render {estilo}: composição PilotoRecortes ainda não existe; pulando",
              flush=True)
        return False
    mp4 = saida / f"piloto_{estilo}.mp4"
    comando = [
        "npx", "remotion", "render", "src/piloto/index.ts", "PilotoRecortes",
        str(mp4), f"--props={props}", f"--concurrency={concorrencia}",
        "--codec=h264", "--pixel-format=yuv420p", "--crf=20",
        "--max-rate=3900k", "--buffer-size=5000k",
    ]
    if browser_executable:
        comando.append(f"--browser-executable={browser_executable}")
    print(f"render {estilo}: {' '.join(comando)}", flush=True)
    subprocess.run(comando, cwd=kit, check=True)
    return True


# --------------------------------------------------------------------------
# entrada
# --------------------------------------------------------------------------
def _carregar_ambiente() -> None:
    """Chaves de /projetos/dramaMuse-dados/.env, como o pipeline (sem imprimir)."""
    from dramamuse import utils

    dados = os.environ.get("DRAMAMUSE_DADOS", "/projetos/dramaMuse-dados")
    env = Path(dados) / ".env"
    utils.carregar_dotenv(str(env) if env.is_file() else None)


def _juiz_estilo_padrao(imagem: str | Path, referencia: str | Path, *,
                        sujeito: str | None = None):
    """Juiz de visão barato do repo (Gemini) para comparar recorte e mascote."""
    from dramamuse.qa_estilo import avaliar
    return avaliar(imagem, referencia, sujeito=sujeito)


def executar(roteiro_caminho: str | Path, saida: str | Path,
             dry_run: bool = False, so_props: bool = False,
             estilos: tuple[str, ...] = ("recortes", "silhueta"),
             concorrencia: int = 2,
             browser_executable: str | None = None,
             mascote_dir: str | Path | None = None,
             sfx_dir: str | Path | None = None,
             qa_aviso: bool = False, qa_frames: int = 0, *,
             episodio: str | None = None,
             duracao_formato: tuple[float, float] | None = None,
             gerar_imagem: Callable[[str, Path, str], bool] | None = None,
             juiz_estilo=None, custo: dict | None = None) -> dict:
    roteiro = carregar_roteiro(roteiro_caminho)
    _exigir(isinstance(roteiro, dict), "roteiro precisa ser um objeto JSON")
    if "template" in roteiro:
        _exigir(isinstance(roteiro["template"], str) and bool(roteiro["template"].strip()),
                "template inválido: informe o caminho do arquivo")
    saida = Path(saida).resolve()
    minimo = roteiro_e_minimo(roteiro)
    roleta_props: dict | None = None
    roleta = roteiro.get("roleta")
    if roleta is not None:
        _exigir(minimo, "roleta exige roteiro mínimo")
        _exigir(isinstance(roleta, dict), "roleta deve ser objeto")
        roteiro, roleta_props = _resolver_roleta(roteiro, saida)
    caminho_template = roteiro.get("template", TEMPLATE_PADRAO if minimo else None)
    template = aplicar_template(carregar_template(
        caminho_template, base=Path(roteiro_caminho).resolve().parent))
    if minimo:
        roteiro = gerar_roteiro_rico(roteiro, template)
    validar_roteiro(roteiro)
    if not dry_run:
        _carregar_ambiente()
        if os.getenv("DRAMAMUSE_TTS_PROVEDOR", "").strip():
            from dramamuse import tts
            template = _template_para_provedor(template, tts.provedor_tts_en())

    mascote_dir = PASTA_MASCOTE_PADRAO if mascote_dir is None else mascote_dir
    sfx_dir = PASTA_SFX_PADRAO if sfx_dir is None else sfx_dir

    saida.mkdir(parents=True, exist_ok=True)
    if roleta_props:
        _gravar_escolha(saida, roleta, roleta_props["escolhida"]["id"],
                        retomada=(saida / ROLETA_ARQUIVO).exists())
    print(f"roteiro: {roteiro.get('titulo', '')!r} "
          f"({len(roteiro['assets'])} assets, {len(roteiro['cenas'])} cenas)", flush=True)

    fim_cfg = template.get("fim") or {}
    cauda_s = 0.0
    if minimo:
        # Fala → 0,4 s de caveira + escuro → loop exato no 1º quadro do gancho.
        cauda_s = (float(fim_cfg.get("caveira_s", 0.4))
                   + float(fim_cfg.get("loop_s", 0.4)))
    if duracao_formato is not None:
        minimo_s, maximo_s = duracao_formato
        template = {**template, "janela_narracao_s": (
            minimo_s - cauda_s, maximo_s - cauda_s - 1 / FPS)}
    narracao = preparar_narracao(roteiro, saida, dry_run, template)
    mix = preparar_mix(roteiro, narracao, saida, sfx_dir=sfx_dir,
                       template=template, cauda_s=cauda_s, dry_run=dry_run)
    narracao["audio"] = mix["audio"]
    imagens = preparar_imagens(
        roteiro, saida, dry_run, gerar_imagem=gerar_imagem,
        juiz_estilo=(juiz_estilo if (juiz_estilo is not None or dry_run)
                     else _juiz_estilo_padrao),
        mascote_dir=mascote_dir, custo=custo)
    aspectos_mascote = preparar_mascotes(saida, mascote_dir, dry_run)
    aspectos = _aspectos_assets(roteiro, saida)
    print(f"narração: {narracao['duracao_s']:.2f}s; imagens: "
          f"{imagens['geradas']} gerada(s), {imagens['reusadas']} reaproveitada(s), "
          f"{imagens.get('reutilizadas', 0)} da biblioteca", flush=True)

    props_paths: dict[str, Path] = {}
    for estilo in estilos:
        props = montar_props(roteiro, narracao, estilo, aspectos, aspectos_mascote,
                             cauda_s=cauda_s, saida=saida, config=template,
                             roleta=roleta_props)
        caminho = saida / f"props_{estilo}.json"
        with caminho.open("w", encoding="utf-8") as arquivo:
            json.dump(props, arquivo, ensure_ascii=False, indent=2, allow_nan=False)
        props_paths[estilo] = caminho
        stats = estatisticas_planos(props)
        corpo = _corpo_do_monstro(roteiro)
        nome_monstro = (_nome_proprio(corpo, template)
                        or _nome_de_exibicao(corpo, template)) if corpo else None
        cenas_monstro = tuple(
            cena["id"] for cena in roteiro["cenas"]
            if corpo and any((camada.get("id") or camada.get("asset")) == corpo["id"]
                             for camada in cena.get("camadas") or []))
        silbon = (estatisticas_planos(props, cenas_monstro)
                  if cenas_monstro else {"media": 0.0})
        print(f"props {estilo}: {caminho}", flush=True)
        print(f"planos {estilo}: {stats['total']} planos; média "
              f"{stats['media']:.2f}s; maior {stats['maior']:.2f}s", flush=True)
        print(f"planos {estilo} com o {nome_monstro or 'monstro'}: média "
              f"{silbon['media']:.2f}s (meta ≤ 3,50s)", flush=True)
        if minimo:
            metricas = metricas_do_diretor(props, roteiro)
            print(f"diretor {estilo}: {metricas['planos']} planos; média "
                  f"{metricas['media_plano_s']:.2f}s; monstro antes da revelação "
                  f"{metricas['monstro_antes_da_revelacao']}; cruzamentos "
                  f"{metricas['cruzamentos']}; sfx {metricas['sfx']}; "
                  f"transições {metricas['transicoes']}", flush=True)
            print(f"idade do template: {template.get('id', '?')} "
                  f"v{template.get('versao', '?')}", flush=True)

    resultado = {"props": props_paths, "narracao": narracao, "imagens": imagens,
                 "mix": mix, "renders": {}, "roteiro": roteiro, "template": template,
                 "qa_estilo": imagens.get("qa_estilo")}

    # QA de enquadramento em todo episódio (regras 1-4; frames opcionais).
    import qa_enquadramento as _qa
    problemas: list[str] = []
    for estilo, caminho in props_paths.items():
        props = json.loads(caminho.read_text(encoding="utf-8"))
        problemas += [f"[{estilo}] {erro}" for erro in _qa.validar_props(props)]
        for aviso in _qa.avisos_props(props):
            print(f"qa: aviso [{estilo}] {aviso}", flush=True)
    if problemas:
        for erro in problemas:
            print(f"qa: {erro}", flush=True)
        if not qa_aviso:
            raise RuntimeError(
                f"QA de enquadramento falhou em {len(problemas)} ponto(s)")
    else:
        print("qa: enquadramento ok (regras 1-4)", flush=True)
    falha_frames = False
    if qa_frames:
        relatorio = _qa.qa_frames(
            json.loads(props_paths[estilos[0]].read_text(encoding="utf-8")),
            saida, qa_frames, concorrencia=concorrencia,
            props_path=props_paths[estilos[0]])
        print(f"qa frames: {relatorio['total']} stills; "
              f"{relatorio['com_erro']} com erro; folha {relatorio['folha']}",
              flush=True)
        resultado["qa_frames"] = relatorio
        falha_frames = bool(relatorio["erros"])
        if falha_frames and not qa_aviso:
            raise RuntimeError(
                f"QA de frames falhou em {relatorio['com_erro']} still(s)")

    # Só com TODOS os QAs do episódio aprovados (enquadramento, frames e juiz
    # de estilo) o que foi gerado vira biblioteca e os usos são registrados.
    if not dry_run:
        _biblioteca_apos_qa(roteiro, imagens, saida,
                            _slug_episodio(episodio, saida),
                            problemas=problemas, falha_frames=falha_frames)

    if so_props:
        return resultado

    kit = montar_kit(saida)
    renders = {
        estilo: renderizar(kit, saida, props_paths[estilo], estilo,
                           concorrencia=concorrencia,
                           browser_executable=browser_executable)
        for estilo in estilos
    }
    resultado["renders"] = renders
    if not dry_run and renders:
        from dramamuse.contrato import EN_FOLCLORE
        from dramamuse.templates.animado import normalizar_loudness

        for estilo, gerado in renders.items():
            if gerado:
                normalizar_loudness(saida / f"piloto_{estilo}.mp4", EN_FOLCLORE)
    return resultado


def _parse_estilos(valor: str) -> tuple[str, ...]:
    if valor == "ambos":
        return ("recortes", "silhueta")
    return (valor,)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--roteiro", default="piloto/silbon.json")
    parser.add_argument("--saida", default="/root/piloto-recortes")
    parser.add_argument("--dry-run", action="store_true",
                        help="sem rede e sem gasto: placeholders + silêncio")
    parser.add_argument("--so-props", action="store_true",
                        help="para depois de gravar os props (não renderiza)")
    parser.add_argument("--estilo", choices=("recortes", "silhueta", "ambos"),
                        default="ambos")
    parser.add_argument("--concorrencia", type=int, default=2,
                        help="concorrência do npx remotion render (padrão 2)")
    parser.add_argument("--browser-executable", default=None,
                        help="repassado ao npx remotion render")
    parser.add_argument("--mascote-dir", default=None,
                        help="pasta com as 9 poses do mascote em PNG (config manda)")
    parser.add_argument("--sfx-dir", default=None,
                        help="pasta com os SFX/ambientes reais (config manda)")
    parser.add_argument("--qa-aviso", action="store_true",
                        help="QA de enquadramento só avisa (não falha)")
    parser.add_argument("--qa-frames", type=int, default=0,
                        help="renderiza N stills reais do QA (um por plano, até N)")
    args = parser.parse_args(argv)

    executar(
        args.roteiro, args.saida,
        dry_run=args.dry_run,
        so_props=args.so_props,
        estilos=_parse_estilos(args.estilo),
        concorrencia=max(1, args.concorrencia),
        browser_executable=args.browser_executable,
        mascote_dir=args.mascote_dir,
        sfx_dir=args.sfx_dir,
        qa_aviso=args.qa_aviso,
        qa_frames=max(0, args.qa_frames),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
