"""Roteiro modelado a partir de um viral coletado.

A fala e a historia contada na transcricao do viral, sem a chamada do criador
para o publico; so nomes de pessoas certamente inventados pelo criador viram
nomes da nossa base, da mesma cultura. O storyboard do viral define as cenas e
o ritmo das tomadas. `conferir_literal` garante que nenhuma outra palavra do
texto da historia mudou.
"""
from __future__ import annotations

from collections.abc import Iterable
import copy
import difflib
import functools
import hashlib
import json
import math
import os
import re
from typing import NamedTuple
import unicodedata
from datetime import datetime, timezone

from . import artifacts, estilo_xilogravura, llm, minimax, recuperacao, referencias
from .utils import slugify

NOMES_JSON = os.path.join(os.path.dirname(__file__), "nomes.json")
RECUSA_JSON = "recusa.json"
IMAGENS_JSON = "imagens.json"
SUFIXO_IMAGEM = ", fully clothed, no nudity, no text, no letters"
# A Runware corta `positivePrompt` em `minimax.LIMITE_PROMPT`; a descricao (com
# cultura e sufixo) tem que caber antes do `. Style: <ESTILO>` do prompt final.
LIMITE_DESCRICAO = minimax.LIMITE_PROMPT - len(f". Style: {estilo_xilogravura.ESTILO}")
# Celular/tela vao no negativePrompt: cita-los no prompt positivo puxa o objeto.
NEGATIVO_IMAGEM = ("phone, smartphone, cellphone, screen, user interface, app, "
                   "notification, text, letters, watermark, logo")
ESTILO_VOZ = "tense, measured horror storytelling"
ESTILO_VOZ_FINAL = "slow, ominous reveal"
HUMOR_PADRAO = "relato_sobrenatural"
MIN_CENA_S = 6.0
MAX_CENA_S = 15.0
FIM_DE_FRASE = (".", "!", "?", "…", '."', '?"', '!"', ".”", "?”", "!”")
FIM_DE_FRASE_PONTUADA = (".", "!", "?", "…", '"', "”", ",")
# Chamada do criador para o publico, nunca fala da historia. Palavra inteira:
# "she would follow the river", "a comment from the priest" e "it followed her
# home" ficam. Os fragmentos da legenda automatica se juntam em sentenca antes
# do teste, porque a chamada costuma atravessar dois fragmentos.
CHAMADA_DO_CRIADOR = re.compile(
    r"\b(?:comment\s+(?:your|below|down|if|what|which|the)\b"
    r"|let me know\b"
    r"|follow\s+(?:me|for|us|the account)\b"
    r"|subscribe\b"
    r"|like and (?:share|follow|subscribe)\b"
    r"|hit the like\b"
    r"|part\s+(?:2|two|\d+)\b"
    r"|next part\b"
    r"|next video\b"
    r"|link\s+in\s+bio\b"
    r"|(?:which|what) country are you from\b"
    r"|tag\s+(?:a friend|someone)\b"
    r"|share this\b"
    r"|turn on (?:your )?notifications\b)",
    re.I)
ADJETIVOS_CULTURA = {
    "filipina": "Filipino",
    "indonesia_javanesa": "Javanese Indonesian",
    "japonesa": "Japanese",
    "mexicana": "Mexican",
    "equatoriana": "Ecuadorian",
    "brasileira": "Brazilian",
    "americana": "American",
    "britanica": "British",
    "romena": "Romanian",
    "india": "Indian",
    "malaia": "Malay",
    "chilena": "Chilean",
    "coreana": "Korean",
    "chinesa": "Chinese",
    "nigeriana": "Nigerian",
    "tailandesa": "Thai",
    "generica": None,
}
ANCORA_MAX = 0.98
LIMIAR_VARIANTE = 0.70
LIMIAR_VARIANTE_UMA_PALAVRA = 0.85
MAX_PALAVRAS_NOME = 3
MAX_PALAVRAS_GRAFIA = 4
MAX_CARACTERES_NOME = 40
CAPA_MIN_PALAVRAS = 2
ORACAO_MIN_PALAVRAS = 3
TITULO_ORACAO_MIN_PALAVRAS = 4
CAPA_TITULO_MAX_PALAVRAS = 10
POLITICA_CAPA = 1
# v1: descricoes nao-cartela sem foto/tela/texto/vazio/repeticao.
# v2: a imagem 1 (fundo da capa do frame 0) mostra a entidade/ameaca do episodio.
POLITICA_IMAGENS = 2
CONJUNCOES_DE_CORTE = frozenset(("and", "or", "but", "so", "then", "while", "when"))
CAPA_MAX_PALAVRAS = 7
CAPA_MAX_CARACTERES = 40
MAX_PALAVRAS_GANCHO = CAPA_MAX_PALAVRAS
MAX_PALAVRAS_CARTELA = 8
# Palavra do nome com apostrofo/hifen interno: "O'Brien", "Kuchisake-onna".
PALAVRA_DO_NOME = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
# Tokens de frase/capa: numeros com , . : (3:00, 1,000, 3.14) e siglas (a.m., U.S.) contam como 1 token.
_PALAVRA_DA_FRASE = re.compile(
    r"\d+(?:[.,:]\d+)+(?:[A-Za-z]+)?"
    r"|(?:[A-Za-z]\.){2,}"
    r"|[^\W_]+(?:['’-][^\W_]+)*",
    re.UNICODE,
)
# Gate estrito: palavras funcionais que nunca fecham frase em ingles.
PALAVRAS_QUE_NAO_FECHAM = frozenset((
    # artigos
    "a", "an", "the",
    # determinantes dependentes
    "my", "your", "our", "their", "its", "every",
    # preposicoes nao-particula
    "of", "from", "into", "onto", "with", "without", "against", "between",
    "among", "during", "despite", "until", "toward", "towards", "upon",
    "via", "per", "beneath", "underneath", "concerning", "regarding",
    # conjuncoes puras
    "and", "or", "but", "nor", "if", "because", "although", "though",
    "unless", "while", "whereas", "whether", "than",
    # contracoes abertas
    "he'd", "he'll", "he's", "i'd", "i'll", "i'm", "i've", "it'll", "it's",
    "she'd", "she'll", "she's", "that's", "there's", "they'd", "they'll",
    "they're", "they've", "we'd", "we'll", "we're", "we've", "what's",
    "who's", "you'd", "you'll", "you're", "you've",
))
# Lista mais larga usada apenas na poda do fim de cortes mecanicos de texto longo.
PALAVRAS_DE_PODA = PALAVRAS_QUE_NAO_FECHAM | frozenset((
    "about", "across", "after", "along", "amid", "as", "at", "before",
    "beside", "by", "except", "for", "in", "on", "since", "through",
    "throughout", "till", "to", "under", "unto", "within",
    "so", "that", "when", "where", "which", "who", "whom", "whose", "yet",
    "any", "both", "each", "either", "neither", "some",
    "am", "are", "be", "been", "being", "can", "could", "did", "do", "does",
    "doing", "had", "has", "have", "having", "is", "may", "might", "must",
    "shall", "should", "was", "were", "will", "would",
))
_ABREVIACOES_PONTO = frozenset((
    "mr", "mrs", "ms", "dr", "sr", "jr", "st", "prof", "vs", "etc",
    "rev", "sgt", "capt", "lt", "col", "mt",
))
_SIGLA_PONTO = re.compile(r"(?:^|[^A-Za-z])((?:[A-Za-z]\.)+[A-Za-z])$")
_PALAVRA_ANTES_PONTO = re.compile(r"(?:^|[^A-Za-z.])([A-Za-z]+)$")
_FIM_SENTENCA = re.compile(r"(?<!\.)(\.{3}|[.!?…])[\"”’')\]]*(?=\s+|$)")
_PONTUACAO_CAPA = re.compile(r"(?<!\.)(\.{3}|[.,!?…;:])[\"”’')\]]*(?=\s|$)")
_PONTUACAO_ORACAO = re.compile(r"[;—–]|[,:](?!\d)")
_PONTUACAO_STRIP_FINAL = ".,;:…-—– "
_PONTUACAO_STRIP_ORACAO = ".,!?…;:-—– "
_LIMITES_DE_PAR = frozenset((
    "about", "across", "after", "against", "along", "amid", "among", "around",
    "as", "at", "before", "behind", "beneath", "beside", "between", "beyond",
    "by", "during", "for", "from", "in", "inside", "into", "near", "of", "off",
    "on", "onto", "outside", "over", "since", "through", "throughout", "to",
    "toward", "towards", "under", "underneath", "until", "upon", "with",
    "within", "without",
    "who", "whom", "whose", "that", "which", "where", "when", "while",
    "because", "if", "unless", "though", "although", "and", "or", "but", "nor",
    "not", "never", "still", "always", "tonight", "forever", "alone", "again",
    "here", "there", "now", "then",
))
_INICIOS_DE_OBJETO = frozenset((
    "a", "an", "the", "my", "your", "his", "her", "its", "our", "their",
    "this", "these", "those", "some", "any", "every", "each", "no",
    "another", "other", "one", "two", "three", "four", "five", "six",
    "seven", "eight", "nine", "ten", "me", "you", "him", "it", "us", "them",
    "someone", "somebody", "something", "anyone", "anybody", "anything",
    "everyone", "everybody", "everything", "nobody", "nothing", "to",
))
_PREFIXOS_PAR = frozenset(("both", "either", "neither", "between"))
# Palavra inteira: "expedition", "it followed her" e "apart" sao texto de historia.
TERMOS_MARCA_CARTELA = re.compile(
    r"\b(?:remastered|edition|threat level|part ?\d+|pt\.? ?\d+|follow (?:me|us|for)"
    r"|subscribe|youtube|tiktok|www)\b|@|#|\.com\b", re.I)
_PADRAO_SCREEN = (
    r"(?<!folding[\s-])(?<!shoji[\s-])(?<!paper[\s-])"
    r"\bscreens?(?![\s-]doors?\b)\b"
)
# "folding screen", "shoji screen", "paper screen" e "screen door" (espaco ou hifen) sao cenario, nao celular.
TERMOS_TELA = re.compile(
    r"\b(?:(?:cell[\s-]?|smart[\s-]?|mobile[\s-]|i)?phones?|cellphones?"
    r"|apps?|notifications?|texting|text\s+messages?"
    r"|laptops?|tablets?|selfies?)\b|" + _PADRAO_SCREEN,
    re.I,
)
HASHTAGS_CANAL = ("#FolkloreHorror", "#ScaryStories")
TITULO_MAX = 60
DESCRICAO_MAX = 300

TRATAMENTOS = frozenset((
    "mr", "mrs", "ms", "miss", "dr", "sir", "madam", "pak", "bu", "lola",
    "lolo", "tito", "tita", "nenek", "kakek", "om", "tante", "mas", "mbak",
    "bang", "kak", "ate", "kuya", "uncle", "aunt", "auntie", "grandma",
    "grandpa", "father", "mother", "brother", "sister",
))
ARTIGOS_ENTIDADE = frozenset(("la", "el", "los", "las", "the", "a", "an"))
ENTIDADES = frozenset((
    "tunda", "llorona", "manananggal", "aswang", "pontianak", "kuntilanak",
    "chupacabra", "kuchisake", "wendigo", "skinwalker", "dybbuk", "rusalka",
    "moroi", "strigoi", "churel", "pret", "yakshi", "nukekubi", "jorogumo",
    "tengu", "oni", "kappa", "duende", "curupira", "saci", "boitata", "iara",
    "encantado", "mapinguari", "nahual", "sayona", "silbon", "cadejo",
    "banshee", "revenant", "poltergeist", "charro negro", "imbunche",
    "hachishakusama", "teyau kin",
    "tikbalang", "siguanaba", "sisimite", "chudail", "wak wak", "yuki onna",
    "stingy jack", "mae nak",
))
JANELA_LENDA = 6
_HASHTAG = re.compile(r"#\w+")
_HANDLE = re.compile(r"@\w+")
_JSON = re.compile(r"\{.*\}", re.S)
_ID_TEMPORADA = re.compile(r"\bs\d{1,2}e\d{1,3}\b", re.I)

MIN_PALAVRAS_ASSUNTO = 3
MAX_PALAVRAS_RESUMO_FALLBACK = 10

TERMOS_DOCUMENTARIO: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("vintage photo", re.compile(r"\bvintage\s+photos?\b", re.I)),
    ("photograph", re.compile(r"\bphotograph(?:s|y|ic)?\b", re.I)),
    ("photo", re.compile(r"\bphotos?\b", re.I)),
    ("sepia", re.compile(r"\bsepia\b", re.I)),
    ("museum", re.compile(r"\bmuseums?\b", re.I)),
    ("display case", re.compile(r"\bdisplay\s+cases?\b", re.I)),
    ("exhibit", re.compile(r"\bexhibits?\b|\bexhibition\b", re.I)),
    ("screenshot", re.compile(r"\bscreenshots?\b", re.I)),
    ("screen", re.compile(_PADRAO_SCREEN, re.I)),
    ("poster", re.compile(r"(?<!four[\s-])\bposters?\b", re.I)),
    ("map", re.compile(r"\bmaps?\b", re.I)),
    ("diagram", re.compile(r"\bdiagrams?\b", re.I)),
    ("infographic", re.compile(r"\binfographics?\b", re.I)),
    ("dark background", re.compile(r"\bdark\s+background\b", re.I)),
    ("black background", re.compile(r"\bblack\s+background\b", re.I)),
    ("blank", re.compile(
        r"\bblank\b(?![\s-]+(?:eyes?|eyed|stares?|expressions?|faces?|faced)\b)", re.I)),
)

TERMOS_ESCRITA: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("chalk writing", re.compile(r"\bchalk\s+writing\b", re.I)),
    ("book cover title", re.compile(r"\bbook\s+cover\s+title\b", re.I)),
    ("handwritten", re.compile(r"\bhand-?written\b", re.I)),
    ("handwriting", re.compile(r"\bhand-?writing\b", re.I)),
    ("manuscript", re.compile(r"\bmanuscripts?\b", re.I)),
    ("text", re.compile(r"\btexts?\b", re.I)),
    ("writing", re.compile(r"\bwriting\b", re.I)),
    ("written", re.compile(r"\bwritten\b", re.I)),
    ("letters", re.compile(r"\bletters?\b", re.I)),
    ("words", re.compile(r"\bwords?\b", re.I)),
    ("script", re.compile(r"\bscripts?\b", re.I)),
    ("inscription", re.compile(r"\binscriptions?\b", re.I)),
    ("signage", re.compile(r"\bsignage\b", re.I)),
    ("sign", re.compile(r"\bsigns?\b(?!\s+of\s+(?:life|the\s+cross)\b)", re.I)),
    ("calligraphy", re.compile(r"\bcalligraphy\b", re.I)),
    ("newspaper", re.compile(r"\bnewspapers?\b", re.I)),
    ("label", re.compile(r"\blabels?\b", re.I)),
)

# Sinais de ameaca aceitos na imagem 1 quando a fala/entidade os descreve. O
# texto e comparado normalizado (minusculo, sem acento, hifen/apostrofo viram
# espaco), por isso os padroes usam `\s+` no lugar de hifen.
TERMOS_AMEACA: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("creature", re.compile(r"\bcreatures?\b", re.I)),
    ("monster", re.compile(r"\bmonsters?\b", re.I)),
    ("monstrous", re.compile(r"\bmonstrous\b", re.I)),
    ("beast", re.compile(r"\bbeasts?\b", re.I)),
    ("demon", re.compile(r"\bdemons?\b", re.I)),
    ("devil", re.compile(r"\bdevils?\b", re.I)),
    ("spirit", re.compile(r"\bspirits?\b", re.I)),
    ("ghost", re.compile(r"\bghosts?\b", re.I)),
    ("phantom", re.compile(r"\bphantoms?\b", re.I)),
    ("apparition", re.compile(r"\bapparitions?\b", re.I)),
    ("specter", re.compile(r"\bspect(?:er|re)s?\b", re.I)),
    ("wraith", re.compile(r"\bwraiths?\b", re.I)),
    ("revenant", re.compile(r"\brevenants?\b", re.I)),
    ("vampire", re.compile(r"\bvampires?\b", re.I)),
    ("witch", re.compile(r"\bwitches?\b|\bwitch\b", re.I)),
    ("shadow", re.compile(r"\bshadows?\b", re.I)),
    ("silhouette", re.compile(r"\bsilhouettes?\b", re.I)),
    ("figure", re.compile(r"\bfigures?\b", re.I)),
    ("presence", re.compile(r"\bpresences?\b", re.I)),
    ("horseman", re.compile(r"\bhorsemen?\b", re.I)),
    ("rider in black", re.compile(r"\brider\s+in\s+black\b", re.I)),
    ("horse head", re.compile(r"\bhorse(?:\s+s)?\s+head\b", re.I)),
    ("horse headed", re.compile(r"\bhorse(?:\s+s)?\s+headed\b", re.I)),
    ("long legs", re.compile(r"\blong\s+legs?\b", re.I)),
    ("long limbs", re.compile(r"\blong\s+limbs?\b", re.I)),
    ("twisted limbs", re.compile(r"\btwisted\s+limbs?\b", re.I)),
    ("backward feet", re.compile(r"\bbackward(?:\s+footed)?\s+feet\b", re.I)),
    ("claws", re.compile(r"\bclaws?\b", re.I)),
    ("fangs", re.compile(r"\bfangs?\b", re.I)),
    ("talons", re.compile(r"\btalons?\b", re.I)),
    ("horns", re.compile(r"\bhorns?\b", re.I)),
    ("hooves", re.compile(r"\bhoofs?\b|\bhooves?\b", re.I)),
    ("wings", re.compile(r"\bwings?\b", re.I)),
    ("red eyes", re.compile(r"\bred\s+eyes\b", re.I)),
    ("glowing eyes", re.compile(r"\bglowing\s+eyes\b", re.I)),
    ("blank eyes", re.compile(r"\bblank\s+eyes\b", re.I)),
    ("pale face", re.compile(r"\bpale\s+face\b", re.I)),
    ("veiled figure", re.compile(r"\bveiled\s+figure\b", re.I)),
    ("white dress", re.compile(r"\bwhite\s+dress\b", re.I)),
    ("white kimono", re.compile(r"\bwhite\s+kimono\b", re.I)),
    ("woman in white", re.compile(r"\bwoman\s+in\s+white\b", re.I)),
    ("snow woman", re.compile(r"\bsnow\s+woman\b", re.I)),
    ("long black hair", re.compile(r"\blong\s+black\s+hair\b", re.I)),
    ("long hair", re.compile(r"\blong\s+hair\b", re.I)),
    ("restless dead", re.compile(r"\brestless\s+dead\b", re.I)),
    ("burning coal", re.compile(r"\bburning\s+coal\b", re.I)),
)

