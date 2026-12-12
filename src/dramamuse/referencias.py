"""Coleta de virais de folclore do TikTok para servirem de referencia.

Uma referencia e uma pasta `<raiz>/referencias/<aweme_id>/` com `meta.json`,
`transcricao.vtt`, `frases.json`, `storyboard.json` e, enquanto novo, `video.mp4`
(apagado depois de `RETENCAO_VIDEO_DIAS`). `<raiz>` e `DRAMAMUSE_DADOS` quando
definido; senao o diretorio atual.

A coleta e idempotente: pasta completa e pulada, pasta incompleta e refeita. O
custo somado do treg (linhas `charged $X` do stderr) interrompe a busca quando
atinge `teto_usd`; o Gemini do storyboard fica fora dessa soma. Nao publica nada.
Um `NAO-APAGAR.md` na raiz, em `referencias/` ou na pasta da referencia impede a
limpeza do `video.mp4` e a regravacao daquela pasta. Cada referencia e reservada
por uma trava `.<id>.lock` (flock) antes de qualquer chamada paga; pasta que
reaparece numa coleta concorrente e preservada, sem sobrescrita. O arquivo de
trava fica no disco e nunca e apagado: processo morto nao deixa a referencia
presa, porque a trava cai no fechamento do descritor.

As funcoes puras (parse da busca, parse do VTT, normalizacao do storyboard,
filtros e idioma) ficam separadas das chamadas externas, que chegam por um
`Executor` injetavel. `coletar` sem executor usa o executor padrao e exige treg
e `GEMINI_API_KEY`; com executor injetado, quem chama responde pela configuracao.
"""
from __future__ import annotations

import base64
import fcntl
import html
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import gasto_gemini
from .caminhos import componentes_sem_symlink
from .utils import sem_bearer, verificar_http

TERMOS_PADRAO = (
    "folklore horror story",
    "scary folklore legend",
    "urban legend horror story",
    "creepy legend story",
    "cryptid encounter story",
    "japanese folklore horror",
    "philippine folklore horror",
    "mexican folklore horror",
    "native american folklore horror",
    "brazilian folklore horror",
)

PLATAFORMA = "tiktok"
ARQUIVOS_COMPLETOS = ("meta.json", "transcricao.vtt", "frases.json", "storyboard.json")

# Viral curto rende mais retencao; 30 s e o piso para a historia caber.
DURACAO_MIN_S = 30.0
# A nossa voz sai 13-20% mais lenta que a do viral e o Shorts corta em 3 min.
DURACAO_MAX_S = 145.0
# Referencia ate este tamanho tem prioridade na escolha; a nossa voz sai 13-20% mais lenta.
DURACAO_PREFERIDA_S = 75.0
VIEWS_MIN_PADRAO = 100_000
LIMITE_PADRAO = 10
ESTOQUE_MIN_PADRAO = 6
TETO_USD_PADRAO = 0.30
RESULTADOS_POR_BUSCA = 20
MIN_LETRAS_ASCII = 0.90
MIN_TOMADAS = 3
MARGEM_DURACAO_S = 0.5
TAMANHO_MAX_VIDEO = 14 * 1024 * 1024
RETENCAO_VIDEO_DIAS = 14
# Staging da coleta: `.<aweme_id>.XXXX` criado por `tempfile.mkdtemp`.
_NOME_STAGING = re.compile(r"\.[A-Za-z0-9_-]+\.[A-Za-z0-9_]+")

COMANDO_BUSCA = "treg.tiktok.search.videos"
COMANDO_CAPTIONS = "anyapi.tiktok.video.captions"

MODELO_STORYBOARD_PADRAO = "gemini-3.5-flash-lite"
BASE_GEMINI = "https://generativelanguage.googleapis.com"
TIMEOUT_TREG_S = 120
TIMEOUT_DOWNLOAD_S = 90
TIMEOUT_GEMINI_S = 180
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

TIPOS_TOMADA = {
    "illustration": "ilustracao",
    "ilustracao": "ilustracao",
    "text_card": "cartela_texto",
    "cartela_texto": "cartela_texto",
    "title_card": "cartela_titulo",
    "cartela_titulo": "cartela_titulo",
    "end_card": "cartela_fim",
    "cartela_fim": "cartela_fim",
}
ENQUADRAMENTOS = frozenset({"wide", "medium", "close"})


class SemConfiguracao(RuntimeError):
    """Falta treg ou GEMINI_API_KEY; a coleta nao pode gastar nem baixar nada."""


class VideoMuitoGrande(RuntimeError):
    """O mp4 passou de `TAMANHO_MAX_VIDEO`; o download e abortado e limpo."""


@dataclass(frozen=True)
class Executor:
    """Chamadas externas da coleta, todas substituiveis nos testes."""

    treg: Callable[[str, dict], tuple[int, str, str]]
    baixar: Callable[[str, str], None]
    storyboard: Callable[[str, float, list[dict]], object]
    duracao: Callable[[str], float]


# --- raiz e pastas ------------------------------------------------------------

def raiz_padrao() -> str:
    return (os.environ.get("DRAMAMUSE_DADOS") or "").strip() or "."


def pasta_referencias(raiz: str | None = None) -> str:
    return os.path.join(raiz if raiz is not None else raiz_padrao(), "referencias")


PROTECAO = "NAO-APAGAR.md"


def _existe_sem_seguir(caminho: str) -> bool:
    """True se o nome existe, mesmo symlink quebrado ou diretorio.

    Usa `lstat` e nunca segue o ultimo componente. Erro de inspecao conta como
    presente: na duvida, preserva.
    """
    try:
        os.lstat(caminho)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _pasta_protegida(pasta: str) -> bool:
    """`NAO-APAGAR.md` na pasta (arquivo, diretorio ou link) protege o conteudo."""
    return _existe_sem_seguir(os.path.join(pasta, PROTECAO))


