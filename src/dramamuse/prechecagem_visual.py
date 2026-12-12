"""Pre-checagem visual observacional dos stills do T1, antes do encode.

Le os 4 PNGs que `remotion_m4._revisar_visual` ja renderiza e reaproveita a
metrica de ocupacao de `dramamuse.medir_render` sem alterar aquele modulo:
mesmo normalizador (`_normalizar`), mesmo recorte util (`_recorte_util`,
sem titulo no topo e sem legenda na base), mesma cor de borda (`_cor_borda`)
e mesmo limiar de distancia (`DISTANCIA_OCUPACAO`). Nao renderiza nada novo,
nao usa OCR, rede ou API: so le os stills existentes.

Achados (observacao pura; nao mudam aprovacao nem fallback):

- `ocupacao_baixa`: ocupacao mediana da area util < `LIMIAR_OCUPACAO`
  (0.30), sinal de quadro vazio/"slideshow".
- `risco_titulos_cobertos`: avaliado por quadro, nao pela mediana. A banda de
  titulo usa `BANDA_TITULO_FRACAO` (20% do topo): ela precisa passar da linha
  vermelha (~18% do quadro) para enxergar o titulo real, que pode terminar
  abaixo dos 15% de `CARD_RECORTE_TOPO`. O recorte da metrica do palco
  (`_recorte_util`) continua nos 15% de `medir_render`, intocado. Procuramos a
  assinatura do titulo: texto claro (`LIMIAR_CLAROS_TITULO`) e linha/`kicker`
  vermelho (`LIMIAR_VERMELHOS_TITULO`). O que sobra de pixels diferentes do
  fundo e chamado de "estranho"; variacoes escuras de pouca intensidade
  (brilho abaixo de `LIMIAR_ESCURO_BRILHO` e distancia abaixo de
  `LIMIAR_DISTANCIA_ESCURA`) sao textura de fundo e nao contam. Se a sobra
  passar de `LIMIAR_ESTRANHO_TITULO`, um recorte/carimbo/card invadiu a banda,
  mesmo que seja escuro (o detector nao depende so de brilho alto).
  Banda quase toda clara (`LIMIAR_BANDA_CLARA`) tambem e invasao: o titulo
  deveria ter fundo escuro entre as letras. Por fim, um contorno claro que
  atravessa a banda e continua abaixo da borda inferior (adesivo/card com
  moldura clara) tambem e invasao, mesmo que a sobra de "estranhos" fique
  baixa (`CONTORNO_CLARO_ALTURA_MIN`).
  Sem assinatura e sem estranhos o quadro fica `sem_sinal`; nesse caso nao
  presumimos que havia titulo nem declaramos a banda limpa.

`gravar_medicoes` guarda as medicoes cruas (por still e perfil vertical) em
`prechecagem_visual.json` na pasta do episodio para calibrar os limiares
depois contra as metricas do MP4 (`medir_render.medir`).
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from statistics import median
from typing import Any

from PIL import Image, ImageChops

from . import medir_render as _medir

VERSAO = 3
LIMIAR_OCUPACAO = 0.30
LIMIAR_ESTRANHO_TITULO = 0.08
LIMIAR_CLAROS_TITULO = 0.01
LIMIAR_VERMELHOS_TITULO = 0.0005
LIMIAR_BANDA_CLARA = 0.50
DISTANCIA_ESTRANHO = 15
# A banda do titulo chega a 20% do topo: a linha vermelha fica em ~18% e o
# titulo real pode terminar abaixo dos 15% que `medir_render` recorta.
BANDA_TITULO_FRACAO = 0.20
# Textura de fundo escura (brilho baixo) com variacao fraca nao e invasao.
LIMIAR_ESCURO_BRILHO = 80
LIMIAR_DISTANCIA_ESCURA = 45
# Contorno claro que toca a borda inferior e sobe ao menos esta fracao da banda.
CONTORNO_CLARO_ALTURA_MIN = 0.35
N_BANDAS_PERFIL = 10


def _fracao(mascara: Image.Image) -> float:
    total = mascara.size[0] * mascara.size[1]
    return mascara.histogram()[255] / total if total else 0.0


def _mascaras_titulo(banda: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Mascaras do texto claro (osso) e do vermelho (kicker/linha) do titulo."""
    r, g, b = banda.split()
    minimo = ImageChops.darker(ImageChops.darker(r, g), b)
    maximo = ImageChops.lighter(ImageChops.lighter(r, g), b)
    claro = ImageChops.multiply(
        minimo.point(lambda v: 255 if v >= 120 else 0),
        maximo.point(lambda v: 255 if v >= 170 else 0),
    )
    vermelho = ImageChops.multiply(
        r.point(lambda v: 255 if v >= 90 else 0),
        ImageChops.multiply(
            ImageChops.subtract(r, g).point(lambda v: 255 if v >= 40 else 0),
            ImageChops.subtract(r, b).point(lambda v: 255 if v >= 40 else 0),
        ),
    )
    return claro, vermelho