# Um sinal solto do vocabulario acima nao identifica a ameaca (roupa pendurada,
# objeto ou cenario podem citar "white dress"/"shadow"); dois sinais fisicos
# independentes descrevem a criatura mesmo sem nomea-la (ex.: Yuki-onna como
# "long black hair" + "white kimono").
SINAIS_MINIMOS_NA_DESCRICAO = 2

# Sinais de `TERMOS_AMEACA` que descrevem forma visivel (corpo, roupa, silhueta).
# Rotulo de papel na historia ("restless dead", "beast") nao vira traco do
# prompt: a imagem 1 mostra o que se ve, nao o que a criatura faz.
SINAIS_FISICOS = frozenset((
    "horse head", "horse headed", "long legs", "long limbs", "twisted limbs",
    "backward feet", "claws", "fangs", "talons", "horns", "hooves", "wings",
    "red eyes", "glowing eyes", "blank eyes", "pale face", "veiled figure",
    "white dress", "white kimono", "woman in white", "snow woman",
    "long black hair", "long hair", "silhouette", "shadow", "figure",
))

PALAVRAS_ESTILO = frozenset((
    "woodcut", "linocut", "engraving", "xilogravura", "style", "art",
    "artwork", "illustration", "illustrated", "print", "drawing", "sketch",
    "rendered", "render", "palette", "accents", "accent", "contrast",
    "texture", "textured", "striking", "monochrome", "vertical", "cinematic",
))

PALAVRAS_FUNCIONAIS = frozenset((
    "a", "an", "the", "in", "on", "at", "of", "with", "and", "or", "by",
    "for", "to", "from", "into", "onto", "over", "under", "near", "is",
    "are", "was", "were", "be", "it", "its", "this", "that", "these",
    "those", "as",
))

_FRASES_ESTILO: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:Style:\s*)?" + re.escape(estilo_xilogravura.ESTILO), re.I),
    re.compile(
        r"\b(?:rendered\s+)?in\s+(?:a\s+)?(?:striking\s+)?"
        r"(?:black[,\s]+off[- ]white[,\s]+(?:and\s+)?red\s+)?"
        r"(?:woodcut|linocut|engraving)\s+(?:style|art|print|illustration)"
        r"(?:\s+with\s+red\s+accents?)?\b",
        re.I,
    ),
    re.compile(
        r"\bblack[,\s]+off[- ]white[,\s]+(?:and\s+)?red"
        r"(?:\s+(?:woodcut|linocut)(?:\s+(?:style|art|print|illustration))?)?\b",
        re.I,
    ),
    re.compile(r"\bwith\s+red\s+accents?\b", re.I),
)

PROMPT_REESCREVER_IMAGENS = """You are writing illustration descriptions for a vertical folklore horror short.
For each numbered image below, write ONE concrete, illustratable visual scene in English (at most 40 words) that directly depicts what the narrator is saying during that moment.

EPISODE CULTURE: {cultura}
REPLACED CHARACTER NAMES: {trocas}
EPISODE THREAT: {ameaca}

RULES:
- IMAGE 1 opens the short and is the cover background: it MUST show the episode's threat itself, or an unmistakable sign of it, instead of a neutral landscape, an empty room, floating clothing, or a lone object. When the spoken segment at that moment is only a warning, prioritise the threat over the spoken action.
- Show the threat with the physical trait the narration gives it (body, head, legs, eyes, clothing or silhouette), keeping the same appearance in later images.
- Keep character appearance consistent across all images (describe the same character the same way throughout).
- Keep the original framing (wide, medium, close) whenever it fits the spoken action.
- Use the storyboard reference only for composition/framing ideas, NEVER when it conflicts with the spoken segment.
- NEVER request photographs, photos, sepia, vintage photos, museums, display cases, exhibits, screens, screenshots, posters, maps, diagrams, infographics, or empty dark/black/blank backgrounds.
- NEVER request phones, smartphones, cellphones, mobile phones, laptops, tablets, screens, apps, notifications, texting, text messages, or selfies.
- NEVER request text, writing, written words, handwritten notes, handwriting, manuscripts, letters, scripts, inscriptions, signs, signage, chalk writing, calligraphy, newspapers, book cover titles, or labels.
- Consecutive images must NEVER be identical; if an action continues, change the angle, framing, or visual focus.
- Do NOT include style tags (no "woodcut", no "no text", no cultural suffix) — those are added automatically.
- Reply with ONLY a valid JSON object in this exact shape:
{{"imagens": [{{"n": 1, "descricao": "..."}}]}}

IMAGES:
{itens}
"""

PROMPT_TROCAS = """You are preparing a folklore short story for a retelling.
The text below is the transcript of the story. Identify ONLY proper names of people
that the narrator certainly invented as characters, such as a neighbor, a friend,
a victim or a local man. Never return creatures, legends, spirits, gods, places,
historical figures, or titles and honorifics such as Pak, Lola, Mr, Mrs, Miss, Dr
or Sir.
Choose the culture that best fits the story from this list: {culturas}.
Every returned name must appear literally in the text, exactly as written.
The transcript comes from automatic captions. In "grafias", list proper nouns the
captions clearly misheard (e.g. a creature name split into wrong words), with the
correct spelling taken from the REFERENCE text.
Also write "titulo": an original English title for our retelling, at most 60
characters, curious and specific. Never copy the creator's caption, description,
hashtags or wording.
Also write "descricao": an original 1 to 2 sentence English caption for the post,
at most 300 characters, teasing the story without copying 3+ consecutive words
from the creator's caption or description, and with no invented person names,
no hashtags, no @mentions or emojis.
Also write "capa": a short, complete, self-contained English hook phrase for
the cover, 2 to 7 words and at most 40 characters, naming the episode's threat
or hook (e.g. "REJECTED BY HEAVEN AND HELL", "NEVER OPEN THE DOOR",
"IF YOU HEAR WHISTLING"). No invented person names, no emojis, no hashtags, and
never end on a function word (article, preposition, conjunction, relative
pronoun or auxiliary verb).
Reply with ONLY a JSON object in this shape:
{{"cultura": "<one of the cultures>", "nomes_inventados": ["<name>"],
 "titulo": "<original title>",
 "descricao": "<original 1-2 sentence post description>",
 "capa": "<short cover hook>",
 "grafias": [{{"errado": "<as in text>", "certo": "<as in reference>"}}]}}
If there is no invented person name, return an empty list.

REFERENCE:
{evidencia}

TEXT:
{texto}
"""


def _aviso(mensagem: str) -> None:
    print(f"aviso: {mensagem}", flush=True)


