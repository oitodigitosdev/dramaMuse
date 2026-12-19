"""Integridade ponta a ponta entre roteiro aprovado, fala, Whisper e legenda.

Fecha a lacuna do caso T1C: a ultima palavra ("her") cortada no fim do audio
com ~0,36 s de silencio passava pela folga de fim de legenda (0,5 s). Aqui a
ultima palavra, as negacoes, as quantidades e os nomes proprios do roteiro
sao confrontados com a legenda (e, quando ha Whisper, com as palavras do
Whisper + uma segunda evidencia acustica na janela final).
"""
from __future__ import annotations

import math
import re
import subprocess
import unicodedata
import wave
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Estados da classificacao do fim da fala.
OK = "ok"
ESTADO_OK = OK
CORTE_CONFIRMADO = "corte_confirmado"
CORTE = CORTE_CONFIRMADO
ESTADO_CORTE_CONFIRMADO = CORTE_CONFIRMADO
CORTE_SUSPEITO = "corte_suspeito"
ESTADO_CORTE_SUSPEITO = CORTE_SUSPEITO
INCERTEZA_ASR = "incerteza_asr"
ESTADO_INCERTEZA_ASR = INCERTEZA_ASR
DUVIDA_ASR = INCERTEZA_ASR

LIMIAR_SILENCIO_DBFS = -45.0
JANELA_FINAL_PADRAO_S = 0.4
PALAVRA_CURTA_MAX_CHARS = 4

_CONTRACOES: dict[str, str] = {
    "don't": "do not", "can't": "cannot", "won't": "will not",
    "hasn't": "has not", "haven't": "have not", "hadn't": "had not",
    "didn't": "did not", "doesn't": "does not", "isn't": "is not",
    "aren't": "are not", "wasn't": "was not", "weren't": "were not",
    "couldn't": "could not", "wouldn't": "would not",
    "shouldn't": "should not", "mustn't": "must not",
    "needn't": "need not", "shan't": "shall not",
    "i'm": "i am", "he's": "he is", "she's": "she is", "it's": "it is",
    "that's": "that is", "there's": "there is", "here's": "here is",
    "what's": "what is", "where's": "where is", "who's": "who is",
    "when's": "when is", "why's": "why is", "how's": "how is",
    "you're": "you are", "we're": "we are", "they're": "they are",
    "i've": "i have", "you've": "you have", "we've": "we have",
    "they've": "they have", "i'll": "i will", "you'll": "you will",
    "he'll": "he will", "she'll": "she will", "it'll": "it will",
    "we'll": "we will", "they'll": "they will",
    "i'd": "i would", "you'd": "you would", "he'd": "he would",
    "she'd": "she would", "we'd": "we would", "they'd": "they would",
    "let's": "let us",
}
# Ordem decrescente de comprimento para casar as formas mais longas primeiro.
_RE_CONTRACAO = re.compile(
    r"\b(?:" + "|".join(
        re.escape(k) for k in sorted(_CONTRACOES, key=len, reverse=True)) + r")\b")

_NUMEROS_POR_EXTENSO: dict[str, int] = {
    "zero": 0, "um": 1, "uma": 1, "one": 1, "dois": 2, "duas": 2, "two": 2,
    "tres": 3, "three": 3, "quatro": 4, "four": 4, "cinco": 5, "five": 5,
    "seis": 6, "six": 6, "sete": 7, "seven": 7, "oito": 8, "eight": 8,
    "nove": 9, "nine": 9, "dez": 10, "ten": 10, "onze": 11, "eleven": 11,
    "doze": 12, "twelve": 12, "treze": 13, "thirteen": 13,
    "catorze": 14, "quatorze": 14, "fourteen": 14,
    "quinze": 15, "fifteen": 15, "dezesseis": 16, "sixteen": 16,
    "dezessete": 17, "seventeen": 17, "dezoito": 18, "eighteen": 18,
    "dezenove": 19, "nineteen": 19, "vinte": 20, "twenty": 20,
    "trinta": 30, "thirty": 30, "quarenta": 40, "forty": 40,
    "cinquenta": 50, "fifty": 50, "sessenta": 60, "sixty": 60,
    "setenta": 70, "seventy": 70, "oitenta": 80, "eighty": 80,
    "noventa": 90, "ninety": 90,
}

_DEZENAS_COMPOSTAS: frozenset[int] = frozenset({20, 30, 40, 50, 60, 70, 80, 90})

# Palavras funcionais/comuns de inicio de frase (EN/PT), sem acento/caixa:
# capitalizadas nessa posicao NAO sao nomes proprios.
_PALAVRAS_INICIO_FUNCAO: frozenset[str] = frozenset({
    # EN: artigos/determinantes/pronomes possessivos e demonstrativos
    "the", "a", "an", "this", "that", "these", "those", "my", "his", "her",
    "their", "our", "your", "its", "each", "every", "all", "any", "some",
    "another", "other",
    # EN: pronomes e interrogativos
    "he", "she", "it", "they", "we", "you", "me", "him", "them", "us",
    "who", "what", "when", "where", "why", "how", "whose", "whom", "which",
    # EN: preposicoes, conjuncoes e adverbios comuns
    "in", "on", "at", "to", "of", "for", "from", "with", "by", "about",
    "into", "over", "under", "after", "before", "between", "through",
    "if", "but", "and", "or", "so", "nor", "yet", "as", "while", "because",
    "there", "here", "then", "now", "soon", "once", "still", "just",
    "only", "even", "also", "always", "often", "sometimes", "already",
    "very", "really", "please",
    # EN: negacao/afirmacao e auxiliares
    "no", "not", "never", "yes", "do", "does", "did", "dont", "cannot",
    "cant", "can", "could", "will", "would", "should", "must", "shall",
    "may", "might", "am", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had",
    # EN: indefinidos e ordinais comuns
    "something", "someone", "somebody", "nothing", "nobody", "anybody",
    "anyone", "anything", "everything", "everyone", "everybody",
    "last", "next", "first", "second", "third", "fourth", "fifth",
    # EN: numerais por extenso 0-90
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
    "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    # PT: artigos, preposicoes, pronomes e demonstrativos
    "o", "os", "um", "uma", "uns", "umas", "na", "nos",
    "nas", "em", "de", "da", "dos", "das", "ao", "aos", "por", "para",
    "com", "sem", "ele", "ela", "eles", "elas", "nosso", "nossa", "voce",
    "voces", "eu", "meu", "minha", "seu", "sua", "isso", "isto", "aquilo",
    "este", "esta", "esse", "essa", "aquele", "aquela",
    # PT: adverbios, conjuncoes e inicio comum
    "aqui", "ali", "la", "entao", "quando", "enquanto", "mas", "e", "ou",
    "se", "porque", "pois", "como", "onde", "depois", "antes", "agora",
    "ja", "ainda", "tambem", "sempre", "nao", "nunca", "sim", "favor",
    "todos", "todas", "tudo", "nada", "ninguem", "alguem", "algo",
    "nenhum", "nenhuma", "cada", "outro", "outra", "primeiro", "primeira",
    "segundo", "segunda", "terceiro", "terceira", "ultimo", "ultima",
    "proximo", "proxima",
    # PT: numerais por extenso 0-90 (ja sem acento)
    "dois", "duas", "tres", "quatro", "cinco", "seis", "sete",
    "oito", "nove", "dez", "onze", "doze", "treze", "catorze", "quatorze",
    "quinze", "dezesseis", "dezessete", "dezoito", "dezenove", "vinte",
    "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta",
    "noventa",
})

