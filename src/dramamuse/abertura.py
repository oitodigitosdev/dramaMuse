"""So mede o que da para medir sem julgar semantica; o resto fica no prompt."""
from __future__ import annotations

import re

from .contrato import eh_modelado

REGRAS_GANCHO = (
    "- Open with a self-contained compelling rule or uncanny event.\n"
    "- The first spoken sentence shows the wrong thing (the concrete threat or "
    "anomaly) or immediate danger with stakes, in at most 10 words.\n"
    "- Never open with a generic warning (never, don't, do not, beware), a "
    "rhetorical question or a scenery/setup line.\n"
    "- Establish a named protagonist and what is at stake.\n"
    "- Show the threat through sensory action and escalate the danger.\n"
    "- The frame-zero image and the anchor-0 image of scene 1 show the threat or "
    "anomaly as the main subject, in close or medium shot, with the red accent "
    "on the wrong detail; no scenery-only image.\n"
    "- Name the creature or the concrete threat in both image descriptions.\n"
    "- The frame 0 text is a complete, self-contained phrase (up to 6 words) "
    "supporting the hook without revealing the twist, never ending on a function word."
)

MAX_PALAVRAS_FRASE = 10  # ~2 s de fala
MAX_PALAVRAS_GANCHO_TELA = 6

_AVISO_GENERICO = re.compile(r"^(?:never|don'?t|do not|beware)\b", re.IGNORECASE)
_PERGUNTA = re.compile(
    r"^(?:what|why|who|whom|whose|where|when|how|which|is|are|was|were|"
    r"do|does|did|can|could|would|will|should|shall|may|might|have|has|had)\b",
    re.IGNORECASE,
)

# Substantivos de ameaca: a criatura manda; sem criatura, os substantivos do
# gancho (ou da 1a frase) viram a referencia. Palavras vazias nao identificam nada.
_PALAVRAS_VAZIAS = frozenset(
    "a an and are as at be been but by do does did dont don't beware never for "
    "from had has have he her his i if in into is it its me my no not of on or "
    "our she so that the their them there they this to was we were what when "
    "where which who why will with you your every trust".split()
)

# So prefixos literais: checar lugar no meio da frase daria falso positivo.
_PREFIXOS_CENARIO = re.compile(
    r"^(?:power cut|on a|on the|in a|in the|outside|last night|one night|"
    r"it was|it is|midnight|diary entry|tape|recording|this is|welcome|"
    r"today|my name is|i live in)\b",
    re.IGNORECASE,
)

_FIM_FRASE = re.compile(r"[.?!]|—")


def _primeira_frase(fala: str) -> tuple[str, bool]:
    """(texto da 1a frase, terminou com pontuacao de frase . ? !).

    A frase acaba no primeiro . ? ! ou —; em dash delimita, mas nao vale como
    pontuacao de frase para a regra do titulo/rotulo."""
    m = _FIM_FRASE.search(fala)
    if not m:
        return fala.strip(), False
    return fala[: m.start()].strip(), m.group(0) in (".", "?", "!")