@functools.lru_cache(maxsize=1)
def base_de_nomes() -> dict:
    with open(NOMES_JSON, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def _ler_json(caminho: str):
    with open(caminho, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def _caminho_da_referencia(ref: dict, chave: str, nome: str) -> str:
    caminho = str(ref.get(chave) or "")
    if caminho:
        return caminho
    pasta = str(ref.get("pasta") or "")
    if pasta:
        return os.path.join(pasta, nome)
    raise ValueError(f"referencia sem {nome}")


def frases_da_referencia(ref: dict) -> list[dict]:
    """Frases do `frases.json` da referencia, ordenadas pelo inicio."""
    dados = _ler_json(_caminho_da_referencia(ref, "frases", "frases.json"))
    if not isinstance(dados, list):
        raise ValueError("referencia sem lista de frases")
    frases: list[dict] = []
    for item in dados:
        if not isinstance(item, dict):
            continue
        try:
            inicio = float(item["inicio_s"])
            fim = float(item["fim_s"])
        except (KeyError, TypeError, ValueError):
            continue
        texto = " ".join(str(item.get("texto") or "").split())
        if (texto and math.isfinite(inicio) and math.isfinite(fim)
                and inicio >= 0 and fim > inicio):
            frases.append({"inicio_s": inicio, "fim_s": fim, "texto": texto})
    if not frases:
        raise ValueError("referencia sem frases aproveitaveis")
    frases.sort(key=lambda frase: frase["inicio_s"])
    _completar_pontuacao(frases)
    return frases


def _completar_pontuacao(frases: list[dict]) -> None:
    """Legenda automatica sem ponto: fecha a frase quando a proxima comeca maiuscula."""
    for indice, frase in enumerate(frases):
        texto = str(frase["texto"])
        if texto.endswith(FIM_DE_FRASE_PONTUADA):
            continue
        seguinte = frases[indice + 1]["texto"] if indice + 1 < len(frases) else ""
        if not seguinte or seguinte[:1].isupper():
            frase["texto"] = f"{texto}."


def frases_da_historia(ref: dict) -> list[dict]:
    """Frases da referencia que contam a historia, sem a chamada do criador.

    A legenda automatica corta a fala em fragmentos e a chamada costuma
    atravessar dois deles ("Comment your country name" + "and I will make next
    video..."). Os fragmentos se juntam em sentencas pelo fim de frase e a
    sentenca que casa `CHAMADA_DO_CRIADOR` sai inteira.
    """
    historia: list[dict] = []
    sentenca: list[dict] = []

    def chamada() -> bool:
        return bool(CHAMADA_DO_CRIADOR.search(
            " ".join(item["texto"] for item in sentenca)))

    for frase in frases_da_referencia(ref):
        sentenca.append(frase)
        if not str(frase["texto"]).rstrip().endswith(FIM_DE_FRASE):
            continue
        if not chamada():
            historia.extend(sentenca)
        sentenca = []
    if sentenca and not chamada():
        historia.extend(sentenca)
    return historia


def texto_da_referencia(ref: dict) -> str:
    return " ".join(frase["texto"] for frase in frases_da_historia(ref))


def _normalizar_trocas(dados) -> dict:
    if isinstance(dados, list):
        return {"cultura": None, "trocas": dados}
    if isinstance(dados, dict):
        normalizado = {"cultura": dados.get("cultura"),
                       "trocas": list(dados.get("trocas") or [])}
        titulo = _normalizar_espacos(str(dados.get("titulo") or ""))
        if titulo:
            normalizado["titulo"] = titulo
        capa = _normalizar_espacos(str(dados.get("capa") or ""))
        if capa:
            normalizado["capa"] = capa
        bruto_descricao = dados.get("descricao")
        descricao = (_normalizar_espacos(bruto_descricao)
                     if isinstance(bruto_descricao, str) else "")
        if descricao:
            normalizado["descricao"] = descricao
        return normalizado
    return {"cultura": None, "trocas": []}


def _cache_trocas_valido(dados: dict) -> bool:
    return dados.get("cultura") is not None or bool(dados.get("trocas"))


def trocas_salvas(ref: dict, calcular, dry_run: bool = False) -> dict:
    """A retomada reusa as trocas gravadas: outra resposta do LLM invalidaria a voz paga."""
    caminho = os.path.join(str(ref.get("pasta") or ""), "trocas.json")
    if not dry_run and ref.get("pasta") and os.path.isfile(caminho):
        salvo = _normalizar_trocas(_ler_json(caminho))
        if _cache_trocas_valido(salvo):
            return salvo
    trocas = _normalizar_trocas(calcular())
    if not dry_run and ref.get("pasta") and _cache_trocas_valido(trocas):
        artifacts.atomic_json(caminho, trocas)
    return trocas


def recusa_salva(ref: dict) -> dict | None:
    """Recusa persistente da referencia (`recusa.json`); None quando nao ha.

    Arquivo ilegivel conta como recusa: referencia com marca de recusa nao volta
    a ser escolhida so porque o JSON quebrou.
    """
    pasta = str(ref.get("pasta") or "")
    caminho = os.path.join(pasta, RECUSA_JSON) if pasta else ""
    if not caminho or not os.path.isfile(caminho):
        return None
    try:
        dados = _ler_json(caminho)
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def recusar_referencia(ref: dict, nota: float, motivo: str,
                       tema: str | None = None) -> dict:
    """Grava a recusa da referencia abaixo do corte na pasta dela (dono unico)."""
    pasta = str(ref.get("pasta") or "")
    if not pasta:
        raise ValueError("referencia sem pasta para gravar a recusa")
    dados = {
        "referencia_id": str(ref.get("id") or ""),
        "nota": float(f"{float(nota):.1f}"),
        "motivo": str(motivo),
        "tema": str(tema or ""),
        "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    os.makedirs(pasta, exist_ok=True)
    with open(os.path.join(pasta, RECUSA_JSON), "w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
    return dados


def evidencia_da_referencia(ref: dict) -> str:
    """Texto escrito pelo proprio criador: descricao e textos na tela."""
    tomadas = storyboard_da_referencia(ref).get("tomadas") or []
    textos = [str(t.get("texto_tela") or "") for t in tomadas if isinstance(t, dict)]
    return "\n".join([str(ref.get("descricao") or ""), *textos]).strip()


def _duracao_efetiva(ref: dict) -> float:
    bruto = ref.get("duracao_s")
    if isinstance(bruto, bool):
        duracao = 0.0
    else:
        try:
            duracao = float(bruto or 0)
        except (TypeError, ValueError):
            duracao = 0.0
    if not math.isfinite(duracao) or duracao <= 0:
        duracao = frases_da_referencia(ref)[-1]["fim_s"] + 1.0
    return duracao


def storyboard_da_referencia(ref: dict) -> dict:
    bruto = _ler_json(_caminho_da_referencia(ref, "storyboard", "storyboard.json"))
    duracao = _duracao_efetiva(ref)
    storyboard = referencias.normalizar_storyboard(bruto, duracao)
    if storyboard is None:
        raise ValueError("referencia com storyboard invalido")
    return storyboard


def _views(ref: dict) -> int:
    valor = ref.get("views")
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return 0
    if not math.isfinite(float(valor)):
        return 0
    return int(valor)


_STAGING_EPISODIO = re.compile(r"^\.(.+)\.staging-.+$")


def _slug_tema(tema: str | None) -> str | None:
    return slugify(tema) if tema else None


def _dono_da_pasta(nome: str) -> str | None:
    if not nome.startswith("."):
        return nome
    achado = _STAGING_EPISODIO.match(nome)
    return achado.group(1) if achado else None


def _eh_dry_run(roteiro: object) -> bool:
    if not isinstance(roteiro, dict):
        return False
    jev = roteiro.get("jev")
    vinculo = jev.get("vinculo") if isinstance(jev, dict) else None
    return isinstance(vinculo, dict) and vinculo.get("origem") == "dry-run"


class _EntradaOut(NamedTuple):
    dono: str
    eh_staging: bool
    mtime: float
    pasta: str
    dados: dict


def _id_referencia_do_roteiro(roteiro: dict) -> str:
    referencia = roteiro.get("referencia")
    return str(referencia.get("id") or "") if isinstance(referencia, dict) else ""


def _varrer_out(out_dir: str) -> list[_EntradaOut]:
    """Roteiros reais (nao dry-run) de toda pasta em `out_dir`, incluindo stagings."""
    try:
        nomes = os.listdir(out_dir)
    except OSError:
        return []
    entradas: list[_EntradaOut] = []
    for nome in nomes:
        dono = _dono_da_pasta(nome)
        if not dono:
            continue
        pasta = os.path.join(out_dir, nome)
        caminho = os.path.join(pasta, "roteiro.json")
        if not os.path.isfile(caminho):
            continue
        try:
            mtime = os.path.getmtime(caminho)
            dados = _ler_json(caminho)
        except (OSError, ValueError):
            continue
        if not isinstance(dados, dict) or _eh_dry_run(dados):
            continue
        entradas.append(_EntradaOut(dono, nome.startswith("."), mtime, pasta, dados))
    return entradas


def _escolher_entrada_do_episodio(out_dir: str, dono: str,
                                  entradas: list[_EntradaOut]) -> _EntradaOut:
    """Pasta ativa do episodio segundo o mesmo criterio do pipeline."""
    if len(entradas) == 1:
        return entradas[0]
    from . import pipeline

    destino = os.path.join(out_dir, dono)
    if pipeline._episodio_pronto(destino):
        for entrada in entradas:
            if not entrada.eh_staging:
                return entrada
    retomada = recuperacao.pasta_retomada(out_dir, dono)
    if retomada is not None:
        retomada_abs = os.path.abspath(retomada)
        for entrada in entradas:
            if os.path.abspath(entrada.pasta) == retomada_abs:
                return entrada
    return max(entradas, key=lambda item: (item.mtime, not item.eh_staging))


def _roteiros_por_episodio(
    out_dir: str,
    exceto: str | None = None,
    entradas: list[_EntradaOut] | None = None,
) -> list[tuple[str, float, dict]]:
    """Um roteiro real por episodio em `out_dir`, respeitando o criterio do pipeline."""
    slug_exceto = _slug_tema(exceto)
    lista = _varrer_out(out_dir) if entradas is None else entradas
    por_dono: dict[str, list[_EntradaOut]] = {}
    for entrada in lista:
        if entrada.dono == slug_exceto:
            continue
        por_dono.setdefault(entrada.dono, []).append(entrada)
    resultado: list[tuple[str, float, dict]] = []
    for dono, grupo in por_dono.items():
        escolhida = _escolher_entrada_do_episodio(out_dir, dono, grupo)
        resultado.append((dono, escolhida.mtime, escolhida.dados))
    return resultado


def _referencia_do_proprio_episodio(out_dir: str, slug_tema: str,
                                    entradas: list[_EntradaOut]) -> str | None:
    """Referencia do proprio episodio na retomada (mesma fonte de verdade do pipeline)."""
    proprias = [entrada for entrada in entradas if entrada.dono == slug_tema]
    if not proprias:
        return None
    escolhida = _escolher_entrada_do_episodio(out_dir, slug_tema, proprias)
    return _id_referencia_do_roteiro(escolhida.dados) or None


def _ids_usados_de_outros(entradas: list[_EntradaOut],
                          exceto: str | None = None) -> set[str]:
    """Todo id de referencia de qualquer pasta real de outros episodios (sem colapsar)."""
    slug_exceto = _slug_tema(exceto)
    usados: set[str] = set()
    for entrada in entradas:
        if entrada.dono == slug_exceto:
            continue
        identificador = _id_referencia_do_roteiro(entrada.dados)
        if identificador:
            usados.add(identificador)
    return usados


def _entidade_da_referencia(ref: dict) -> str | None:
    """Lenda do viral: a fala da referencia e o que o criador escreveu."""
    try:
        texto = texto_da_referencia(ref)
        evidencia = evidencia_da_referencia(ref)
    except (OSError, ValueError, TypeError):
        return None
    return entidade(f"{texto}\n{evidencia}")


def escolher_referencia(raiz: str | None, out_dir: str,
                        preferida: str | None = None,
                        tema: str | None = None,
                        ignorar: Iterable[str] | None = None) -> dict | None:
    """Melhor referencia completa ainda nao usada, sem narrador em camera.

    A mesma referencia nunca gera dois episodios: o id ja gravado em qualquer
    `out_dir/*/roteiro.json` fica de fora. Referencia com `recusa.json` (Jev
    abaixo do corte) nunca volta, nem como `preferida`. Ordena por views e
    depois por data. Lenda dos episodios recentes (`entidades_recentes`) fica
    para tras; sem alternativa, escolhe a melhor e avisa. O episodio `tema`
    ja gravado mantem a sua: a retomada nao troca de viral.
    """
    slug_tema = _slug_tema(tema)
    entradas_out = _varrer_out(out_dir)
    if slug_tema and preferida is None:
        preferida = _referencia_do_proprio_episodio(out_dir, slug_tema, entradas_out)
    usados = _ids_usados_de_outros(entradas_out, exceto=slug_tema)
    if ignorar:
        usados.update(str(item) for item in ignorar if item)
    candidatas: list[dict] = []
    for ref in referencias.listar(raiz):
        identificador = str(ref.get("id") or "")
        if not identificador or identificador in usados:
            continue
        if recusa_salva(ref) is not None:
            continue
        try:
            if not frases_da_historia(ref):
                continue
            duracao = _duracao_efetiva(ref)
            if duracao > referencias.DURACAO_MAX_S and identificador != str(preferida):
                continue
            storyboard = storyboard_da_referencia(ref)
        except (OSError, ValueError, TypeError):
            continue
        if storyboard["narrador_em_camera"]:
            continue
        candidatas.append(ref)
    if preferida is not None:
        return next((ref for ref in candidatas
                     if str(ref.get("id")) == str(preferida)), None)
    candidatas.sort(key=lambda ref: str(ref.get("publicado_em") or ""), reverse=True)
    candidatas.sort(key=_views, reverse=True)
    if not candidatas:
        return None
    recentes = _entidades_recentes(out_dir, entradas_out, exceto=slug_tema)
    repetidas: list[tuple[dict, str]] = []
    for ref in candidatas:
        achada = _entidade_da_referencia(ref) if recentes else None
        if achada in recentes:
            repetidas.append((ref, achada))
            continue
        return ref
    ref, achada = repetidas[0]
    _aviso(f"todas as referencias repetem lenda recente ({achada})")
    return ref


def _tokens_nome(texto: object) -> list[str]:
    """Tokens alfanumericos de um nome sem acento, caixa, hifen nem ponto."""
    return re.findall(r"[a-z0-9]+", _sem_acento(texto))


def _genero_do_nome(nome: str) -> str | None:
    tokens = _tokens_nome(nome)
    if not tokens:
        return None
    primeiro = tokens[0]
    achados: set[str] = set()
    for cultura in base_de_nomes().values():
        for genero in ("masculino", "feminino"):
            if any(_sem_acento(nome_base).strip() == primeiro
                   for nome_base in cultura[genero]):
                achados.add(genero)
    return achados.pop() if len(achados) == 1 else None


def _sem_acento_com_caixa(texto: object) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(caractere for caractere in base
                   if not unicodedata.combining(caractere))


def _nome_no_texto(nome: str, texto: str) -> bool:
    alvo = _sem_acento(nome).strip()
    if not alvo:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(alvo)}(?!\w)", _sem_acento(texto)))


def _nome_capitalizado_no_texto(nome: str, texto: str) -> bool:
    alvo = _sem_acento(nome).strip()
    if not alvo:
        return False
    texto_norm = _sem_acento_com_caixa(_normalizar_espacos(str(texto or "")))
    for achado in re.finditer(
        rf"(?<!\w){re.escape(alvo)}(?!\w)", texto_norm, flags=re.IGNORECASE,
    ):
        if any(palavra[:1].isupper() for palavra in achado.group(0).split()):
            return True
    return False


def _pessoa_plausivel(nome: str, texto: str) -> bool:
    nome = _normalizar_espacos(str(nome or "")).strip(" .,;:!?\"'()[]")
    if not nome or not nome[0].isupper() or not re.search(r"[A-Za-z]", _sem_acento(nome)):
        return False
    if any(caractere.isdigit() for caractere in nome):
        return False
    if len(nome) > MAX_CARACTERES_NOME or len(nome.split()) > MAX_PALAVRAS_NOME:
        return False
    if not _nome_capitalizado_no_texto(nome, texto):
        return False
    tokens = _tokens_nome(nome)
    if not tokens:
        return False
    if any(token in TRATAMENTOS for token in tokens):
        return False
    if tokens[0] in _PALAVRAS_COMUNS_VARIANTE and tokens[0] not in _NOMES_COMUNS_PERMITIDOS:
        return False
    if len(tokens) > 1 and tokens[-1] in PALAVRAS_QUE_NAO_FECHAM:
        return False
    if entidade(nome) is not None:
        return False
    return True


def _escolher_substituto(nome: str, cultura: str, texto: str,
                         usados: set[str], referencia_id: str) -> str | None:
    base = base_de_nomes()[cultura]
    genero = _genero_do_nome(nome)
    opcoes = (base[genero] if genero else base["masculino"] + base["feminino"])
    if not opcoes:
        return None
    chave_nome = _chave_de_nome(nome)
    tokens_nome = _tokens_nome(nome)
    primeiro_nome = tokens_nome[0] if tokens_nome else ""
    usados_norm = {_chave_de_nome(item) for item in usados}
    semente = hashlib.sha256(f"{referencia_id}:{nome}".encode("utf-8")).digest()
    inicio = int.from_bytes(semente[:8], "big") % len(opcoes)
    for deslocamento in range(len(opcoes)):
        candidato = opcoes[(inicio + deslocamento) % len(opcoes)]
        chave_cand = _chave_de_nome(candidato)
        if chave_cand == chave_nome or (primeiro_nome and chave_cand == primeiro_nome):
            continue
        if chave_cand in usados_norm:
            continue
        if _nome_no_texto(candidato, texto):
            continue
        return candidato
    return None


def _json_da_resposta(texto: str) -> dict:
    limpo = str(texto or "").strip()
    achado = _JSON.search(limpo)
    if achado is None:
        raise ValueError("resposta sem JSON")
    dados = json.loads(achado.group(0))
    if not isinstance(dados, dict):
        raise ValueError("resposta JSON nao e objeto")
    return dados


def _grafias(dados: dict, texto: str, evidencia: str) -> list[dict]:
    """Correcao de legenda automatica so vale com a grafia certa no proprio viral."""
    corrigidas = []
    texto_norm = _normalizar_espacos(texto)
    for item in dados.get("grafias") or []:
        if not isinstance(item, dict):
            continue
        errado = _normalizar_espacos(str(item.get("errado") or ""))
        certo = _normalizar_espacos(str(item.get("certo") or ""))
        if (errado and certo and errado != certo and errado in texto_norm
                and _nome_no_texto(certo, evidencia)
                and _troca_plausivel_direta(errado, certo, texto_norm, evidencia)):
            corrigidas.append({"de": errado, "para": certo})
        elif errado or certo:
            _aviso(f"grafia recusada: {errado!r} -> {certo!r}")
    return corrigidas


def cultura_e_trocas(texto: str, dry_run: bool = False,
                     referencia_id: str = "", evidencia: str = "",
                     descricao: str = "") -> dict:
    """Cultura do viral e nomes de pessoas inventados viram nomes da nossa base.

    Uma chamada ao LLM da cadeia do repositorio; a escolha do substituto e
    deterministica pelo id da referencia. A mesma chamada devolve o titulo
    proprio e a frase curta de capa do episodio. Resposta invalida nao troca nada.
    """
    vazio: dict = {"cultura": None, "trocas": [], "titulo": None, "capa": None,
                   "descricao": None}
    if dry_run or not str(texto or "").strip():
        return vazio
    culturas = ", ".join(sorted(base_de_nomes()))
    resposta = llm.completar([{
        "role": "user",
        "content": PROMPT_TROCAS.format(culturas=culturas, texto=texto,
                                        evidencia=evidencia or "(none)"),
    }])
    try:
        dados = _json_da_resposta(resposta)
        cultura = str(dados.get("cultura") or "").strip().casefold()
        nomes = dados.get("nomes_inventados")
        if cultura not in base_de_nomes():
            raise ValueError(f"cultura desconhecida: {cultura!r}")
        if not isinstance(nomes, list):
            raise ValueError("nomes_inventados exige lista")
    except (ValueError, TypeError) as erro:
        _aviso(f"trocas de nome ignoradas: {erro}")
        return vazio
    grafias = _grafias(dados, texto, evidencia)
    nomes_inventados: list[str] = []
    substituicoes: list[dict] = []
    usados: set[str] = set()
    vistos: set[str] = set()
    for bruto in nomes:
        nome = _normalizar_espacos(str(bruto or "")).strip(" .,;:!?\"'()[]")
        chave = _chave_de_nome(nome)
        if not nome or chave in vistos:
            continue
        vistos.add(chave)
        if not _pessoa_plausivel(nome, texto):
            _aviso(f"nome recusado na troca: {nome!r}")
            continue
        nomes_inventados.append(nome)
        substituto = _escolher_substituto(nome, cultura, texto, usados, referencia_id)
        if substituto is None:
            _aviso(f"sem substituto para o nome {nome!r}")
            continue
        usados.add(_chave_de_nome(substituto))
        substituicoes.append({"de": nome, "para": substituto})
    # Grafia corrigida para um nome que tambem e trocado vai direto ao nome final,
    # sem sensibilidade a caixa/acento: evita dois nomes ou cancelamento da troca.
    subst_por_chave = {_chave_de_nome(t["de"]): t["para"] for t in substituicoes}
    trocas: list[dict] = list(substituicoes)
    chaves_trocas = set(subst_por_chave)
    ancoras_subst = [(t["de"], t["para"]) for t in substituicoes]
    for grafia in grafias:
        errado, certo = grafia["de"], grafia["para"]
        chave_errado = _chave_de_nome(errado)
        chave_certo = _chave_de_nome(certo)
        if chave_certo in subst_por_chave:
            destino = subst_por_chave[chave_certo]
            nomes_inventados.append(errado)
            candidata = {"de": errado, "para": destino}
            if chave_errado not in chaves_trocas:
                if _troca_plausivel(candidata, texto, evidencia, ancoras_subst):
                    trocas.append(candidata)
                    chaves_trocas.add(chave_errado)
                else:
                    _aviso(f"grafia recusada na unificacao: {errado!r} -> {destino!r}")
            continue
        if chave_errado in subst_por_chave:
            destino = subst_por_chave[chave_errado]
            nomes_inventados.append(certo)
            candidata = {"de": certo, "para": destino}
            if chave_certo not in chaves_trocas and _nome_no_texto(certo, texto):
                if _troca_plausivel(candidata, texto, evidencia, ancoras_subst):
                    trocas.append(candidata)
                    chaves_trocas.add(chave_certo)
                else:
                    _aviso(f"grafia recusada na unificacao: {certo!r} -> {destino!r}")
            continue
        if chave_errado not in chaves_trocas:
            trocas.append({"de": errado, "para": certo})
            chaves_trocas.add(chave_errado)
    finais = {_chave_de_nome(troca["de"]): troca["para"] for troca in trocas}
    for troca in trocas:
        chave_para = _chave_de_nome(troca["para"])
        if chave_para in finais and chave_para != _chave_de_nome(troca["de"]):
            troca["para"] = finais[chave_para]
    ancoras = _ancoras_plausiveis(trocas, texto, evidencia)
    trocas = [
        troca for troca in trocas
        if _troca_plausivel(troca, texto, evidencia, ancoras)
    ]
    titulo = _titulo_valido(dados.get("titulo"), descricao, nomes_inventados)
    if dados.get("titulo") and titulo is None:
        _aviso(f"titulo do LLM recusado: {str(dados.get('titulo'))!r}")
    capa = _capa_valida(dados.get("capa"), nomes_inventados)
    if dados.get("capa") and capa is None:
        _aviso(f"capa do LLM recusada: {str(dados.get('capa'))!r}")
    texto_norm = _sem_acento(texto)
    trocas.sort(key=lambda troca: texto_norm.find(_sem_acento(troca["de"])))
    nomes_bloqueados = list(dict.fromkeys([
        *nomes_inventados,
        *(troca["de"] for troca in trocas),
    ]))
    descricao_post = _descricao_valida(
        dados.get("descricao"), descricao, nomes_bloqueados)
    if dados.get("descricao") and descricao_post is None:
        _aviso(f"descricao do LLM recusada: {str(dados.get('descricao'))!r}")
    return {"cultura": cultura, "trocas": trocas, "titulo": titulo, "capa": capa,
            "descricao": descricao_post}


def trocas_de_nome(texto: str, dry_run: bool = False,
                   referencia_id: str = "", evidencia: str = "") -> list[dict]:
    return cultura_e_trocas(texto, dry_run, referencia_id, evidencia)["trocas"]


def _compilar_trocas(trocas: list[dict]) -> tuple[dict[str, str], re.Pattern[str] | None]:
    mapa: dict[str, str] = {}
    for troca in trocas or []:
        if not isinstance(troca, dict):
            continue
        de = _normalizar_espacos(str(troca.get("de") or ""))
        para = _normalizar_espacos(str(troca.get("para") or ""))
        if de and para and de != para:
            mapa[de] = para
    if not mapa:
        return {}, None
    chaves = sorted(mapa, key=len, reverse=True)
    padrao = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(chave) for chave in chaves) + r")(?!\w)")
    return mapa, padrao


def aplicar_trocas(texto: str, trocas: list[dict]) -> str:
    """Troca por palavra inteira, preservando o tratamento ao redor do nome."""
    mapa, padrao = _compilar_trocas(trocas)
    if padrao is None:
        return texto
    return padrao.sub(lambda achado: mapa[achado.group(0)], texto)


def _aplicar_trocas_grupos(textos: list[str], trocas: list[dict]) -> list[str]:
    """Aplica trocas no texto inteiro dos grupos, mantendo a divisao em cenas.

    Usa o mesmo padrao de `aplicar_trocas` sobre a juncao dos grupos: um nome
    multipalavra partido entre dois cues ou entre duas cenas e trocado de forma
    identica ao que `conferir_literal` verifica.
    """
    normalizados = [_normalizar_espacos(texto) for texto in textos]
    mapa, padrao = _compilar_trocas(trocas)
    if padrao is None or not normalizados:
        return normalizados
    completo = " ".join(normalizados)
    limites: list[tuple[int, int]] = []
    pos = 0
    for texto in normalizados:
        limites.append((pos, pos + len(texto)))
        pos += len(texto) + 1
    partes: list[list[str]] = [[] for _ in normalizados]
    cursores = [inicio for inicio, _ in limites]
    achados = list(padrao.finditer(completo))
    idx = 0
    while idx < len(achados):
        achado = achados[idx]
        inicio_m, fim_m = achado.start(), achado.end()
        para = mapa[achado.group(0)]
        g_ini = next(i for i, (_, fim_g) in enumerate(limites) if inicio_m < fim_g)
        g_fim = next(i for i, (_, fim_g) in enumerate(limites) if fim_m <= fim_g)
        if g_ini == g_fim:
            partes[g_ini].append(completo[cursores[g_ini]:inicio_m])
            partes[g_ini].append(para)
            cursores[g_ini] = fim_m
            idx += 1
            continue
        inicio_prefixo = inicio_m
        while inicio_prefixo > cursores[g_ini] and not completo[inicio_prefixo - 1].isspace():
            inicio_prefixo -= 1
        ja_na_origem = "".join(partes[g_ini])
        prefixo_colado_em_anterior = (
            inicio_prefixo == cursores[g_ini]
            and bool(ja_na_origem)
            and not ja_na_origem[-1].isspace()
        )
        origem_fica_com_texto = (
            bool((ja_na_origem + completo[cursores[g_ini]:inicio_prefixo]).strip())
            and not prefixo_colado_em_anterior
        )
        fim_sufixo = fim_m
        while fim_sufixo < limites[g_fim][1] and not completo[fim_sufixo].isspace():
            fim_sufixo += 1
        prox_inicio = achados[idx + 1].start() if idx + 1 < len(achados) else None
        sufixo_bate_prox = prox_inicio is not None and prox_inicio < fim_sufixo
        destino_vazio = (
            fim_sufixo == limites[g_fim][1]
            and cursores[g_fim] == limites[g_fim][0]
            and not partes[g_fim]
            and origem_fica_com_texto
        )
        colocar_no_destino = destino_vazio or (sufixo_bate_prox and origem_fica_com_texto)
        if colocar_no_destino:
            partes[g_ini].append(completo[cursores[g_ini]:inicio_prefixo])
            cursores[g_ini] = limites[g_ini][1]
            for g_meio in range(g_ini + 1, g_fim):
                cursores[g_meio] = limites[g_meio][1]
            partes[g_fim].append(completo[inicio_prefixo:inicio_m])
            partes[g_fim].append(para)
            cursores[g_fim] = fim_m
            idx += 1
            continue
        partes[g_ini].append(completo[cursores[g_ini]:inicio_m])
        partes[g_ini].append(para)
        pos_sufixo = fim_m
        while idx + 1 < len(achados) and achados[idx + 1].start() < fim_sufixo:
            idx += 1
            prox = achados[idx]
            partes[g_ini].append(completo[pos_sufixo:prox.start()])
            partes[g_ini].append(mapa[prox.group(0)])
            pos_sufixo = prox.end()
            g_fim = next(i for i, (_, fim_g) in enumerate(limites) if pos_sufixo <= fim_g)
            fim_sufixo = max(fim_sufixo, pos_sufixo)
            while fim_sufixo < limites[g_fim][1] and not completo[fim_sufixo].isspace():
                fim_sufixo += 1
        partes[g_ini].append(completo[pos_sufixo:fim_sufixo])
        cursores[g_ini] = limites[g_ini][1]
        for g_meio in range(g_ini + 1, g_fim):
            cursores[g_meio] = limites[g_meio][1]
        cursores[g_fim] = fim_sufixo
        idx += 1
    resultado: list[str] = []
    for i, (_, fim_g) in enumerate(limites):
        partes[i].append(completo[cursores[i]:fim_g])
        resultado.append(_normalizar_espacos("".join(partes[i])))
    return resultado


def _caixa_do_nome(nome: str) -> str:
    """Nome todo em maiusculas (texto na tela do criador) vira Title Case."""
    if not nome.isupper():
        return nome
    return " ".join(parte[:1].upper() + parte[1:].lower() for parte in nome.split())


def _chave_de_nome(texto: object) -> str:
    return re.sub(r"\s+", "", _sem_acento(texto))


def _similaridade_de_nomes(a: str, b: str) -> float:
    return difflib.SequenceMatcher(
        None, _chave_de_nome(a), _chave_de_nome(b)).ratio()


@functools.lru_cache(maxsize=1)
def _nomes_protegidos() -> frozenset[str]:
    """Nomes da base (qualquer cultura/genero) e tratamentos que nunca viram variante."""
    return frozenset(
        _chave_de_nome(nome)
        for cultura in base_de_nomes().values()
        for nomes in cultura.values()
        for nome in nomes
    ) | frozenset(_chave_de_nome(tratamento) for tratamento in TRATAMENTOS)


_POSSESSIVO_FINAL = re.compile(r"['’][sS]$")
_PALAVRAS_COMUNS_VARIANTE = (
    PALAVRAS_DE_PODA | PALAVRAS_FUNCIONAIS | _INICIOS_DE_OBJETO
    | _LIMITES_DE_PAR | ARTIGOS_ENTIDADE
)
_NOMES_COMUNS_PERMITIDOS = frozenset(("will", "may"))


def _sequencias_de_palavras(texto: str, palavras: int) -> list[str]:
    tokens = [_POSSESSIVO_FINAL.sub("", token)
              for token in PALAVRA_DO_NOME.findall(texto)]
    tokens = [token for token in tokens if token]
    return [" ".join(tokens[inicio:inicio + palavras])
            for inicio in range(len(tokens) - palavras + 1)]


def _eh_correcao_de_grafia(de: str, para: str) -> bool:
    """True quando `para` e apenas a grafia corrigida do mesmo nome `de`."""
    return (len(de.split()) == len(para.split())
            and _similaridade_de_nomes(de, para) >= LIMIAR_VARIANTE)


def _segmentos_fora_das_originais(texto: str, originais: list[dict]) -> list[str]:
    """Separa o texto fora das ocorrencias exatas ja cobertas por originais."""
    termos = sorted(
        {termo for troca in originais
         for termo in (troca["de"], troca["para"]) if termo},
        key=len, reverse=True,
    )
    if not termos:
        return [texto]
    padrao = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(termo) for termo in termos) + r")(?!\w)"
    )
    return padrao.split(texto)