NEGACOES: frozenset[str] = frozenset({
    "not", "no", "never", "none", "nothing", "nobody", "nowhere",
    "neither", "nor", "without", "cannot",
    "nao", "nunca", "nenhum", "ninguem", "nada", "jamais", "nem",
})

_RE_TOKEN = re.compile(r"[a-z0-9']+")
_RE_PALAVRA_ORIGINAL = re.compile(r"[^\W\d_][\w'\u2019\-]*", re.UNICODE)
_RE_FIM_ORACAO = re.compile(r"[.!?;:]+")


def _sem_acentos(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(ch for ch in decomposto if not unicodedata.combining(ch))


def expandir_contracoes(texto: str) -> str:
    """Expande contracoes inglesas para a forma plena (don't -> do not)."""
    limpo = re.sub(r"\{\\[^}]*\}", "", texto)
    limpo = re.sub(r"\\[Nnh]", " ", limpo)
    base = _sem_acentos(limpo).lower().replace("\u2019", "'").replace("\u2018", "'")
    base = base.replace("`", "'")
    return _RE_CONTRACAO.sub(lambda m: _CONTRACOES[m.group(0)], base)


def _combinar_numerais_compostos(palavras: list[str]) -> list[str]:
    """Combina dezena+unidade em inteiro composto (EN `twenty one`, PT `vinte e um`)."""
    combinadas: list[str] = []
    indice = 0
    while indice < len(palavras):
        token = palavras[indice]
        if token.isdigit():
            dezena = int(token)
            if dezena in _DEZENAS_COMPOSTAS:
                if indice + 1 < len(palavras) and palavras[indice + 1].isdigit():
                    unidade = int(palavras[indice + 1])
                    if 1 <= unidade <= 9:
                        combinadas.append(str(dezena + unidade))
                        indice += 2
                        continue
                if (
                    indice + 2 < len(palavras)
                    and palavras[indice + 1] == "e"
                    and palavras[indice + 2].isdigit()
                ):
                    unidade = int(palavras[indice + 2])
                    if 1 <= unidade <= 9:
                        combinadas.append(str(dezena + unidade))
                        indice += 3
                        continue
        combinadas.append(token)
        indice += 1
    return combinadas


def normalizar_palavras(texto: str) -> list[str]:
    """Tokens normalizados EN/PT: sem acento/pontuacao, contracoes expandidas
    e numerais basicos e compostos (zero..ninety, um..noventa,
    `twenty one`/`vinte e um`) em digitos."""
    expandido = expandir_contracoes(texto or "")
    palavras: list[str] = []
    for bruto in _RE_TOKEN.findall(expandido):
        token = bruto.strip("'")
        if not token:
            continue
        if token in _NUMEROS_POR_EXTENSO:
            palavras.append(str(_NUMEROS_POR_EXTENSO[token]))
        elif token.isdigit():
            palavras.append(str(int(token)))
        elif "'" in token:
            # Possessivo ingles (ex.: Mateo's -> mateo; contracoes ja foram expandidas).
            if token.endswith("'s") and len(token) > 2:
                palavras.append(token[:-2].replace("'", ""))
            else:
                # Contracao desconhecida (ex.: o'clock): junta sem o apostrofo.
                limpo = token.replace("'", "")
                if limpo:
                    palavras.append(limpo)
        else:
            palavras.append(token)
    return _combinar_numerais_compostos(palavras)


def normalizar_texto(texto: str) -> str:
    """Forma normalizada como string unica (tokens separados por espaco)."""
    return " ".join(normalizar_palavras(texto))


# Aliases historicos/previstos.
tokenizar_normalizado = normalizar_palavras
normalizar_tokens = normalizar_palavras


@dataclass(frozen=True)
class TokensCriticos:
    """Tokens criticos extraidos de um texto (original ou normalizado)."""

    palavras: tuple[str, ...] = ()
    negacoes: tuple[str, ...] = ()
    quantidades: tuple[str, ...] = ()
    nomes_proprios: tuple[str, ...] = ()
    ultima_palavra: str = ""
    ultima_oracao: str = ""
    ultima_oracao_normalizada: str = ""

    def __getitem__(self, chave: str) -> Any:
        return getattr(self, chave)

    def get(self, chave: str, padrao: Any = None) -> Any:
        return getattr(self, chave, padrao)

    def to_dict(self) -> dict[str, Any]:
        return {
            "palavras": list(self.palavras),
            "negacoes": list(self.negacoes),
            "quantidades": list(self.quantidades),
            "nomes_proprios": list(self.nomes_proprios),
            "nomes": list(self.nomes_proprios),
            "ultima_palavra": self.ultima_palavra,
            "ultima_oracao": self.ultima_oracao,
            "ultima_oracao_normalizada": self.ultima_oracao_normalizada,
        }


def _eh_palavra_funcional_inicio(bruto: str) -> bool:
    """True se a palavra (normalizada) e funcional/comum de inicio de frase EN/PT."""
    base = _sem_acentos(bruto).lower().replace("\u2019", "'").strip("'-")
    if base in _PALAVRAS_INICIO_FUNCAO or base.replace("'", "") in _PALAVRAS_INICIO_FUNCAO:
        return True
    expandida = normalizar_palavras(bruto)
    return bool(
        expandida
        and all(
            token in _PALAVRAS_INICIO_FUNCAO or token.replace("'", "") in _PALAVRAS_INICIO_FUNCAO
            for token in expandida
        )
    )


def _nomes_proprios(texto: str) -> list[str]:
    """Palavras capitalizadas ja normalizadas; no inicio da oracao so contam
    as que nao sao palavras funcionais/comuns fechadas de inicio de frase."""
    nomes: list[str] = []
    for oracao in _RE_FIM_ORACAO.split(texto or ""):
        palavras = list(_RE_PALAVRA_ORIGINAL.finditer(oracao))
        for indice, achado in enumerate(palavras):
            bruto = achado.group(0)
            if len(bruto) < 2 or not bruto[0].isupper():
                continue
            if indice == 0 and _eh_palavra_funcional_inicio(bruto):
                continue
            if not bruto.isupper():
                nomes.extend(normalizar_palavras(bruto))
            elif len(bruto) > 1:
                # Sigla/nome todo em caixa alta tambem e nome.
                nomes.extend(normalizar_palavras(bruto))
    return nomes


def extrair_tokens_criticos(texto: str) -> TokensCriticos:
    """Extrai negacoes, quantidades, nomes proprios e a ultima oracao/palavra."""
    palavras = normalizar_palavras(texto or "")
    oracoes = [o.strip() for o in _RE_FIM_ORACAO.split(texto or "") if o.strip()]
    ultima_oracao = oracoes[-1] if oracoes else (texto or "").strip()
    return TokensCriticos(
        palavras=tuple(palavras),
        negacoes=tuple(p for p in palavras if p in NEGACOES),
        quantidades=tuple(p for p in palavras if p.isdigit()),
        nomes_proprios=tuple(_nomes_proprios(texto or "")),
        ultima_palavra=palavras[-1] if palavras else "",
        ultima_oracao=ultima_oracao,
        ultima_oracao_normalizada=normalizar_texto(ultima_oracao),
    )


extrair_tokens = extrair_tokens_criticos
tokens_criticos = extrair_tokens_criticos


def _faltantes(esperado: Sequence[str], obtido: Sequence[str]) -> list[str]:
    resto = Counter(obtido)
    faltantes: list[str] = []
    for token in esperado:
        if resto[token] > 0:
            resto[token] -= 1
        elif token not in faltantes:
            faltantes.append(token)
    return faltantes


@dataclass(frozen=True)
class ResultadoValidacao:
    """Resultado de `validar_legenda_vs_roteiro` (acesso por campo ou por chave)."""

    ok: bool
    ultima_palavra_roteiro: str = ""
    ultima_palavra_legenda: str = ""
    ultima_palavra_presente: bool = False
    negacoes_faltantes: tuple[str, ...] = ()
    quantidades_faltantes: tuple[str, ...] = ()
    nomes_proprios_faltantes: tuple[str, ...] = ()
    problemas: tuple[str, ...] = ()
    tokens_roteiro: TokensCriticos = field(default_factory=TokensCriticos)
    tokens_legenda: TokensCriticos = field(default_factory=TokensCriticos)

    @property
    def aprovado(self) -> bool:
        return self.ok

    @property
    def motivos(self) -> tuple[str, ...]:
        return self.problemas

    @property
    def ultima_palavra(self) -> str:
        return self.ultima_palavra_roteiro

    def __getitem__(self, chave: str) -> Any:
        if chave in ("aprovado",):
            return self.ok
        if chave in ("motivos",):
            return list(self.problemas)
        if chave in ("ultima_palavra",):
            return self.ultima_palavra_roteiro
        if chave in (
            "negacoes_faltantes", "quantidades_faltantes", "nomes_proprios_faltantes",
        ):
            return list(getattr(self, chave))
        if chave in ("problemas",):
            return list(self.problemas)
        if chave in ("tokens_roteiro", "tokens_legenda"):
            return getattr(self, chave).to_dict()
        return getattr(self, chave)

    def get(self, chave: str, padrao: Any = None) -> Any:
        try:
            return self[chave]
        except AttributeError:
            return padrao

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "aprovado": self.ok,
            "ultima_palavra": self.ultima_palavra_roteiro,
            "ultima_palavra_roteiro": self.ultima_palavra_roteiro,
            "ultima_palavra_legenda": self.ultima_palavra_legenda,
            "ultima_palavra_presente": self.ultima_palavra_presente,
            "negacoes_faltantes": list(self.negacoes_faltantes),
            "quantidades_faltantes": list(self.quantidades_faltantes),
            "nomes_proprios_faltantes": list(self.nomes_proprios_faltantes),
            "nomes_faltantes": list(self.nomes_proprios_faltantes),
            "problemas": list(self.problemas),
            "motivos": list(self.problemas),
            "tokens_roteiro": self.tokens_roteiro.to_dict(),
            "tokens_legenda": self.tokens_legenda.to_dict(),
        }