def _tokens(texto: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", texto.casefold()).split()


def primeira_frase(fala: str) -> str:
    """Texto da primeira frase, sem a pontuacao final."""
    return _primeira_frase(fala)[0]


def imagem_do_frame_zero(roteiro: dict) -> str:
    """Descricao de `gancho_tela.imagem_frame0`; string usa a 1a imagem, como o
    `_normalizar_gancho_tela` do pipeline."""
    gancho = roteiro.get("gancho_tela")
    if isinstance(gancho, dict):
        return str(gancho.get("imagem_frame0") or "").strip()
    if isinstance(gancho, str):
        return primeira_imagem_da_cena(roteiro)
    return ""


def primeira_imagem_da_cena(roteiro: dict) -> str:
    """Descricao da imagem de ancora 0 da cena 1 (ou da 1a imagem, sem ancora 0)."""
    cenas = roteiro.get("cenas")
    if not (isinstance(cenas, list) and cenas and isinstance(cenas[0], dict)):
        return ""
    cena = cenas[0]
    imagens = cena.get("imagens")
    if isinstance(imagens, list):
        for imagem in imagens:
            if isinstance(imagem, dict) and _ancora_zero(imagem.get("ancora")):
                return str(imagem.get("descricao") or "").strip()
        for imagem in imagens:
            if isinstance(imagem, dict):
                return str(imagem.get("descricao") or "").strip()
    return str(cena.get("prompt_imagem") or "").strip()


def _ancora_zero(valor) -> bool:
    try:
        return float(valor) == 0.0
    except (TypeError, ValueError):
        return False


def _termos(texto: str) -> set[str]:
    return {t for t in _tokens(texto) if len(t) >= 3 and t not in _PALAVRAS_VAZIAS}


def _termos_da_ameaca(roteiro: dict) -> set[str]:
    """Criatura quando declarada; senao os substantivos do gancho e da 1a fala."""
    criatura = _termos(str(roteiro.get("criatura") or ""))
    if criatura:
        return criatura
    gancho = _termos(str(roteiro.get("gancho") or ""))
    if gancho:
        return gancho
    cenas = roteiro.get("cenas")
    if isinstance(cenas, list) and cenas and isinstance(cenas[0], dict):
        return _termos(str(cenas[0].get("fala") or ""))
    return set()


def _eh_pergunta(fala: str, frase: str) -> bool:
    m = _FIM_FRASE.search(fala)
    if m and m.group(0) == "?":
        return True
    return bool(_PERGUNTA.match(frase))


def checar_gancho_forte(roteiro: dict) -> list[str]:
    """Regra local barata: a coisa errada na fala e a ameaca nas duas imagens.

    Reprova o aviso generico e a pergunta na 1a frase e a imagem de atmosfera no
    frame 0 ou na ancora 0 da cena 1. Sem criatura nem substantivo de gancho, a
    regra nao inventa ameaca; o Jev continua julgando o texto.
    """
    cenas = roteiro.get("cenas")
    if not (isinstance(cenas, list) and cenas and isinstance(cenas[0], dict)):
        return ["cena 1: roteiro sem cena 1 para medir o hook"]
    fala = str(cenas[0].get("fala") or "").strip()
    if not fala:
        return ["cena 1: roteiro sem fala na primeira cena"]
    if eh_modelado(roteiro):
        # A fala vem do viral e nao e reescrita: o estilo do gancho nao e portao.
        return []
    problemas: list[str] = []
    frase = primeira_frase(fala).replace("’", "'")
    aviso = _AVISO_GENERICO.match(frase)
    if aviso:
        problemas.append(
            f"cena 1: 1a frase com aviso generico ({aviso.group(0)!r}): {frase!r}")
    elif _eh_pergunta(fala, frase):
        problemas.append(f"cena 1: 1a frase e pergunta: {frase!r}")
    termos = _termos_da_ameaca(roteiro)
    if not termos:
        return problemas
    referencia = ", ".join(sorted(termos))
    for onde, descricao in (
            ("frame 0", imagem_do_frame_zero(roteiro)),
            ("1a imagem da cena 1", primeira_imagem_da_cena(roteiro))):
        if not descricao:
            problemas.append(
                f"cena 1: {onde} ausente: sem a criatura/ameaca ({referencia})")
        elif not set(_tokens(descricao)) & termos:
            problemas.append(
                f"cena 1: {onde} nao mostra a criatura/ameaca "
                f"(termos: {referencia}): {descricao[:120]!r}")
    return problemas


def _problemas_da_cena(numero: int, fala: str, titulo: list[str]) -> list[str]:
    frase, terminada = _primeira_frase(fala)
    palavras = frase.split()
    onde = f"cena {numero}: 1a frase"
    problemas: list[str] = []
    prefixo = _PREFIXOS_CENARIO.match(frase)
    if prefixo:
        problemas.append(
            f"{onde} abre com cenario/moldura ({prefixo.group(0)!r}): {frase!r}")
    if not terminada and len(palavras) <= 3:
        problemas.append(f"{onde} sem pontuacao de frase parece titulo: {frase!r}")
    if titulo and _tokens(frase) == titulo:
        problemas.append(f"{onde} repete o titulo do roteiro: {frase!r}")
    return problemas


def problemas_abertura_piloto(roteiro: dict) -> list[str]:
    problemas = []
    for numero, cena in enumerate((roteiro.get("cenas") or [])[:2], 1):
        if not isinstance(cena, dict):
            problemas.append(f"cena {numero}: formato inválido")
            continue
        frase = primeira_frase(str(cena.get("fala") or ""))
        if len(frase.split()) > MAX_PALAVRAS_FRASE:
            problemas.append(f"cena {numero}: 1a frase excede {MAX_PALAVRAS_FRASE} palavras")
    gancho = roteiro.get("gancho_tela")
    texto = gancho.get("texto") if isinstance(gancho, dict) else gancho
    if len(str(texto or "").split()) > MAX_PALAVRAS_GANCHO_TELA:
        problemas.append("gancho_tela longo demais")
    return problemas


def checar_abertura(roteiro: dict, exigir_gancho_tela: bool = False) -> list[str]:
    cenas = roteiro.get("cenas") or []
    if not (isinstance(cenas, list) and cenas
            and isinstance(cenas[0], dict)
            and str(cenas[0].get("fala") or "").strip()):
        return ["cena 1: roteiro sem fala na primeira cena"]
    if eh_modelado(roteiro):
        # Do texto do viral so se exige fala na cena 1 e gancho_tela.texto;
        # prefixo de cenario, aviso generico e pergunta nao reprovam o modelado.
        faltando: list[str] = []
        gancho = roteiro.get("gancho_tela")
        texto = (str(gancho.get("texto") or "").strip()
                 if isinstance(gancho, dict) else "")
        if exigir_gancho_tela and not texto:
            faltando.append(
                "gancho_tela ausente: falta o texto na tela "
                f"(max {MAX_PALAVRAS_GANCHO_TELA} palavras)")
        return faltando
    titulo = _tokens(str(roteiro.get("titulo") or ""))
    problemas: list[str] = []
    for numero, cena in enumerate(cenas[:2], 1):
        if not isinstance(cena, dict):
            continue
        fala = str(cena.get("fala") or "").strip()
        if fala:
            problemas.extend(_problemas_da_cena(numero, fala, titulo))
    gancho = roteiro.get("gancho_tela")
    texto = str((gancho or {}).get("texto") or "").strip() if isinstance(gancho, dict) else ""
    if not texto:
        if exigir_gancho_tela:
            problemas.append(
                "gancho_tela ausente: falta o texto na tela "
                f"(max {MAX_PALAVRAS_GANCHO_TELA} palavras)")
    return problemas
