"""So mede o que da para medir sem julgar semantica; o resto fica no prompt."""
from __future__ import annotations

import re

REGRAS_GANCHO = (
    "- Open with a self-contained compelling rule or uncanny event.\n"
    "- Establish a named protagonist and what is at stake.\n"
    "- Show the threat through sensory action and escalate the danger.\n"
    "- The frame 0 text supports the hook without revealing the twist."
)

MAX_PALAVRAS_FRASE = 10  # ~2 s de fala
MAX_PALAVRAS_GANCHO_TELA = 6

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


def checar_abertura(roteiro: dict, exigir_gancho_tela: bool = False) -> list[str]:
    cenas = roteiro.get("cenas") or []
    if not (isinstance(cenas, list) and cenas
            and isinstance(cenas[0], dict)
            and str(cenas[0].get("fala") or "").strip()):
        return ["cena 1: roteiro sem fala na primeira cena"]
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
