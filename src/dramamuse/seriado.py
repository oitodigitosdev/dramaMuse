"""Seriado The Night Road Tapes: regras do capitulo continuo e coesao mensuravel.

O app agora gera UM capitulo por dia da serie, e o capitulo novo tem de
continuar o anterior: mesmo narrador, primeira fala no ultimo gancho falado do
capitulo anterior, exatamente um fio aberto avancado, e ultima fala = o gancho
que o proximo capitulo e obrigado a abrir. `checar_coesao` mede isso sem LLM:
contagem de palavras e tokens distintivos em comum com a cauda do texto do
capitulo anterior, com a primeira fala falada e com a ultima frase da ultima
fala. O LLM nao passa pelo portao se nao bater; reescreve ate 3x (pipeline).
"""
from __future__ import annotations

import math
import re

REGRAS_SERIADO = (
    "- This is the next chapter of ONE ongoing series, not a standalone tale: "
    "the same truck driver in the same night cab with the same recorder, in first "
    "person.\n"
    "- The first spoken line continues the last spoken hook of the previous "
    "chapter; it never restarts the series and never opens a new unrelated "
    "account.\n"
    "- Advance exactly one open thread from the previous chapter; the other open "
    "threads stay hanging.\n"
    "- The last spoken line is the hook the NEXT chapter is required to open "
    "with; do not resolve it here.\n"
    "- Do not resolve the season. Do not repeat an episode that is already on air."
)

_STOPWORDS = frozenset({
    "the", "that", "this", "with", "from", "your", "they", "them", "have",
    "been", "were", "night", "tape", "road", "just", "only", "then", "than",
    "into", "over", "after", "before", "what", "when", "where", "which",
    "would", "could", "should", "there", "here", "about",
})

_TOKEN = re.compile(r"[a-z]{4,}")
_BLOCO_JSON = re.compile(r"```json\s*\{.*?\}\s*```", re.DOTALL | re.IGNORECASE)

MIN_PALAVRAS_ABRE = 4
MIN_TOKENS_ABRE = 2
MIN_PALAVRAS_FIO = 3
MIN_PALAVRAS_GANCHO = 4
MIN_TOKENS_GANCHO = 2
ULTIMAS_PALAVRAS_ANTERIOR = 80
# Cobertura falada: a primeira fala e a ultima frase da ultima fala precisam
# repetir a maior parte dos tokens distintivos do campo correspondente.
FRACAO_TOKENS_ABRE_NA_PRIMEIRA_FALA = 0.6
FRACAO_TOKENS_GANCHO_NA_ULTIMA_FRASE = 0.6
MIN_TOKENS_COBERTURA_FALADA = 2


def _tokens_distintivos(texto: str) -> set[str]:
    """Tokens ascii [a-z]{4,} do texto, sem as stopwords curtas."""
    return {t for t in _TOKEN.findall(texto.lower()) if t not in _STOPWORDS}


def _palavras(texto: str) -> list[str]:
    return texto.split()


def _primeira_fala(roteiro: dict) -> str:
    """Texto falado da primeira cena com fala nao vazia."""
    cenas = roteiro.get("cenas") or []
    if isinstance(cenas, list):
        for cena in cenas:
            if not isinstance(cena, dict):
                continue
            fala = str(cena.get("fala") or "").strip()
            if fala:
                return str(cena["fala"]).strip()
    return ""


def _ultima_fala(roteiro: dict) -> str:
    cenas = roteiro.get("cenas") or []
    if isinstance(cenas, list):
        for cena in reversed(cenas):
            if not isinstance(cena, dict):
                continue
            fala = str(cena.get("fala") or "").strip()
            if fala:
                return str(cena["fala"]).strip()
    return ""


def _ultima_frase(texto: str) -> str:
    """Ultimo trecho nao vazio ao dividir em [.!?]; sem pontuacao, a fala inteira."""
    trechos = [t.strip() for t in re.split(r"[.!?]", texto) if t.strip()]
    return trechos[-1] if trechos else ""


def _min_tokens_cobertura(tokens: set[str], fracao: float) -> int:
    """max(2, ceil(fracao * |tokens|)): o piso que a fala precisa repetir."""
    return max(MIN_TOKENS_COBERTURA_FALADA, math.ceil(fracao * len(tokens)))


