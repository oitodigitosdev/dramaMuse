"""Composicao deterministica do `src/Episode.tsx` a partir do plano visual.

Puro Python (json + constantes do dominio), sem PIL, requests, node ou render:
recebe o plano e o manifest de assets e devolve o TSX. Extraido de
`remotion_m4`; la os nomes seguem reexportados para os clientes antigos.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from .plano_visual import GRAFICOS_VALIDOS, SFX_VALIDOS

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
# Rodada 11: o close do FUNDO em tela cheia saiu (ampliado virava textura
# abstrata que nao contava historia). O corte agora e sempre sobre a FIGURA:
# punch (close do proprio recorte ancorado no rosto/topo do bbox do alfa),
# lado e espelho. Nada de flash nem escurecimento.
INTERVALO_MAX_SEM_CORTE_S = 3.6
MARGEM_CORTE_BATIDA = 15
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
# Corpo cortado flutuando: a base visivel do alfa ate esta distancia do chao
# do palco nao esta apoiada — o reenquadro ganha sombra gradual inferior local.
DISTANCIA_BASE_FLUTUANTE = 24.0
# Tokens direcionais de identidade (sinal trocado pelo espelho: cicatriz de um
# lado, pinta num olho, mao que carrega o objeto).
_TOKENS_DIRECIONAIS = frozenset({
    "left", "right", "esquerda", "direita", "esquerdo", "direito",
})
_PALAVRAS_LIGACAO = frozenset({
    "the", "a", "an", "of", "for", "in", "on", "to", "and", "or", "but", "with",
    "at", "by", "from", "that", "is", "was", "were", "her", "his", "its", "their",
})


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


def _norm_direcao(valor: Any) -> str:
    """Normaliza texto do contrato de direcao como o validador (sem acento)."""
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto.lower()).strip()


def _intervalo_sobrepoe(
    inicio: int, fim: int, intervalos: list[tuple[int, int]],
) -> bool:
    return any(ini < fim and inicio < fim_iv for ini, fim_iv in intervalos)


def _resumo_direcao(plano: dict[str, Any]) -> dict[str, Any]:
    """Resumo read-only do contrato novo (`direcao`, worker 185126).

    Le `entidades[].fases[].recortes`, `entidade`/`fase`/`objetos` por recorte,
    `gancho` (+`retorno`), `ancoras` e `acoes_decisivas` (preparo/contato/
    resultado). Plano legado SEM `direcao` devolve `atual=False` e conjuntos
    vazios: espelho, loop do fecho e apoio seguem o comportamento historico.

    `sensivel`: recorte cuja identidade tem lado — ficha/roupa/acessorio fixo
    com token direcional, qualquer acessorio fixo, ou objeto carregado numa
    mao (esquerda/direita). Espelhar inverte esses sinais.
    `intervalos_criticos`: gancho/retorno, ancoras e preparo/contato/resultado
    das acoes decisivas. `intervalos_fecho`: resultado, contato e retorno.
    """
    vazio: dict[str, Any] = {
        "atual": False,
        "entidade_por_recorte": {},
        "fase_por_recorte": {},
        "sensivel": set(),
        "intervalos_criticos": [],
        "intervalos_fecho": [],
    }
    if not isinstance(plano, dict):
        return vazio
    direcao = plano.get("direcao")
    if not isinstance(direcao, dict):
        return vazio
    recortes = {
        str(r["id"]): r for r in (plano.get("recortes") or [])
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    entidades = {
        str(e["id"]): e for e in (direcao.get("entidades") or [])
        if isinstance(e, dict) and isinstance(e.get("id"), str)
    }
    entidade_por_recorte: dict[str, str] = {}
    fase_por_recorte: dict[str, str] = {}
    for eid, ent in entidades.items():
        for fase in ent.get("fases") or []:
            if not isinstance(fase, dict):
                continue
            for rid in fase.get("recortes") or []:
                if isinstance(rid, str):
                    entidade_por_recorte.setdefault(rid, eid)
                    if isinstance(fase.get("nome"), str):
                        fase_por_recorte.setdefault(rid, fase["nome"])
    # Os campos do proprio recorte vencem o mapa das fases (o validador exige
    # que coincidam; na montagem nao se revalida, so se le).
    for rid, recorte in recortes.items():
        if isinstance(recorte.get("entidade"), str) and recorte["entidade"]:
            entidade_por_recorte[rid] = recorte["entidade"]
        if isinstance(recorte.get("fase"), str) and recorte["fase"]:
            fase_por_recorte[rid] = recorte["fase"]

    def _mao_direcional(recorte: dict[str, Any]) -> bool:
        for item in recorte.get("objetos") or []:
            mao = item.get("mao") if isinstance(item, dict) else None
            if mao in ("esquerda", "direita"):
                return True
        return False

    sensivel: set[str] = set()
    for rid, eid in entidade_por_recorte.items():
        ent = entidades.get(eid) or {}
        fixos = [
            str(v) for v in (ent.get("acessorios_fixos") or [])
            if isinstance(v, str) and v.strip()
        ]
        textos = " ".join(
            [str(ent.get("ficha") or ""), str(ent.get("roupa") or ""), *fixos]
        )
        direcional = bool(set(_norm_direcao(textos).split()) & _TOKENS_DIRECIONAIS)
        recorte = recortes.get(rid) or {}
        if fixos or direcional or _mao_direcional(recorte):
            sensivel.add(rid)

    criticos: list[tuple[int, int]] = []
    fecho: list[tuple[int, int]] = []

    def _intervalo(dono: Any) -> tuple[int, int] | None:
        if not isinstance(dono, dict):
            return None
        ini, fim = dono.get("inicio_frame"), dono.get("fim_frame")
        if isinstance(ini, int) and isinstance(fim, int) and fim > ini:
            return (ini, fim)
        return None

    gancho = direcao.get("gancho") if isinstance(direcao.get("gancho"), dict) else {}
    for dono in (gancho, gancho.get("retorno") if isinstance(gancho, dict) else None):
        iv = _intervalo(dono)
        if iv:
            criticos.append(iv)
            if dono is (gancho.get("retorno") if isinstance(gancho, dict) else None):
                fecho.append(iv)
    for ancora in direcao.get("ancoras") or []:
        iv = _intervalo(ancora)
        if iv:
            criticos.append(iv)
    for acao in direcao.get("acoes_decisivas") or []:
        if not isinstance(acao, dict):
            continue
        for chave in ("preparo", "resultado"):
            iv = _intervalo(acao.get(chave))
            if iv:
                criticos.append(iv)
                if chave == "resultado":
                    fecho.append(iv)
        contato = acao.get("contato")
        frame = contato.get("frame") if isinstance(contato, dict) else None
        if isinstance(frame, int) and not isinstance(frame, bool):
            criticos.append((frame, frame + 1))
            fecho.append((frame, frame + 1))
    return {
        "atual": True,
        "entidade_por_recorte": entidade_por_recorte,
        "fase_por_recorte": fase_por_recorte,
        "sensivel": sensivel,
        "intervalos_criticos": criticos,
        "intervalos_fecho": fecho,
    }


def _objetos_por_recorte(plano: dict[str, Any]) -> dict[str, set[str]]:
    """Nomes normalizados dos objetos carregados por recorte (contrato)."""
    saida: dict[str, set[str]] = {}
    for recorte in (plano or {}).get("recortes") or []:
        if not isinstance(recorte, dict) or not isinstance(recorte.get("id"), str):
            continue
        nomes: set[str] = set()
        for item in recorte.get("objetos") or []:
            nome = item.get("nome") if isinstance(item, dict) else item
            if isinstance(nome, str) and nome.strip():
                nomes.add(_norm_direcao(nome))
        if nomes:
            saida[recorte["id"]] = nomes
    return saida


def _filtrar_apoio_duplicado(
    rid_principal: str,
    apoio: list[Any],
    objetos_por_recorte: dict[str, set[str]] | None = None,
) -> list[str]:
    """Apoio nunca repete a figura principal, outro apoio ou o mesmo objeto.

    Duplicado por id (legado incluso) ou por objeto carregado normalizado
    (contrato novo): o primeiro a aparecer fica, os demais nao entram.
    """
    objetos_por_recorte = objetos_por_recorte or {}
    vistos: set[str] = set()
    nomes = set(objetos_por_recorte.get(rid_principal, set()))
    saida: list[str] = []
    for bruto in apoio or []:
        aid = str(bruto)
        if not aid or aid == rid_principal or aid in vistos:
            continue
        nomes_aid = objetos_por_recorte.get(aid, set())
        if nomes_aid & nomes:
            continue
        vistos.add(aid)
        nomes.update(nomes_aid)
        saida.append(aid)
    return saida


def _normalizar_contagem(
    rotulos_brutos: Any, valor_bruto: Any,
) -> tuple[list[str], int | None]:
    """Grafico `contagem` coerente apesar do kit (so exibe `rotulos[0]`).

    O `ExplainerGraphic` do kit anima o numero ate `valor` e imprime apenas
    o PRIMEIRO rotulo: `valor=2, rotulos=[FIRST, SECOND]` virava "2 / FIRST".
    Como nao ha prop para sequencia de rotulos, suprimimos os rotulos e
    geramos o valor estatico coerente: inteiro positivo do `valor` quando
    numerico, senao a quantidade de rotulos sequenciais do plano. Sem nenhum
    dos dois, devolve `( [], None)` e o grafico nao entra. Vale tambem para
    plano legado (sem `direcao`): o kit e o mesmo.
    """
    rotulos = [
        str(r).strip() for r in (rotulos_brutos or [])
        if isinstance(r, str) and str(r).strip()
    ] if isinstance(rotulos_brutos, (list, tuple)) else []
    alvo: int | None = None
    if isinstance(valor_bruto, bool):
        alvo = None
    elif isinstance(valor_bruto, int) and valor_bruto > 0:
        alvo = valor_bruto
    elif isinstance(valor_bruto, float) and valor_bruto > 0 and float(valor_bruto).is_integer():
        alvo = int(valor_bruto)
    elif isinstance(valor_bruto, str):
        achado = re.search(r"\d+", valor_bruto)
        if achado and int(achado.group()) > 0:
            alvo = int(achado.group())
    if alvo is None and rotulos:
        alvo = len(rotulos)
    return ([], alvo)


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


def _precisa_sombra_inferior(sticker: dict[str, Any]) -> bool:
    """True quando o alfa termina cortado e a base visivel flutua sem apoio.

    A caixa do sticker e a do bbox do alfa: se a base dela fica a mais de
    `DISTANCIA_BASE_FLUTUANTE` do chao do palco, a figura termina numa linha
    horizontal no meio do quadro (punch fechado no tronco, heroi alto demais
    para as faixas). Recorte de fundo (`background`, respiro de profundidade)
    e heroi apoiado na base nao levam a sombra.
    """
    if sticker.get("background"):
        return False
    try:
        base = float(sticker["y"]) + float(sticker["height"]) / 2
    except (KeyError, TypeError, ValueError):
        return False
    return base < FAIXA_PALCO_BASE - DISTANCIA_BASE_FLUTUANTE


def _jsx_sombra_inferior(
    sticker: dict[str, Any], z_index: int | None = None,
) -> str:
    """Vinheta/sombra gradual inferior local (CSS) sob o corte horizontal.

    Faixa de 30% da altura do sticker, ancorada na base visivel, com
    gradiente transparente -> preto. Nao tenta seguir rotacao/flutuacao do
    kit (amplitude pequena frente ao degradê suave), so ancora a borda
    cortada no palco em vez de deixa-la flutuando seca.
    """
    if not _precisa_sombra_inferior(sticker):
        return ""
    largura = float(sticker["width"])
    altura = float(sticker["height"])
    esquerda = float(sticker["x"]) - largura / 2
    faixa = max(1.0, altura * 0.30)
    topo = float(sticker["y"]) + altura / 2 - faixa
    z = int(sticker["zIndex"]) if z_index is None else int(z_index)
    return (
        '\n          <div data-sombra-inferior="true" style={{'
        f' position: "absolute", left: {esquerda:.2f}, top: {topo:.2f},'
        f' width: {largura:.2f}, height: {faixa:.2f}, zIndex: {z},'
        ' pointerEvents: "none",'
        ' background: "linear-gradient(to top, rgba(0,0,0,0.55) 0%,'
        ' rgba(0,0,0,0) 100%)" }} />'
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
        # Contrato novo: espelhar inverte sinais de identidade (cicatriz/pinta
        # de um lado, acessorio fixo, objeto numa mao) e, em plano critico
        # (gancho/ancora/acao decisiva), ainda repetiria a figura espelhada.
        # O gerador marca `_identidade_sensivel`/`_plano_critico` no heroi;
        # sem a marca (legado) o espelho historico segue valendo.
        if sticker.get("_identidade_sensivel") or sticker.get("_plano_critico"):
            return None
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
        # Punch e lado so valem se a mudanca for grande o bastante para o
        # `scdet` (threshold 10) enxergar: sem isso o trecho fica sem corte e
        # estoura o intervalo maximo do `--verificar`. O punch fecha o bbox do
        # alfa no rosto (zoom de conteudo), entao vale mesmo com a caixa visivel
        # presa nas zonas; o lado precisa deslocar ou crescer de verdade.
        if tentativa == "punch":
            # A troca do alphaBox (close do rosto) ja e um corte real, mesmo
            # quando a caixa visivel quase nao muda porque o heroi ja ocupa a
            # faixa livre. Aceitar ANTES do bloqueio de caixa igual (o
            # comentario acima ja descrevia isso).
            if (
                not caixa.get("alphaBox")
                or caixa.get("alphaBox") == (anterior or sticker).get("alphaBox")
            ):
                continue
            return caixa, tentativa
        # Dois cortes seguidos com a mesma caixa seriam um nao-corte.
        if caixa_anterior is not None:
            nova = _caixa_visivel(caixa)
            if (abs(nova[0] - caixa_anterior[0]) < 6
                    and abs(nova[2] - caixa_anterior[2]) < 6
                    and abs(nova[1] - caixa_anterior[1]) < 6
                    and abs(nova[3] - caixa_anterior[3]) < 6):
                continue
        if tentativa == "lado":
            nova = _caixa_visivel(caixa)
            referencia = _caixa_visivel(anterior) if anterior else _caixa_visivel(sticker)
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
        + _jsx_sombra_inferior(sticker, z_index)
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
    # Corte seco de verdade: o reenquadro (punch/lado/espelho) NAO leva
    # `continuous`/`from*` nem animacao de entrada. O kit tratava o FLIP de si
    # mesmo (from* == caixa nova) com a caixa anterior clampada e deslizava por
    # spring, divergindo do cortes_montagem.json. Sem `continuous` o recorte
    # nasce na caixa nova e o corte e instantaneo.
    if reframe:
        # `from="none"` desliga a animacao de entrada do kit (sem deslize nem
        # zoom inicial); o trecho aparece direto na caixa nova.
        props_entrada = (
            '            from="none"\n'
            "            enterFrame={0}\n"
        )
    else:
        props_entrada = (
            f'            from="{sticker["from"]}"\n'
            "            enterFrame={0}\n"
            "            continuous={true}\n"
            f"            fromX={{{sticker['x']}}}\n"
            f"            fromY={{{sticker['y']}}}\n"
            f"            fromWidth={{{sticker['width']}}}\n"
            f"            fromHeight={{{sticker['height']}}}\n"
        )
    return (
        "          <CutoutSticker\n"
        f"            src={{{json.dumps(sticker['src'], ensure_ascii=False)}}}\n"
        f"            x={{{sticker['x']}}}\n"
        f"            y={{{sticker['y']}}}\n"
        f"            width={{{sticker['width']}}}\n"
        f"            height={{{sticker['height']}}}" + props_alfa + props_espelho + "\n"
        + props_entrada
        + f"            rotateDeg={{{float(sticker.get('rotateDeg') or 0)}}}\n"
        f"            floatAmp={{{sticker.get('floatAmp', 8)}}}\n"
        f"            zIndex={{{sticker['zIndex']}}}" + props_plano + props_reframe + "\n"
        f"            cameraFrames={{{camera_frames}}}\n"
        f"            cameraStart={{{camera_start}}}\n"
        "          />"
        + _jsx_sombra_inferior(sticker)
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
    # Apoio duplicado (mesma figura do heroi ou repetida) nao entra: sem
    # duplicar a figura no palco nem o entulho de composicao ele gera.
    apoio = _filtrar_apoio_duplicado(rid, list(batida.get("apoio") or []))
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
    alpha_box: tuple[float, float, float, float] | None = None
    virada: bool = False

    def assinatura(self) -> tuple[Any, ...]:
        """(recorte, caixa arredondada x/y/w/h, espelho, alphaBox) do heroi."""
        return (
            self.recorte_id,
            round(float(self.caixa[0]), 2),
            round(float(self.caixa[1]), 2),
            round(float(self.caixa[2]), 2),
            round(float(self.caixa[3]), 2),
            bool(self.espelhado),
            self.alpha_box,
        )


def _dados_do_heroi(
    stickers: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None,
) -> tuple[
    str,
    tuple[float, float, float, float],
    bool,
    tuple[float, float, float, float] | None,
]:
    """(recorte, caixa x/y/largura/altura, espelho, alphaBox) do heroi."""
    if not stickers:
        return ("", (0.0, 0.0, 0.0, 0.0), False, None)
    heroi = stickers[0]
    alfa = heroi.get("alphaBox")
    caixa_alfa: tuple[float, float, float, float] | None = (
        (
            round(float(alfa[0]), 5),
            round(float(alfa[1]), 5),
            round(float(alfa[2]), 5),
            round(float(alfa[3]), 5),
        )
        if alfa else None
    )
    return (
        str(heroi.get("_id") or ""),
        (
            round(float(heroi.get("x") or 0.0), 2),
            round(float(heroi.get("y") or 0.0), 2),
            round(float(heroi.get("width") or 0.0), 2),
            round(float(heroi.get("height") or 0.0), 2),
        ),
        bool(heroi.get("espelhado")),
        caixa_alfa,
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
    ids_ameaca = {
        str(item.get("id"))
        for item in (plano.get("recortes") or [])
        if isinstance(item, dict) and item.get("ameaca") is True
    }
    # Contrato novo (direcao): so leitura. Sem `direcao` fica o resumo vazio
    # e todas as travas de identidade/fecho/apoio-por-objeto ficam inertes.
    resumo_direcao = _resumo_direcao(plano)
    objetos_por_recorte = _objetos_por_recorte(plano)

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

        ultima_variante: str | None = None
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
            recorte_trocado_no_fecho = False
            batida_layout = batida
            # Fecho que mostra a ameaca (revelacao/close_rosto) e intocavel:
            # nao repete o enquadramento da abertura nem perde o rosto da
            # ameaca para o protagonista. O loop so vale para o fecho comum.
            fecho_mostra_ameaca = (
                eh_fecho
                and str(batida.get("recorte") or "") in ids_revelacao
            )
            recorte_batida = str(batida.get("recorte") or "")
            recorte_primeiro = (
                str(primeira_batida_plano.get("recorte") or "")
                if isinstance(primeira_batida_plano, dict) else ""
            )
            # O loop do fecho comum nao pode trocar a acao final de um
            # personagem pela ameaca que abriu o episodio: se o primeiro plano
            # e da criatura e o fecho e de um protagonista/objeto, mantem o
            # recorte do fecho (a revelacao final ja e protegida acima).
            loop_troca_por_ameaca = (
                recorte_primeiro in ids_ameaca
                and bool(recorte_batida)
                and recorte_batida not in ids_ameaca
            )
            # Contrato novo: o loop do fecho nao troca o recorte da acao
            # final pelo gancho (primeiro plano) quando isso muda o estado —
            # entidade/fase diferentes, ou a batida e resultado/contato de uma
            # acao decisiva ou o retorno da pista do gancho. Mesmo
            # entidade+fase (e fora dessas evidencias) o loop segue valendo.
            # Legado sem `direcao`: `fecho_muda_estado` fica False.
            fecho_muda_estado = False
            if eh_fecho and resumo_direcao["atual"] and recorte_batida:
                ent_por = resumo_direcao["entidade_por_recorte"]
                fase_por = resumo_direcao["fase_por_recorte"]
                ent_fim, ent_ini = ent_por.get(recorte_batida), ent_por.get(recorte_primeiro)
                fase_fim, fase_ini = fase_por.get(recorte_batida), fase_por.get(recorte_primeiro)
                fecho_muda_estado = bool(
                    (ent_fim and ent_ini and ent_fim != ent_ini)
                    or (fase_fim and fase_ini and fase_fim != fase_ini)
                    or _intervalo_sobrepoe(
                        b_inicio, b_fim, resumo_direcao["intervalos_fecho"],
                    )
                )
            fecho_protegido = (
                fecho_mostra_ameaca or loop_troca_por_ameaca or fecho_muda_estado
            )
            if (
                eh_fecho
                and not fecho_protegido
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
            # Apoio duplicado por objeto carregado (contrato) nao sobrepoe o
            # heroi: mesmo objeto no principal e no apoio = figura repetida.
            # O layout tambem filtra duplicado por id (legado incluso).
            if objetos_por_recorte:
                apoio_filtrado = _filtrar_apoio_duplicado(
                    str(batida_layout.get("recorte") or ""),
                    list(batida_layout.get("apoio") or []),
                    objetos_por_recorte,
                )
                if apoio_filtrado != list(batida_layout.get("apoio") or []):
                    batida_layout = {**batida_layout, "apoio": apoio_filtrado}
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
                    if fecho_protegido
                    else (0 if eh_fecho else indice_global)
                ),
                eh_fecho=eh_fecho,
                dimensoes=dimensoes,
                caixas_alfa=caixas_alfa,
                topo_minimo=topo_cabecalho if cabecalho_visivel else None,
            )
            # Contrato novo: marca o heroi sensivel/critico para o
            # reenquadramento recusar `espelho` (identidade invertida /
            # figura repetida em plano critico). Legado: nenhuma marca.
            if resumo_direcao["atual"] and stickers:
                if str(stickers[0]["_id"]) in resumo_direcao["sensivel"]:
                    stickers[0]["_identidade_sensivel"] = True
                if _intervalo_sobrepoe(
                    b_inicio, b_fim, resumo_direcao["intervalos_criticos"],
                ):
                    stickers[0]["_plano_critico"] = True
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
                if (
                    eh_fecho
                    and not fecho_protegido
                    and total_batidas > 1
                ):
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
                    + _jsx_sombra_inferior(st)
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
                if grafico.get("tipo") == "contagem":
                    # Kit so exibe rotulos[0] com o numero final ("2/FIRST"):
                    # suprime rotulos e fica o valor coerente (ver helper).
                    # Sem valor nem rotulos sequenciais, o grafico nao entra.
                    rotulos, valor = _normalizar_contagem(
                        grafico.get("rotulos"), grafico.get("valor"),
                    )
                    if valor is None:
                        tem_grafico_batida = False
                # Regra 12: o grafico entra no maior vazio; se nem a versao
                # compacta cabe sem cobrir figura, ele nao entra.
                escolhido = None
                for largura_graf in (
                    (620, 520, 420, 380, 340, 300) if tem_grafico_batida else ()
                ):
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

            recorte_heroi, caixa_heroi, espelho_heroi, alfa_heroi = (
                _dados_do_heroi(stickers)
            )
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
                    alpha_box=alfa_heroi,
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
                        alpha_box=alfa_heroi,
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
                    rid_seg, caixa_seg, esp_seg, alfa_seg = _dados_do_heroi(stickers_seg)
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
                        # O bloco interno NAO leva `continuous` no TSX: entra
                        # seco na caixa nova. `continuidade`/`flip_origem`
                        # ficam iguais a caixa para o registro derivar o corte
                        # da mesma lista (from* sem continuous = corte seco).
                        continuidade=True,
                        flip_origem=caixa_seg,
                        recorte_id=rid_seg,
                        caixa=caixa_seg,
                        espelhado=esp_seg,
                        alpha_box=alfa_seg,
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

    tsx = (
        MARCA_TSX_DETERMINISTICO + "\n"
        'import React from "react";\n'
        'import { AbsoluteFill, Sequence } from "remotion";\n'
        f'import {{ {", ".join(kit_imports)} }} from "./components/HorrorKit";\n\n'
        "export const Episode: React.FC = () => (\n"
        "  <AbsoluteFill>\n"
        + "\n".join(blocos_atos)
        + impact_jsx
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
