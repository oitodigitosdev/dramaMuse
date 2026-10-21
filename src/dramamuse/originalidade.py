"""Originalidade do lote e QA de imagem: os portoes anti fabrica-robô.

Duas coisas diferentes:

- `checar_lote`: o texto nao pode ser a mesma peca com o nome trocado. Mede
  8-gramas de palavras (minusculas, sem pontuacao) compartilhados entre dois
  episodios do lote; o 8-grama precisa ter >=3 tokens nao-stopword para contar
  (stopword sozinha nao e assinatura). Qualquer 8-grama identico reprova.
- `qa_imagem`: mensuravel e honesto. Arquivo existe, modo RGB/RGBA, desvio
  padrao da luminancia >= 8 (chapa/placeholder reprova) e, se o tesseract
  existir, OCR reprova texto queimado fora do `gancho_tela` (>= 8 palavras).
  Maos e rostos deformados NAO tem modelo de visao: fica `NOT_MEASURED`,
  `obrigatoria=False`, com o detalhe honesto. Nunca PASS silencioso.

Sem rede em nenhum caminho.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import unicodedata

from .contrato import Checagem

JANELA_NGRAMA = 8
MIN_TOKENS_UTEIS = 3
MIN_DESVIO_LUMINANCIA = 8.0
MAX_PALAVRAS_OCR_FORA = 8
MODOS_VALIDOS = ("RGB", "RGBA")

# Stopwords para decidir se um 8-grama tem conteudo. Mesma ideia de
# `seriado._STOPWORDS`, com as palavras funcionais que aparecem em prosa EN.
_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "if", "so", "as", "at", "by", "for",
    "from", "in", "into", "of", "on", "onto", "over", "to", "up", "with",
    "that", "this", "these", "those", "it", "its", "is", "are", "was", "were",
    "be", "been", "being", "am", "do", "does", "did", "not", "no", "my", "me",
    "i", "you", "your", "he", "she", "we", "they", "them", "his", "her",
    "our", "their", "there", "here", "what", "when", "where", "which", "who",
    "how", "why", "just", "only", "then", "than", "too", "very", "all", "any",
    "some", "one", "two", "out", "off", "again", "still", "would", "could",
    "should", "have", "has", "had", "will", "can", "about", "after", "before",
    "night", "tape", "road",
})

_PALAVRA = re.compile(r"[a-z0-9']+")


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _palavras(texto: str) -> list[str]:
    """Palavras minusculas, sem pontuacao (8-gramas do texto falado)."""
    return _PALAVRA.findall(_sem_acento(str(texto or "")).casefold())


def _narracao(roteiro: dict) -> str:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return ""
    falas = [str(c.get("fala") or "").strip() for c in cenas if isinstance(c, dict)]
    return " ".join(f for f in falas if f)


def _id(roteiro: dict) -> str:
    return str((roteiro or {}).get("id") or (roteiro or {}).get("episodio") or "?")


def ngramas(texto: str, n: int = JANELA_NGRAMA) -> set[tuple[str, ...]]:
    palavras = _palavras(texto)
    return {tuple(palavras[i:i + n]) for i in range(len(palavras) - n + 1)}


def _tem_conteudo(grama: tuple[str, ...]) -> bool:
    return sum(1 for p in grama if p not in _STOPWORDS) >= MIN_TOKENS_UTEIS


def checar_lote(roteiros: list[dict], n: int = JANELA_NGRAMA) -> dict:
    """8-gramas identicos entre dois episodios do lote (com conteudo) reprovam."""
    textos = {_id(r): _narracao(r) for r in (roteiros or []) if isinstance(r, dict)}
    gramas = {chave: {g for g in ngramas(texto, n) if _tem_conteudo(g)}
              for chave, texto in textos.items()}
    ids = list(textos)
    problemas: list[str] = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            comuns = gramas[a] & gramas[b]
            if not comuns:
                continue
            exemplo = " ".join(sorted(comuns)[0])
            problemas.append(
                f"ngrama_repetido: {a} e {b} compartilham {len(comuns)} 8-grama(s) "
                f"com conteudo, ex.: {exemplo!r}")
    detalhe = (f"{len(ids)} episodios, nenhum {n}-grama de conteudo repetido"
               if not problemas else "; ".join(problemas))
    return {"ok": not problemas, "notas": [{"nome": "ngramas", "ok": not problemas,
                                            "detalhe": detalhe}],
            "problemas": problemas}


def _checagem_dict(c: Checagem) -> dict:
    return {"nome": c.nome, "ok": c.ok, "estado": c.estado,
            "obrigatoria": c.obrigatoria, "valor": c.valor,
            "esperado": c.esperado, "motivo": c.motivo}


def _ocr(caminho: str) -> str | None:
    if not shutil.which("tesseract"):
        return None
    try:
        saida = subprocess.run(["tesseract", caminho, "stdout"],
                               capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return saida.stdout or ""


def qa_imagem(caminho: str, gancho_tela: str | None = None) -> dict:
    """QA mensuravel de uma imagem (capa/frame): luminancia, modo e OCR honesto."""
    from PIL import Image, ImageStat

    texto_gancho = _sem_acento(str(gancho_tela or "")).casefold()
    permitidas = set(_palavras(texto_gancho))
    checagens: list[Checagem] = []
    existe = os.path.isfile(caminho)
    checagens.append(Checagem("arquivo", existe, "existe" if existe else "ausente",
                              "arquivo de imagem"))
    if not existe:
        return {"ok": False, "checagens": [_checagem_dict(c) for c in checagens]}
    try:
        with Image.open(caminho) as im:
            modo = im.mode
            lum = im.convert("L")
            desvio = float(ImageStat.Stat(lum).stddev[0])
    except (OSError, ValueError) as exc:
        checagens.append(Checagem("leitura", False, type(exc).__name__,
                                  "imagem legivel"))
        return {"ok": False, "checagens": [_checagem_dict(c) for c in checagens]}
    checagens.append(Checagem("modo", modo in MODOS_VALIDOS, modo, "RGB ou RGBA"))
    checagens.append(Checagem(
        "luminancia", desvio >= MIN_DESVIO_LUMINANCIA, f"desvio {desvio:.1f}",
        f">= {MIN_DESVIO_LUMINANCIA:g} (chapa/placeholder reprova)"))

    texto = _ocr(caminho)
    if texto is None:
        checagens.append(Checagem(
            "ocr", False, "tesseract ausente; nao medido",
            "texto queimado so dentro do gancho_tela", estado="NOT_MEASURED",
            obrigatoria=False))
    else:
        vistas = _palavras(texto)
        fora = [p for p in vistas if p not in permitidas]
        checagens.append(Checagem(
            "ocr", len(fora) < MAX_PALAVRAS_OCR_FORA,
            f"{len(fora)} palavras fora do gancho_tela",
            f"< {MAX_PALAVRAS_OCR_FORA} palavras queimadas fora do gancho"))

    # Sem modelo de visao nao existe PASS de maos/rostos: fica registrado como
    # nao medido, nunca como aprovado.
    checagens.append(Checagem(
        "maos_rostos", False, "sem modelo de visao; nao medido",
        "maos e rostos sem deformacao (exige modelo de visao)",
        estado="NOT_MEASURED", obrigatoria=False))

    return {"ok": all(c.ok for c in checagens),
            "checagens": [_checagem_dict(c) for c in checagens]}
