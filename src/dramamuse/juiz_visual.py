"""Juiz visual barato (TypeSafe/Jev) para uma imagem do episodio, sem render.

Uma chamada por imagem, com um asset `frame` (JPEG reduzido a lado <= 768 px)
e cinco perguntas tipadas:

- `anatomy_ok` (noul): anatomia/maos corretas; abaixo de `ANATOMY_MIN` reprova;
- `garbled_text` (noul): texto embaralhado; acima de `GARBLED_MAX` reprova;
- `text_legible` (noul): texto legivel; so reprova com `capa=True` (frame 0), onde
  texto e obrigatorio. Em imagem de cena a nota e medida e registrada, sem corte;
- `ai_slop` (choice): crafted / generic / broken; P(broken) acima de `BROKEN_MAX`
  ou P(generic) acima de `GENERIC_MAX` reprova;
- `title_box` (box): caixa do titulo, quando vier. Sem limiar: so registra.

Sem `TYPESAFE_API_KEY` nada vai para a rede: devolve `ok=True, pulado=True` e
imprime uma linha (nunca a chave). `DRAMAMUSE_JUIZ_VISUAL` em 0/false/nao/off
desliga o lote inteiro (a suite usa isso); ausente = ligado. `dry_run=True`
tambem pula. A imagem reprovada pode ser regerada ate `max_regeracoes` vezes
(2 por padrao) e rejulgada so ela; se continuar reprovada, grava alerta local
(`alerta_slack.registrar` com `dry_run=True`, sem socket e sem `permitir_envio`).

O HTTP e injetavel (`postar=`) e o lookup de `requests`/`executar_http` fica
dentro da funcao, para o teste trocar sem rede. Erro de rede ou resposta sem
`answers` reprova aquela imagem, nunca levanta.
"""
from __future__ import annotations

import base64
import io
import os
import re
import uuid

from PIL import Image

BASE_PADRAO = "https://api.typesafe.ai/v1"
MODELO_PADRAO = "jev-1.14.0"       # o jev-1.13.0 de temas.py e outro trabalho
REF_FRAME = "frame"
TIMEOUT_S = 30
LADO_MAXIMO = 768
QUALIDADE_JPEG = 85

# Limiares nomeados: o teste aponta o numero medido, nao um literal solto.
# OIT-39: calibrado nas 14 imagens limpas do E16 (22/10, apos o fix da ref):
# anatomy_ok 0.12-0.97 (cenas escuras puxam pra baixo), garbled_text 0.06-0.69.
# Corte logo abaixo/acima da faixa limpa; juiz esta em shadow (so registra).
ANATOMY_MIN = 0.1
GARBLED_MAX = 0.8
TEXT_LEGIBLE_MIN = 0.8
BROKEN_MAX = 0.3
GENERIC_MAX = 0.5

VARIAVEL_LIGA = "DRAMAMUSE_JUIZ_VISUAL"
VARIAVEL_MENCAO = "DRAMAMUSE_SLACK_MENTION"
DESLIGADO = {"0", "false", "nao", "off"}

_MAX_REGERACOES = 2


def _ligado() -> bool:
    """Env ausente = ligado; qualquer valor da lista `DESLIGADO` desliga."""
    return (os.environ.get(VARIAVEL_LIGA, "") or "").strip().lower() not in DESLIGADO


def _perguntas() -> dict:
    """Perguntas do Jev para uma imagem (nomes exatos usados no parser)."""
    return {
        "anatomy_ok": {
            "type": "noul",
            "instructions": (
                "The image in `frame` has no anatomy defects: any people or "
                "animals shown have correct hands, faces and limbs"),
            "criteria": {"true": "no people shown, or anatomy is clean",
                         "false": "extra or missing fingers, distorted face or limbs"},
        },
        "garbled_text": {
            "type": "noul",
            "instructions": (
                "Any text visible in `frame` is garbled, misspelled or "
                "impossible to read as real words"),
            "criteria": {"true": "text is mangled",
                         "false": "no text or text is clean"},
        },
        "text_legible": {
            "type": "noul",
            "instructions": (
                "The text drawn on the cover in `frame` is legible at thumbnail size: "
                "correct spelling, no letters cut off"),
            "criteria": {"true": "legible", "false": "illegible or missing"},
        },
        "ai_slop": {
            "type": "choice",
            "instructions": "How does the image in `frame` read visually?",
            "criteria": {
                "crafted": "looks like a deliberate, crafted photograph or frame",
                "generic": "generic AI image, stock look, no specific choice",
                "broken": "broken output: melted shapes, duplicated limbs, unreadable",
            },
        },
        "title_box": {
            "type": "box",
            "instructions": (
                "Bounding box of the title text block drawn on the cover in `frame`, if any"),
        },
    }