def _subarvore_protegida(caminho: str) -> bool:
    """True se a arvore tem `NAO-APAGAR.md` em qualquer nivel ou inspecao falha.

    Nao segue symlinks. Erro ao listar conta como protegida: na duvida preserva.
    """
    try:
        info = os.lstat(caminho)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if not stat.S_ISDIR(info.st_mode):
        return False
    if _pasta_protegida(caminho):
        return True
    try:
        entradas = os.scandir(caminho)
    except OSError:
        return True
    with entradas:
        for entrada in entradas:
            try:
                if not entrada.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                return True
            if _subarvore_protegida(entrada.path):
                return True
    return False


def _ler_meta_se_completa(pasta: str) -> dict | None:
    """Devolve o dict de `meta.json` se os 4 arquivos existem e sao legiveis."""
    if not all(os.path.isfile(os.path.join(pasta, nome)) for nome in ARQUIVOS_COMPLETOS):
        return None
    try:
        with open(os.path.join(pasta, "meta.json"), encoding="utf-8") as arquivo:
            meta = json.load(arquivo)
        if not isinstance(meta, dict):
            return None
        with open(os.path.join(pasta, "transcricao.vtt"), encoding="utf-8") as arquivo:
            if not arquivo.read().strip():
                return None
        with open(os.path.join(pasta, "frases.json"), encoding="utf-8") as arquivo:
            frases = json.load(arquivo)
        if not isinstance(frases, list):
            return None
        with open(os.path.join(pasta, "storyboard.json"), encoding="utf-8") as arquivo:
            storyboard = json.load(arquivo)
        if not isinstance(storyboard, (dict, list)):
            return None
    except (OSError, ValueError):
        return None
    return meta


def pasta_completa(pasta: str) -> bool:
    return _ler_meta_se_completa(pasta) is not None


def listar(raiz: str | None = None) -> list[dict]:
    """Referencias completas da raiz, com o meta e os caminhos de cada arquivo."""
    base = pasta_referencias(raiz)
    if not os.path.isdir(base):
        return []
    referencias: list[dict] = []
    for nome in sorted(os.listdir(base)):
        if nome.startswith("."):
            continue
        pasta = os.path.join(base, nome)
        if not os.path.isdir(pasta):
            continue
        meta = _ler_meta_se_completa(pasta)
        if meta is None:
            continue
        entrada = dict(meta)
        video = os.path.join(pasta, "video.mp4")
        entrada.update({
            "pasta": pasta,
            "meta": os.path.join(pasta, "meta.json"),
            "transcricao": os.path.join(pasta, "transcricao.vtt"),
            "frases": os.path.join(pasta, "frases.json"),
            "storyboard": os.path.join(pasta, "storyboard.json"),
            "video": video if os.path.isfile(video) else None,
        })
        referencias.append(entrada)
    return referencias


def contar_livres(raiz: str | None = None, out_dir: str | None = None) -> int:
    """Conta virais completos, validos para modelagem e ainda nao usados/recusados."""
    from . import modelado

    raiz_efetiva = os.fspath(raiz) if raiz is not None else raiz_padrao()
    pasta_out = (os.fspath(out_dir) if out_dir is not None
                 else os.path.join(raiz_efetiva, "out"))
    return len(modelado.referencias_livres(raiz_efetiva, pasta_out))


def _resolver_estoque_min(estoque_min: int | None = None) -> int:
    """Resolve o piso de estoque livre (`estoque_min` ou `DRAMAMUSE_COLETA_ESTOQUE_MIN`)."""
    if estoque_min is not None:
        if isinstance(estoque_min, bool) or not isinstance(estoque_min, int) or estoque_min < 0:
            raise ValueError(
                f"estoque_min invalido: {estoque_min!r} (use inteiro >= 0)")
        return estoque_min
    bruto = os.environ.get("DRAMAMUSE_COLETA_ESTOQUE_MIN")
    if bruto is None or not bruto.strip():
        return ESTOQUE_MIN_PADRAO
    try:
        valor = int(bruto.strip())
    except ValueError:
        raise ValueError(
            f"DRAMAMUSE_COLETA_ESTOQUE_MIN invalido: {bruto!r} (use inteiro >= 0)"
        ) from None
    if valor < 0:
        raise ValueError(
            f"DRAMAMUSE_COLETA_ESTOQUE_MIN invalido: {bruto!r} (use inteiro >= 0)")
    return valor


# --- funcoes puras: busca, custo e filtros -----------------------------------

def _video_url_valida(valor) -> bool:
    """`video_url` precisa ser texto nao vazio; nula, vazia ou so espacos descarta."""
    return isinstance(valor, str) and bool(valor.strip())


def _dicionario(valor) -> dict:
    return valor if isinstance(valor, dict) else {}