# Nome alternativo curto para o resultado.
ResultadoIntegridade = ResultadoValidacao


def validar_legenda_vs_roteiro(texto_roteiro: str, texto_legenda: str) -> ResultadoValidacao:
    """Confere ultima palavra, negacoes, quantidades e nomes roteiro x legenda.

    Rejeita quando a ultima palavra do roteiro nao fecha a legenda ou quando
    uma negacao/quantidade/nome desaparece. Contracao equivalente conta como
    presente (don't roteiro x do not legenda), porque os dois lados passam
    pela mesma normalizacao.
    """
    roteiro = extrair_tokens_criticos(texto_roteiro or "")
    legenda = extrair_tokens_criticos(texto_legenda or "")
    neg_falt = _faltantes(roteiro.negacoes, legenda.negacoes)
    qtd_falt = _faltantes(roteiro.quantidades, legenda.quantidades)
    # Nome presente na legenda conta mesmo se a legenda veio em caixa baixa:
    # compara contra todas as palavras da legenda, nao so as capitalizadas.
    nomes_falt = _faltantes(roteiro.nomes_proprios, legenda.palavras)
    presente = bool(
        roteiro.ultima_palavra
        and legenda.palavras
        and legenda.palavras[-1] == roteiro.ultima_palavra
    )
    problemas: list[str] = []
    if roteiro.palavras and not presente:
        problemas.append(
            f"ultima palavra do roteiro {roteiro.ultima_palavra!r} ausente no fim da legenda "
            f"(legenda termina em {legenda.ultima_palavra!r})"
        )
    if neg_falt:
        problemas.append("negacoes ausentes na legenda: " + ", ".join(neg_falt))
    if qtd_falt:
        problemas.append("quantidades ausentes na legenda: " + ", ".join(qtd_falt))
    if nomes_falt:
        problemas.append("nomes proprios ausentes na legenda: " + ", ".join(nomes_falt))
    return ResultadoValidacao(
        ok=not problemas,
        ultima_palavra_roteiro=roteiro.ultima_palavra,
        ultima_palavra_legenda=legenda.ultima_palavra,
        ultima_palavra_presente=presente,
        negacoes_faltantes=tuple(neg_falt),
        quantidades_faltantes=tuple(qtd_falt),
        nomes_proprios_faltantes=tuple(nomes_falt),
        problemas=tuple(problemas),
        tokens_roteiro=roteiro,
        tokens_legenda=legenda,
    )


