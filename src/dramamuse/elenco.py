"""Ficha visual fixa dos personagens recorrentes da temporada S01."""
from __future__ import annotations

import re
import unicodedata

FICHA_ELENCO_S01 = {
    "ze_arlindo": {
        "idade_aparente": "Brazilian man in his late 50s",
        "rosto": "weathered angular face with deep-set dark eyes and a short gray-flecked beard",
        "cabelo": "short black hair graying at the temples",
        "roupa_base": "faded navy work shirt, brown trucker jacket and dark jeans",
        "paleta": "navy blue, tobacco brown and faded denim",
    },
    "dona_benedita": {
        "idade_aparente": "Brazilian woman in her early 70s",
        "rosto": "round dark-brown face with gentle deep wrinkles and attentive dark eyes",
        "cabelo": "white hair gathered in a low braided bun",
        "roupa_base": "long plum cotton dress, cream shawl and simple gold earrings",
        "paleta": "plum, cream and antique gold",
    },
}

_ALIASES = {
    "ze_arlindo": ("ze_arlindo", "zé arlindo", "the trucker"),
    "dona_benedita": ("dona_benedita", "dona benedita"),
}
_CAMPOS = ("idade_aparente", "rosto", "cabelo", "roupa_base", "paleta")


def _normalizar(texto: str) -> str:
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", texto.casefold())
                         if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento).strip()


def _contem(texto: str, trecho: str) -> bool:
    return f" {_normalizar(trecho)} " in f" {_normalizar(texto)} "


def _mencionados(*textos: str) -> list[str]:
    return [nome for nome in FICHA_ELENCO_S01
            if any(_contem(texto, alias) for texto in textos for alias in _ALIASES[nome])]


def aplicar_ficha_elenco(prompt: str, personagens: str = "") -> str:
    """Acrescenta só os descritores ausentes dos personagens citados ou listados."""
    resultado = prompt
    for nome in _mencionados(prompt, personagens):
        ficha = FICHA_ELENCO_S01[nome]
        faltantes = [ficha[campo] for campo in _CAMPOS if not _contem(resultado, ficha[campo])]
        if faltantes:
            bloco = f"Canonical appearance ({nome}): {'; '.join(faltantes)}."
            resultado = f"{resultado.rstrip()} {bloco}" if resultado.strip() else bloco
    return resultado


def checar_ficha_elenco(prompt: str, personagens: str = "") -> bool:
    """Confere todos os descritores de cada personagem citado ou listado."""
    return all(all(_contem(prompt, FICHA_ELENCO_S01[nome][campo]) for campo in _CAMPOS)
               for nome in _mencionados(prompt, personagens))