def _numero(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    return numero if math.isfinite(numero) else None


def _data_criacao(epoch) -> str:
    valor = _numero(epoch)
    if valor is None or valor <= 0:
        return ""
    return datetime.fromtimestamp(valor, tz=timezone.utc).strftime("%Y-%m-%d")


def parse_busca(stdout: str) -> list[dict]:
    """Candidatos da resposta de `treg.tiktok.search.videos`."""
    dados = _dicionario(json.loads(stdout))
    videos = _dicionario(dados.get("output")).get("videos")
    if not isinstance(videos, list):
        return []
    candidatos: list[dict] = []
    for video in videos:
        info = _dicionario(_dicionario(video).get("aweme_info"))
        aweme_id = str(info.get("aweme_id") or "").strip()
        if not aweme_id:
            continue
        autor = str(_dicionario(info.get("author")).get("unique_id") or "").strip()
        estatisticas = _dicionario(info.get("statistics"))
        video_info = _dicionario(info.get("video"))
        urls = _dicionario(video_info.get("play_addr")).get("url_list")
        video_url = (str(urls[0]) if isinstance(urls, list) and urls
                     and isinstance(urls[0], str) else "")
        duracao_ms = _numero(video_info.get("duration")) or 0.0
        views = _numero(estatisticas.get("play_count")) or 0.0
        url = (f"https://www.tiktok.com/@{autor}/video/{aweme_id}" if autor
               else f"https://www.tiktok.com/video/{aweme_id}")
        candidatos.append({
            "id": aweme_id,
            "autor": autor,
            "url": url,
            "views": int(views),
            "duracao_s": duracao_ms / 1000.0,
            "publicado_em": _data_criacao(info.get("create_time")),
            "descricao": str(info.get("desc") or ""),
            "video_url": video_url,
        })
    return candidatos


_COBRANCA = re.compile(r"charged\s+\$\s*(\d+(?:\.\d+)?)")


def custo_do_stderr(stderr: str) -> float:
    """Soma os `treg: charged $X` de uma chamada."""
    return sum(float(valor) for valor in _COBRANCA.findall(stderr or ""))


def motivo_descarte(candidato: dict, pasta_base: str,
                    min_views: int = VIEWS_MIN_PADRAO) -> str | None:
    """Primeiro filtro que derruba o candidato, na ordem do contrato da coleta."""
    aweme_id = str(candidato.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", aweme_id):
        return "id_invalido"
    duracao = _numero(candidato.get("duracao_s"))
    if duracao is None or not DURACAO_MIN_S <= duracao <= DURACAO_MAX_S:
        return "duracao"
    views = _numero(candidato.get("views"))
    if views is None or views < min_views:
        return "views"
    if pasta_completa(os.path.join(pasta_base, aweme_id)):
        return "ja_coletado"
    return None


def parse_transcricao(stdout: str) -> str:
    """WEBVTT cru da resposta de `anyapi.tiktok.video.captions`; vazio se nao achou."""
    dados = _dicionario(json.loads(stdout))
    saida = _dicionario(dados.get("output"))
    if not saida.get("found"):
        return ""
    transcript = _dicionario(saida.get("data")).get("transcript")
    return transcript.strip() if isinstance(transcript, str) else ""


def parse_idioma_transcricao(stdout: str) -> str:
    """Codigo de idioma de `output.data.language` em captions; vazio se ausente."""
    dados = _dicionario(json.loads(stdout))
    saida = _dicionario(dados.get("output"))
    if not saida.get("found"):
        return ""
    idioma = _dicionario(saida.get("data")).get("language")
    return idioma.strip().lower() if isinstance(idioma, str) else ""


def _idioma_eh_ingles(codigo: str) -> bool:
    base = re.split(r"[-_]", codigo.strip().lower(), maxsplit=1)[0]
    return base in {"en", "eng"}


# --- funcoes puras: VTT e idioma ---------------------------------------------

_TEMPO = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})"
_CUE = re.compile(rf"^{_TEMPO}\s*-->\s*{_TEMPO}(?:\s+.*)?$")
_TAG = re.compile(r"<[^>]*>")
_PALAVRAS_EN = frozenset({
    "the", "and", "of", "to", "in", "is", "it", "that", "was", "for", "with",
    "they", "this", "from", "have", "not", "but", "what", "were", "when",
    "there", "your", "their", "would", "she", "her", "his", "him", "who",
    "into", "about", "because", "until", "where", "while", "then", "them",
    "been", "had", "did", "does", "you", "are", "will", "can", "all", "out",
    "if", "an", "by", "or", "at", "be", "we", "my", "our", "its", "could",
    "should", "which", "never", "before", "after", "through", "between",
    "under", "again", "very", "just", "only", "still", "even", "here",
    "these", "those", "some", "any", "every", "someone", "something",
    "nothing", "didn", "wasn", "couldn", "wouldn", "isn", "aren", "won",
    "i", "he", "on", "up", "us", "has", "now", "away", "saw", "so", "off",
    "over", "down", "back", "night", "tonight", "outside",
})
_PALAVRAS_NAO_EN = frozenset({
    "el", "la", "los", "las", "del", "un", "una", "unos", "unas", "de",
    "en", "que", "por", "para", "sobre", "entre", "desde",
    "hasta", "pero", "porque", "cuando", "donde", "como", "muy", "mas", "más",
    "tambien", "también", "entonces", "siempre", "nunca", "todo", "toda",
    "todos", "todas", "este", "esta", "estos", "estas", "ese", "esa", "eso",
    "aqui", "aquí", "ella", "ellos", "ellas", "usted", "ustedes", "nosotros",
    "quien", "quién", "cual", "cuál", "fue", "fueron", "eran",
    "estaba", "está", "están", "tiene", "tienen", "hace", "puede",
    "nadie", "nada", "algo", "alguien", "noche", "historia", "leyenda",
    "uma", "uns", "umas", "em", "da", "na", "ao", "os", "dos", "das",
    "nos", "nas", "aos", "pelo", "pela", "pelos", "pelas", "com", "sem",
    "até", "quando", "onde", "muito", "mais", "entao", "então",
    "sempre", "esse", "essa", "isso", "ela", "eles", "elas", "voce", "você",
    "voces", "vocês", "nós", "quem", "qual", "foi", "foram", "estava",
    "estao", "estão", "tem", "têm", "há", "faz", "pode", "diz", "ninguem",
    "ninguém", "noite", "lenda", "nao", "não", "seu", "sua", "seus", "suas",
    "meu", "minha",
})
_PARTICULAS_NOME = frozenset({
    "el", "la", "los", "las", "del", "al", "de", "da", "do", "dos", "das",
})


def _segundos(horas, minutos, segundos, milesimos) -> float:
    return (int(horas or 0) * 3600 + int(minutos) * 60
            + int(segundos) + int(milesimos) / 1000.0)


def _texto_limpo(linhas: list[str]) -> str:
    partes = [html.unescape(_TAG.sub("", linha)) for linha in linhas]
    return " ".join(" ".join(partes).split())