def _estranhos(
    banda: Image.Image, cor: tuple[int, int, int],
    claro: Image.Image, vermelho: Image.Image,
) -> Image.Image:
    """Pixels que fogem do fundo e nao fazem parte da assinatura do titulo."""
    fundo = Image.new("RGB", banda.size, cor)
    dif = ImageChops.difference(banda, fundo)
    r, g, b = dif.split()
    distancia = ImageChops.lighter(ImageChops.lighter(r, g), b)
    nao_fundo = distancia.point(lambda v: 255 if v > DISTANCIA_ESTRANHO else 0)
    # Variacao escura de baixa intensidade e textura de fundo, nao invasao.
    brilho = banda.convert("L")
    escuro_fundo = ImageChops.multiply(
        brilho.point(lambda v: 255 if v < LIMIAR_ESCURO_BRILHO else 0),
        distancia.point(lambda v: 255 if v < LIMIAR_DISTANCIA_ESCURA else 0),
    )
    sem_titulo = ImageChops.subtract(ImageChops.subtract(nao_fundo, claro), vermelho)
    return ImageChops.subtract(sem_titulo, escuro_fundo)


def _contorno_claro(claro: Image.Image) -> bool:
    """Contorno claro que cruza a banda e continua abaixo da borda inferior.

    Um adesivo/card com moldura clara corta a banda de cima a baixo: o
    componente claro toca a ultima linha do recorte e tem altura relevante.
    Letras do titulo ficam acima da borda inferior e nao disparam.
    """
    largura, altura = claro.size
    minimo = max(20, int(largura * altura * 0.001))
    for comp in _medir._componentes(claro.tobytes(), largura, altura, minimo):
        ys = [p // largura for p in comp]
        if max(ys) < altura - 2:
            continue
        if (max(ys) - min(ys) + 1) < CONTORNO_CLARO_ALTURA_MIN * altura:
            continue
        xs = [p % largura for p in comp]
        if (max(xs) - min(xs) + 1) < 2:
            continue
        return True
    return False


def _avaliar_titulo(
    claros: float, vermelhos: float, estranhos: float,
    contorno_claro: bool = False,
) -> tuple[bool, str]:
    if (
        contorno_claro
        or claros >= LIMIAR_BANDA_CLARA
        or estranhos >= LIMIAR_ESTRANHO_TITULO
    ):
        return True, "invadido"
    if claros >= LIMIAR_CLAROS_TITULO or vermelhos >= LIMIAR_VERMELHOS_TITULO:
        return False, "livre"
    return False, "sem_sinal"


def metricas_do_still(caminho: str | Path) -> dict[str, Any]:
    """Mede um still com o pipeline de ocupacao de `medir_render` (sem video)."""
    with Image.open(caminho) as im:
        rgb = im.convert("RGB")
    quadro = _medir._normalizar(rgb)
    util = _medir._recorte_util(quadro)
    cor = _medir._cor_borda(util)

    largura, altura = quadro.size
    corte_titulo = max(
        2,
        round(altura * max(_medir.CARD_RECORTE_TOPO, BANDA_TITULO_FRACAO)),
    )
    banda_titulo = quadro.crop((0, 0, largura, corte_titulo))
    ocupacao_titulo = _medir._ocupacao(banda_titulo, cor)
    claro, vermelho = _mascaras_titulo(banda_titulo)
    fracao_claros = _fracao(claro)
    fracao_vermelhos = _fracao(vermelho)
    fracao_estranhos = _fracao(_estranhos(banda_titulo, cor, claro, vermelho))
    contorno_claro = _contorno_claro(claro)
    risco_titulo, situacao_titulo = _avaliar_titulo(
        fracao_claros, fracao_vermelhos, fracao_estranhos, contorno_claro,
    )

    perfil: list[float] = []
    util_largura, util_altura = util.size
    for indice in range(N_BANDAS_PERFIL):
        topo = round(util_altura * indice / N_BANDAS_PERFIL)
        base = round(util_altura * (indice + 1) / N_BANDAS_PERFIL)
        faixa = util.crop((0, topo, util_largura, max(topo + 1, base)))
        perfil.append(round(_medir._ocupacao(faixa, cor), 4))

    return {
        "arquivo": Path(caminho).name,
        "largura": rgb.size[0],
        "altura": rgb.size[1],
        "ocupacao": round(_medir._ocupacao(util, cor), 4),
        "ocupacao_titulo": round(ocupacao_titulo, 4),
        "fracao_claros": round(fracao_claros, 4),
        "fracao_vermelhos": round(fracao_vermelhos, 4),
        "fracao_estranhos": round(fracao_estranhos, 4),
        "contorno_claro": contorno_claro,
        "situacao_titulo": situacao_titulo,
        "risco_titulo": risco_titulo,
        "perfil_vertical": perfil,
    }


def analisar_stills(stills: Sequence[str | Path]) -> dict[str, Any]:
    """Mede todos os stills e devolve as medicoes com os alertas observacionais."""
    por_still: list[dict[str, Any]] = []
    for caminho in stills:
        try:
            por_still.append(metricas_do_still(caminho))
        except (OSError, ValueError) as exc:
            por_still.append({"arquivo": Path(caminho).name, "erro": type(exc).__name__})

    ocupacoes = [s["ocupacao"] for s in por_still if "ocupacao" in s]
    titulos = [s["ocupacao_titulo"] for s in por_still if "ocupacao_titulo" in s]
    mediana = median(ocupacoes) if ocupacoes else None
    mediana_titulo = median(titulos) if titulos else None
    riscos = [s for s in por_still if s.get("risco_titulo")]
    sem_sinal = [s for s in por_still if s.get("situacao_titulo") == "sem_sinal"]

    alertas: list[dict[str, Any]] = []
    if mediana is not None and mediana < LIMIAR_OCUPACAO:
        alertas.append({
            "tipo": "ocupacao_baixa",
            "valor": round(mediana, 4),
            "limiar": LIMIAR_OCUPACAO,
            "mensagem": (
                f"median stage occupancy {mediana:.2f} is below {LIMIAR_OCUPACAO:.2f}: "
                "the stage reads empty/slideshow-like."
            ),
        })
    if riscos:
        alertas.append({
            "tipo": "risco_titulos_cobertos",
            "valor": max(s["fracao_estranhos"] for s in riscos),
            "limiar": LIMIAR_ESTRANHO_TITULO,
            "stills_com_risco": len(riscos),
            "stills_com_contorno": sum(1 for s in riscos if s.get("contorno_claro")),
            "arquivos": [s["arquivo"] for s in riscos],
            "mensagem": (
                f"{len(riscos)}/{len(por_still)} stills show art in the title band "
                f"(top {BANDA_TITULO_FRACAO:.0%}) or a broken title signature: "
                "cutouts/stamps can cover the title even when they are dark, and a "
                "light contour crossing the band below its bottom edge is also a cover."
            ),
        })

    return {
        "versao": VERSAO,
        "n_stills": len(stills),
        "limiares": {
            "ocupacao": LIMIAR_OCUPACAO,
            "estranho_titulo": LIMIAR_ESTRANHO_TITULO,
            "claros_titulo": LIMIAR_CLAROS_TITULO,
            "vermelhos_titulo": LIMIAR_VERMELHOS_TITULO,
            "banda_clara": LIMIAR_BANDA_CLARA,
            "faixa_titulo": BANDA_TITULO_FRACAO,
            "faixa_recorte_palco": _medir.CARD_RECORTE_TOPO,
            "distancia_ocupacao": _medir.DISTANCIA_OCUPACAO,
            "distancia_estranho": DISTANCIA_ESTRANHO,
            "escuro_brilho": LIMIAR_ESCURO_BRILHO,
            "distancia_escura": LIMIAR_DISTANCIA_ESCURA,
            "contorno_altura": CONTORNO_CLARO_ALTURA_MIN,
        },
        "ocupacao_mediana": round(mediana, 4) if mediana is not None else None,
        "ocupacao_titulo_mediana": (
            round(mediana_titulo, 4) if mediana_titulo is not None else None
        ),
        "stills_sem_sinal": len(sem_sinal),
        "stills": por_still,
        "alertas": alertas,
    }


def texto_achados(medicoes: dict[str, Any]) -> str:
    """Bloco curto (ingles, como o prompt do M4) com as medicoes e os alertas."""
    linhas = [
        "AUTOMATED PRE-CHECK of the 4 stills (observation only; "
        "do not change the approval flow):",
    ]
    mediana = medicoes.get("ocupacao_mediana")
    if mediana is not None:
        linhas.append(
            f"- Median stage occupancy (util area, same metric as the MP4 gate): "
            f"{mediana:.2f} (alert below {LIMIAR_OCUPACAO:.2f})."
        )
    mediana_titulo = medicoes.get("ocupacao_titulo_mediana")
    if mediana_titulo is not None:
        linhas.append(
            f"- Median title-band occupancy (top "
            f"{BANDA_TITULO_FRACAO:.0%}): {mediana_titulo:.2f} "
            f"(risk when foreign art passes {LIMIAR_ESTRANHO_TITULO:.2f} per still)."
        )
    por_still = [s for s in medicoes.get("stills") or [] if "ocupacao" in s]
    if por_still:
        linhas.append(
            "- Per-still occupancy/title: "
            + ", ".join(
                f"{s['arquivo']}={s['ocupacao']:.2f}/{s.get('situacao_titulo', '?')}"
                for s in por_still
            )
            + "."
        )
    for alerta in medicoes.get("alertas") or []:
        linhas.append(f"- ALERT {alerta['tipo']}: {alerta['mensagem']}")
    if not medicoes.get("alertas"):
        sem_sinal = medicoes.get("stills_sem_sinal") or 0
        if sem_sinal:
            linhas.append(
                f"- No automated layout alert, but {sem_sinal} still(s) had no title "
                "signature; the band was not evaluated."
            )
        else:
            linhas.append(
                "- No automated layout alert: title signature present and no foreign "
                "art in the title band."
            )
    return "\n".join(linhas)


def resumo_medicoes(medicoes: dict[str, Any]) -> dict[str, Any]:
    """Resumo curto para o manifesto (sem o perfil por still)."""
    situacoes: dict[str, int] = {}
    for still in medicoes.get("stills") or []:
        chave = still.get("situacao_titulo")
        if chave:
            situacoes[chave] = situacoes.get(chave, 0) + 1
    return {
        "ocupacao_mediana": medicoes.get("ocupacao_mediana"),
        "ocupacao_titulo_mediana": medicoes.get("ocupacao_titulo_mediana"),
        "situacoes_titulo": situacoes,
        "alertas": [alerta["tipo"] for alerta in medicoes.get("alertas") or []],
    }


def gravar_medicoes(pasta: str | Path, medicoes: dict[str, Any]) -> Path:
    """Grava `prechecagem_visual.json` na pasta do episodio (dono unico)."""
    destino = Path(pasta) / "prechecagem_visual.json"
    destino.write_text(
        json.dumps(medicoes, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return destino