validar_roteiro_legenda = validar_legenda_vs_roteiro
conferir_integridade = validar_legenda_vs_roteiro
validar_integridade_fala = validar_legenda_vs_roteiro


def _texto_do_roteiro(roteiro: Any) -> str:
    """Texto falado de um roteiro: string, dict com `cenas` ou lista de cenas."""
    if roteiro is None:
        return ""
    if isinstance(roteiro, str):
        return roteiro
    if isinstance(roteiro, Mapping):
        cenas = roteiro.get("cenas")
        if isinstance(cenas, (list, tuple)):
            return _texto_do_roteiro(list(cenas))
        for chave in ("fala", "texto", "roteiro"):
            valor = roteiro.get(chave)
            if isinstance(valor, str):
                return valor
        return ""
    if isinstance(roteiro, (list, tuple)):
        partes: list[str] = []
        for item in roteiro:
            if isinstance(item, Mapping):
                for chave in ("fala", "texto"):
                    valor = item.get(chave)
                    if isinstance(valor, str) and valor.strip():
                        partes.append(valor)
                        break
            elif item is not None:
                partes.append(str(item))
        return " ".join(partes)
    return str(roteiro)


def _texto_dos_eventos(eventos: Any) -> str:
    """Texto de eventos de legenda: tuplas (ini, fim, texto), dicts ou strings."""
    if eventos is None:
        return ""
    if isinstance(eventos, str):
        return eventos
    if isinstance(eventos, Mapping):
        for chave in ("texto", "fala", "legenda"):
            valor = eventos.get(chave)
            if isinstance(valor, str):
                return valor
        return ""
    if isinstance(eventos, (list, tuple)):
        partes: list[str] = []
        for item in eventos:
            if isinstance(item, str):
                partes.append(item)
            elif isinstance(item, Mapping):
                texto = _texto_dos_eventos(item)
                if texto:
                    partes.append(texto)
            elif isinstance(item, (list, tuple)) and item:
                partes.append(str(item[-1]))
            elif item is not None:
                partes.append(str(item))
        return " ".join(partes)
    return str(eventos)


def confrontar_texto_e_legenda(roteiro: Any, eventos_legenda: Any) -> dict[str, Any]:
    """Confronta roteiro x legenda e devolve dict com ok/erros/avisos e faltantes.

    `roteiro` pode ser o texto ou o dict com cenas; `eventos_legenda` pode ser
    texto, lista de tuplas (ini, fim, texto) ou lista de strings. Rejeita se a
    ultima palavra do roteiro sumir da legenda ou se negacao, quantidade ou
    nome proprio critico desaparecer (contracao equivalente e aceita).
    """
    resultado = validar_legenda_vs_roteiro(
        _texto_do_roteiro(roteiro), _texto_dos_eventos(eventos_legenda))
    erros = list(resultado.problemas)
    avisos: list[str] = []
    if not resultado.tokens_roteiro.palavras:
        avisos.append("roteiro sem palavras para confrontar")
    if not resultado.tokens_legenda.palavras:
        avisos.append("legenda sem palavras para confrontar")
    return {
        "ok": resultado.ok,
        "aprovado": resultado.ok,
        "erros": erros,
        "avisos": avisos,
        "problemas": list(erros),
        "ultima_palavra_esperada": resultado.ultima_palavra_roteiro,
        "ultima_palavra_roteiro": resultado.ultima_palavra_roteiro,
        "ultima_palavra_legenda": resultado.ultima_palavra_legenda,
        "ultima_palavra_presente": resultado.ultima_palavra_presente,
        "negacoes_faltantes": list(resultado.negacoes_faltantes),
        "quantidades_faltantes": list(resultado.quantidades_faltantes),
        "nomes_faltantes": list(resultado.nomes_proprios_faltantes),
        "nomes_proprios_faltantes": list(resultado.nomes_proprios_faltantes),
    }


def _rms_dbfs_amostras(amostras: Sequence[float]) -> float | None:
    if not amostras:
        return None
    quadrados = sum(a * a for a in amostras) / len(amostras)
    if quadrados <= 0:
        return None
    rms = math.sqrt(quadrados)
    if rms <= 0:
        return None
    return round(20.0 * math.log10(rms), 3)