def parse_vtt(conteudo: str) -> list[dict]:
    """Frases `{inicio_s, fim_s, texto}` dos cues do WEBVTT."""
    linhas = (conteudo or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    frases: list[dict] = []
    indice = 0
    while indice < len(linhas):
        achado = _CUE.match(linhas[indice].strip())
        indice += 1
        if achado is None:
            continue
        grupos = achado.groups()
        inicio = _segundos(*grupos[:4])
        fim = _segundos(*grupos[4:])
        textos: list[str] = []
        while indice < len(linhas) and linhas[indice].strip():
            if _CUE.match(linhas[indice].strip()):
                break
            textos.append(linhas[indice])
            indice += 1
        texto = _texto_limpo(textos)
        if texto and fim > inicio:
            frases.append({"inicio_s": inicio, "fim_s": fim, "texto": texto})
    return frases


def _letras_ascii_suficientes(texto: str, minimo: float = MIN_LETRAS_ASCII) -> bool:
    letras = [caractere for caractere in (texto or "") if caractere.isalpha()]
    if not letras:
        return False
    ascii_letras = sum(1 for caractere in letras if caractere.isascii())
    return ascii_letras / len(letras) >= minimo


def _eh_particula_de_nome(tokens: list[str], indice: int) -> bool:
    if tokens[indice].lower() not in _PARTICULAS_NOME:
        return False
    proximo = indice + 1
    while proximo < len(tokens) and tokens[proximo].lower() in _PARTICULAS_NOME:
        proximo += 1
    if proximo >= len(tokens):
        return False
    alvo = tokens[proximo]
    return alvo[0].isupper() and not alvo.isupper()


def texto_em_ingles(texto: str, minimo: float = MIN_LETRAS_ASCII) -> bool:
    """Confere se o texto limpo tem letras ASCII suficientes e perfil de ingles."""
    if not _letras_ascii_suficientes(texto, minimo):
        return False
    tokens = re.findall(r"[A-Za-zÀ-ÿ]+", texto or "")
    pontos_en = 0
    pontos_nao_en = 0
    for indice, token in enumerate(tokens):
        palavra = token.lower()
        if palavra in _PALAVRAS_EN:
            pontos_en += 1
        elif palavra in _PALAVRAS_NAO_EN and not _eh_particula_de_nome(tokens, indice):
            pontos_nao_en += 1
    return pontos_en > 0 and pontos_en > pontos_nao_en


# --- funcoes puras: storyboard -----------------------------------------------

def _primeiro(dados: dict, chaves: tuple[str, ...]):
    for chave in chaves:
        if chave in dados and dados[chave] is not None:
            return dados[chave]
    return None


def _booleano(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return valor == 1
    if isinstance(valor, str):
        return valor.strip().lower() in {"true", "sim", "yes", "1"}
    return False


def _normalizar_tomada(bruta) -> dict | None:
    dados = _dicionario(bruta)
    inicio = _numero(_primeiro(dados, ("inicio_s", "start_s", "inicio", "start")))
    fim = _numero(_primeiro(dados, ("fim_s", "end_s", "fim", "end")))
    tipo = TIPOS_TOMADA.get(str(_primeiro(dados, ("tipo", "type")) or "").strip().lower())
    assunto = str(_primeiro(dados, ("assunto", "subject")) or "").strip()
    enquadramento = str(_primeiro(dados, ("enquadramento", "framing")) or "").strip().lower()
    texto = str(_primeiro(dados, ("texto_tela", "on_screen_text")) or "").strip()
    prompt = str(_primeiro(dados, ("prompt_imagem", "image_prompt", "prompt")) or "").strip()
    if (inicio is None or fim is None or tipo is None or not assunto
            or enquadramento not in ENQUADRAMENTOS):
        return None
    if not prompt:
        prompt = (f"{assunto} — black, off-white and red woodcut "
                  "(xilogravura) illustration")
    return {
        "inicio_s": inicio,
        "fim_s": fim,
        "tipo": tipo,
        "assunto": assunto,
        "enquadramento": enquadramento,
        "texto_tela": texto,
        "prompt_imagem": prompt,
    }


def normalizar_storyboard(bruto, duracao_s: float) -> dict | None:
    """Objeto do contrato ou lista de tomadas; None quando os tempos nao fecham.

    Lista solta nao traz o narrador nem o estilo: viram `False` e `""`.
    """
    if isinstance(bruto, list):
        casca: dict = {}
        tomadas_brutas = bruto
    elif isinstance(bruto, dict):
        casca = bruto
        tomadas_brutas = bruto.get("tomadas") or bruto.get("shots") or []
    else:
        return None
    if not isinstance(tomadas_brutas, list):
        return None
    tomadas: list[dict] = []
    for bruta in tomadas_brutas:
        tomada = _normalizar_tomada(bruta)
        if tomada is None:
            return None
        tomadas.append(tomada)
    if len(tomadas) < MIN_TOMADAS:
        return None
    inicio_anterior: float | None = None
    for tomada in tomadas:
        inicio = tomada["inicio_s"]
        fim = tomada["fim_s"]
        if inicio < 0 or fim <= inicio or fim > duracao_s + MARGEM_DURACAO_S:
            return None
        if inicio_anterior is not None and inicio <= inicio_anterior:
            return None
        inicio_anterior = inicio
    return {
        "tomadas": tomadas,
        "estilo": str(casca.get("estilo") or casca.get("style") or ""),
        "narrador_em_camera": _booleano(
            _primeiro(casca, ("narrador_em_camera", "narrator_on_camera"))),
    }


def montar_prompt_storyboard(duracao_s: float, frases: list[dict]) -> str:
    falas = "\n".join(
        f"[{float(frase['inicio_s']):.2f}-{float(frase['fim_s']):.2f}] {frase['texto']}"
        for frase in frases)
    return f"""You break a vertical short-form horror video into its exact visual shot list.
The video lasts {duracao_s:.2f} seconds. Its spoken transcript, with timestamps, is:
{falas}

Watch the video and list EVERY visual change (cut, transition, new illustration or
text card), including the first seconds and the ending.

Rules:
- Times are in seconds. Each shot must satisfy 0 <= inicio_s < fim_s <= {duracao_s:.2f}.
- Shot start times strictly increase; the first shot starts at 0.
- Give at least {MIN_TOMADAS} shots.
- Return ONLY a JSON object in this exact shape:
{{"tomadas": [{{"inicio_s": 0.0, "fim_s": 3.2, "tipo": "ilustracao",
"assunto": "what is on screen", "enquadramento": "wide",
"texto_tela": "exact on-screen text or empty string",
"prompt_imagem": "one sentence to recreate this shot as a woodcut illustration"}}],
"estilo": "one sentence about the overall visual style",
"narrador_em_camera": false}}
- "tipo" is one of "ilustracao", "cartela_texto", "cartela_titulo", "cartela_fim".
- "enquadramento" is one of "wide", "medium", "close".
- "prompt_imagem" is one sentence that recreates the shot in black, off-white and
  red woodcut (xilogravura) style, without any text in the image.
- "narrador_em_camera" is true only when a real person speaks directly to the camera.
"""


# --- chamadas externas -------------------------------------------------------

def caminho_treg() -> str | None:
    """`DRAMAMUSE_TREG` -> PATH -> `~/.local/bin/treg`."""
    escolhido = (os.environ.get("DRAMAMUSE_TREG") or "").strip()
    if escolhido:
        return escolhido
    achado = shutil.which("treg")
    if achado:
        return achado
    padrao = os.path.expanduser("~/.local/bin/treg")
    return padrao if os.path.isfile(padrao) else None


def chave_gemini() -> str:
    return sem_bearer(os.getenv("GEMINI_API_KEY", ""))


def _executar_processo(argv: list[str]) -> tuple[int, str, str]:
    try:
        resultado = subprocess.run(argv, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   timeout=TIMEOUT_TREG_S)
    except (OSError, subprocess.SubprocessError) as erro:
        raise RuntimeError(f"treg nao executou ({type(erro).__name__})") from None
    return resultado.returncode, resultado.stdout, resultado.stderr


def chamar_treg(comando: str, dados: dict,
                executar: Callable[[list[str]], tuple[int, str, str]] | None = None
                ) -> tuple[int, str, str]:
    """`treg call <comando> --method POST --data <json>`; devolve codigo, stdout, stderr."""
    caminho = caminho_treg()
    if caminho is None:
        raise SemConfiguracao(
            "treg nao encontrado: defina DRAMAMUSE_TREG, ponha o treg no PATH "
            "ou em ~/.local/bin/treg")
    argv = [caminho, "call", comando, "--method", "POST",
            "--data", json.dumps(dados, ensure_ascii=False, separators=(",", ":"))]
    return (executar or _executar_processo)(argv)


def baixar_video(url: str, destino: str) -> None:
    """Baixa o mp4 do CDN, abortando e limpando se passar de `TAMANHO_MAX_VIDEO`.

    O link assinado nunca entra em mensagem de erro. Falhas no meio do stream
    tambem removem o arquivo parcial.
    """
    parcial = destino + ".part"
    baixado = 0
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True,
                          timeout=TIMEOUT_DOWNLOAD_S) as resposta:
            verificar_http(resposta)
            with open(parcial, "wb") as arquivo:
                for pedaco in resposta.iter_content(65536):
                    if not pedaco:
                        continue
                    baixado += len(pedaco)
                    if baixado > TAMANHO_MAX_VIDEO:
                        raise VideoMuitoGrande(
                            f"video passou de {TAMANHO_MAX_VIDEO} bytes")
                    arquivo.write(pedaco)
        os.replace(parcial, destino)
    finally:
        if os.path.exists(parcial):
            os.unlink(parcial)


def duracao_video(caminho: str) -> float:
    resultado = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", caminho],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=30)
    if resultado.returncode != 0:
        raise RuntimeError("ffprobe nao leu o video baixado")
    try:
        duracao = float(json.loads(resultado.stdout)["format"]["duration"])
    except (ValueError, KeyError, TypeError) as erro:
        raise RuntimeError("duracao invalida no video baixado") from erro
    if not math.isfinite(duracao) or duracao <= 0:
        raise RuntimeError("duracao invalida no video baixado")
    return duracao


def _json_do_texto(texto: str):
    limpo = texto.strip()
    if limpo.startswith("```"):
        limpo = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", limpo)
        limpo = re.sub(r"\s*```$", "", limpo).strip()
    return json.loads(limpo)


def _storyboard_da_resposta(corpo: dict):
    textos: list[str] = []
    candidatos = corpo.get("candidates") if isinstance(corpo, dict) else None
    for candidato in candidatos or []:
        conteudo = _dicionario(_dicionario(candidato).get("content"))
        for parte in conteudo.get("parts") or []:
            parte_dict = _dicionario(parte)
            if parte_dict.get("thought"):
                continue
            texto = parte_dict.get("text")
            if isinstance(texto, str):
                textos.append(texto)
    if not textos:
        raise RuntimeError("Gemini sem texto no storyboard")
    return _json_do_texto("\n".join(textos))


def pedir_storyboard(caminho: str, duracao_s: float, frases: list[dict],
                     postar=None):
    """Pede o storyboard ao Gemini com o video inteiro no inline_data."""
    chave = chave_gemini()
    if not chave:
        raise SemConfiguracao("GEMINI_API_KEY ausente: sem ela o storyboard nao e gerado")
    modelo = ((os.getenv("DRAMAMUSE_STORYBOARD_MODEL") or "").strip()
              or MODELO_STORYBOARD_PADRAO)
    with open(caminho, "rb") as arquivo:
        dados = base64.b64encode(arquivo.read()).decode("ascii")
    corpo = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "video/mp4", "data": dados},
             "video_metadata": {"fps": 4}},
            {"text": montar_prompt_storyboard(duracao_s, frases)},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    url = f"{BASE_GEMINI}/v1beta/models/{modelo}:generateContent"
    cabecalhos = {"x-goog-api-key": chave, "Content-Type": "application/json"}
    if postar is not None:
        resposta = postar(url, headers=cabecalhos, json=corpo, timeout=TIMEOUT_GEMINI_S)
    else:
        resposta = requests.post(url, headers=cabecalhos, json=corpo,
                                 timeout=TIMEOUT_GEMINI_S)
    verificar_http(resposta)
    devolvido = resposta.json()
    # Mede antes do parser do storyboard: JSON invalido ou sem texto tambem gastou
    # tokens. Uma unica gravacao, e erro de registro nunca derruba a coleta.
    try:
        gasto_gemini.registrar(
            modelo,
            "storyboard",
            devolvido.get("usageMetadata") if isinstance(devolvido, dict) else None,
        )
    except Exception as erro:
        from .utils import redigir
        print(redigir(f"gasto-gemini: aviso, sem registro do storyboard "
                      f"({type(erro).__name__})"), file=sys.stderr, flush=True)
    return _storyboard_da_resposta(devolvido)


