"""Filtro anti-clichê e portões de estrutura do roteiro (OIT-75).

Três regras que não dependem de modelo e que o roteiro tem de cumprir antes do
render:

- **anti-slop**: nenhuma frase de IA barata no título, no gancho, no título do
  post ou em qualquer fala (`FRASES_PROIBIDAS_SLOP` / `achar_frases_slop`);
- **rehook de meio** (cena 3 ou 4, ~15-20 s): uma frase que contradiz a primeira
  suposição do espectador e reabre a tensão antes do clímax
  (`validar_rehook_meio`);
- **loop invisível** (última cena -> cena 1): a última frase não pode ser
  despedida ("the end", "thanks for watching") e precisa fechar o replay, ou
  pelo campo `loop_fim_inicio` ou por uma ponte lexical com a cena 1 / o
  `gancho_proximo` (`validar_loop_invisivel`).

O módulo é folha: não importa `juizes`, `temporada` nem `fabrica_roteiros`, para
poder ser usado pelos três sem ciclo.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

# Clichês de IA que o modelo deixa passar: EN e PT, na forma mais comum.
FRASES_PROIBIDAS_SLOP: tuple[str, ...] = (
    "little did he know",
    "little did she know",
    "little did they know",
    "little did i know",
    "chills down my spine",
    "shivers down my spine",
    "sent chills down",
    "blood ran cold",
    "testament to",
    "delve into",
    "in a world where",
    "more than meets the eye",
    "what happened next will shock",
    "you won't believe what",
    "not for the faint of heart",
    "mal sabia ele",
    "mal sabia ela",
    "um arrepio na espinha",
    "gelou o sangue",
)

# Marcadores de virada/contradição que valem como rehook na cena 3 ou 4.
MARCADORES_VIRADA: tuple[str, ...] = (
    "but", "except", "until", "wasn't", "never", "wrong", "instead", "already",
    "inside", "only", "no one", "nobody", "nothing",
    "mas", "só que", "exceto", "nunca", "errado", "já estava", "?", "—",
)
# Pontuação de virada não sobrevive à normalização (o travessão não é ASCII).
_PONTUACAO_VIRADA = ("?", "—", "–")

# Assinatura de canal no fim do vídeo: mata o replay, então reprova.
DESFECHOS_MORTOS: tuple[str, ...] = (
    "the end", "thanks for watching", "subscribe", "follow for more",
)

MIN_CENAS_REHOOK = 5
MIN_PALAVRAS_REHOOK = 3
MIN_LETRAS_CONTEUDO = 4

_PALAVRA = re.compile(r"[a-z0-9']+")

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
    "without", "while", "until", "because", "every", "each", "own",
})


def _normalizar(texto: object) -> str:
    """Minúsculas, sem acento, aspas tipográficas viradas e espaço colapsado."""
    base = unicodedata.normalize("NFKD", str(texto or ""))
    base = "".join(c for c in base if not unicodedata.combining(c))
    base = (base.replace("’", "'").replace("‘", "'")
            .replace("“", '"').replace("”", '"'))
    return re.sub(r"\s+", " ", base).strip().casefold()


_SLOP_NORMALIZADO: tuple[tuple[str, str], ...] = tuple(
    (frase, _normalizar(frase)) for frase in FRASES_PROIBIDAS_SLOP)


def _textos_do_roteiro(roteiro: dict) -> list[tuple[str, str]]:
    """(campo, texto) que o filtro anti-slop mede: título, gancho, post e falas."""
    dados = roteiro if isinstance(roteiro, dict) else {}
    textos: list[tuple[str, str]] = []
    for campo in ("titulo", "gancho_proximo"):
        valor = dados.get(campo)
        if isinstance(valor, str) and valor.strip():
            textos.append((campo, valor))
    meta = dados.get("metadados")
    if isinstance(meta, dict):
        valor = meta.get("titulo_post")
        if isinstance(valor, str) and valor.strip():
            textos.append(("metadados.titulo_post", valor))
    cenas = dados.get("cenas")
    if isinstance(cenas, list):
        for numero, cena in enumerate(cenas, 1):
            if isinstance(cena, dict):
                fala = cena.get("fala")
                if isinstance(fala, str) and fala.strip():
                    textos.append((f"cena {numero}", fala))
    return textos


def achar_frases_slop(roteiro: dict) -> list[str]:
    """Frases proibidas presentes no roteiro, na ordem de `FRASES_PROIBIDAS_SLOP`.

    Compara sem acento e sem caixa (o mesmo clichê em PT ou EN, com aspas
    tipográficas, cai igual). Devolve a grafia canônica da lista, sem repetir.
    """
    achados: list[str] = []
    for _campo, texto in _textos_do_roteiro(roteiro):
        normal = _normalizar(texto)
        for frase, alvo in _SLOP_NORMALIZADO:
            if frase in achados:
                continue
            if alvo and alvo in normal:
                achados.append(frase)
    return achados


def _cenas(roteiro: dict) -> list[str]:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return []
    return [str(c.get("fala") or "").strip() for c in cenas if isinstance(c, dict)]


def _acha_marcador(texto: str) -> list[str]:
    """Marcadores de virada no texto, comparando palavra inteira e pontuação."""
    normal = _normalizar(texto)
    achados: list[str] = []
    for marcador in MARCADORES_VIRADA:
        if marcador in _PONTUACAO_VIRADA:
            if marcador in texto:
                achados.append(marcador)
            continue
        alvo = _normalizar(marcador)
        if not alvo:
            continue
        padrao = r"(?<![a-z0-9])" + re.escape(alvo) + r"(?![a-z0-9])"
        if re.search(padrao, normal):
            achados.append(marcador)
    return achados


def validar_rehook_meio(roteiro: dict) -> tuple[bool, str]:
    """Virada de meio: campo `rehook` explícito ou marcador na cena 3 ou 4.

    O rehook é o que impede o vídeo de virar uma subida reta até o twist: uma
    frase, por volta dos 15-20 s, que derruba a primeira suposição do espectador.
    Roteiro que declara `rehook` passa (o campo é a decisão autoral); sem o
    campo, a cena 3 ou a 4 precisa carregar um marcador de contradição.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}
    declarado = str(dados.get("rehook") or "").strip()
    if declarado:
        palavras = len(declarado.split())
        if palavras < MIN_PALAVRAS_REHOOK:
            return False, (f"rehook com {palavras} palavras (minimo "
                           f"{MIN_PALAVRAS_REHOOK}): precisa ser uma frase")
        return True, f"rehook declarado: {declarado!r}"
    cenas = _cenas(dados)
    if len(cenas) < MIN_CENAS_REHOOK:
        return False, (f"rehook de meio sem cena 3/4: o episodio tem {len(cenas)} "
                       f"cenas (minimo {MIN_CENAS_REHOOK})")
    trecho = " / ".join(cenas[2:4])
    achados = _acha_marcador(trecho)
    if achados:
        return True, (f"virada de meio nas cenas 3-4 (marcador "
                      f"{', '.join(repr(a) for a in achados[:3])})")
    return False, ("rehook de meio ausente: sem `rehook` declarado e sem marcador "
                   "de virada na cena 3 ou 4; a tensao sobe reta ate o twist")