def _amostras_wav(caminho: Path, inicio_s: float, fim_s: float) -> list[float] | None:
    try:
        with wave.open(str(caminho), "rb") as wav:
            taxa = wav.getframerate()
            canais = max(1, wav.getnchannels())
            largura = wav.getsampwidth()
            quadros_total = wav.getnframes()
            ini = max(0, int(inicio_s * taxa))
            fim = max(ini, min(quadros_total, int(math.ceil(fim_s * taxa))))
            if fim <= ini:
                return []
            wav.setpos(ini)
            bruto = wav.readframes(fim - ini)
    except (wave.Error, OSError, EOFError, ValueError):
        return None
    amostras: list[float] = []
    tamanho = largura * canais
    escala = float(1 << (8 * largura - 1)) if largura > 1 else 128.0
    limite = (len(bruto) // max(1, tamanho)) * tamanho
    for pos in range(0, limite, tamanho):
        for canal in range(canais):
            inicio_b = pos + canal * largura
            pedaco = bruto[inicio_b:inicio_b + largura]
            if largura == 1:
                amostras.append((pedaco[0] - 128) / 128.0)
            else:
                valor = int.from_bytes(pedaco, "little", signed=True)
                amostras.append(valor / escala)
    return amostras


def _amostras_ffmpeg(caminho: Path, inicio_s: float, fim_s: float) -> list[float] | None:
    duracao = max(0.0, fim_s - inicio_s)
    if duracao <= 0:
        return []
    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{inicio_s:.3f}", "-t", f"{duracao:.3f}",
             "-i", str(caminho), "-vn", "-ac", "1", "-ar", "16000",
             "-f", "s16le", "-"],
            capture_output=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    dados = proc.stdout
    return [
        int.from_bytes(dados[i:i + 2], "little", signed=True) / 32768.0
        for i in range(0, len(dados) - 1, 2)
    ]


def medir_energia_janela(
    caminho_audio: str | Path | None, inicio_s: float, fim_s: float,
    *, limiar_silencio_db: float = LIMIAR_SILENCIO_DBFS,
) -> dict[str, Any]:
    """RMS em dBFS na janela [inicio_s, fim_s]; WAV direto, resto via ffmpeg.

    Retorna dict com `disponivel`/`tem_energia`/`silencio` (bool) e
    `rms_dbfs` (float|None; None sem sinal ou sem medicao). Sem rede.
    """
    indisponivel: dict[str, Any] = {
        "disponivel": False, "medido": False, "tem_energia": False,
        "rms_dbfs": None, "silencio": False,
    }
    if caminho_audio is None:
        return dict(indisponivel)
    caminho = Path(caminho_audio)
    if not caminho.is_file():
        return dict(indisponivel)
    try:
        ini = max(0.0, float(inicio_s))
        fim = max(ini, float(fim_s))
    except (TypeError, ValueError):
        return dict(indisponivel)
    if caminho.suffix.lower() == ".wav":
        amostras = _amostras_wav(caminho, ini, fim)
    else:
        amostras = _amostras_ffmpeg(caminho, ini, fim)
    if amostras is None:
        return dict(indisponivel)
    rms = _rms_dbfs_amostras(amostras)
    silencio = rms is None or rms < limiar_silencio_db
    # Janela vazia (alem do fim do audio) nao mede nada: nao e silencio provado.
    medido = bool(amostras)
    return {
        "disponivel": True,
        "medido": medido,
        "tem_energia": bool(medido and rms is not None and rms >= limiar_silencio_db),
        "rms_dbfs": rms,
        "silencio": bool(medido and silencio),
    }


medir_rms_janela = medir_energia_janela
verificar_energia_janela = medir_energia_janela
energia_na_janela = medir_energia_janela


def evidencia_acustica_cauda(
    caminho_audio: str | Path | None, inicio_s: float, fim_s: float,
    *, limiar_silencio_db: float = -45.0,
) -> dict[str, Any]:
    """RMS em dBFS na janela [inicio_s, fim_s] (segunda evidencia acustica).

    WAV e lido direto via `wave`; outros formatos via `ffmpeg -f s16le`. Sem
    rede. Retorna `medida` (bool), `rms_db` (float|None) e `tem_energia_vocal`.
    """
    medicao = medir_energia_janela(
        caminho_audio, inicio_s, fim_s, limiar_silencio_db=limiar_silencio_db)
    medida = bool(medicao.get("disponivel") and medicao.get("medido"))
    rms_db = medicao.get("rms_dbfs")
    rms_db = float(rms_db) if isinstance(rms_db, (int, float)) and not isinstance(rms_db, bool) else None
    return {
        "medida": medida,
        "rms_db": rms_db,
        "rms_dbfs": rms_db,
        "tem_energia_vocal": bool(medida and rms_db is not None and rms_db >= limiar_silencio_db),
        "tem_energia": bool(medida and rms_db is not None and rms_db >= limiar_silencio_db),
        "disponivel": bool(medicao.get("disponivel")),
        "medido": medida,
        "silencio": bool(medida and (rms_db is None or rms_db < limiar_silencio_db)),
        "limiar_silencio_db": float(limiar_silencio_db),
    }