def executor_padrao() -> Executor:
    return Executor(treg=chamar_treg, baixar=baixar_video,
                    storyboard=pedir_storyboard, duracao=duracao_video)


# --- coleta ------------------------------------------------------------------

def _exigir_configuracao() -> None:
    if caminho_treg() is None:
        raise SemConfiguracao(
            "treg nao encontrado: defina DRAMAMUSE_TREG, ponha o treg no PATH "
            "ou em ~/.local/bin/treg")
    if not chave_gemini():
        raise SemConfiguracao(
            "GEMINI_API_KEY ausente: sem ela o storyboard das referencias nao e gerado")


def limpar_videos_antigos(raiz: str | None = None, dias: int = RETENCAO_VIDEO_DIAS,
                          agora: float | None = None) -> list[str]:
    """Apaga os `video.mp4` mais velhos que `dias`; os JSON/VTT ficam.

    `NAO-APAGAR.md` na raiz, em `referencias/` ou na pasta da referencia protege
    tudo ali. A inspecao usa `lstat` (nunca segue symlink) e erro de leitura
    preserva o video. Travas `.id.lock` nunca sao tocadas; o staging
    `.<id>.XXXX` abandonado por processo morto tem o `video.mp4` vencido varrido,
    sem apagar a pasta.
    """
    raiz_efetiva = raiz if raiz is not None else raiz_padrao()
    base = pasta_referencias(raiz_efetiva)
    try:
        info_base = os.lstat(base)
    except FileNotFoundError:
        return []
    except OSError:
        return []
    if not (componentes_sem_symlink(Path(raiz_efetiva))
            and componentes_sem_symlink(Path(base))):
        print("limpeza: raiz ou referencias passam por symlink; "
              "videos preservados", file=sys.stderr, flush=True)
        return []
    if not stat.S_ISDIR(info_base.st_mode):
        return []
    if _pasta_protegida(raiz_efetiva) or _pasta_protegida(base):
        return []
    try:
        nomes = os.listdir(base)
    except OSError:
        return []
    limite = (time.time() if agora is None else agora) - dias * 86400
    removidos: list[str] = []
    for nome in nomes:
        if nome.endswith(".lock"):
            # Travas nunca sao varridas nem apagadas.
            continue
        if nome.startswith(".") and not _NOME_STAGING.fullmatch(nome):
            # Outras entradas com ponto ficam de fora; so o staging da coleta
            # (.<id>.XXXX) e varrido, para o mp4 vencido nao ficar preso.
            continue
        pasta = os.path.join(base, nome)
        video = os.path.join(pasta, "video.mp4")
        try:
            info = os.lstat(video)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_mtime >= limite:
            continue
        if not componentes_sem_symlink(Path(pasta)):
            continue
        if _pasta_protegida(pasta) or _subarvore_protegida(pasta):
            continue
        try:
            os.unlink(video)
            removidos.append(video)
        except OSError:
            continue
    return removidos