def checar_coesao(roteiro: dict, texto_anterior: str) -> list[str]:
    """Problemas de continuidade do capitulo novo contra o anterior, sem LLM.

    "Primeira fala" e o texto falado da primeira cena com fala nao vazia;
    "ultima fala", o da ultima cena com fala nao vazia. Os tokens distintivos
    usam a mesma normalizacao de `_tokens_distintivos` (minusculas ascii,
    `[a-z]{4,}`, sem as stopwords). A "ultima frase" e o ultimo trecho nao
    vazio ao dividir a ultima fala em `[.!?]`; sem pontuacao, e a fala inteira.

    * abre_do_anterior: >= 4 palavras e >= 2 tokens distintivos em comum com as
      ultimas 80 palavras do texto do capitulo anterior.
    * abre_na_primeira_fala: com A = tokens distintivos de abre_do_anterior,
      a primeira fala precisa repetir >= max(2, ceil(0.6*|A|)) tokens de A
      (`FRACAO_TOKENS_ABRE_NA_PRIMEIRA_FALA`,
      `MIN_TOKENS_COBERTURA_FALADA`).
    * fio_que_avanca: >= 3 palavras.
    * gancho_proximo: >= 4 palavras e >= 2 tokens distintivos em comum com a
      fala da ultima cena.
    * gancho_na_ultima_fala: com G = tokens distintivos de gancho_proximo,
      a ULTIMA FRASE da ultima fala precisa repetir
      >= max(2, ceil(0.6*|G|)) tokens de G
      (`FRACAO_TOKENS_GANCHO_NA_ULTIMA_FRASE`).

    Se A ou G for vazio, o problema do proprio campo (ja emitido pelas regras
    acima) cobre a falha; a regra de cobertura falada nao duplica a mensagem.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}

    def texto(campo: str) -> str:
        valor = dados.get(campo)
        return valor.strip() if isinstance(valor, str) else ""

    abre = texto("abre_do_anterior")
    fio = texto("fio_que_avanca")
    gancho = texto("gancho_proximo")
    primeira_fala = _primeira_fala(dados)
    ultima_fala = _ultima_fala(dados)
    ultima_frase = _ultima_frase(ultima_fala)

    tokens_abre = _tokens_distintivos(abre)
    tokens_gancho = _tokens_distintivos(gancho)
    bruto_anterior = str(texto_anterior or "")
    sem_json = _BLOCO_JSON.sub("", bruto_anterior).strip()
    cauda = " ".join(_palavras(sem_json or bruto_anterior)[-ULTIMAS_PALAVRAS_ANTERIOR:])
    comuns_abre = tokens_abre & _tokens_distintivos(cauda)
    comuns_gancho = tokens_gancho & _tokens_distintivos(ultima_fala)

    problemas: list[str] = []

    if not abre:
        problemas.append("abre_do_anterior ausente ou vazio")
    else:
        palavras_abre = len(_palavras(abre))
        if palavras_abre < MIN_PALAVRAS_ABRE:
            problemas.append(
                f"abre_do_anterior com {palavras_abre} palavras "
                f"(minimo {MIN_PALAVRAS_ABRE})")
        if len(comuns_abre) < MIN_TOKENS_ABRE:
            problemas.append(
                f"abre_do_anterior sem {MIN_TOKENS_ABRE} tokens do final do "
                "capitulo anterior")
        if tokens_abre:
            cobertura = tokens_abre & _tokens_distintivos(primeira_fala)
            exigidos = _min_tokens_cobertura(
                tokens_abre, FRACAO_TOKENS_ABRE_NA_PRIMEIRA_FALA)
            if len(cobertura) < exigidos:
                problemas.append(
                    "primeira fala não abre com abre_do_anterior "
                    f"({len(cobertura)} de {len(tokens_abre)} tokens)")

    if not fio:
        problemas.append("fio_que_avanca ausente ou vazio")
    else:
        palavras_fio = len(_palavras(fio))
        if palavras_fio < MIN_PALAVRAS_FIO:
            problemas.append(
                f"fio_que_avanca com {palavras_fio} palavras "
                f"(minimo {MIN_PALAVRAS_FIO})")

    if not gancho:
        problemas.append("gancho_proximo ausente ou vazio")
    else:
        palavras_gancho = len(_palavras(gancho))
        if palavras_gancho < MIN_PALAVRAS_GANCHO:
            problemas.append(
                f"gancho_proximo com {palavras_gancho} palavras "
                f"(minimo {MIN_PALAVRAS_GANCHO})")
        if not ultima_fala:
            problemas.append("gancho_proximo sem fala na ultima cena")
        else:
            if len(comuns_gancho) < MIN_TOKENS_GANCHO:
                problemas.append(
                    f"gancho_proximo sem {MIN_TOKENS_GANCHO} tokens da ultima fala")
            if tokens_gancho:
                cobertura = tokens_gancho & _tokens_distintivos(ultima_frase)
                exigidos = _min_tokens_cobertura(
                    tokens_gancho, FRACAO_TOKENS_GANCHO_NA_ULTIMA_FRASE)
                if len(cobertura) < exigidos:
                    problemas.append(
                        "última frase não fecha com gancho_proximo "
                        f"({len(cobertura)} de {len(tokens_gancho)} tokens)")

    return problemas