def trocas_efetivas(trocas: list[dict], texto: str) -> list[dict]:
    """Trocas que a fala aplica: caixa do nome e variantes da legenda automatica.

    A legenda escreve o mesmo nome de varios jeitos; toda sequencia parecida com
    o `de` (ou com `para` quando for correcao de grafia) vira troca para o mesmo
    nome final. A mesma grafia normalizada (caixa/acento) de `de` sempre entra.
    Nome diferente da base, tratamento e palavras comuns nunca viram variante:
    "Andrea" nao vira "Andres" e "A vivid" nao vira "David". Roda tambem sobre as
    trocas ja gravadas em `trocas.json`, entao a retomada nao fica com a grafia
    antiga.
    """
    efetivas: list[dict] = []
    vistos: set[str] = set()
    for bruta in trocas or []:
        if not isinstance(bruta, dict):
            continue
        de = _normalizar_espacos(str(bruta.get("de") or ""))
        para = _caixa_do_nome(_normalizar_espacos(str(bruta.get("para") or "")))
        if not de or not para or de == para or de in vistos:
            continue
        vistos.add(de)
        efetivas.append({"de": de, "para": para})
    originais = list(efetivas)
    segmentos = _segmentos_fora_das_originais(texto, originais)
    protegidos = _nomes_protegidos()
    for troca in originais:
        de, para = troca["de"], troca["para"]
        chave_de = _chave_de_nome(de)
        chave_para = _chave_de_nome(para)
        reservados = {_chave_de_nome(outra["de"])
                      for outra in originais if outra is not troca}
        reservados |= {_chave_de_nome(outra["para"]) for outra in originais
                       if outra is not troca and _chave_de_nome(outra["para"]) != chave_para}
        uma_palavra = len(de.split()) == 1
        grafia = _eh_correcao_de_grafia(de, para)
        palavras_referencia = set(_tokens_nome(de))
        if grafia:
            palavras_referencia |= set(_tokens_nome(para))
        candidatos = [
            sequencia
            for segmento in segmentos
            for sequencia in _sequencias_de_palavras(segmento, len(de.split()))
        ]
        for sequencia in candidatos:
            palavras = sequencia.split()
            chave_seq = _chave_de_nome(sequencia)
            if (sequencia == para or sequencia in vistos
                    or chave_seq in reservados
                    or not any(palavra[:1].isupper() for palavra in palavras)):
                continue
            if chave_seq == chave_de:
                if not _forma_termo_troca(sequencia, exigir_maiuscula=True,
                                          permitir_comuns=True):
                    continue
                vistos.add(sequencia)
                efetivas.append({"de": sequencia, "para": para})
                continue
            if not _forma_termo_troca(sequencia, exigir_maiuscula=True):
                continue
            tokens_seq = _tokens_nome(sequencia)
            if any(tok in _PALAVRAS_COMUNS_VARIANTE and tok not in palavras_referencia
                   for tok in tokens_seq):
                continue
            if uma_palavra:
                if (_similaridade_de_nomes(sequencia, de) < LIMIAR_VARIANTE_UMA_PALAVRA
                        or chave_seq in protegidos):
                    continue
            else:
                if any(tok in protegidos and tok not in palavras_referencia
                       for tok in tokens_seq):
                    continue
                similaridade = (
                    max(_similaridade_de_nomes(sequencia, de),
                        _similaridade_de_nomes(sequencia, para))
                    if grafia else _similaridade_de_nomes(sequencia, de)
                )
                if similaridade < LIMIAR_VARIANTE:
                    continue
            vistos.add(sequencia)
            efetivas.append({"de": sequencia, "para": para})
    return efetivas


def _normalizar_espacos(texto: str) -> str:
    return " ".join(str(texto or "").split())


def _sem_acento(texto: object) -> str:
    base = unicodedata.normalize("NFKD", str(texto or "").casefold())
    return "".join(caractere for caractere in base
                   if not unicodedata.combining(caractere))


def _palavras_normalizadas(texto: object) -> list[str]:
    """Palavras minusculas, sem acento, pontuacao nem hashtag."""
    return re.findall(r"[a-z0-9]+", _sem_acento(_HASHTAG.sub(" ", str(texto or ""))))


def _sem_entidades(palavras: list[str]) -> list[str]:
    """Tira o nome da lenda: ele e o assunto da historia, nao copia do criador."""
    nomes = sorted((tuple(nome.split()) for nome in ENTIDADES),
                   key=len, reverse=True)
    restantes: list[str] = []
    indice = 0
    while indice < len(palavras):
        for nome in nomes:
            if tuple(palavras[indice:indice + len(nome)]) == nome:
                indice += len(nome)
                break
        else:
            restantes.append(palavras[indice])
            indice += 1
    return restantes


def _repete_descricao(texto: object, descricao: object, palavras: int = 3) -> bool:
    """Texto repete uma sequencia de 3+ palavras da descricao do viral."""
    do_texto = _sem_entidades(_palavras_normalizadas(texto))
    do_viral = _sem_entidades(_palavras_normalizadas(descricao))
    if len(do_texto) < palavras or len(do_viral) < palavras:
        return False
    sequencias = {tuple(do_viral[i:i + palavras])
                  for i in range(len(do_viral) - palavras + 1)}
    return any(tuple(do_texto[i:i + palavras]) in sequencias
               for i in range(len(do_texto) - palavras + 1))


def entidade(texto: str) -> str | None:
    """Criatura ou lenda da base presente no texto (sem acento e palavra inteira)."""
    normalizado = " ".join(_palavras_normalizadas(texto))
    achados = []
    for nome in ENTIDADES:
        achado = re.search(rf"(?<!\w){re.escape(nome)}(?!\w)", normalizado)
        if achado:
            achados.append((achado.start(), -len(nome), nome))
    return min(achados)[2] if achados else None


def _texto_hashtag(tag: object) -> str:
    limpa = str(tag or "").lstrip("#")
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", limpa)


def _entidade_do_roteiro(roteiro: dict) -> str | None:
    partes = [str(roteiro.get("titulo") or "")]
    cenas = roteiro.get("cenas")
    if isinstance(cenas, list):
        partes.extend(str(cena.get("fala") or "") for cena in cenas
                      if isinstance(cena, dict))
    referencia = roteiro.get("referencia")
    if isinstance(referencia, dict):
        partes.append(str(referencia.get("descricao") or ""))
    metadados = roteiro.get("metadados")
    if isinstance(metadados, dict):
        hashtags = metadados.get("hashtags")
        if isinstance(hashtags, list):
            partes.extend(_texto_hashtag(tag) for tag in hashtags)
    return entidade("\n".join(partes))


def _entidades_recentes(out_dir: str, entradas: list[_EntradaOut],
                        exceto: str | None = None,
                        limite: int = JANELA_LENDA) -> set[str]:
    roteiros = sorted(
        ((mtime, roteiro)
         for _, mtime, roteiro in _roteiros_por_episodio(
             out_dir, exceto=exceto, entradas=entradas)),
        key=lambda item: item[0],
        reverse=True,
    )
    encontradas: set[str] = set()
    for _, roteiro in roteiros[:limite]:
        achada = _entidade_do_roteiro(roteiro)
        if achada:
            encontradas.add(achada)
    return encontradas


def entidades_recentes(out_dir: str, exceto: str | None = None,
                       limite: int = JANELA_LENDA) -> set[str]:
    """Lendas dos episodios mais recentes: o turno nao repete a anterior.

    Olha titulo, falas, descricao da referencia e hashtags gravadas de cada
    episodio real (destino ou staging), ordenados pelo mtime do roteiro.
    """
    return _entidades_recentes(out_dir, _varrer_out(out_dir),
                               exceto=exceto, limite=limite)


def _eh_ponto_abreviacao(texto: str, pos: int) -> bool:
    if pos <= 0 or pos >= len(texto) or texto[pos] != ".":
        return False
    if texto[pos - 1] == "." or (pos + 1 < len(texto) and texto[pos + 1] == "."):
        return False
    if texto[pos - 1].isdigit() and pos + 1 < len(texto) and texto[pos + 1].isdigit():
        return True
    antes = texto[:pos]
    if _SIGLA_PONTO.search(antes):
        return True
    achado = _PALAVRA_ANTES_PONTO.search(antes)
    return bool(achado and achado.group(1).casefold() in _ABREVIACOES_PONTO)


def _rstrip_pontuacao(texto: str, caracteres: str) -> str:
    limpo = str(texto or "").rstrip()
    while limpo and limpo[-1] in caracteres:
        if limpo[-1] == "." and _eh_ponto_abreviacao(limpo, len(limpo) - 1):
            break
        limpo = limpo[:-1].rstrip()
    return limpo


def _eh_apostrofo_interno(texto: str, pos: int) -> bool:
    return (0 < pos < len(texto) - 1
            and texto[pos - 1].isalnum() and texto[pos + 1].isalnum())


def _remover_aspas_externas_balanceadas(texto: str) -> str:
    atual = texto.strip()
    while len(atual) >= 2:
        inicio, fim = atual[0], atual[-1]
        if (inicio, fim) in (("“", "”"), ("‘", "’")):
            profundidade = 0
            cerca_tudo = True
            for i, ch in enumerate(atual):
                if ch == inicio:
                    profundidade += 1
                elif ch == fim:
                    if fim == "’" and _eh_apostrofo_interno(atual, i):
                        continue
                    profundidade -= 1
                    if profundidade < 0 or (profundidade == 0 and i != len(atual) - 1):
                        cerca_tudo = False
                        break
            if cerca_tudo and profundidade == 0:
                atual = atual[1:-1].strip()
                continue
        elif inicio == '"' and fim == '"' and '"' not in atual[1:-1]:
            atual = atual[1:-1].strip()
            continue
        elif inicio == "'" and fim == "'":
            miolo = atual[1:-1]
            if all(_eh_apostrofo_interno(miolo, i)
                   for i, ch in enumerate(miolo) if ch == "'"):
                atual = miolo.strip()
                continue
        break
    return atual


def _remover_aspas_orfas(texto: str) -> str:
    remover: set[int] = set()
    pilha_curva_dupla: list[int] = []
    pilha_dupla: list[int] = []
    pilha_curva_simples: list[int] = []
    pilha_simples: list[int] = []
    for i, ch in enumerate(texto):
        if ch == "“":
            pilha_curva_dupla.append(i)
        elif ch == "”":
            if pilha_curva_dupla:
                pilha_curva_dupla.pop()
            else:
                remover.add(i)
        elif ch == '"':
            if pilha_dupla:
                pilha_dupla.pop()
            elif i == 0 or texto[i - 1].isspace() or texto[i - 1] in "([{—–-:":
                pilha_dupla.append(i)
            elif (i + 1 == len(texto) or texto[i + 1].isspace()
                  or texto[i + 1] in ".,!?;:…)]}"):
                remover.add(i)
            else:
                pilha_dupla.append(i)
        elif ch == "‘":
            pilha_curva_simples.append(i)
        elif ch == "’":
            if _eh_apostrofo_interno(texto, i):
                continue
            if pilha_curva_simples:
                pilha_curva_simples.pop()
            elif i == 0 or not texto[i - 1].isalnum():
                remover.add(i)
        elif ch == "'":
            if _eh_apostrofo_interno(texto, i):
                continue
            if pilha_simples:
                pilha_simples.pop()
            elif (i > 0 and texto[i - 1].lower() == "s"
                  and (i + 1 == len(texto) or not texto[i + 1].isalnum())):
                continue
            elif i == 0 or texto[i - 1].isspace() or texto[i - 1] in "([{—–-:":
                pilha_simples.append(i)
            elif (i + 1 == len(texto) or texto[i + 1].isspace()
                  or texto[i + 1] in ".,!?;:…)]}"):
                remover.add(i)
            else:
                pilha_simples.append(i)
    remover.update(pilha_curva_dupla)
    remover.update(pilha_dupla)
    remover.update(pilha_curva_simples)
    remover.update(pilha_simples)
    if not remover:
        return texto
    return _normalizar_espacos(
        "".join(ch for i, ch in enumerate(texto) if i not in remover))


def _limpar_aspas(texto: str) -> str:
    atual = _normalizar_espacos(texto)
    for _ in range(3):
        novo = _remover_aspas_externas_balanceadas(_remover_aspas_orfas(atual))
        if novo == atual:
            break
        atual = novo
    return atual


def _limpar_pontuacao_e_aspas(texto: str, pontuacao_final: str) -> str:
    atual = _normalizar_espacos(texto)
    for _ in range(3):
        novo = _limpar_aspas(_rstrip_pontuacao(_limpar_aspas(atual), pontuacao_final))
        if novo == atual:
            break
        atual = novo
    return atual


def _cortar_em_palavra(texto: str, limite: int) -> str:
    texto = _normalizar_espacos(texto)
    if len(texto) <= limite:
        return texto
    corte = _rstrip_pontuacao(texto[:limite].rsplit(" ", 1)[0], " ,;:-—–…")
    return corte or texto[:limite]