class ResultadoFimFala(str):
    """Estado do fim da fala como string comparavel, com detalhes por campo."""

    estado: str
    ultima_palavra: str
    ultima_palavra_casada: bool
    motivo: str
    energia: dict[str, Any]

    def __new__(cls, estado: str, *, ultima_palavra: str = "",
                ultima_palavra_casada: bool = False, motivo: str = "",
                energia: dict[str, Any] | None = None) -> ResultadoFimFala:
        self = super().__new__(cls, estado)
        self.estado = estado
        self.ultima_palavra = ultima_palavra
        self.ultima_palavra_casada = ultima_palavra_casada
        self.motivo = motivo
        self.energia = dict(energia or {})
        return self

    @property
    def ok(self) -> bool:
        return self.estado == OK

    @property
    def aprovado(self) -> bool:
        return self.ok

    def __getitem__(self, chave: Any) -> Any:  # type: ignore[override]
        if isinstance(chave, str):
            mapa: dict[str, Any] = {
                "estado": self.estado, "ultima_palavra": self.ultima_palavra,
                "ultima_palavra_casada": self.ultima_palavra_casada,
                "motivo": self.motivo, "energia": self.energia,
                "ok": self.ok, "aprovado": self.ok,
                "rms_dbfs": self.energia.get("rms_dbfs"),
                "silencio": self.energia.get("silencio"),
            }
            return mapa[chave]
        return super().__getitem__(chave)  # type: ignore[index]

    def get(self, chave: str, padrao: Any = None) -> Any:
        try:
            return self[chave]
        except (KeyError, IndexError, TypeError):
            return padrao

    def to_dict(self) -> dict[str, Any]:
        return {
            "estado": self.estado, "ok": self.ok, "aprovado": self.ok,
            "ultima_palavra": self.ultima_palavra,
            "ultima_palavra_casada": self.ultima_palavra_casada,
            "motivo": self.motivo, "energia": dict(self.energia),
        }


def _tokens_whisper(palavras_whisper: Iterable[str] | str | None) -> list[str]:
    if palavras_whisper is None:
        return []
    if isinstance(palavras_whisper, str):
        return normalizar_palavras(palavras_whisper)
    partes: list[str] = []
    for item in palavras_whisper:
        if isinstance(item, Mapping):
            bruto = item.get("word") or item.get("palavra") or item.get("norm") or ""
        else:
            bruto = item
        partes.append(str(bruto))
    return normalizar_palavras(" ".join(partes))


