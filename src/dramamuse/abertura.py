"""Regras dos 5 primeiros segundos do roteiro EN (gancho de retencao).

Dados reais (set-out/2026): no YouTube o publico sai aos 9-10 s (~12% assistido).
As aberturas que prendem trazem conflito em 1a pessoa de cara (E12 "The tape knew
what I was stealing."; E13 "Never take a tape from a dying woman.") e uma prova
estranha concreta logo depois; as que perdem abrem com cenario ("Power cut on a
Canastra cheese farm. The radio log starts: ...", E14) ou exposicao (E11 cena 2,
"I live in Brazil's Jequitinhonha Valley. On certain Fridays...").

`REGRAS_GANCHO` e o texto em ingles que entra no contexto da geracao
(`temporada.contexto`, bloco "HOOK RULES (first 5 seconds):"). `checar_abertura`
mede o roteiro e devolve a lista de problemas (vazia = ok); o pipeline usa no
roteiro novo do LLM (en_folclore), antes do Jev, exigindo `gancho_tela`, e o
`--verificar` usa sem exigir (episodios antigos nao quebram). As regras sao
conservadoras: contam a 1a frase das duas primeiras cenas (ate o primeiro . ? !
ou —), reconhecem so os prefixos literais de cenario/moldura medidos e comparam
a frase com o `titulo`; nada de julgar semantica, lugar/regiao ou o meio da frase.
"""
from __future__ import annotations

import re

# Texto em ingles para o prompt do roteiro EN (o contexto da geracao monta o bloco).
REGRAS_GANCHO = (
    "- First sentence (up to the first . ? ! or em dash): at most 10 words, "
    "about 2 seconds of speech.\n"
    "- Cold open at the most intense moment: an impossible claim, a forbidden "
    "rule or a transgression in the first person; never scenery, weather, time, "
    "place or a frame.\n"
    "- No title, intro or frame (\"diary entry\", \"tape\", \"recording\", "
    "\"this is\") in the first two sentences.\n"
    "- The second sentence escalates with a concrete strange proof happening "
    "now: what the narrator sees, hears or feels in the moment, not backstory "
    "and not geography; name the place or region only after ~8 seconds.\n"
    "- Frame 0: close-up of the most intense object or threat.\n"
    "- On-screen text at frame 0: at most 6 words."
)

MAX_PALAVRAS_FRASE = 10  # ~2 s de fala
MAX_PALAVRAS_GANCHO_TELA = 6  # texto na tela no frame 0

# Inicios de cenario/tempo/moldura listados a partir dos episodios reais (E14 abre
# com "Power cut ..."). Conservador: so o inicio da 1a frase, literal, com palavra
# completa; lugar/regiao depois da 5a palavra nao e checado (o prompt pede, a
# checagem nao arrisca falso positivo).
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
    if len(palavras) > MAX_PALAVRAS_FRASE:
        problemas.append(
            f"{onde} com {len(palavras)} palavras (max {MAX_PALAVRAS_FRASE}): {frase!r}")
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
    """Problemas de gancho dos 5 primeiros segundos (vazio = ok).

    Mede a 1a frase das duas primeiras cenas e o `gancho_tela` do roteiro como o
    pipeline grava (`{"texto": ..., "imagem_frame0": ...}`). Semantica (prova
    estranha, cold open) fica no prompt; aqui so o que da para medir sem julgar.
    `exigir_gancho_tela=True` (roteiro novo do LLM, antes do Jev): sem texto no
    gancho e problema; o `--verificar` chama sem exigir (episodios antigos).
    """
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
    elif len(texto.split()) > MAX_PALAVRAS_GANCHO_TELA:
        problemas.append(
            f"gancho_tela com {len(texto.split())} palavras "
            f"(max {MAX_PALAVRAS_GANCHO_TELA}): {texto!r}")
    return problemas