def _sentencas_da_fala(fala: str) -> list[str]:
    texto = _normalizar_espacos(fala)
    if not texto:
        return []
    frases: list[str] = []
    inicio = 0
    for match in _FIM_SENTENCA.finditer(texto):
        pont = match.group(1)
        if pont == "." and _eh_ponto_abreviacao(texto, match.start()):
            continue
        resto = texto[match.end():].lstrip()
        if resto:
            if (pont in ("?", "!") and match.group(0)[-1] in "\"”'’"
                    and resto[:1].islower()):
                continue
            if pont in ("...", "…"):
                trecho = texto[inicio:match.start()].strip()
                if (not resto[:1].isupper()
                        or len(_palavras_da_frase(trecho)) < ORACAO_MIN_PALAVRAS):
                    continue
        parte = texto[inicio:match.end()].strip()
        if parte:
            frases.append(parte)
        inicio = match.end()
        while inicio < len(texto) and texto[inicio].isspace():
            inicio += 1
    if inicio < len(texto):
        resto = texto[inicio:].strip()
        if resto:
            frases.append(resto)
    return frases


def _frases_da_fala(fala: str, quantidade: int) -> str:
    if quantidade <= 0:
        return ""
    return " ".join(_sentencas_da_fala(fala)[:quantidade])


def _palavras_da_frase(texto: object) -> list[str]:
    return _PALAVRA_DA_FRASE.findall(str(texto or ""))


def _ultima_palavra(texto: object) -> str:
    palavras = _palavras_da_frase(texto)
    return palavras[-1].replace("’", "'").casefold() if palavras else ""


def termina_em_palavra_funcional(texto: object) -> bool:
    return _ultima_palavra(texto) in PALAVRAS_QUE_NAO_FECHAM


def problema_capa_frase_inteira(texto: object) -> str | None:
    """Gate unico da capa: None se fecha bem; motivo caso contrario."""
    limpo = _normalizar_espacos(str(texto or ""))
    if not limpo:
        return "texto da capa ausente"
    ultima = _ultima_palavra(limpo)
    if not ultima:
        return f"capa sem palavras: {limpo!r}"
    if ultima in PALAVRAS_QUE_NAO_FECHAM:
        return f"capa termina em palavra funcional ({ultima!r}): {limpo!r}"
    return None


def _tem_emoji(texto: str) -> bool:
    return any(
        unicodedata.category(ch) == "So" or ord(ch) in (0x200D, 0xFE0F, 0x20E3)
        for ch in texto
    )


@functools.lru_cache(maxsize=512)
def _cabe_na_capa(texto: str) -> bool:
    """True se respeita CAPA_MAX_CARACTERES e cabe em capa.layout_titulo."""
    if not texto or len(texto) > CAPA_MAX_CARACTERES:
        return False
    from . import capa
    try:
        capa.layout_titulo(texto)
    except ValueError:
        return False
    return True


def _remover_funcionais_do_fim(
    texto: str,
    pontuacao_final: str = ",;:…-—– ",
    *,
    palavras: frozenset[str] = PALAVRAS_DE_PODA,
) -> str:
    tokens = _normalizar_espacos(texto).split()
    while tokens:
        palavra = _ultima_palavra(tokens[-1])
        if not palavra or palavra in palavras:
            tokens.pop()
            continue
        break
    return _rstrip_pontuacao(" ".join(tokens), pontuacao_final)


def _tem_marcador_social(texto: str) -> bool:
    return "#" in texto or "@" in texto or _tem_emoji(texto)


def _contem_nome_inventado(texto: str, nomes_inventados: Iterable[str] = ()) -> bool:
    for nome in nomes_inventados or ():
        alvo = _normalizar_espacos(str(nome or "")).strip(" .,;:!?\"'()[]")
        if alvo and _nome_no_texto(alvo, texto):
            return True
    return False


def _capa_valida(capa: object, nomes_inventados: Iterable[str] = ()) -> str | None:
    if not isinstance(capa, str):
        return None
    limpo = _limpar_pontuacao_e_aspas(capa, _PONTUACAO_STRIP_FINAL)
    if not limpo or len(limpo) > CAPA_MAX_CARACTERES:
        return None
    if _tem_marcador_social(limpo):
        return None
    palavras = _palavras_da_frase(limpo)
    if not (CAPA_MIN_PALAVRAS <= len(palavras) <= CAPA_MAX_PALAVRAS):
        return None
    if problema_capa_frase_inteira(limpo) is not None:
        return None
    if not _cabe_na_capa(limpo):
        return None
    if _contem_nome_inventado(limpo, nomes_inventados):
        return None
    return limpo


def _titulo_para_capa(titulo: object,
                      nomes_inventados: Iterable[str] = ()) -> str | None:
    if not isinstance(titulo, str):
        return None
    limpo = _limpar_pontuacao_e_aspas(titulo, _PONTUACAO_STRIP_FINAL)
    if not limpo or _tem_marcador_social(limpo):
        return None
    palavras = _palavras_da_frase(limpo)
    if not (CAPA_MIN_PALAVRAS <= len(palavras) <= CAPA_TITULO_MAX_PALAVRAS):
        return None
    if problema_capa_frase_inteira(limpo) is not None:
        return None
    if not _cabe_na_capa(limpo):
        return None
    if _contem_nome_inventado(limpo, nomes_inventados):
        return None
    return limpo


def _primeira_oracao_capa(fala: str) -> str | None:
    texto = _normalizar_espacos(fala)
    for match in _PONTUACAO_CAPA.finditer(texto):
        pont = match.group(1)
        if pont == "." and _eh_ponto_abreviacao(texto, match.start()):
            continue
        resto = texto[match.end():].lstrip()
        prefixo = _limpar_aspas(texto[:match.start()])
        palavras = _palavras_da_frase(prefixo)
        if not palavras:
            continue
        if pont in ("...", "…") and resto:
            if resto[:1].islower() or len(palavras) < ORACAO_MIN_PALAVRAS:
                continue
        if len(palavras) > CAPA_MAX_PALAVRAS:
            break
        limpo = _limpar_pontuacao_e_aspas(prefixo, _PONTUACAO_STRIP_ORACAO)
        palavras_limpas = _palavras_da_frase(limpo)
        if len(limpo) > CAPA_MAX_CARACTERES:
            break
        if (ORACAO_MIN_PALAVRAS <= len(palavras_limpas) <= CAPA_MAX_PALAVRAS
                and problema_capa_frase_inteira(limpo) is None
                and _cabe_na_capa(limpo)):
            return limpo
    return None


def _cortar_para_capa(texto: str) -> str:
    todos = _normalizar_espacos(texto).split()
    if todos and len(todos) <= CAPA_MAX_PALAVRAS:
        inteiro = _limpar_pontuacao_e_aspas(" ".join(todos), _PONTUACAO_STRIP_ORACAO)
        if _cabe_na_capa(inteiro) and problema_capa_frase_inteira(inteiro) is None:
            return inteiro
    tokens = todos[:CAPA_MAX_PALAVRAS]
    for lista_poda in (PALAVRAS_DE_PODA, PALAVRAS_QUE_NAO_FECHAM):
        atual = list(tokens)
        while atual:
            bruto = _limpar_pontuacao_e_aspas(
                " ".join(atual), _PONTUACAO_STRIP_ORACAO)
            cortado = _remover_funcionais_do_fim(
                bruto, _PONTUACAO_STRIP_ORACAO, palavras=lista_poda)
            cortado = _limpar_pontuacao_e_aspas(cortado, _PONTUACAO_STRIP_ORACAO)
            if not cortado:
                break
            if _cabe_na_capa(cortado) and problema_capa_frase_inteira(cortado) is None:
                return cortado
            restantes = cortado.split()
            if len(restantes) < len(atual):
                atual = restantes[:-1]
            else:
                atual.pop()
    return ""


def texto_da_capa(capa_llm: object, fala1: str, titulo: str, *,
                  titulo_llm: object = None,
                  nomes_inventados: Iterable[str] = ()) -> str:
    """Frase da capa em ordem: capa LLM -> titulo LLM -> 1a oracao -> titulo -> corte."""
    from . import capa as capa_mod

    capa = _capa_valida(capa_llm, nomes_inventados)
    if capa:
        return capa
    titulo_do_llm = _titulo_para_capa(titulo_llm, nomes_inventados)
    if titulo_do_llm:
        return titulo_do_llm
    oracao = _primeira_oracao_capa(fala1)
    if oracao:
        return oracao
    titulo_limpo = _titulo_para_capa(titulo, nomes_inventados)
    if titulo_limpo:
        return titulo_limpo
    return _cortar_para_capa(fala1) or _cortar_para_capa(titulo) or capa_mod.SERIE_PADRAO


def _titulo_valido(titulo: object, descricao: object,
                   nomes_inventados: Iterable[str] = ()) -> str | None:
    if not isinstance(titulo, str):
        return None
    limpo = _limpar_aspas(_normalizar_espacos(titulo))
    if not limpo or len(limpo) > TITULO_MAX:
        return None
    if _tem_marcador_social(limpo):
        return None
    if _contem_nome_inventado(limpo, nomes_inventados):
        return None
    if _repete_descricao(limpo, descricao):
        return None
    return limpo


def _termina_em_pontuacao_final(texto: str) -> bool:
    limpo = str(texto or "").rstrip(" \"”'’)]")
    return limpo.endswith((".", "!", "?", "…"))


def _preservar_par_coordenado(tokens: list[str], i: int,
                              frase_tokens: list[str]) -> bool:
    """Nao quebra par coordenado curto ('men and women') ao cortar antes de and/or."""
    restantes = len(tokens) - 1 - i
    if restantes >= 3:
        return True
    if i >= 2 and _ultima_palavra(tokens[i - 2]) in _PREFIXOS_PAR:
        return True
    if restantes <= 0:
        return False
    n = len(tokens)
    if n >= len(frase_tokens):
        return True
    if frase_tokens[n - 1].rstrip(" \"”'’)]").endswith(
            (",", ";", ":", "—", "–", ".", "!", "?", "…")):
        return True
    seguinte = _ultima_palavra(frase_tokens[n])
    if restantes >= 2:
        return seguinte not in _INICIOS_DE_OBJETO
    return (seguinte in _LIMITES_DE_PAR
            or (len(seguinte) > 4 and seguinte.endswith(("ing", "ly", "ed"))))


def _titulo_da_fala(fala: str) -> str:
    frase = _frases_da_fala(fala, 1)
    if len(frase) <= TITULO_MAX:
        limpa = _limpar_aspas(frase) or frase
        if _termina_em_pontuacao_final(limpa):
            return limpa
        if termina_em_palavra_funcional(limpa):
            limpo = _remover_funcionais_do_fim(limpa, _PONTUACAO_STRIP_FINAL)
            if not limpo:
                limpo = _remover_funcionais_do_fim(
                    limpa, _PONTUACAO_STRIP_FINAL, palavras=PALAVRAS_QUE_NAO_FECHAM)
            return _limpar_aspas(limpo) or limpa
        return limpa
    for match in reversed(list(_PONTUACAO_ORACAO.finditer(frase))):
        if match.start() > TITULO_MAX:
            continue
        trecho = _limpar_aspas(frase[:match.start()].strip(" ,;—–:-…"))
        limpo = _limpar_aspas(
            _remover_funcionais_do_fim(trecho, _PONTUACAO_STRIP_FINAL))
        if (len(_palavras_da_frase(limpo)) >= TITULO_ORACAO_MIN_PALAVRAS
                and len(limpo) <= TITULO_MAX):
            return limpo
    corte = _cortar_em_palavra(frase, TITULO_MAX)
    limpo = _remover_funcionais_do_fim(corte, _PONTUACAO_STRIP_FINAL)
    if limpo:
        corte = limpo
    frase_tokens = _normalizar_espacos(frase).split()
    tokens = corte.split()
    for i in range(len(tokens) - 1, TITULO_ORACAO_MIN_PALAVRAS - 1, -1):
        conj = _ultima_palavra(tokens[i])
        if conj not in CONJUNCOES_DE_CORTE:
            continue
        if conj in ("and", "or") and _preservar_par_coordenado(tokens, i, frase_tokens):
            continue
        corte = " ".join(tokens[:i])
        break
    limpo = _remover_funcionais_do_fim(corte, _PONTUACAO_STRIP_FINAL)
    if not limpo:
        limpo = _remover_funcionais_do_fim(
            corte, _PONTUACAO_STRIP_FINAL, palavras=PALAVRAS_QUE_NAO_FECHAM)
    return _limpar_aspas(limpo or corte)


def _grafia_da_entidade(cenas: list[dict], entidade_nome: str) -> str | None:
    """Grafia da entidade como aparece na fala (caixa e acento do criador)."""
    alvo = _palavras_normalizadas(entidade_nome)
    if not alvo:
        return None
    for cena in cenas:
        tokens = re.findall(r"[^\W_]+", str(cena.get("fala") or ""))
        normalizados = [_sem_acento(token) for token in tokens]
        for inicio in range(len(tokens) - len(alvo) + 1):
            if normalizados[inicio:inicio + len(alvo)] == alvo:
                return " ".join(tokens[inicio:inicio + len(alvo)])
    return None


_TITULOS_RESERVA_FIXOS = (
    "A Dark Folklore Tale",
    "Folklore Retelling",
    "Midnight Woodcut",
    "Shadow Chronicle",
)


def _titulo_reserva(cenas: list[dict], descricao_viral: object, *,
                    nomes_inventados: Iterable[str] = (),
                    entidade_nome: str | None = None) -> str:
    """Titulo reserva que nao repete a descricao do viral (o verificador manda).

    Sem descricao do viral, mantem o comportamento historico: 1a frase da fala.
    """
    if not _normalizar_espacos(str(descricao_viral or "")):
        return _titulo_da_fala(str(cenas[0].get("fala") or "") if cenas else "")

    def serve(titulo: str) -> bool:
        return (bool(titulo) and len(titulo) <= TITULO_MAX
                and not _tem_marcador_social(titulo)
                and not _contem_nome_inventado(titulo, nomes_inventados)
                and not _repete_descricao(titulo, descricao_viral)
                and not _repete_descricao(_titulo_post(titulo), descricao_viral))

    for cena in cenas:
        for sentenca in _sentencas_da_fala(str(cena.get("fala") or "")):
            titulo = _titulo_da_fala(sentenca)
            if serve(titulo):
                return titulo
    grafia = _grafia_da_entidade(cenas, str(entidade_nome or ""))
    if grafia:
        titulo = f"The legend of {grafia}"
        if serve(titulo):
            return titulo
    for fixa in _TITULOS_RESERVA_FIXOS:
        if serve(fixa):
            return fixa
    # Ultimo recurso caso todas as frases fixas acima colidam com a descricao
    # (inclusive na juncao com a marca "| Legends in Ink").
    return "Woodcut Chronicle"


def _contem_nome(texto: str, nomes: Iterable[str] = ()) -> bool:
    for nome in nomes or ():
        alvo = _normalizar_espacos(str(nome or "")).strip(" .,;:!?\"'()[]")
        if alvo and re.search(rf"(?<!\w){re.escape(alvo)}(?!\w)", texto, re.I):
            return True
    return False


def _descricao_valida(descricao: object, descricao_viral: object,
                      nomes_inventados: Iterable[str] = ()) -> str | None:
    if not isinstance(descricao, str):
        return None
    limpo = _limpar_aspas(_normalizar_espacos(descricao))
    if (not limpo or len(limpo) > DESCRICAO_MAX
            or _HASHTAG.search(limpo) or _HANDLE.search(limpo)
            or _tem_emoji(limpo)):
        return None
    if _repete_descricao(limpo, descricao_viral):
        return None
    if _contem_nome(limpo, nomes_inventados):
        return None
    return limpo


def _descricao_da_fala(fala: str) -> str:
    return _cortar_em_palavra(_frases_da_fala(fala, 2), DESCRICAO_MAX)


def descricao_propria(cenas: list[dict], descricao_viral: object, *,
                      descricao: object = None, titulo: str = "",
                      entidade_nome: str | None = None,
                      nomes_inventados: Iterable[str] = ()) -> str:
    """Descricao propria do post: LLM validada ou fallback sem repetir o viral."""
    valida = _descricao_valida(descricao, descricao_viral, nomes_inventados)
    if valida:
        return valida
    primeira = str(cenas[0].get("fala") or "") if cenas else ""
    da_fala1 = _descricao_da_fala(primeira)
    if (da_fala1 and not _repete_descricao(da_fala1, descricao_viral)
            and not _contem_nome(da_fala1, nomes_inventados)):
        return da_fala1
    limpas: list[str] = []
    for cena in cenas:
        for sentenca in _sentencas_da_fala(str(cena.get("fala") or "")):
            if (_repete_descricao(sentenca, descricao_viral)
                    or _contem_nome(sentenca, nomes_inventados)):
                continue
            junta = _cortar_em_palavra(" ".join([*limpas, sentenca]), DESCRICAO_MAX)
            if junta and not _repete_descricao(junta, descricao_viral):
                limpas.append(sentenca)
                if len(limpas) >= 2:
                    return junta
    if limpas:
        return _cortar_em_palavra(" ".join(limpas), DESCRICAO_MAX)
    titulo_limpo = _limpar_aspas(_normalizar_espacos(titulo))
    entidade_txt = " ".join(p.capitalize() for p in str(entidade_nome or "").split())
    candidatas: list[str] = []
    if titulo_limpo and not _contem_nome(titulo_limpo, nomes_inventados):
        if entidade_txt:
            candidatas.append(f"{titulo_limpo} — a {entidade_txt} folklore retelling.")
        candidatas.append(f"{titulo_limpo} — a dark folklore retelling.")
        candidatas.append(titulo_limpo)
    if entidade_txt:
        candidatas.append(f"A dark folklore retelling of {entidade_txt}.")
    candidatas.append("A dark folklore retelling from Legends in Ink.")
    for candidata in candidatas:
        cortada = _cortar_em_palavra(candidata, DESCRICAO_MAX)
        if cortada and not _repete_descricao(cortada, descricao_viral):
            return cortada
    return "Folklore retelling."