def classificar_fim_fala(
    ultima_palavra: str,
    palavras_whisper: Iterable[str] | str | None = None,
    *,
    caminho_audio: str | Path | None = None,
    inicio_s: float | None = None,
    fim_s: float | None = None,
    fim_legenda_s: float | None = None,
    duracao_s: float | None = None,
    janela_s: float = JANELA_FINAL_PADRAO_S,
    ultima_palavra_casada: bool | None = None,
) -> ResultadoFimFala:
    """Classifica o fim da ultima cena quando o Whisper nao casa a ultima palavra.

    Palavra curta (<=4) sem casamento + silencio na janela final = corte
    confirmado (T1C). Com energia vocal na janela = incerteza do ASR (nem
    aprova nem reprova cegamente). Palavra longa ou sem audio = corte
    suspeito. Ultima palavra casada = ok.
    """
    tokens_ultima = normalizar_palavras(ultima_palavra or "")
    ultima = tokens_ultima[-1] if tokens_ultima else ""
    whisper_tokens = _tokens_whisper(palavras_whisper)
    if ultima_palavra_casada is not None:
        casada = bool(ultima_palavra_casada)
    else:
        casada = bool(ultima and whisper_tokens and whisper_tokens[-1] == ultima)
    if casada:
        return ResultadoFimFala(
            OK, ultima_palavra=ultima, ultima_palavra_casada=True,
            motivo="ultima palavra casada pelo Whisper")
    if not ultima:
        return ResultadoFimFala(
            CORTE_SUSPEITO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo="sem ultima palavra no roteiro para casar")
    if palavras_whisper is None and ultima_palavra_casada is None:
        # Sem evidencia do Whisper nao se confirma corte automaticamente.
        return ResultadoFimFala(
            INCERTEZA_ASR, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo="sem evidencia do Whisper (palavras_whisper e "
                   "ultima_palavra_casada ausentes): sem ASR nao se confirma "
                   "corte automaticamente; revisar")
    if len(ultima) > PALAVRA_CURTA_MAX_CHARS:
        return ResultadoFimFala(
            CORTE_SUSPEITO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra longa ({ultima!r}) nao casada pelo Whisper")
    caminho = Path(caminho_audio) if caminho_audio is not None else None
    if caminho is None or not caminho.is_file():
        return ResultadoFimFala(
            CORTE_SUSPEITO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra curta ({ultima!r}) nao casada pelo Whisper "
                   "e sem audio para segunda evidencia")
    fim_ref = fim_s
    if fim_ref is None:
        fim_ref = fim_legenda_s if fim_legenda_s is not None else duracao_s
    if fim_ref is None:
        return ResultadoFimFala(
            CORTE_SUSPEITO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra curta ({ultima!r}) nao casada pelo Whisper "
                   "e sem janela final para medir energia")
    ini_ref = inicio_s if inicio_s is not None else max(0.0, float(fim_ref) - janela_s)
    energia = medir_energia_janela(caminho, ini_ref, float(fim_ref))
    if not energia.get("medido"):
        return ResultadoFimFala(
            CORTE_SUSPEITO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra curta ({ultima!r}) nao casada pelo Whisper "
                   "e janela final sem medicao de energia",
            energia=energia)
    if energia.get("silencio") or not energia.get("tem_energia"):
        return ResultadoFimFala(
            CORTE_CONFIRMADO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra ({ultima!r}) nao casada pelo Whisper e "
                   "silencio na janela final: corte real",
            energia=energia)
    return ResultadoFimFala(
        INCERTEZA_ASR, ultima_palavra=ultima, ultima_palavra_casada=False,
        motivo=f"ultima palavra ({ultima!r}) nao casada pelo Whisper, mas ha "
               "energia vocal na janela final: incerteza do ASR, revisar",
        energia=energia)


avaliar_ultima_palavra = classificar_fim_fala
decidir_fim_fala = classificar_fim_fala
classificar_ultima_palavra = classificar_fim_fala

PASS = "PASS"
FAIL = "FAIL"
REVISAO = "REVISAO"


class ResultadoAvaliacaoAsr(str):
    """Estado PASS/FAIL/REVISAO da ultima palavra no ASR (string + campos)."""

    estado: str
    ultima_palavra: str
    ultima_palavra_casada: bool
    motivo: str
    evidencia: dict[str, Any]
    energia: dict[str, Any]

    def __new__(cls, estado: str, *, ultima_palavra: str = "",
                ultima_palavra_casada: bool = False, motivo: str = "",
                evidencia: dict[str, Any] | None = None) -> ResultadoAvaliacaoAsr:
        self = super().__new__(cls, estado)
        self.estado = estado
        self.ultima_palavra = ultima_palavra
        self.ultima_palavra_casada = ultima_palavra_casada
        self.motivo = motivo
        self.evidencia = dict(evidencia or {})
        self.energia = self.evidencia
        return self

    @property
    def ok(self) -> bool:
        return self.estado == PASS

    @property
    def aprovado(self) -> bool:
        return self.ok

    def __getitem__(self, chave: Any) -> Any:  # type: ignore[override]
        if isinstance(chave, str):
            mapa: dict[str, Any] = {
                "estado": self.estado, "ultima_palavra": self.ultima_palavra,
                "ultima_palavra_esperada": self.ultima_palavra,
                "ultima_palavra_casada": self.ultima_palavra_casada,
                "motivo": self.motivo, "evidencia": self.evidencia,
                "energia": self.evidencia, "ok": self.ok, "aprovado": self.ok,
            }
            return mapa[chave]
        return super().__getitem__(chave)  # type: ignore[index]

    def get(self, chave: str, padrao: Any = None) -> Any:
        try:
            return self[chave]
        except (KeyError, IndexError, TypeError):
            return padrao

    def keys(self) -> list[str]:
        return ["estado", "ultima_palavra", "ultima_palavra_esperada",
                "ultima_palavra_casada", "motivo", "evidencia", "energia",
                "ok", "aprovado"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "estado": self.estado, "ok": self.ok, "aprovado": self.ok,
            "ultima_palavra": self.ultima_palavra,
            "ultima_palavra_esperada": self.ultima_palavra,
            "ultima_palavra_casada": self.ultima_palavra_casada,
            "motivo": self.motivo, "evidencia": dict(self.evidencia),
            "energia": dict(self.evidencia),
        }


def _ultima_cena_whisper(cenas_alinhamento: Any) -> Any:
    """Ultima cena de uma lista/dict de alinhamento (ou a propria cena)."""
    if isinstance(cenas_alinhamento, Mapping):
        cenas = cenas_alinhamento.get("cenas")
        if isinstance(cenas, (list, tuple)) and cenas:
            return cenas[-1]
        return cenas_alinhamento
    if isinstance(cenas_alinhamento, (list, tuple)) and cenas_alinhamento:
        return cenas_alinhamento[-1]
    return cenas_alinhamento


def _palavras_whisper_da_cena(cena: Any) -> list[str] | None:
    if isinstance(cena, Mapping):
        for chave in ("palavras_whisper", "palavras_whisper_normalizadas",
                      "palavras_ouvidas", "palavras_whisper_normalizada",
                      "words", "whisper_words"):
            if chave in cena:
                return _tokens_whisper(cena[chave])  # type: ignore[arg-type]
        return None
    if isinstance(cena, (list, tuple, str)):
        return _tokens_whisper(cena)  # type: ignore[arg-type]
    return None


def avaliar_ultima_palavra_asr(
    roteiro: Any, cenas_alinhamento: Any, *,
    caminho_audio: str | Path | None = None,
    fim_legenda_s: float | None = None,
    duracao_audio_s: float | None = None,
) -> ResultadoAvaliacaoAsr:
    """Avalia a ultima palavra contra o Whisper com segunda evidencia acustica.

    Retorna estado PASS/FAIL/REVISAO: ultima palavra casada = PASS; nao casada
    e palavra longa ou sem audio/janela = FAIL; palavra curta nao casada com
    silencio na janela final = FAIL (corte real, T1C); palavra curta nao
    casada mas com energia vocal real na janela = REVISAO (incerteza do ASR).
    Sem Whisper valido na ultima cena, nao ha corte por ASR a reprovar (PASS).
    """
    tokens = normalizar_palavras(_texto_do_roteiro(roteiro))
    ultima = tokens[-1] if tokens else ""
    cena = _ultima_cena_whisper(cenas_alinhamento)
    palavras_whisper = _palavras_whisper_da_cena(cena)
    casada_explicita: bool | None = None
    origem: Any = None
    if isinstance(cena, Mapping):
        valor = cena.get("ultima_palavra_casada")
        casada_explicita = valor if isinstance(valor, bool) else None
        origem = cena.get("origem_tempos") or cena.get("origem")
    tem_whisper = bool(
        casada_explicita is not None
        or palavras_whisper
        or (isinstance(origem, str) and origem == "whisper_word_alignment"
            and palavras_whisper is not None)
    )
    if not ultima:
        return ResultadoAvaliacaoAsr(
            FAIL, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo="roteiro sem ultima palavra para casar pelo Whisper")
    if not tem_whisper:
        return ResultadoAvaliacaoAsr(
            PASS, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo="sem Whisper valido na ultima cena; nada a reprovar pelo ASR")
    if casada_explicita is not None:
        casada = casada_explicita
    else:
        casada = bool(palavras_whisper and palavras_whisper[-1] == ultima)
    if casada:
        return ResultadoAvaliacaoAsr(
            PASS, ultima_palavra=ultima, ultima_palavra_casada=True,
            motivo="ultima palavra casada pelo Whisper")
    nao_casada = ResultadoAvaliacaoAsr(
        FAIL, ultima_palavra=ultima, ultima_palavra_casada=False,
        motivo=f"ultima palavra {ultima!r} nao casada pelo Whisper")
    if len(ultima) > PALAVRA_CURTA_MAX_CHARS:
        return ResultadoAvaliacaoAsr(
            FAIL, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra longa ({ultima!r}) nao casada pelo Whisper")
    caminho = Path(caminho_audio) if caminho_audio is not None else None
    fim_ref = fim_legenda_s if fim_legenda_s is not None else duracao_audio_s
    if caminho is None or not caminho.is_file() or fim_ref is None:
        return nao_casada
    ini_ref = max(0.0, float(fim_ref) - JANELA_FINAL_PADRAO_S)
    evidencia = evidencia_acustica_cauda(caminho, ini_ref, float(fim_ref))
    if not evidencia.get("medida"):
        return ResultadoAvaliacaoAsr(
            FAIL, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra {ultima!r} nao casada pelo Whisper e "
                   "janela final sem medicao acustica",
            evidencia=evidencia)
    if evidencia.get("tem_energia_vocal"):
        return ResultadoAvaliacaoAsr(
            REVISAO, ultima_palavra=ultima, ultima_palavra_casada=False,
            motivo=f"ultima palavra {ultima!r} nao casada pelo Whisper, mas ha "
                   "energia vocal real na janela final: incerteza do ASR",
            evidencia=evidencia)
    return ResultadoAvaliacaoAsr(
        FAIL, ultima_palavra=ultima, ultima_palavra_casada=False,
        motivo=f"ultima palavra {ultima!r} nao casada pelo Whisper e silencio "
               "na janela final: corte real",
        evidencia=evidencia)


@dataclass(frozen=True)
class ResultadoAuditoriaCadeia:
    ok: bool
    primeira_divergencia: str | None = None
    etapa: str | None = None
    etapa_anterior: str | None = None
    etapa_corte: str | None = None
    diferenca_s: float = 0.0
    diferencas: tuple[dict[str, Any], ...] = ()
    tolerancia_s: float = 0.15
    motivo: str = ""

    @property
    def aprovado(self) -> bool:
        return self.ok

    def __getitem__(self, chave: str) -> Any:
        if chave == "aprovado":
            return self.ok
        if chave == "diferencas":
            return [dict(d) for d in self.diferencas]
        return getattr(self, chave)

    def get(self, chave: str, padrao: Any = None) -> Any:
        try:
            return self[chave]
        except AttributeError:
            return padrao

    def keys(self) -> list[str]:
        return list(self.to_dict())

    def items(self) -> list[tuple[str, Any]]:
        return list(self.to_dict().items())

    def values(self) -> list[Any]:
        return list(self.to_dict().values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "aprovado": self.ok,
            "primeira_divergencia": self.primeira_divergencia,
            "etapa": self.etapa, "etapa_anterior": self.etapa_anterior,
            "etapa_corte": self.etapa_corte, "diferenca_s": self.diferenca_s,
            "diferencas": [dict(d) for d in self.diferencas],
            "tolerancia_s": self.tolerancia_s, "motivo": self.motivo,
        }


def auditar_cadeia_duracoes(
    duracoes: Mapping[str, float] | Sequence[tuple[str, float]],
    *,
    tolerancia_s: float = 0.15,
    tolerancia: float | None = None,
) -> ResultadoAuditoriaCadeia:
    """Compara duracoes em sequencia (bruto -> processado -> narracao -> mp4).

    Aponta a primeira etapa com encurtamento acima da tolerancia.
    """
    tol = tolerancia_s if tolerancia is None else tolerancia
    if isinstance(duracoes, Mapping):
        etapas = [(str(k), float(v)) for k, v in duracoes.items()]
    else:
        etapas = [(str(k), float(v)) for k, v in duracoes]
    diferencas: list[dict[str, Any]] = []
    primeira: tuple[str, str, float] | None = None
    for (nome_ant, dur_ant), (nome, dur) in zip(etapas, etapas[1:], strict=False):
        encurtamento = round(dur_ant - dur, 6)
        registro = {
            "de": nome_ant, "para": nome, "etapa_anterior": nome_ant, "etapa": nome,
            "duracao_anterior_s": dur_ant, "duracao_s": dur,
            "encurtamento_s": encurtamento, "diferenca_s": encurtamento,
            "suspeita": encurtamento > tol,
        }
        diferencas.append(registro)
        if primeira is None and encurtamento > tol:
            primeira = (nome_ant, nome, encurtamento)
    if primeira is None:
        return ResultadoAuditoriaCadeia(
            ok=True, diferencas=tuple(diferencas), tolerancia_s=tol,
            motivo="nenhum encurtamento acima da tolerancia na cadeia")
    ant, nome, dif = primeira
    return ResultadoAuditoriaCadeia(
        ok=False, primeira_divergencia=nome, etapa=nome, etapa_anterior=ant,
        etapa_corte=nome, diferenca_s=dif, diferencas=tuple(diferencas),
        tolerancia_s=tol,
        motivo=f"encurtamento de {dif:.3f}s em {ant} -> {nome} "
               f"(tolerancia {tol:g}s): primeiro corte da cadeia")


auditar_cadeia = auditar_cadeia_duracoes
conferir_cadeia_duracoes = auditar_cadeia_duracoes


DERIVADOS_FALA: tuple[str, ...] = (
    "legendas.srt", "legendas.ass", "alinhamento.json", "verificacao.json",
    "prova.jpg", "short.mp4", "narracao.mp3", "marcas.json",
)
ARQUIVOS_BRUTOS_PROTEGIDOS: tuple[str, ...] = ("roteiro.json",)
PADROES_BRUTOS_PROTEGIDOS: tuple[str, ...] = ("fala-*.wav", "fala-*.mp3")


def _eh_bruto_protegido(nome: str) -> bool:
    if nome in ARQUIVOS_BRUTOS_PROTEGIDOS:
        return True
    return any(Path(nome).match(padrao) for padrao in PADROES_BRUTOS_PROTEGIDOS)


def invalidar_derivados(
    pasta: str | Path, *, derivados: Sequence[str] | None = None,
) -> list[str]:
    """Remove derivados dependentes da fala; nunca apaga bruto (roteiro/fala-NN).

    Retorna a lista de caminhos removidos.
    """
    raiz = Path(pasta)
    nomes = list(derivados) if derivados is not None else list(DERIVADOS_FALA)
    removidos: list[str] = []
    for nome in nomes:
        base = Path(str(nome)).name
        if _eh_bruto_protegido(base):
            continue
        caminho = raiz / base
        try:
            if caminho.is_file() or caminho.is_symlink():
                caminho.unlink()
                removidos.append(str(caminho))
        except OSError:
            continue
    return removidos


invalidar_derivados_fala = invalidar_derivados
remover_derivados = invalidar_derivados