def _gravar_json(caminho: str, dados) -> None:
    with open(caminho, "w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        arquivo.write("\n")


def _gravar_referencia(staging: str, candidato: dict, termo: str,
                       transcricao: str, frases: list[dict], storyboard: dict,
                       duracao_s: float) -> None:
    meta = {
        "id": candidato["id"],
        "plataforma": PLATAFORMA,
        "autor": candidato["autor"],
        "url": candidato["url"],
        "views": int(candidato["views"]),
        "duracao_s": float(duracao_s),
        "publicado_em": candidato["publicado_em"],
        "descricao": candidato["descricao"],
        "termo": termo,
        "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _gravar_json(os.path.join(staging, "meta.json"), meta)
    with open(os.path.join(staging, "transcricao.vtt"), "w", encoding="utf-8") as arquivo:
        arquivo.write(transcricao if transcricao.endswith("\n") else transcricao + "\n")
    _gravar_json(os.path.join(staging, "frases.json"), frases)
    _gravar_json(os.path.join(staging, "storyboard.json"), storyboard)


def _caminho_trava(base: str, aweme_id: str) -> str:
    return os.path.join(base, f".{aweme_id}.lock")


def _reservar_referencia(base: str, aweme_id: str) -> int | None:
    """Trava a referencia antes de qualquer chamada paga; devolve o descritor.

    Abre o `.id.lock` com `O_NOFOLLOW` e tenta `flock` nao bloqueante: o arquivo
    existir nao basta, so a trava ativa de outra coleta devolve None. Nunca
    desvincula o arquivo (unlink de lock em uso abriria corrida de inode); um
    processo morto solta a trava no fechamento do descritor, entao nao ha lock
    preso para sempre.
    """
    caminho = _caminho_trava(base, aweme_id)
    descritor = os.open(caminho, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descritor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descritor)
        return None
    return descritor


def _liberar_referencia(descritor: int | None) -> None:
    """Fecha o descritor e, com ele, solta o `flock`; o arquivo permanece."""
    if descritor is None:
        return
    try:
        os.close(descritor)
    except OSError:
        pass


def _processar_candidato(candidato: dict, termo: str, base: str,
                         executor: Executor) -> tuple[str | None, str | None, float, list[str]]:
    """Devolve (id novo, motivo de descarte, custo treg, avisos)."""
    aweme_id = str(candidato["id"])
    destino = os.path.join(base, aweme_id)
    custo = 0.0
    avisos: list[str] = []
    try:
        codigo, saida, erro = executor.treg(COMANDO_CAPTIONS,
                                            {"url": candidato["url"]})
    except Exception as exc:  # rede/subprocesso: um candidato nao derruba a coleta
        avisos.append(f"transcricao {aweme_id} falhou ({type(exc).__name__})")
        return None, "transcricao", custo, avisos
    custo += custo_do_stderr(erro)
    if codigo != 0:
        return None, "transcricao", custo, avisos
    try:
        transcricao = parse_transcricao(saida)
        idioma = parse_idioma_transcricao(saida)
    except (ValueError, TypeError, AttributeError):
        transcricao = ""
        idioma = ""
    if not transcricao:
        return None, "transcricao", custo, avisos
    if idioma and not _idioma_eh_ingles(idioma):
        return None, "idioma", custo, avisos
    frases = parse_vtt(transcricao)
    if not frases:
        return None, "transcricao", custo, avisos
    texto_falado = " ".join(frase["texto"] for frase in frases)
    if idioma:
        if not _letras_ascii_suficientes(texto_falado):
            return None, "idioma", custo, avisos
    elif not texto_em_ingles(texto_falado):
        return None, "idioma", custo, avisos

    if _existe_sem_seguir(destino):
        avisos.append(
            f"referencia {aweme_id} reapareceu durante a coleta; preservada")
        return None, "duplicado", custo, avisos

    staging: str | None = None
    promovido = False
    try:
        staging = tempfile.mkdtemp(prefix=f".{aweme_id}.", dir=base)
        video = os.path.join(staging, "video.mp4")
        try:
            executor.baixar(candidato["video_url"], video)
        except VideoMuitoGrande:
            return None, "tamanho", custo, avisos
        except Exception as exc:  # link assinado nunca vai para a mensagem
            avisos.append(f"download {aweme_id} falhou ({type(exc).__name__})")
            return None, "download", custo, avisos
        if _existe_sem_seguir(destino):
            avisos.append(
                f"referencia {aweme_id} reapareceu durante a coleta; preservada")
            return None, "duplicado", custo, avisos
        if os.path.getsize(video) > TAMANHO_MAX_VIDEO:
            return None, "tamanho", custo, avisos
        try:
            duracao = float(executor.duracao(video))
        except Exception as exc:
            avisos.append(f"duracao {aweme_id} falhou ({type(exc).__name__})")
            return None, "duracao", custo, avisos
        if not math.isfinite(duracao) or not DURACAO_MIN_S <= duracao <= DURACAO_MAX_S:
            return None, "duracao", custo, avisos
        # Revalida antes do Gemini: nunca pagar storyboard se a pasta reapareceu.
        if _existe_sem_seguir(destino):
            avisos.append(
                f"referencia {aweme_id} reapareceu durante a coleta; preservada")
            return None, "duplicado", custo, avisos
        try:
            bruto = executor.storyboard(video, duracao, frases)
        except Exception as exc:
            avisos.append(f"storyboard {aweme_id} falhou ({type(exc).__name__})")
            return None, "storyboard", custo, avisos
        storyboard = normalizar_storyboard(bruto, duracao)
        if storyboard is None:
            return None, "storyboard", custo, avisos
        if storyboard["narrador_em_camera"]:
            return None, "narrador", custo, avisos
        _gravar_referencia(staging, candidato, termo, transcricao, frases,
                           storyboard, duracao)
        if _existe_sem_seguir(destino):
            avisos.append(
                f"referencia {aweme_id} reapareceu durante o download; "
                "preservada")
            return None, "duplicado", custo, avisos
        os.replace(staging, destino)
        promovido = True
        return aweme_id, None, custo, avisos
    except OSError as exc:
        avisos.append(f"referencia {aweme_id} falhou ({type(exc).__name__})")
        return None, "erro", custo, avisos
    finally:
        if staging is not None and not promovido:
            shutil.rmtree(staging, ignore_errors=True)


def _validar_teto_usd(teto_usd) -> None:
    """Rejeita teto nan/inf/negativo antes de qualquer efeito pago."""
    if isinstance(teto_usd, bool) or not isinstance(teto_usd, (int, float)):
        raise ValueError("teto_usd invalido (use numero finito >= 0)")
    valor = float(teto_usd)
    if not math.isfinite(valor) or valor < 0:
        raise ValueError("teto_usd invalido (use numero finito >= 0)")


def _teto_atingido(custo: float, teto_usd: float) -> bool:
    return custo >= teto_usd or math.isclose(custo, teto_usd, rel_tol=0.0, abs_tol=1e-9)


def coletar(raiz: str | None = None, termos: list[str] | None = None,
            limite: int = LIMITE_PADRAO, min_views: int = VIEWS_MIN_PADRAO,
            teto_usd: float | None = TETO_USD_PADRAO,
            executor: Executor | None = None,
            estoque_min: int | None = None,
            forcar: bool = False,
            out_dir: str | None = None) -> dict:
    """Coleta ate `limite` referencias novas; devolve o resumo da execucao."""
    if teto_usd is None:
        teto_usd = TETO_USD_PADRAO
    _validar_teto_usd(teto_usd)
    piso = _resolver_estoque_min(estoque_min)
    livres = contar_livres(raiz, out_dir=out_dir)
    if piso > 0 and not forcar and livres >= piso:
        print(f"Coleta pulada: estoque livre ({livres}) >= piso ({piso})")
        return {
            "pulada": True,
            "livres": livres,
            "estoque_min": piso,
            "buscas": 0,
            "candidatos": 0,
            "descartados": {},
            "novas": 0,
            "ids_novos": [],
            "custo_usd": 0.0,
            "avisos": [],
            "videos_removidos": [],
        }
    if executor is None:
        _exigir_configuracao()
        executor = executor_padrao()
    base = pasta_referencias(raiz)
    os.makedirs(base, exist_ok=True)
    raiz_efetiva = raiz if raiz is not None else raiz_padrao()
    protegida_global = (_pasta_protegida(raiz_efetiva)
                        or _pasta_protegida(base))
    videos_removidos = limpar_videos_antigos(raiz)
    descartados: dict[str, int] = {}
    avisos: list[str] = []
    if not (componentes_sem_symlink(Path(raiz_efetiva))
            and componentes_sem_symlink(Path(base))):
        avisos.append(
            "limpeza de videos pulada: raiz ou referencias com symlink")
    ids_novos: list[str] = []
    vistos: set[str] = set()
    custo = 0.0
    buscas = 0
    candidatos_total = 0
    lista_termos = list(TERMOS_PADRAO) if termos is None else list(termos)

    def descartar(motivo: str) -> None:
        descartados[motivo] = descartados.get(motivo, 0) + 1

    for termo in lista_termos:
        if len(ids_novos) >= limite or _teto_atingido(custo, teto_usd):
            break
        buscas += 1
        try:
            codigo, saida, erro = executor.treg(
                COMANDO_BUSCA, {"q": termo, "limit": RESULTADOS_POR_BUSCA})
        except Exception as exc:
            avisos.append(f"busca '{termo}' falhou ({type(exc).__name__})")
            continue
        custo += custo_do_stderr(erro)
        if codigo != 0:
            avisos.append(f"busca '{termo}' falhou (codigo {codigo})")
            continue
        try:
            candidatos = parse_busca(saida)
        except (ValueError, TypeError, AttributeError):
            avisos.append(f"busca '{termo}' devolveu JSON invalido")
            continue
        candidatos_total += len(candidatos)
        for candidato in candidatos:
            if len(ids_novos) >= limite or _teto_atingido(custo, teto_usd):
                break
            motivo = motivo_descarte(candidato, base, min_views=min_views)
            if motivo:
                descartar(motivo)
                continue
            if not _video_url_valida(candidato.get("video_url")):
                # Antes de vistos/rmtree/captions: um mesmo ID valido depois ainda entra.
                descartar("download")
                continue
            aweme_id = str(candidato["id"])
            if aweme_id in vistos:
                descartar("duplicado")
                continue
            vistos.add(aweme_id)
            try:
                trava = _reservar_referencia(base, aweme_id)
            except OSError:
                avisos.append(f"referencia {aweme_id} nao pode ser reservada")
                descartar("erro")
                continue
            if trava is None:
                avisos.append(
                    f"referencia {aweme_id} em coleta concorrente; preservada")
                descartar("duplicado")
                continue
            try:
                pasta = os.path.join(base, aweme_id)
                try:
                    info_pasta = os.lstat(pasta)
                except FileNotFoundError:
                    info_pasta = None
                except OSError:
                    avisos.append(
                        f"pasta incompleta {candidato['id']} nao pode ser inspecionada")
                    descartar("erro")
                    continue
                if info_pasta is not None:
                    # Revalida sob a trava: outra coleta pode ter concluido a
                    # pasta entre o filtro e a reserva; nao sobrescreve dados.
                    if _ler_meta_se_completa(pasta) is not None:
                        avisos.append(
                            f"referencia {aweme_id} completa reapareceu; "
                            "preservada")
                        descartar("ja_coletado")
                        continue
                    if not stat.S_ISDIR(info_pasta.st_mode):
                        avisos.append(
                            f"pasta incompleta {candidato['id']} preservada "
                            "(nao e diretorio)")
                        descartar("protegido")
                        continue
                    if not (componentes_sem_symlink(Path(raiz_efetiva))
                            and componentes_sem_symlink(Path(base))
                            and componentes_sem_symlink(Path(pasta))):
                        avisos.append(
                            f"pasta incompleta {candidato['id']} preservada "
                            "(caminho com symlink)")
                        descartar("protegido")
                        continue
                    if protegida_global or _pasta_protegida(pasta):
                        avisos.append(
                            f"pasta incompleta {candidato['id']} protegida por "
                            f"{PROTECAO}; preservada")
                        descartar("protegido")
                        continue
                    if _subarvore_protegida(pasta):
                        avisos.append(
                            f"pasta incompleta {candidato['id']} protegida por "
                            f"{PROTECAO} em subpasta; preservada")
                        descartar("protegido")
                        continue
                    try:
                        shutil.rmtree(pasta)
                    except OSError:
                        avisos.append(
                            f"pasta incompleta {candidato['id']} nao pode ser refeita")
                        descartar("erro")
                        continue
                novo_id, motivo, custo_candidato, avisos_candidato = _processar_candidato(
                    candidato, termo, base, executor)
                custo += custo_candidato
                avisos.extend(avisos_candidato)
                if novo_id is not None:
                    ids_novos.append(novo_id)
                elif motivo is not None:
                    descartar(motivo)
            finally:
                _liberar_referencia(trava)

    return {
        "pulada": False,
        "livres": livres,
        "estoque_min": piso,
        "buscas": buscas,
        "candidatos": candidatos_total,
        "descartados": descartados,
        "novas": len(ids_novos),
        "ids_novos": ids_novos,
        "custo_usd": custo,
        "avisos": avisos,
        "videos_removidos": videos_removidos,
    }