# --- leitura da imagem --------------------------------------------------------

def _jpeg_base64(caminho: str) -> str:
    """Reduz a imagem para JPEG RGB de lado <= `LADO_MAXIMO` e devolve base64."""
    with Image.open(caminho) as imagem:
        reduzida = imagem.convert("RGB")
        reduzida.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.LANCZOS)
        buffer = io.BytesIO()
        reduzida.save(buffer, "JPEG", quality=QUALIDADE_JPEG, optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


# --- parser tolerante das respostas ------------------------------------------

def _prob(valor) -> float | None:
    """Probabilidade 0-1; bool, texto e fora da faixa nao valem."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    valor = float(valor)
    return valor if 0.0 <= valor <= 1.0 else None


def _num(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def _noul(bruto) -> float | None:
    """noul como float solto ou dict com noul/probability/prob/score/value."""
    if isinstance(bruto, dict):
        for chave in ("noul", "probability", "prob", "score", "value"):
            if chave in bruto:
                return _prob(bruto[chave])
        return None
    return _prob(bruto)


def _probs_slop(probabilidades: dict) -> tuple[float, float] | None:
    """(P(broken), P(generic)); chave ausente conta como 0, valor invalido nao vale."""
    if not any(chave in probabilidades for chave in ("crafted", "generic", "broken")):
        return None
    valores = {}
    for chave in ("broken", "generic"):
        if chave in probabilidades:
            valor = _prob(probabilidades[chave])
            if valor is None:
                return None
            valores[chave] = valor
        else:
            valores[chave] = 0.0
    return valores["broken"], valores["generic"]


def _pelo_rotulo(rotulo) -> tuple[float, float] | None:
    """So o rotulo do choice: crafted nao soma nada, generic=1, broken=1."""
    nome = str(rotulo or "").strip().lower()
    if nome == "crafted":
        return 0.0, 0.0
    if nome == "generic":
        return 0.0, 1.0
    if nome == "broken":
        return 1.0, 0.0
    return None


def _choice(bruto) -> tuple[float, float] | None:
    """(P(broken), P(generic)) do ai_slop, aceitando as formas do Jev."""
    if isinstance(bruto, str):
        return _pelo_rotulo(bruto)
    if not isinstance(bruto, dict):
        return None
    probabilidades = bruto.get("probabilities")
    if isinstance(probabilidades, dict):
        return _probs_slop(probabilidades)
    if any(chave in bruto for chave in ("crafted", "generic", "broken")):
        return _probs_slop(bruto)
    return _pelo_rotulo(bruto.get("choice"))


def _box(bruto):
    """Caixa do titulo quando vier: lista de 4 numeros ou dict de numeros."""
    if isinstance(bruto, dict) and bruto:
        caixa = {str(k): _num(v) for k, v in bruto.items()}
        return caixa if all(v is not None for v in caixa.values()) else None
    if isinstance(bruto, (list, tuple)) and len(bruto) == 4:
        caixa = [_num(v) for v in bruto]
        return caixa if all(v is not None for v in caixa) else None
    return None


def _notas_vazias() -> dict:
    return {"anatomy_ok": None, "garbled_text": None, "text_legible": None,
            "p_broken": None, "p_generic": None, "title_box": None}


# --- HTTP ---------------------------------------------------------------------

def _pedir(corpo: dict, postar=None):
    """POST em /systemone: `postar=` do teste ou requests/executar_http aqui dentro."""
    chave = os.environ.get("TYPESAFE_API_KEY", "").strip()
    url = os.getenv("TYPESAFE_BASE", BASE_PADRAO).rstrip("/") + "/systemone"
    cabecalhos = {
        "Authorization": f"Bearer {chave}",
        "Content-Type": "application/json",
        "TypeSafe-Danger-Zone-Images": "true",
    }
    if postar is not None:
        return postar(url, headers=cabecalhos, json=corpo, timeout=TIMEOUT_S)
    import requests

    from .utils import executar_http

    return executar_http(requests.post, url, headers=cabecalhos, json=corpo,
                         timeout=TIMEOUT_S, _servico="jev_visual")


# --- uma imagem ---------------------------------------------------------------

def _resultado(ok: bool, notas: dict, problemas: list[str], arquivo: str) -> dict:
    return {"ok": bool(ok), "pulado": False, "notas": notas,
            "problemas": problemas, "arquivo": arquivo}


def julgar_arquivo(caminho, *, capa: bool = False, postar=None) -> dict:
    """Julga uma imagem; devolve `{ok, pulado, notas, problemas, arquivo}`.

    Sem chave nao chama HTTP (`pulado=True`). Erro de rede, JSON sem `answers`
    ou nota ausente/fora de 0-1 reprova aquela imagem com motivo curto, sem
    levantar. `capa=True` liga o corte de `text_legible`; imagem de cena mede e
    registra a nota, mas nao reprova por ela.
    """
    arquivo = os.path.basename(str(caminho))
    if not os.environ.get("TYPESAFE_API_KEY", "").strip():
        print("juiz_visual: sem TYPESAFE_API_KEY, pulando", flush=True)
        return {"ok": True, "pulado": True, "motivo": "sem TYPESAFE_API_KEY",
                "notas": _notas_vazias(), "problemas": [], "arquivo": arquivo}

    ref = f"img-{uuid.uuid4()}"
    try:
        corpo = {
            # OIT-39: a ref do asset tem de aparecer como VALOR no state (chave
            # de objeto nao e trocada pela imagem). Antes o state levava o nome
            # do arquivo e so o ai_slop via a imagem (por "frame" no texto dele),
            # entao anatomy/garbled saiam chapados em ~0.33/0.4.
            "state": {REF_FRAME: ref, "arquivo": arquivo},
            "model": os.getenv("TYPESAFE_MODELO_VISUAL", MODELO_PADRAO),
            "assets": {ref: {"type": "image", "format": "jpg",
                             "data_base64": _jpeg_base64(caminho)}},
            "questions": _perguntas(),
        }
        resposta = _pedir(corpo, postar=postar)
        verificar = getattr(resposta, "raise_for_status", None)
        if callable(verificar):
            verificar()
        dados = resposta if isinstance(resposta, dict) else resposta.json()
    except Exception as erro:  # rede/arquivo/JSON: reprova a imagem, nao derruba
        return _resultado(False, _notas_vazias(),
                          [f"falha {type(erro).__name__}"], arquivo)

    respostas = dados.get("answers") if isinstance(dados, dict) else None
    if not isinstance(respostas, dict):
        return _resultado(False, _notas_vazias(), ["resposta sem answers"], arquivo)

    anatomia = _noul(respostas.get("anatomy_ok"))
    embaralhado = _noul(respostas.get("garbled_text"))
    legivel = _noul(respostas.get("text_legible"))
    slop = _choice(respostas.get("ai_slop"))
    caixa = _box(respostas.get("title_box"))
    notas = {"anatomy_ok": anatomia, "garbled_text": embaralhado,
             "text_legible": legivel,
             "p_broken": slop[0] if slop is not None else None,
             "p_generic": slop[1] if slop is not None else None,
             "title_box": caixa}

    problemas: list[str] = []
    for nome, valor in (("anatomy_ok", anatomia), ("garbled_text", embaralhado),
                        ("text_legible", legivel)):
        if valor is None:
            problemas.append(f"{nome}: nota ausente ou fora de 0-1")
    if slop is None:
        problemas.append("ai_slop: resposta sem probabilidades")
    if anatomia is not None and anatomia < ANATOMY_MIN:
        problemas.append(f"anatomy_ok {anatomia:g} < {ANATOMY_MIN:g}")
    if embaralhado is not None and embaralhado > GARBLED_MAX:
        problemas.append(f"garbled_text {embaralhado:g} > {GARBLED_MAX:g}")
    if capa and legivel is not None and legivel < TEXT_LEGIBLE_MIN:
        problemas.append(f"text_legible {legivel:g} < {TEXT_LEGIBLE_MIN:g} (capa)")
    if slop is not None:
        if slop[0] > BROKEN_MAX:
            problemas.append(f"ai_slop broken {slop[0]:g} > {BROKEN_MAX:g}")
        if slop[1] > GENERIC_MAX:
            problemas.append(f"ai_slop generic {slop[1]:g} > {GENERIC_MAX:g}")
    return _resultado(not problemas, notas, problemas, arquivo)


# --- alerta e lote ------------------------------------------------------------

def _mencao_slack(padrao: str) -> str:
    """Env normalizada (`<@U999>`/`@U999` -> `U999`), igual a fabrica."""
    bruto = os.environ.get(VARIAVEL_MENCAO, "").strip()
    if not bruto:
        return padrao
    limpo = bruto[2:] if bruto.startswith("<@") else bruto
    limpo = limpo.rstrip(">").lstrip("@").strip()
    return limpo or padrao


def _id_alerta(episodio_id) -> str:
    """Id do alerta sem barra nem caminho."""
    limpo = re.sub(r"[^A-Za-z0-9._-]+", "-", str(episodio_id or "")).strip("-")
    return limpo or "imagem"


def _alertar(mensagem: str, *, episodio_id: str, diretorio: str) -> str:
    """Grava o alerta local: `dry_run=True` e sem `permitir_envio` (nunca socket)."""
    from . import alerta_slack

    return alerta_slack.registrar(
        _id_alerta(episodio_id), mensagem, dry_run=True, diretorio=diretorio,
        mencao=_mencao_slack(alerta_slack.MENCAO))


def _pares(pares) -> list[tuple[str, str]]:
    """Normaliza para (caminho, prompt); item solto e caminho, sem prompt."""
    normalizados = []
    for item in pares or []:
        if isinstance(item, (tuple, list)):
            caminho = item[0] if item else ""
            prompt = item[1] if len(item) > 1 else ""
        else:
            caminho, prompt = item, ""
        normalizados.append((str(caminho), str(prompt or "")))
    return normalizados


def revisar_lote(pares, *, regenerar=None, capa: bool = False,
                 episodio_id: str = "imagem", diretorio: str = ".",
                 max_regeracoes: int = _MAX_REGERACOES, postar=None,
                 dry_run: bool = False) -> dict:
    """Julga as imagens, regera as reprovadas e alerta as que continuarem ruins.

    `pares` e uma lista de `(caminho, prompt)` ou de caminhos; o prompt so serve
    para `regenerar(prompt, caminho)`, chamado no maximo `max_regeracoes` vezes
    por imagem (2 por padrao = 3 julgamentos). `dry_run=True`, env desligada ou
    sem chave pulam sem HTTP. Devolve
    `{ok, pulado, imagens, alertas, problemas}`; `ok=True` se pulou ou se todas
    passaram.
    """
    if dry_run:
        print("juiz_visual: dry-run, pulando", flush=True)
        return {"ok": True, "pulado": True, "imagens": [], "alertas": [],
                "problemas": [], "motivo": "dry-run"}
    if not _ligado():
        print("juiz_visual: DRAMAMUSE_JUIZ_VISUAL desligado, pulando", flush=True)
        return {"ok": True, "pulado": True, "imagens": [], "alertas": [],
                "problemas": [], "motivo": "DRAMAMUSE_JUIZ_VISUAL desligado"}
    if not os.environ.get("TYPESAFE_API_KEY", "").strip():
        print("juiz_visual: sem TYPESAFE_API_KEY, pulando", flush=True)
        return {"ok": True, "pulado": True, "imagens": [], "alertas": [],
                "problemas": [], "motivo": "sem TYPESAFE_API_KEY"}

    imagens: list[dict] = []
    problemas: list[str] = []
    alertas: list[str] = []
    for caminho, prompt in _pares(pares):
        julgamento = julgar_arquivo(caminho, capa=capa, postar=postar)
        regeracoes = 0
        while (not julgamento["ok"] and not julgamento.get("pulado")
               and regenerar is not None and regeracoes < max_regeracoes):
            regeracoes += 1
            try:
                novo = regenerar(prompt, caminho)
            except Exception as erro:  # sem regenerar, o problema da imagem fica
                julgamento["problemas"].append(
                    f"regenerar falhou {type(erro).__name__}")
                break
            if novo is None:
                break
            alvo = novo if isinstance(novo, str) and novo else caminho
            julgamento = julgar_arquivo(alvo, capa=capa, postar=postar)
        julgamento["regeracoes"] = regeracoes
        imagens.append(julgamento)
        if julgamento.get("pulado") or julgamento["ok"]:
            continue
        resumo = "; ".join(julgamento["problemas"])[:300]
        problemas.append(f"{julgamento['arquivo']}: {resumo}")
        texto = (f"juiz visual reprovou {julgamento['arquivo']} "
                 f"({regeracoes} regeracoes): {resumo}")
        alertas.append(_alertar(texto, episodio_id=episodio_id,
                                diretorio=diretorio))
    return {"ok": all(i["ok"] for i in imagens), "pulado": False,
            "imagens": imagens, "alertas": alertas, "problemas": problemas}