def _titulo_post(titulo: str) -> str:
    from . import capa
    limpo = _normalizar_espacos(_ID_TEMPORADA.sub(" ", titulo)).strip()
    return f"{limpo} | {capa.SERIE_PADRAO}" if limpo else capa.SERIE_PADRAO


def _hashtag_da_serie() -> str:
    from . import capa
    return "#" + "".join(parte.capitalize() for parte in capa.SERIE_PADRAO.split())


def _hashtag_da_entidade(nome: str) -> str:
    return "#" + "".join(parte.capitalize() for parte in nome.split())


def _hashtags(fala: str) -> list[str]:
    vistas = [_hashtag_da_serie(), *HASHTAGS_CANAL]
    achada = entidade(fala)
    if achada:
        vistas.append(_hashtag_da_entidade(achada))
    return list(dict.fromkeys(vistas))


def _formato_titulo(titulo: str) -> str:
    return "question" if "?" in titulo else "impossible claim"


def _contexto_cultural(cultura: str | None) -> str:
    adjetivo = ADJETIVOS_CULTURA.get(str(cultura or "").casefold())
    return f", {adjetivo} people and setting" if adjetivo else ""


def _texto_de_cartela(texto: object) -> str | None:
    """Texto curto de cartela; None quando imita o card do viral ou e longo demais."""
    limpo = _normalizar_espacos(str(texto or "").replace("[", " ").replace("]", " "))
    baixo = limpo.casefold()
    if TERMOS_MARCA_CARTELA.search(baixo):
        return None
    palavras = [parte for parte in limpo.split() if re.search(r"[0-9A-Za-z]", parte)]
    if not palavras or len(palavras) > MAX_PALAVRAS_CARTELA:
        return None
    return limpo


def _sem_tela(texto: str) -> str:
    """Remove os trechos (entre virgulas) que falam de celular, tela, app ou notificacao.

    O storyboard costuma vir numa frase so: cortar a frase inteira apagaria a tomada.
    """
    trechos = re.split(r"(?<=[.!?,;])\s+", texto)
    limpo = " ".join(trecho for trecho in trechos if not TERMOS_TELA.search(trecho))
    return _normalizar_espacos(limpo).rstrip(",;")


_SUFIXO_SEM_VIRGULA = SUFIXO_IMAGEM.lstrip(", ")
_PADRAO_SUFIXO = re.compile(
    r"(?:,\s*)?" + re.escape(_SUFIXO_SEM_VIRGULA) + r"\.?",
    re.I,
)
_PADROES_CULTURA = tuple(
    re.compile(rf"(?:,\s*)?\b{re.escape(adjetivo)}\s+people\s+and\s+setting\b\.?", re.I)
    for adjetivo in ADJETIVOS_CULTURA.values() if adjetivo
)
_VARIACOES_ENQUADRAMENTO = (
    "wide angle view",
    "low angle view",
    "close perspective",
    "high angle view",
    "side profile view",
    "over-the-shoulder view",
)
_FALLBACK_CENA = "a shadowy figure in a misty night setting"
_INICIOS_NAO_DESCRITIVOS = frozenset((
    "i", "you", "your", "we", "our", "he", "she", "they", "it", "his", "her",
    "their", "its", "this", "these", "those", "there",
    "if", "when", "whenever", "never", "dont", "don", "do", "did", "does",
    "imagine", "especially", "even", "still", "just", "only", "not",
    "on", "in", "at", "from", "by", "under", "over", "near", "inside",
    "outside", "behind", "beside", "between", "through", "across",
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had",
    "can", "could", "will", "would", "shall", "should", "may", "might", "must",
))


def _remover_sufixo_e_cultura(descricao: str) -> str:
    texto = _normalizar_espacos(descricao)
    texto = _PADRAO_SUFIXO.sub("", texto)
    for padrao in _PADROES_CULTURA:
        texto = padrao.sub("", texto)
    return _normalizar_espacos(texto).strip(" ,;")


def _normalizar_para_comparacao(descricao: str) -> str:
    corpo = _remover_sufixo_e_cultura(descricao)
    return " ".join(re.findall(r"[a-z0-9]+", _sem_acento(corpo)))


def _termos_encontrados(
    texto: str,
    padroes: tuple[tuple[str, re.Pattern[str]], ...],
) -> list[str]:
    achados: list[str] = []
    for nome, padrao in padroes:
        if padrao.search(texto) and not any(nome in existente for existente in achados):
            achados.append(nome)
    return achados


def _palavras_de_conteudo(corpo: str) -> list[str]:
    sem_estilo = corpo
    for padrao in _FRASES_ESTILO:
        sem_estilo = padrao.sub(" ", sem_estilo)
    return [
        palavra
        for palavra in re.findall(r"[a-z0-9]+", _sem_acento(sem_estilo))
        if palavra not in PALAVRAS_FUNCIONAIS and palavra not in PALAVRAS_ESTILO
    ]


class Ameaca(NamedTuple):
    """Entidade/ameaca da imagem 1, derivada do proprio roteiro (sem LLM).

    `termos` sao as frases normalizadas que contam como a ameaca na descricao:
    o nome da entidade/seus tokens, o traco fisico da fala e os sinais de ameaca
    (`TERMOS_AMEACA`) realmente presentes no texto do episodio.
    """

    nome: str | None
    grafia: str
    termos: tuple[str, ...]
    traco: str | None


def _normalizar_termo(texto: object) -> str:
    """Minusculo, sem acento, pontuacao/hifen/apostrofo viram espaco.

    O `s` solto de possessivo ("horse's head", "Tikbalang's") sai para a mesma
    frase casar com a forma sem apostrofo.
    """
    palavras = re.findall(r"[a-z0-9]+", _sem_acento(str(texto or "")))
    limpas = [
        palavra for indice, palavra in enumerate(palavras)
        if not (palavra == "s" and 0 < indice < len(palavras) - 1)
    ]
    return " ".join(limpas)


def _texto_da_ameaca(roteiro: dict) -> str:
    """Texto do episodio que pode nomear a ameaca (sem a descricao da imagem 1)."""
    partes: list[str] = []
    titulo = roteiro.get("titulo")
    if titulo:
        partes.append(str(titulo))
    gancho = roteiro.get("gancho_tela")
    if isinstance(gancho, dict) and gancho.get("texto"):
        partes.append(str(gancho["texto"]))
    metadados = roteiro.get("metadados")
    if isinstance(metadados, dict):
        if metadados.get("descricao"):
            partes.append(str(metadados["descricao"]))
        tags = metadados.get("hashtags")
        if isinstance(tags, list):
            partes.extend(_texto_hashtag(tag) for tag in tags)
    referencia = roteiro.get("referencia")
    if isinstance(referencia, dict) and referencia.get("descricao"):
        partes.append(str(referencia["descricao"]))
    for cena in roteiro.get("cenas") or []:
        if isinstance(cena, dict) and cena.get("fala"):
            partes.append(str(cena["fala"]))
    return "\n".join(partes)


def _termos_de_ameaca_no_texto(texto: str) -> list[str]:
    normalizado = _normalizar_termo(texto)
    achados: list[str] = []
    for rotulo, padrao in TERMOS_AMEACA:
        if padrao.search(normalizado) and rotulo not in achados:
            achados.append(rotulo)
    return achados


def problema_da_ameaca(descricao: str, ameaca: Ameaca) -> str | None:
    """None quando a descricao mostra a entidade/ameaca da imagem 1.

    Aceita o nome/termo da ameaca (do proprio roteiro) ou a criatura descrita
    pelos tracos, quando a descricao acumula pelo menos
    `SINAIS_MINIMOS_NA_DESCRICAO` sinais fisicos de `TERMOS_AMEACA`.
    """
    if not ameaca.termos:
        return None
    normalizada = f" {_normalizar_termo(descricao)} "
    if any(termo and f" {termo} " in normalizada for termo in ameaca.termos):
        return None
    if len(_termos_de_ameaca_no_texto(descricao)) >= SINAIS_MINIMOS_NA_DESCRICAO:
        return None
    rotulo = ameaca.grafia or ameaca.nome or ameaca.termos[0]
    return f"imagem 1 sem a ameaca ({rotulo})"


def problemas_da_descricao(descricao: str, anterior: str | None = None, *,
                           ameaca: Ameaca | None = None) -> list[str]:
    """Travas deterministicas da descricao de imagem (sem LLM).

    Verifica:
    - sem assunto (< 3 palavras de conteudo apos tirar SUFIXO_IMAGEM, cultura e estilo);
    - termos de documentario / fora da historia / fundo vazio;
    - termos de celular / tela (`TERMOS_TELA`);
    - termos que pedem texto/escrita na imagem;
    - descricao repetida (normalizada) em relacao a imagem anterior;
    - imagem 1 sem a entidade/ameaca quando o contexto `ameaca` e passado.
    """
    problemas: list[str] = []
    corpo = _remover_sufixo_e_cultura(str(descricao or "")).rstrip(".")
    conteudo = _palavras_de_conteudo(corpo)
    if len(conteudo) < MIN_PALAVRAS_ASSUNTO:
        problemas.append(f"sem assunto ({len(conteudo)} palavras de conteudo)")
    documentario = _termos_encontrados(corpo, TERMOS_DOCUMENTARIO)
    if documentario:
        problemas.append(f"pede documentario/fora da historia: {', '.join(documentario)}")
    tela = list(dict.fromkeys(m.group(0).casefold() for m in TERMOS_TELA.finditer(corpo)))
    if tela:
        problemas.append(f"pede celular/tela: {', '.join(tela)}")
    escrita = _termos_encontrados(corpo, TERMOS_ESCRITA)
    if escrita:
        problemas.append(f"pede escrita: {', '.join(escrita)}")
    if ameaca is not None:
        faltando = problema_da_ameaca(str(descricao or ""), ameaca)
        if faltando:
            problemas.append(faltando)
    if anterior is not None:
        atual_norm = _normalizar_para_comparacao(str(descricao or ""))
        anterior_norm = _normalizar_para_comparacao(anterior)
        if atual_norm and atual_norm == anterior_norm:
            problemas.append("repetida: descricao igual a imagem anterior")
    return problemas


def _pos_processar_descricao(base: str, cultura: str | None = None) -> str:
    limpa = _remover_sufixo_e_cultura(base).rstrip(" .,;")
    contexto = _contexto_cultural(cultura)
    if limpa:
        return f"{limpa}{contexto}{SUFIXO_IMAGEM}"
    return f"{contexto.lstrip(', ')}{SUFIXO_IMAGEM}" if contexto else SUFIXO_IMAGEM.lstrip(", ")


def _descricao_da_tomada(tomada: dict, cultura: str | None = None) -> str:
    prompt = _normalizar_espacos(str(tomada.get("prompt_imagem") or ""))
    assunto = _normalizar_espacos(str(tomada.get("assunto") or ""))
    if TERMOS_TELA.search(prompt) or TERMOS_TELA.search(assunto):
        prompt = _sem_tela(prompt)
        if not prompt:
            assunto = _sem_tela(assunto)
    base = (prompt or assunto).rstrip(".")
    return _pos_processar_descricao(base, cultura)


def _descricao_frame0(imagem: dict) -> str:
    if imagem.get("tipo") == "cartela":
        return f"on-screen text card: {imagem.get('texto', '')}".strip()
    descricao = str(imagem.get("descricao") or "")
    if descricao.endswith(SUFIXO_IMAGEM):
        return descricao[:-len(SUFIXO_IMAGEM)].rstrip(" ,")
    return descricao


def trechos_das_imagens(roteiro: dict) -> list[dict]:
    """Para cada imagem do roteiro, extrai o trecho proporcional da fala pela ancora."""
    itens: list[dict] = []
    nao_cartela = 0
    global_idx = 0
    for cena_idx, cena in enumerate(roteiro.get("cenas") or []):
        if not isinstance(cena, dict):
            continue
        fala = _normalizar_espacos(str(cena.get("fala") or ""))
        palavras = fala.split()
        total_palavras = len(palavras)
        imagens = cena.get("imagens") or []
        for img_idx, imagem in enumerate(imagens):
            if not isinstance(imagem, dict):
                continue
            global_idx += 1
            ancora_ini = float(imagem.get("ancora") or 0.0)
            ancora_fim = (float(imagens[img_idx + 1].get("ancora") or 1.0)
                          if img_idx + 1 < len(imagens) and isinstance(imagens[img_idx + 1], dict)
                          else 1.0)
            ancora_ini = max(0.0, min(1.0, ancora_ini))
            ancora_fim = max(ancora_ini, min(1.0, ancora_fim))
            if total_palavras == 0:
                trecho = ""
            else:
                i_ini = min(total_palavras - 1, max(0, int(round(ancora_ini * total_palavras))))
                i_fim = min(total_palavras, max(i_ini + 1, int(round(ancora_fim * total_palavras))))
                trecho = " ".join(palavras[i_ini:i_fim])
            eh_cartela = imagem.get("tipo") == "cartela"
            if not eh_cartela:
                nao_cartela += 1
            itens.append({
                "cena_idx": cena_idx,
                "img_idx": img_idx,
                "global_idx": global_idx,
                "n": None if eh_cartela else nao_cartela,
                "cartela": eh_cartela,
                "fala_cena": fala,
                "trecho": trecho,
                "enquadramento": str(imagem.get("enquadramento") or "medium"),
                "descricao_atual": str(imagem.get("descricao") or ""),
            })
    return itens


def _limpar_trecho_para_fallback(trecho: str) -> str:
    limpo = _normalizar_espacos(trecho)
    limpo = TERMOS_TELA.sub(" ", limpo)
    for _, padrao in (*TERMOS_DOCUMENTARIO, *TERMOS_ESCRITA):
        limpo = padrao.sub(" ", limpo)
    limpo = _normalizar_espacos(limpo).strip(" ,.;:!?\"'()[]-")
    if not limpo:
        return ""
    palavras = limpo.split()[:MAX_PALAVRAS_RESUMO_FALLBACK]
    return " ".join(palavras).rstrip(" ,.;:!?\"'()[]-")


def _limpar_traco(texto: str) -> str:
    """Traco curto e ilustravel da fala; vazio quando e comando/pronome/setting."""
    if len(_normalizar_espacos(str(texto or "")).split()) > MAX_PALAVRAS_RESUMO_FALLBACK:
        return ""
    limpo = _limpar_trecho_para_fallback(texto)
    if not limpo:
        return ""
    limpo = re.sub(
        r"^(?:and|but|so|because|then|when|while|as|if|that)\s+", "", limpo, flags=re.I)
    limpo = _normalizar_espacos(limpo).strip(" ,.;:!?\"'()[]-")
    if not limpo or termina_em_palavra_funcional(limpo):
        return ""
    if len(_palavras_de_conteudo(limpo)) < 1:
        return ""
    if limpo.split()[0].casefold() in _INICIOS_NAO_DESCRITIVOS:
        return ""
    return limpo


def _clausulas_do_traco(texto: str) -> list[str]:
    partes = re.split(
        r"[,;:—–…]|\.\.\.|\b(?:before|after|until|while|when|by|to)\b",
        _normalizar_espacos(texto),
        flags=re.I,
    )
    candidatos: list[str] = []
    for parte in [texto, *partes]:
        limpo = _limpar_traco(parte)
        if limpo and limpo not in candidatos:
            candidatos.append(limpo)
    return candidatos


def _posicao_do_nome(texto: str, nome: str) -> tuple[int, int] | None:
    alvo = _palavras_normalizadas(nome)
    if not alvo:
        return None
    tokens = re.findall(r"[^\W_]+", texto)
    normalizados = [_sem_acento(token) for token in tokens]
    for inicio in range(len(tokens) - len(alvo) + 1):
        if normalizados[inicio:inicio + len(alvo)] == alvo:
            return inicio, inicio + len(alvo)
    return None


def _traco_da_ameaca(roteiro: dict, nome: str | None) -> str | None:
    """Traco fisico da entidade na fala (ou na descricao propria/referencia)."""
    if not nome:
        return None
    textos: list[str] = [
        _HASHTAG.sub(" ", str(cena.get("fala") or ""))
        for cena in roteiro.get("cenas") or []
        if isinstance(cena, dict) and cena.get("fala")
    ]
    metadados = roteiro.get("metadados")
    if isinstance(metadados, dict) and metadados.get("descricao"):
        textos.append(_HASHTAG.sub(" ", str(metadados["descricao"])))
    referencia = roteiro.get("referencia")
    if isinstance(referencia, dict) and referencia.get("descricao"):
        textos.append(_HASHTAG.sub(" ", str(referencia["descricao"])))
    melhor: tuple[int, str] | None = None
    for texto in textos:
        sentencas = _sentencas_da_fala(texto) or [texto]
        for indice, sentenca in enumerate(sentencas):
            posicao = _posicao_do_nome(sentenca, nome)
            if posicao is None:
                continue
            tokens = re.findall(r"[^\W_]+", sentenca)
            depois = " ".join(tokens[posicao[1]:])
            for candidato in _clausulas_do_traco(depois):
                forte = candidato.split()[0].casefold() in _INICIOS_DE_OBJETO
                ameaca = bool(_termos_de_ameaca_no_texto(candidato))
                nota = 5 if ameaca else 4 if forte else 2
                if melhor is None or nota > melhor[0]:
                    melhor = (nota, candidato)
            acumulado: list[str] = []
            for anterior in reversed(sentencas[:indice]):
                limpo = _limpar_traco(anterior)
                if not limpo:
                    for candidato in _clausulas_do_traco(anterior):
                        if _termos_de_ameaca_no_texto(candidato):
                            if melhor is None or 5 > melhor[0]:
                                melhor = (5, candidato)
                    break
                tentativa = [limpo, *acumulado]
                if len(" ".join(tentativa).split()) > MAX_PALAVRAS_RESUMO_FALLBACK:
                    break
                acumulado = tentativa
            if acumulado:
                inteiro = ", ".join(acumulado)
                if len(inteiro.split()) <= MAX_PALAVRAS_RESUMO_FALLBACK:
                    limpo = _limpar_traco(inteiro)
                    if limpo:
                        nota = 5 if _termos_de_ameaca_no_texto(limpo) else 4
                        if melhor is None or nota > melhor[0]:
                            melhor = (nota, limpo)
                for candidato in _clausulas_do_traco(inteiro):
                    forte = candidato.split()[0].casefold() in _INICIOS_DE_OBJETO
                    ameaca = bool(_termos_de_ameaca_no_texto(candidato))
                    nota = 5 if ameaca else 4 if forte else 1
                    if melhor is None or nota > melhor[0]:
                        melhor = (nota, candidato)
    return melhor[1] if melhor else None