def _conteudo(texto: str) -> set[str]:
    """Palavras de conteúdo (4+ letras, fora da lista de função)."""
    return {p for p in _PALAVRA.findall(_normalizar(texto))
            if len(p) >= MIN_LETRAS_CONTEUDO and p not in _STOPWORDS}


def validar_loop_invisivel(roteiro: dict) -> tuple[bool, str]:
    """Loop invisível: a última frase não assina embaixo e fecha o replay.

    Sem campo `loop_fim_inicio`, exige ponte lexical entre a última fala e a
    cena 1 ou o `gancho_proximo`. Despedida ("the end", "thanks for watching")
    reprova sempre: quebra o replay, que é o ponto do loop.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}
    cenas = _cenas(dados)
    if not cenas:
        return False, "loop invisivel: episodio sem fala"
    ultima = _normalizar(cenas[-1]).rstrip(" .!?…")
    for morto in DESFECHOS_MORTOS:
        if ultima.endswith(_normalizar(morto)):
            return False, (f"loop invisivel: a ultima fala assina embaixo "
                           f"({morto!r}) e mata o replay")
    ponte = dados.get("loop_fim_inicio")
    if isinstance(ponte, str) and ponte.strip():
        return True, (f"loop invisivel declarado: {ponte.strip()!r} fecha na "
                      "primeira cena")
    comuns = sorted((_conteudo(cenas[0]) & _conteudo(cenas[-1]))
                    | (_conteudo(str(dados.get("gancho_proximo") or ""))
                       & _conteudo(cenas[-1])))
    if comuns:
        return True, ("loop invisivel por ponte lexical com a cena 1/gancho: "
                      + ", ".join(comuns[:4]))
    return False, ("loop invisivel ausente: sem `loop_fim_inicio` e sem ponte "
                   "lexical entre a ultima fala e a cena 1 ou o gancho_proximo")


_MENCOES_PROIBIDAS = re.compile(
    r"\b(brazilian\s+night|based on a true story|true story|real footage|real event)\b"
)
_TERMOS_DE_IMAGEM_PROIBIDOS = re.compile(r"\b(child|kid|minor|gore|blood|mutilated)\b")


def _textos_de_imagem(roteiro: dict) -> Iterator[tuple[str, object]]:
    cenas = roteiro.get("cenas")
    if not isinstance(cenas, list):
        return
    for numero, cena in enumerate(cenas, 1):
        if not isinstance(cena, dict):
            continue
        prefixo = f"cena {numero}"
        yield f"{prefixo}.prompt_imagem", cena.get("prompt_imagem")
        imagens = cena.get("imagens")
        if isinstance(imagens, list):
            for indice, imagem in enumerate(imagens, 1):
                campo = f"{prefixo}.imagens[{indice}]"
                if isinstance(imagem, dict):
                    for chave, valor in imagem.items():
                        yield f"{campo}.{chave}", valor
                else:
                    yield campo, imagem


def validar_conformidade_canal(roteiro: dict) -> list[str]:
    """Localiza menções proibidas no roteiro e termos restritos nas imagens."""
    textos: list[tuple[str, object]] = list(_textos_do_roteiro(roteiro))
    gancho = roteiro.get("gancho_tela")
    textos.extend([
        ("titulo_post", roteiro.get("titulo_post")),
        ("gancho_tela", gancho.get("texto") if isinstance(gancho, dict) else gancho),
    ])
    erros = []
    for campos, padroes in (
        (textos, (_MENCOES_PROIBIDAS,)),
        (_textos_de_imagem(roteiro), (_MENCOES_PROIBIDAS, _TERMOS_DE_IMAGEM_PROIBIDOS)),
    ):
        for campo, texto in campos:
            if not isinstance(texto, str):
                continue
            normalizado = _normalizar(texto)
            for padrao in padroes:
                for termo in dict.fromkeys(padrao.findall(normalizado)):
                    erros.append(f"{campo}: termo proibido '{termo}'")
    return erros