def _grafia_no_texto(texto: str, nome: str) -> str | None:
    alvo = _palavras_normalizadas(nome)
    if not alvo:
        return None
    for parte in str(texto or "").splitlines():
        tokens = re.findall(r"[^\W_]+", parte)
        normalizados = [_sem_acento(token) for token in tokens]
        for inicio in range(len(tokens) - len(alvo) + 1):
            if normalizados[inicio:inicio + len(alvo)] == alvo:
                return " ".join(tokens[inicio:inicio + len(alvo)])
    return None


def _termos_da_ameaca(texto: str, nome: str | None,
                      traco: str | None) -> tuple[str, ...]:
    termos: list[str] = []

    def adicionar(valor: object) -> None:
        termo = _normalizar_termo(valor)
        if termo and termo not in termos:
            termos.append(termo)

    if nome:
        adicionar(nome)
        for token in _palavras_normalizadas(nome):
            if len(token) >= 4:
                adicionar(token)
    if traco:
        adicionar(traco)
    for termo in _termos_de_ameaca_no_texto(texto):
        adicionar(termo)
    return tuple(termos)


def ameaca_da_primeira_imagem(roteiro: dict) -> Ameaca:
    """Entidade/ameaca da imagem 1 derivada do proprio roteiro, sem chamada LLM."""
    texto = _texto_da_ameaca(roteiro)
    nome = entidade(texto)
    grafia = _grafia_no_texto(texto, nome) if nome else ""
    if grafia and grafia.isupper() and len(grafia) > 1:
        grafia = grafia.title()
    traco = _traco_da_ameaca(roteiro, nome) if nome else None
    termos_texto = _termos_de_ameaca_no_texto(texto)
    if not traco:
        multi = [termo for termo in termos_texto if len(termo.split()) >= 2]
        traco = max(multi, key=lambda termo: len(termo.split())) if multi else None
    return Ameaca(nome=nome, grafia=grafia or "",
                  termos=_termos_da_ameaca(texto, nome, traco), traco=traco)


def _minuscula_inicial(texto: str) -> str:
    """Minuscula a primeira letra, preservando siglas ("TV", "II")."""
    primeira = re.match(r"[^\W\d_]+", texto)
    if (texto[:1].isupper() and primeira
            and not (len(primeira.group()) > 1 and primeira.group().isupper())):
        return texto[:1].lower() + texto[1:]
    return texto


_PALAVRA_DO_TRACO = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")


def _fim_do_sinal_fisico(clausula: str) -> int | None:
    """Fim (em palavras) do sinal fisico de `TERMOS_AMEACA` mais a direita.

    Compara palavra a palavra em minusculo e sem acento (o possessivo `'s` cai:
    "horse's head" casa com o rotulo `horse head`), sem perder a grafia do texto.
    """
    palavras = _PALAVRA_DO_TRACO.findall(clausula)
    normalizadas = [re.sub(r"['’]s$", "", _sem_acento(p).casefold()) for p in palavras]
    fim: int | None = None
    for rotulo, _ in TERMOS_AMEACA:
        if rotulo not in SINAIS_FISICOS:
            continue
        alvo = rotulo.split()
        for inicio in range(len(normalizadas) - len(alvo) + 1):
            if normalizadas[inicio:inicio + len(alvo)] == alvo:
                candidato = inicio + len(alvo)
                if fim is None or candidato > fim:
                    fim = candidato
    return fim


def _traco_fisico(traco: str | None) -> str | None:
    """Parte visivel do traco da fala ("a horse's head"), sem o comportamento.

    A fala costuma dar papel e aparencia juntos ("a veiled figure lures solitary
    men into the dark"); a imagem 1 so aproveita ate o fim do sinal fisico de
    cada clausula. Sem sinal fisico ("asks for a ride"), devolve None.
    """
    if not traco:
        return None
    partes: list[str] = []
    for clausula in re.split(r"[,;:]", _normalizar_espacos(str(traco))):
        fim = _fim_do_sinal_fisico(clausula)
        if not fim:
            continue
        palavras = _PALAVRA_DO_TRACO.findall(clausula)[:fim]
        trecho = " ".join(palavras[:MAX_PALAVRAS_RESUMO_FALLBACK]).strip()
        if trecho and _palavras_de_conteudo(trecho) and trecho not in partes:
            partes.append(trecho)
    if not partes:
        return None
    return ", ".join(_minuscula_inicial(parte) for parte in partes)


def _quem_da_ameaca(ameaca: Ameaca) -> str:
    nome = ameaca.grafia or ameaca.nome
    if nome:
        return nome
    termo = ameaca.termos[0] if ameaca.termos else ""
    return termo[:1].upper() + termo[1:] if termo else ""


def _corpo_da_ameaca(ameaca: Ameaca) -> str:
    nome = _quem_da_ameaca(ameaca)
    traco = _minuscula_inicial(_traco_fisico(ameaca.traco) or _FALLBACK_CENA)
    return f"{nome}, {traco}" if nome else traco


def _descricao_com_ameaca(ameaca: Ameaca, cultura: str | None = None) -> str:
    return _pos_processar_descricao(_corpo_da_ameaca(ameaca), cultura)


def _frase_descreve_cenario(frase: str) -> bool:
    """Frase da descricao original que descreve uma cena (nao fala/comando)."""
    palavras = frase.split()
    if not palavras:
        return False
    inicio = palavras[0].strip("\"'([").casefold().replace("'", "").replace("’", "")
    if inicio in _INICIOS_NAO_DESCRITIVOS:
        return False
    return len(_palavras_de_conteudo(frase)) >= MIN_PALAVRAS_ASSUNTO


def _cenario_aproveitavel(original: str | None) -> str | None:
    """Descricao original como cenario do composto, sem sufixo/cultura/tela/texto."""
    corpo = _remover_sufixo_e_cultura(str(original or ""))
    if not corpo:
        return None
    corpo = TERMOS_TELA.sub(" ", corpo)
    for _, padrao in (*TERMOS_DOCUMENTARIO, *TERMOS_ESCRITA):
        corpo = padrao.sub(" ", corpo)
    frases = [frase for frase in _sentencas_da_fala(_normalizar_espacos(corpo))
              if _frase_descreve_cenario(frase)]
    if not frases:
        return None
    cenario = _minuscula_inicial(_normalizar_espacos(" ".join(frases))).strip(" ,;:.")
    if len(_palavras_de_conteudo(cenario)) < MIN_PALAVRAS_ASSUNTO:
        return None
    return cenario


def _frente_da_ameaca(ameaca: Ameaca) -> str:
    quem = _quem_da_ameaca(ameaca)
    if not quem:
        return ""
    traco = _traco_fisico(ameaca.traco)
    sujeito = f"{quem} ({traco})" if traco else quem
    return (f"The {sujeito} looms in the foreground, menacing and clearly visible; "
            "behind it: ")


def _descricao_composta(ameaca: Ameaca, original: str | None,
                        cultura: str | None = None,
                        anterior: str | None = None) -> str | None:
    """Ameaca em primeiro plano com a descricao original de cenario atras.

    None quando a original nao tem cenario aproveitavel, quando o composto
    reprova em `problemas_da_descricao` ou nao cabe em `LIMITE_DESCRICAO`
    (nesse caso o cenario e truncado palavra a palavra, nunca a ameaca).
    """
    cenario = _cenario_aproveitavel(original)
    frente = _frente_da_ameaca(ameaca)
    if not cenario or not frente:
        return None
    teto = LIMITE_DESCRICAO - len(_pos_processar_descricao(frente, cultura))
    cenario = _cortar_em_palavra(cenario, max(teto, 0))
    while cenario:
        composta = _pos_processar_descricao(f"{frente}{cenario}", cultura)
        if len(composta) <= LIMITE_DESCRICAO:
            if problemas_da_descricao(composta, anterior=anterior, ameaca=ameaca):
                return None
            return composta
        cenario = _cortar_em_palavra(cenario, len(cenario) - 1)
    return None


def _descricao_segura(trecho: str, cultura: str | None = None,
                      enquadramento: str = "medium",
                      anterior: str | None = None,
                      ameaca: Ameaca | None = None,
                      original: str | None = None) -> str:
    """Fallback seguro quando LLM e original falham.

    Na imagem 1, a ameaca/entidade manda no fallback: o composto poe a ameaca em
    primeiro plano e a descricao original (`original`) de cenario atras; sem
    cenario aproveitavel, a descricao nasce da entidade + traco da fala antes de
    qualquer resumo do trecho.
    """
    variacoes = ((f"{enquadramento} view",) if enquadramento else ()) + _VARIACOES_ENQUADRAMENTO
    if ameaca is not None and ameaca.termos:
        composta = _descricao_composta(ameaca, original, cultura, anterior)
        if composta:
            return composta
        candidata = _descricao_com_ameaca(ameaca, cultura)
        if not problemas_da_descricao(candidata, anterior=anterior, ameaca=ameaca):
            return candidata
        for variacao in variacoes:
            alt = _pos_processar_descricao(
                f"{_corpo_da_ameaca(ameaca)}, {variacao}, dramatic scene", cultura)
            if not problemas_da_descricao(alt, anterior=anterior, ameaca=ameaca):
                return alt
        return candidata
    resumo = _limpar_trecho_para_fallback(trecho)
    if (resumo
            and len(_palavras_de_conteudo(resumo)) >= MIN_PALAVRAS_ASSUNTO
            and not problemas_da_descricao(_pos_processar_descricao(resumo, cultura))):
        nucleo = resumo
    else:
        nucleo = _FALLBACK_CENA
    candidata = _pos_processar_descricao(f"{nucleo}, dramatic scene", cultura)
    if not problemas_da_descricao(candidata, anterior=anterior):
        return candidata
    for variacao in variacoes:
        alt = _pos_processar_descricao(f"{nucleo}, {variacao}, dramatic scene", cultura)
        if not problemas_da_descricao(alt, anterior=anterior):
            return alt
    return candidata


def _pasta_referencia_do_roteiro(roteiro: dict,
                                 referencia: dict | None = None) -> str | None:
    if isinstance(referencia, dict) and referencia.get("pasta"):
        return str(referencia["pasta"])
    ref_roteiro = roteiro.get("referencia")
    if not isinstance(ref_roteiro, dict):
        return None
    bruto = ref_roteiro.get("id")
    if not isinstance(bruto, str):
        return None
    identificador = bruto.strip()
    if (not identificador or identificador == "." or ".." in identificador
            or os.path.isabs(identificador)
            or "/" in identificador or "\\" in identificador
            or "\x00" in identificador
            or os.sep in identificador
            or (os.altsep and os.altsep in identificador)):
        return None
    base = os.path.realpath(referencias.pasta_referencias())
    candidata = os.path.join(base, identificador)
    if os.path.islink(candidata):
        return None
    resolvida = os.path.realpath(candidata)
    if os.path.dirname(resolvida) != base:
        return None
    return resolvida if os.path.isdir(resolvida) else None


def _sha256_entrada_imagens(roteiro: dict) -> str:
    cenas_entrada = []
    for cena in roteiro.get("cenas") or []:
        if not isinstance(cena, dict):
            continue
        imagens_entrada = [
            {
                "tipo": img.get("tipo"),
                "ancora": img.get("ancora"),
                "enquadramento": img.get("enquadramento"),
                "descricao": str(img.get("descricao") or ""),
            }
            for img in cena.get("imagens") or []
            if isinstance(img, dict)
        ]
        cenas_entrada.append({
            "fala": str(cena.get("fala") or ""),
            "imagens": imagens_entrada,
        })
    carga = {
        "cultura": roteiro.get("cultura"),
        "trocas_de_nome": list(roteiro.get("trocas_de_nome") or []),
        "cenas": cenas_entrada,
    }
    return hashlib.sha256(json.dumps(
        carga, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode("utf-8")).hexdigest()


def _ameaca_para_prompt(ameaca: Ameaca) -> str:
    nome = ameaca.grafia or ameaca.nome
    traco = _traco_fisico(ameaca.traco)
    if nome:
        if traco:
            return (f"{nome} - the narration gives this physical trait: "
                    f"{traco}.")
        return f"{nome}."
    if ameaca.termos:
        return ("the threat the narration warns about: "
                + ", ".join(ameaca.termos[:3]) + ".")
    return "the creature or presence the narration warns about."


def _formatar_prompt_imagens(roteiro: dict, alvos: list[dict]) -> str:
    cultura = str(roteiro.get("cultura") or "generica")
    trocas = [
        f"{t.get('de')} -> {t.get('para')}"
        for t in (roteiro.get("trocas_de_nome") or [])
        if isinstance(t, dict) and t.get("de") and t.get("para")
    ]
    trocas_txt = ", ".join(trocas) if trocas else "none"
    ameaca = _ameaca_para_prompt(ameaca_da_primeira_imagem(roteiro))
    linhas: list[str] = []
    for item in alvos:
        ref_storyboard = _remover_sufixo_e_cultura(item["descricao_atual"])
        bloco = [
            f"{item['n']}. [scene {item['cena_idx'] + 1} | framing: {item['enquadramento']}]",
            f"   Spoken segment: {item['trecho'] or item['fala_cena']}",
        ]
        if item["fala_cena"] and item["trecho"] != item["fala_cena"]:
            bloco.append(f"   Full scene speech: {item['fala_cena']}")
        bloco.append(f"   Storyboard reference: {ref_storyboard}")
        linhas.append("\n".join(bloco))
    return PROMPT_REESCREVER_IMAGENS.format(
        cultura=cultura,
        trocas=trocas_txt,
        ameaca=ameaca,
        itens="\n".join(linhas),
    )


def _mapa_imagens_por_n(lista: list) -> dict[int, str]:
    por_n: dict[int, str] = {}
    for item in lista:
        if not isinstance(item, dict):
            continue
        bruto_n = item.get("n")
        if isinstance(bruto_n, bool):
            continue
        if isinstance(bruto_n, int):
            n = bruto_n
        elif isinstance(bruto_n, float):
            if not math.isfinite(bruto_n) or not bruto_n.is_integer():
                continue
            try:
                n = int(bruto_n)
            except (OverflowError, ValueError):
                continue
        elif isinstance(bruto_n, str):
            try:
                n = int(bruto_n.strip())
            except (OverflowError, ValueError):
                continue
        else:
            continue
        bruto_desc = item.get("descricao")
        if not isinstance(bruto_desc, str):
            continue
        desc = _normalizar_espacos(bruto_desc)
        if desc and n not in por_n:
            por_n[n] = desc
    return por_n


def _atualizar_frame0(roteiro: dict) -> None:
    if isinstance(roteiro.get("gancho_tela"), dict):
        cenas = roteiro.get("cenas") or []
        if cenas and isinstance(cenas[0], dict) and cenas[0].get("imagens"):
            roteiro["gancho_tela"]["imagem_frame0"] = _descricao_frame0(
                cenas[0]["imagens"][0])


def _aplicar_descricoes(roteiro: dict, alvos: list[dict],
                        por_n: dict[int, str]) -> tuple[dict, list[dict], int]:
    cultura_bruta = roteiro.get("cultura")
    cultura = str(cultura_bruta) if cultura_bruta else None
    ameaca = ameaca_da_primeira_imagem(roteiro)
    anterior: str | None = None
    gravadas: list[dict] = []
    usadas_do_llm = 0
    for item in alvos:
        img = roteiro["cenas"][item["cena_idx"]]["imagens"][item["img_idx"]]
        original = str(img.get("descricao") or "")
        bruta = _normalizar_espacos(por_n.get(item["n"], ""))
        contexto = ameaca if item["n"] == 1 else None
        escolhida: str | None = None
        if _remover_sufixo_e_cultura(bruta):
            candidata = _pos_processar_descricao(bruta, cultura)
            if not problemas_da_descricao(candidata, anterior=anterior, ameaca=contexto):
                escolhida = candidata
                usadas_do_llm += 1
        if escolhida is None and not problemas_da_descricao(
                original, anterior=anterior, ameaca=contexto):
            escolhida = original
        if escolhida is None:
            escolhida = _descricao_segura(
                item["trecho"],
                cultura=cultura,
                enquadramento=item["enquadramento"],
                anterior=anterior,
                ameaca=contexto,
                original=original,
            )
        img["descricao"] = escolhida
        anterior = escolhida
        gravadas.append({"n": item["n"], "descricao": escolhida})
    _atualizar_frame0(roteiro)
    return roteiro, gravadas, usadas_do_llm


def _ler_cache_imagens(pasta_ref: str | None, entrada_sha: str,
                       alvos: list[dict],
                       ameaca: Ameaca | None = None) -> dict[int, str] | None:
    if not pasta_ref:
        return None
    caminho = os.path.join(pasta_ref, IMAGENS_JSON)
    if not os.path.isfile(caminho):
        return None
    try:
        dados = _ler_json(caminho)
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict) or dados.get("sha256") != entrada_sha:
        return None
    lista = dados.get("imagens")
    if not isinstance(lista, list):
        return None
    por_n = _mapa_imagens_por_n(lista)
    esperados = {item["n"] for item in alvos}
    if not esperados.issubset(por_n):
        return None
    anterior: str | None = None
    for item in alvos:
        desc = por_n[item["n"]]
        contexto = ameaca if item["n"] == 1 else None
        if problemas_da_descricao(desc, anterior=anterior, ameaca=contexto):
            return None
        anterior = desc
    return por_n


def reescrever_imagens(roteiro: dict, dry_run: bool = False,
                       referencia: dict | None = None,
                       usar_cache: bool = True) -> dict:
    """Reescreve as descricoes nao-cartela a partir da fala em uma chamada LLM.

    Devolve um roteiro novo sem mutar o recebido. Valida cada imagem pelas
    travas deterministicas; fallback na original (se valida) ou descricao segura
    derivada da fala. A imagem 1 (fundo da capa do frame 0) precisa mostrar a
    entidade/ameaca do episodio: o prompt pede isso e a trava usa o fallback
    deterministico da entidade + traco da fala. Usa cache `imagens.json` na
    pasta da referencia indexado pelo sha256 da entrada (so grava quando ao
    menos uma descricao do LLM e aproveitada; desligavel com `usar_cache=False`).
    """
    novo = copy.deepcopy(roteiro)
    novo["politica_imagens"] = POLITICA_IMAGENS
    if dry_run:
        return novo
    alvos = [item for item in trechos_das_imagens(novo) if not item["cartela"]]
    if not alvos:
        return novo
    ameaca = ameaca_da_primeira_imagem(novo)
    pasta_ref = _pasta_referencia_do_roteiro(novo, referencia) if usar_cache else None
    entrada_sha = _sha256_entrada_imagens(novo) if usar_cache else ""
    cache = (_ler_cache_imagens(pasta_ref, entrada_sha, alvos, ameaca)
             if usar_cache else None)
    if cache is not None:
        for item in alvos:
            novo["cenas"][item["cena_idx"]]["imagens"][item["img_idx"]]["descricao"] = cache[item["n"]]
        _atualizar_frame0(novo)
        return novo
    prompt = _formatar_prompt_imagens(novo, alvos)
    resposta = llm.completar([{"role": "user", "content": prompt}])
    por_n: dict[int, str] = {}
    aviso_emitido = False
    try:
        dados = _json_da_resposta(resposta)
        lista = dados.get("imagens")
        if not isinstance(lista, list):
            raise ValueError("campo imagens ausente ou invalido")
    except (ValueError, TypeError) as erro:
        _aviso(f"reescrita de imagens ignorada: {erro}")
        aviso_emitido = True
    else:
        por_n = _mapa_imagens_por_n(lista)
    novo, gravadas, usadas_do_llm = _aplicar_descricoes(novo, alvos, por_n)
    if usadas_do_llm == 0:
        if not aviso_emitido:
            _aviso("reescrita de imagens sem descricoes aproveitaveis do LLM; "
                   "usando fallback sem gravar cache")
        return novo
    if usar_cache and pasta_ref and os.path.isdir(pasta_ref):
        artifacts.atomic_json(
            os.path.join(pasta_ref, IMAGENS_JSON),
            {"sha256": entrada_sha, "imagens": gravadas},
        )
    return novo


def _grupos_de_frases(frases: list[dict], minimo_s: float = MIN_CENA_S,
                      maximo_s: float = MAX_CENA_S) -> list[list[dict]]:
    """Cada cena e uma chamada de voz: fecha no fim de frase para nao pausar no meio dela."""
    grupos: list[list[dict]] = []
    atual: list[dict] = []
    duracao = 0.0
    for frase in frases:
        atual.append(frase)
        duracao += frase["fim_s"] - frase["inicio_s"]
        fim_de_frase = str(frase["texto"]).rstrip().endswith(FIM_DE_FRASE)
        if (duracao >= minimo_s and fim_de_frase) or duracao >= maximo_s:
            grupos.append(atual)
            atual = []
            duracao = 0.0
    if atual:
        if grupos:
            grupos[-1].extend(atual)
        else:
            grupos.append(atual)
    return grupos


def _tomadas_da_cena(tomadas: list[dict], inicio: float, fim: float) -> list[dict]:
    selecionadas = [tomada for tomada in tomadas
                    if tomada["inicio_s"] < fim and tomada["fim_s"] > inicio]
    if selecionadas:
        return selecionadas

    def distancia(tomada: dict) -> float:
        return min(abs(tomada["fim_s"] - inicio), abs(tomada["inicio_s"] - fim))

    return [min(tomadas, key=distancia)] if tomadas else []


def _imagens_da_cena(tomadas: list[dict], inicio: float, fim: float,
                     cultura: str | None = None,
                     trocas: list[dict] | None = None) -> list[dict]:
    duracao = fim - inicio
    if duracao <= 0:
        return []
    imagens: list[dict] = []
    for indice, tomada in enumerate(_tomadas_da_cena(tomadas, inicio, fim)):
        ancora = 0.0 if indice == 0 else (tomada["inicio_s"] - inicio) / duracao
        if indice > 0 and ancora >= ANCORA_MAX:
            continue
        if imagens and ancora <= imagens[-1]["ancora"]:
            continue
        texto = _texto_de_cartela(aplicar_trocas(str(tomada.get("texto_tela") or ""),
                                                 list(trocas or []))) \
            if tomada["tipo"].startswith("cartela") else None
        if texto is not None:
            imagem = {"tipo": "cartela", "texto": texto, "ancora": ancora,
                      "descricao": _descricao_da_tomada(tomada),
                      "personagens": "", "enquadramento": tomada["enquadramento"]}
        else:
            imagem = {"ancora": ancora,
                      "descricao": _descricao_da_tomada(tomada, cultura),
                      "negativo": NEGATIVO_IMAGEM,
                      "personagens": "", "enquadramento": tomada["enquadramento"]}
        imagens.append(imagem)
    return imagens


def _cena_virada(grupos: list[list[dict]]) -> int | None:
    if len(grupos) < 2:
        return None
    total = sum(frase["fim_s"] - frase["inicio_s"]
                for grupo in grupos for frase in grupo)
    alvo = total * 0.7
    acumulado = 0.0
    escolhida = len(grupos)
    for indice, grupo in enumerate(grupos, 1):
        acumulado += sum(frase["fim_s"] - frase["inicio_s"] for frase in grupo)
        if acumulado >= alvo:
            escolhida = indice
            break
    return max(2, min(escolhida, len(grupos)))


def montar_roteiro(ref: dict, trocas: list[dict],
                   cultura: str | None = None, titulo: str | None = None,
                   capa: str | None = None,
                   descricao: str | None = None) -> dict:
    """Roteiro modelado puro a partir da referencia e das trocas de nome.

    O titulo, a descricao e as hashtags do post sao nossos; a descricao e as
    hashtags do criador nunca vao para o episodio.
    """
    frases = frases_da_historia(ref)
    storyboard = storyboard_da_referencia(ref)
    if storyboard["narrador_em_camera"]:
        raise ValueError("referencia com narrador em camera nao vira roteiro modelado")
    tomadas = sorted(storyboard["tomadas"], key=lambda tomada: tomada["inicio_s"])
    grupos = _grupos_de_frases(frases)
    trocas = trocas_efetivas(trocas, " ".join(frase["texto"] for frase in frases))
    falas_grupos = _aplicar_trocas_grupos(
        [" ".join(frase["texto"] for frase in grupo) for grupo in grupos],
        trocas,
    )
    cenas: list[dict] = []
    for indice, (grupo, fala) in enumerate(zip(grupos, falas_grupos, strict=True)):
        inicio = grupo[0]["inicio_s"]
        fim = max(frase["fim_s"] for frase in grupo)
        cenas.append({
            "fala": fala,
            "estilo_voz": (ESTILO_VOZ_FINAL if indice == len(grupos) - 1 else ESTILO_VOZ),
            "imagens": _imagens_da_cena(tomadas, inicio, fim, cultura, trocas),
        })
    if not cenas:
        raise ValueError("referencia sem cenas")
    descricao_viral = str(ref.get("descricao") or "")
    nomes_trocados = [troca["de"] for troca in trocas]
    fala_total = " ".join(cena["fala"] for cena in cenas)
    evidencia = evidencia_da_referencia(ref)
    entidade_nome = entidade(f"{fala_total}\n{evidencia}")
    titulo_llm = _titulo_valido(titulo, descricao_viral, nomes_trocados)
    titulo_proprio = titulo_llm or _titulo_reserva(
        cenas, descricao_viral,
        nomes_inventados=nomes_trocados, entidade_nome=entidade_nome)
    # A capa e a fala do frame 0, nao o post: segue na 1a frase mesmo quando
    # o titulo reserva troca de frase para nao repetir a descricao do viral.
    texto_capa = texto_da_capa(
        capa, cenas[0]["fala"], titulo_llm or _titulo_da_fala(cenas[0]["fala"]),
        titulo_llm=titulo_llm, nomes_inventados=nomes_trocados,
    )
    descricao_post = descricao_propria(
        cenas, descricao_viral,
        descricao=descricao, titulo=titulo_proprio,
        entidade_nome=entidade_nome,
        nomes_inventados=nomes_trocados,
    )
    primeira = cenas[0]["imagens"][0]
    roteiro: dict[str, object] = {
        "modo": "modelado",
        "cultura": cultura,
        "referencia": {
            "id": str(ref.get("id") or ""),
            "url": str(ref.get("url") or ""),
            "autor": str(ref.get("autor") or ""),
            "views": _views(ref),
            "descricao": descricao_viral,
        },
        "titulo": titulo_proprio,
        "gancho_tela": {
            "texto": texto_capa,
            "imagem_frame0": _descricao_frame0(primeira),
            "politica_capa": POLITICA_CAPA,
        },
        "humor_bgm": HUMOR_PADRAO,
        "metadados": {
            "titulo_post": _titulo_post(titulo_proprio),
            "descricao": descricao_post,
            "hashtags": _hashtags(fala_total),
            "comentario_fixado": "Would you have followed?",
            "formato_titulo": _formato_titulo(titulo_proprio),
            "folklore_note": descricao_post,
        },
        "trocas_de_nome": trocas,
        "cenas": cenas,
    }
    virada = _cena_virada(grupos)
    if virada is not None:
        roteiro["cena_virada"] = virada
    return roteiro


def _palavra_de_nome_valida(palavra: str) -> bool:
    if PALAVRA_DO_NOME.fullmatch(palavra):
        return True
    if palavra.endswith(".") and len(palavra) >= 2:
        raiz = palavra[:-1]
        if PALAVRA_DO_NOME.fullmatch(raiz) and (
            _sem_acento(raiz) in _ABREVIACOES_PONTO
            or (len(raiz) == 1 and raiz.isupper())
        ):
            return True
    return False


def _forma_termo_troca(valor: str, *, exigir_maiuscula: bool,
                       max_palavras: int = MAX_PALAVRAS_GRAFIA,
                       permitir_comuns: bool = False,
                       permitir_tratamento_composto: bool = False) -> bool:
    """Forma plausivel de nome/termo em trocas: 1-N palavras, sem digito nem tratamento."""
    limpo = _normalizar_espacos(valor)
    if not limpo or len(limpo) > MAX_CARACTERES_NOME:
        return False
    palavras = limpo.split()
    if not (1 <= len(palavras) <= max_palavras):
        return False
    if not re.search(r"[A-Za-z]", _sem_acento(limpo)):
        return False
    if any(caractere.isdigit() for caractere in limpo):
        return False
    if not all(_palavra_de_nome_valida(palavra) for palavra in palavras):
        return False
    if exigir_maiuscula and not any(palavra[:1].isupper() for palavra in palavras):
        return False
    tokens = _tokens_nome(limpo)
    if not tokens:
        return False
    if any(token in TRATAMENTOS for token in tokens):
        if not (permitir_tratamento_composto and len(tokens) > 1
                and any(token not in TRATAMENTOS
                        and token not in _PALAVRAS_COMUNS_VARIANTE
                        for token in tokens)):
            return False
    if not permitir_comuns:
        if len(palavras) == 1 and tokens[0] in _PALAVRAS_COMUNS_VARIANTE:
            return False
        if len(palavras) > 1:
            if tokens[-1] in PALAVRAS_QUE_NAO_FECHAM:
                return False
            if (tokens[0] in _PALAVRAS_COMUNS_VARIANTE
                    and tokens[0] not in ARTIGOS_ENTIDADE
                    and tokens[0] not in _NOMES_COMUNS_PERMITIDOS):
                return False
            if all(token in _PALAVRAS_COMUNS_VARIANTE for token in tokens):
                return False
    return True


def _nome_unico_comum_permitido(valor: str) -> bool:
    """Permite nome proprio de 1 palavra que tambem e palavra comum (Will, May)."""
    limpo = _normalizar_espacos(valor)
    tokens = _tokens_nome(limpo)
    return (
        len(limpo.split()) == 1
        and len(tokens) == 1
        and tokens[0] in _NOMES_COMUNS_PERMITIDOS
    )


def _eh_variante_de_ancora(de: str, de_ancora: str) -> bool:
    return (
        _chave_de_nome(de) == _chave_de_nome(de_ancora)
        or _eh_correcao_de_grafia(de, de_ancora)
    )


def _troca_plausivel_direta(de: str, para: str,
                            texto_original: str, evidencia: str) -> bool:
    if not de or not para or de == para:
        return False
    if (
        _pessoa_plausivel(de, texto_original)
        and _forma_termo_troca(
            de, exigir_maiuscula=True, max_palavras=MAX_PALAVRAS_NOME,
            permitir_comuns=_nome_unico_comum_permitido(de),
        )
        and _forma_termo_troca(
            para, exigir_maiuscula=True, max_palavras=MAX_PALAVRAS_NOME,
            permitir_comuns=_nome_unico_comum_permitido(para),
        )
    ):
        return True
    if not _nome_no_texto(de, texto_original):
        return False
    if _nome_no_texto(para, evidencia):
        return (
            _forma_termo_troca(de, exigir_maiuscula=False, permitir_comuns=True)
            and _forma_termo_troca(
                para, exigir_maiuscula=True,
                permitir_comuns=_nome_unico_comum_permitido(para),
                permitir_tratamento_composto=True,
            )
        )
    if _eh_correcao_de_grafia(de, para):
        return (
            _forma_termo_troca(de, exigir_maiuscula=False)
            and _forma_termo_troca(para, exigir_maiuscula=True)
        )
    return False


def _ancoras_plausiveis(trocas: Iterable[object],
                        texto_original: str, evidencia: str) -> list[tuple[str, str]]:
    ancoras: list[tuple[str, str]] = []
    for troca in trocas:
        if not isinstance(troca, dict):
            continue
        de = _normalizar_espacos(str(troca.get("de") or ""))
        para = _normalizar_espacos(str(troca.get("para") or ""))
        if _troca_plausivel_direta(de, para, texto_original, evidencia):
            ancoras.append((de, para))
    return ancoras


def _troca_plausivel(troca: object, texto_original: str, evidencia: str,
                     ancoras: Iterable[tuple[str, str]] = ()) -> bool:
    if not isinstance(troca, dict):
        return False
    de = _normalizar_espacos(str(troca.get("de") or ""))
    para = _normalizar_espacos(str(troca.get("para") or ""))
    if _troca_plausivel_direta(de, para, texto_original, evidencia):
        return True
    if not de or not para or de == para:
        return False
    if not (_forma_termo_troca(de, exigir_maiuscula=False)
            and _forma_termo_troca(
                para, exigir_maiuscula=True,
                permitir_comuns=_nome_unico_comum_permitido(para),
                permitir_tratamento_composto=True,
            )):
        return False
    if not _nome_no_texto(de, texto_original):
        return False
    chave_para = _chave_de_nome(para)
    return any(
        _chave_de_nome(para_anc) == chave_para
        and _eh_variante_de_ancora(de, de_anc)
        for de_anc, para_anc in ancoras
    )


def conferir_literal(ref: dict, roteiro: dict) -> None:
    """A fala do roteiro e a historia do viral com as trocas aplicadas, nada mais."""
    texto_original = _normalizar_espacos(
        " ".join(frase["texto"] for frase in frases_da_historia(ref)))
    trocas = roteiro.get("trocas_de_nome") or []
    if not isinstance(trocas, list):
        raise ValueError("roteiro modelado com trocas_de_nome invalido")
    if trocas:
        try:
            evidencia = evidencia_da_referencia(ref)
        except (OSError, ValueError, TypeError):
            evidencia = str(ref.get("descricao") or "")
        ancoras = _ancoras_plausiveis(trocas, texto_original, evidencia)
        for troca in trocas:
            if not _troca_plausivel(troca, texto_original, evidencia, ancoras):
                raise ValueError(
                    f"roteiro modelado declara troca de nome invalida: {troca!r}")
    esperado = _normalizar_espacos(aplicar_trocas(texto_original, trocas))
    recebido = _normalizar_espacos(" ".join(
        str(cena.get("fala") or "") for cena in roteiro.get("cenas") or []
        if isinstance(cena, dict)))
    chamada = CHAMADA_DO_CRIADOR.search(recebido)
    if chamada is not None:
        raise ValueError(
            "roteiro modelado mantem chamada do criador na fala "
            f"({chamada.group(0)!r}); gere o roteiro de novo a partir da referencia")
    if recebido != esperado:
        posicao = next((i for i, (a, b) in enumerate(zip(recebido, esperado, strict=False))
                        if a != b), min(len(recebido), len(esperado)))
        raise ValueError(
            "roteiro modelado nao preserva a transcricao literal "
            f"(diferenca na posicao {posicao}: "
            f"{recebido[posicao:posicao + 60]!r} != {esperado[posicao:posicao + 60]!r})")
