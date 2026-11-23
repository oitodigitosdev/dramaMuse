"""Roteiro modelado a partir de um viral coletado.

A fala e a historia contada na transcricao do viral, sem a chamada do criador
para o publico; so nomes de pessoas certamente inventados pelo criador viram
nomes da nossa base, da mesma cultura. O storyboard do viral define as cenas e
o ritmo das tomadas. `conferir_literal` garante que nenhuma outra palavra do
texto da historia mudou.
"""
from __future__ import annotations

from collections.abc import Iterable
import difflib
import functools
import hashlib
import json
import math
import os
import re
import unicodedata
from datetime import datetime, timezone

from . import llm, referencias

NOMES_JSON = os.path.join(os.path.dirname(__file__), "nomes.json")
RECUSA_JSON = "recusa.json"
SUFIXO_IMAGEM = ", fully clothed, no nudity, no text, no letters"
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
CAPA_MIN_PALAVRAS = 2
ORACAO_MIN_PALAVRAS = 3
TITULO_ORACAO_MIN_PALAVRAS = 4
CAPA_TITULO_MAX_PALAVRAS = 10
POLITICA_CAPA = 1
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
# "folding screen", "shoji screen" e "screen door" sao cenario, nao celular.
TERMOS_TELA = re.compile(
    r"\b(?:(?:cell|smart|mobile |i)?phones?|cellphones?|(?<!folding )(?<!shoji )"
    r"(?<!paper )screens?(?! doors?)|apps?|notifications?|texting|text messages?"
    r"|laptops?|tablets?|selfies?)\b", re.I)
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
))
JANELA_LENDA = 6
_HASHTAG = re.compile(r"#\w+")
_JSON = re.compile(r"\{.*\}", re.S)
_ID_TEMPORADA = re.compile(r"\bs\d{1,2}e\d{1,3}\b", re.I)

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
Also write "capa": a short, complete, self-contained English hook phrase for
the cover, 2 to 7 words and at most 40 characters, naming the episode's threat
or hook (e.g. "REJECTED BY HEAVEN AND HELL", "NEVER OPEN THE DOOR",
"IF YOU HEAR WHISTLING"). No invented person names, no emojis, no hashtags, and
never end on a function word (article, preposition, conjunction, relative
pronoun or auxiliary verb).
Reply with ONLY a JSON object in this shape:
{{"cultura": "<one of the cultures>", "nomes_inventados": ["<name>"],
 "titulo": "<original title>",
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
        return normalizado
    return {"cultura": None, "trocas": []}


def trocas_salvas(ref: dict, calcular, dry_run: bool = False) -> dict:
    """A retomada reusa as trocas gravadas: outra resposta do LLM invalidaria a voz paga."""
    caminho = os.path.join(str(ref.get("pasta") or ""), "trocas.json")
    if not dry_run and ref.get("pasta") and os.path.isfile(caminho):
        return _normalizar_trocas(_ler_json(caminho))
    trocas = _normalizar_trocas(calcular())
    if not dry_run and ref.get("pasta"):
        with open(caminho, "w", encoding="utf-8") as arquivo:
            json.dump(trocas, arquivo, ensure_ascii=False, indent=2)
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


def storyboard_da_referencia(ref: dict) -> dict:
    bruto = _ler_json(_caminho_da_referencia(ref, "storyboard", "storyboard.json"))
    try:
        duracao = float(ref.get("duracao_s") or 0)
    except (TypeError, ValueError):
        duracao = 0.0
    if not math.isfinite(duracao) or duracao <= 0:
        duracao = frases_da_referencia(ref)[-1]["fim_s"] + 1.0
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


def _ids_usados(out_dir: str, exceto: str | None = None) -> dict[str, str]:
    """{episodio: id da referencia} de cada `out_dir/*/roteiro.json` modelado."""
    usados: dict[str, str] = {}
    try:
        nomes = os.listdir(out_dir)
    except OSError:
        return usados
    for nome in nomes:
        if nome.startswith(".") or nome == exceto:
            continue
        caminho = os.path.join(out_dir, nome, "roteiro.json")
        if not os.path.isfile(caminho):
            continue
        try:
            dados = _ler_json(caminho)
        except (OSError, ValueError):
            continue
        referencia = dados.get("referencia") if isinstance(dados, dict) else None
        if isinstance(referencia, dict):
            usados[nome] = str(referencia.get("id") or "")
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
                        tema: str | None = None) -> dict | None:
    """Melhor referencia completa ainda nao usada, sem narrador em camera.

    A mesma referencia nunca gera dois episodios: o id ja gravado em qualquer
    `out_dir/*/roteiro.json` fica de fora. Referencia com `recusa.json` (Jev
    abaixo do corte) nunca volta, nem como `preferida`. Ordena por views e
    depois por data. Lenda dos episodios recentes (`entidades_recentes`) fica
    para tras; sem alternativa, escolhe a melhor e avisa. O episodio `tema`
    ja gravado mantem a sua: a retomada nao troca de viral.
    """
    if tema and preferida is None:
        preferida = _ids_usados(out_dir).get(tema) or None
    usados = set(_ids_usados(out_dir, exceto=tema).values())
    candidatas: list[dict] = []
    for ref in referencias.listar(raiz):
        identificador = str(ref.get("id") or "")
        if not identificador or identificador in usados:
            continue
        if recusa_salva(ref) is not None:
            continue
        duracao = ref.get("duracao_s")
        if (isinstance(duracao, (int, float)) and duracao > referencias.DURACAO_MAX_S
                and identificador != str(preferida)):
            continue
        try:
            frases_da_referencia(ref)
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
    recentes = entidades_recentes(out_dir, exceto=tema)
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


def _genero_do_nome(nome: str) -> str | None:
    baixo = nome.casefold()
    achados: set[str] = set()
    for cultura in base_de_nomes().values():
        for genero in ("masculino", "feminino"):
            if any(nome_base.casefold() == baixo for nome_base in cultura[genero]):
                achados.add(genero)
    return achados.pop() if len(achados) == 1 else None


def _nome_no_texto(nome: str, texto: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(nome)}(?!\w)", texto))


def _pessoa_plausivel(nome: str, texto: str) -> bool:
    nome = " ".join(str(nome).split()).strip(" .,;:!?\"'()[]")
    if not nome or not nome[0].isupper() or not re.search(r"[A-Za-z]", nome):
        return False
    if any(caractere.isdigit() for caractere in nome):
        return False
    if not _nome_no_texto(nome, texto):
        return False
    tokens = nome.split()
    if any(token.casefold() in TRATAMENTOS for token in tokens):
        return False
    if tokens[0].casefold() in ARTIGOS_ENTIDADE:
        return False
    if any(token.casefold() in ENTIDADES for token in tokens):
        return False
    return True


def _escolher_substituto(nome: str, cultura: str, texto: str,
                         usados: set[str], referencia_id: str) -> str | None:
    base = base_de_nomes()[cultura]
    genero = _genero_do_nome(nome)
    opcoes = (base[genero] if genero else base["masculino"] + base["feminino"])
    if not opcoes:
        return None
    semente = hashlib.sha256(f"{referencia_id}:{nome}".encode("utf-8")).digest()
    inicio = int.from_bytes(semente[:8], "big") % len(opcoes)
    for deslocamento in range(len(opcoes)):
        candidato = opcoes[(inicio + deslocamento) % len(opcoes)]
        if candidato.casefold() == nome.casefold():
            continue
        if candidato.casefold() in usados:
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
    for item in dados.get("grafias") or []:
        if not isinstance(item, dict):
            continue
        errado = " ".join(str(item.get("errado") or "").split())
        certo = " ".join(str(item.get("certo") or "").split())
        if (errado and certo and errado != certo and errado in texto
                and certo.casefold() in evidencia.casefold()):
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
    vazio: dict = {"cultura": None, "trocas": [], "titulo": None, "capa": None}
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
    titulo = _titulo_valido(dados.get("titulo"), descricao)
    if dados.get("titulo") and titulo is None:
        _aviso(f"titulo do LLM recusado: {str(dados.get('titulo'))!r}")
    trocas: list[dict] = _grafias(dados, texto, evidencia)
    nomes_inventados: list[str] = []
    usados: set[str] = set()
    vistos: set[str] = set()
    for bruto in nomes:
        nome = " ".join(str(bruto or "").split()).strip(" .,;:!?\"'()[]")
        if not nome or nome.casefold() in vistos:
            continue
        vistos.add(nome.casefold())
        if not _pessoa_plausivel(nome, texto):
            _aviso(f"nome recusado na troca: {nome!r}")
            continue
        nomes_inventados.append(nome)
        substituto = _escolher_substituto(nome, cultura, texto, usados, referencia_id)
        if substituto is None:
            _aviso(f"sem substituto para o nome {nome!r}")
            continue
        usados.add(substituto.casefold())
        trocas.append({"de": nome, "para": substituto})
    capa = _capa_valida(dados.get("capa"), nomes_inventados)
    if dados.get("capa") and capa is None:
        _aviso(f"capa do LLM recusada: {str(dados.get('capa'))!r}")
    # Grafia corrigida para um nome que tambem e trocado vai direto ao nome final:
    # a troca e simultanea e "Lallo"->"Lalo"->"Andres" deixaria o personagem com dois nomes.
    finais = {troca["de"]: troca["para"] for troca in trocas}
    for troca in trocas:
        troca["para"] = finais.get(troca["para"], troca["para"])
    trocas.sort(key=lambda troca: texto.find(troca["de"]))
    return {"cultura": cultura, "trocas": trocas, "titulo": titulo, "capa": capa}


def trocas_de_nome(texto: str, dry_run: bool = False,
                   referencia_id: str = "", evidencia: str = "") -> list[dict]:
    return cultura_e_trocas(texto, dry_run, referencia_id, evidencia)["trocas"]


def aplicar_trocas(texto: str, trocas: list[dict]) -> str:
    """Troca por palavra inteira, preservando o tratamento ao redor do nome."""
    mapa: dict[str, str] = {}
    for troca in trocas or []:
        if not isinstance(troca, dict):
            continue
        de = " ".join(str(troca.get("de") or "").split())
        para = " ".join(str(troca.get("para") or "").split())
        if de and para and de != para:
            mapa[de] = para
    if not mapa:
        return texto
    chaves = sorted(mapa, key=len, reverse=True)
    padrao = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(chave) for chave in chaves) + r")(?!\w)")
    return padrao.sub(lambda achado: mapa[achado.group(0)], texto)


def _caixa_do_nome(nome: str) -> str:
    """Nome todo em maiusculas (texto na tela do criador) vira Title Case."""
    if not nome.isupper():
        return nome
    return " ".join(parte[:1].upper() + parte[1:].lower() for parte in nome.split())


def _chave_de_nome(texto: str) -> str:
    decomposto = unicodedata.normalize("NFD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return re.sub(r"\s+", "", sem_acento).casefold()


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


def _sequencias_de_palavras(texto: str, palavras: int) -> list[str]:
    tokens = PALAVRA_DO_NOME.findall(texto)
    return [" ".join(tokens[inicio:inicio + palavras])
            for inicio in range(len(tokens) - palavras + 1)]


def trocas_efetivas(trocas: list[dict], texto: str) -> list[dict]:
    """Trocas que a fala aplica: caixa do nome e variantes da legenda automatica.

    A legenda escreve o mesmo nome de varios jeitos; toda sequencia parecida com
    o `de` (nome de uma palavra) ou com o `de`/`para` (duas ou mais palavras) vira
    troca para o mesmo nome final. Nome de uma palavra que ja e nome da base ou
    tratamento nunca vira variante: "Andrea" nao vira "Andres" so por parecer. Roda
    tambem sobre as trocas ja gravadas em `trocas.json`, entao a retomada nao fica
    com a grafia antiga.
    """
    efetivas: list[dict] = []
    vistos: set[str] = set()
    for bruta in trocas or []:
        if not isinstance(bruta, dict):
            continue
        de = " ".join(str(bruta.get("de") or "").split())
        para = _caixa_do_nome(" ".join(str(bruta.get("para") or "").split()))
        if not de or not para or de == para or de in vistos:
            continue
        vistos.add(de)
        efetivas.append({"de": de, "para": para})
    originais = list(efetivas)
    for troca in originais:
        de, para = troca["de"], troca["para"]
        reservados = {outra["de"].casefold()
                      for outra in originais if outra is not troca}
        reservados |= {outra["para"].casefold() for outra in originais
                       if outra is not troca and outra["para"] != para}
        uma_palavra = len(de.split()) == 1
        for sequencia in _sequencias_de_palavras(texto, len(de.split())):
            palavras = sequencia.split()
            if (sequencia == para or sequencia in vistos
                    or sequencia.casefold() in reservados
                    or not any(palavra[:1].isupper() for palavra in palavras)):
                continue
            if uma_palavra:
                if (_similaridade_de_nomes(sequencia, de) < LIMIAR_VARIANTE_UMA_PALAVRA
                        or _chave_de_nome(sequencia) in _nomes_protegidos()):
                    continue
            elif max(_similaridade_de_nomes(sequencia, de),
                     _similaridade_de_nomes(sequencia, para)) < LIMIAR_VARIANTE:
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


def entidades_recentes(out_dir: str, exceto: str | None = None,
                       limite: int = JANELA_LENDA) -> set[str]:
    """Lendas dos episodios mais recentes: o turno nao repete a anterior.

    Olha o titulo e as falas de cada `out_dir/*/roteiro.json`, de qualquer
    modo, ordenados pelo mtime do roteiro.
    """
    roteiros: list[tuple[float, str]] = []
    try:
        nomes = os.listdir(out_dir)
    except OSError:
        return set()
    for nome in nomes:
        if nome.startswith(".") or nome == exceto:
            continue
        caminho = os.path.join(out_dir, nome, "roteiro.json")
        if not os.path.isfile(caminho):
            continue
        try:
            roteiros.append((os.path.getmtime(caminho), caminho))
        except OSError:
            continue
    encontradas: set[str] = set()
    for _, caminho in sorted(roteiros, reverse=True)[:limite]:
        try:
            roteiro = _ler_json(caminho)
        except (OSError, ValueError):
            continue
        if not isinstance(roteiro, dict):
            continue
        cenas = roteiro.get("cenas")
        falas = ([str(cena.get("fala") or "") for cena in cenas
                  if isinstance(cena, dict)] if isinstance(cenas, list) else [])
        achada = entidade("\n".join([str(roteiro.get("titulo") or ""), *falas]))
        if achada:
            encontradas.add(achada)
    return encontradas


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


def _frases_da_fala(fala: str, quantidade: int) -> str:
    texto = _normalizar_espacos(fala)
    if not texto or quantidade <= 0:
        return ""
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
            if len(frases) >= quantidade:
                return " ".join(frases)
        inicio = match.end()
        while inicio < len(texto) and texto[inicio].isspace():
            inicio += 1
    if inicio < len(texto) and len(frases) < quantidade:
        resto = texto[inicio:].strip()
        if resto:
            frases.append(resto)
    return " ".join(frases)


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


def _capa_valida(capa: object, nomes_inventados: Iterable[str] = ()) -> str | None:
    if not isinstance(capa, str):
        return None
    limpo = _limpar_pontuacao_e_aspas(capa, _PONTUACAO_STRIP_FINAL)
    if not limpo or len(limpo) > CAPA_MAX_CARACTERES:
        return None
    if "#" in limpo or _tem_emoji(limpo):
        return None
    palavras = _palavras_da_frase(limpo)
    if not (CAPA_MIN_PALAVRAS <= len(palavras) <= CAPA_MAX_PALAVRAS):
        return None
    if problema_capa_frase_inteira(limpo) is not None:
        return None
    if not _cabe_na_capa(limpo):
        return None
    for nome in nomes_inventados or ():
        alvo = _normalizar_espacos(str(nome or "")).strip(" .,;:!?\"'()[]")
        if alvo and re.search(rf"(?<!\w){re.escape(alvo)}(?!\w)", limpo, re.I):
            return None
    return limpo


def _titulo_para_capa(titulo: object) -> str | None:
    if not isinstance(titulo, str):
        return None
    limpo = _limpar_pontuacao_e_aspas(titulo, _PONTUACAO_STRIP_FINAL)
    if not limpo or "#" in limpo or _tem_emoji(limpo):
        return None
    palavras = _palavras_da_frase(limpo)
    if not (CAPA_MIN_PALAVRAS <= len(palavras) <= CAPA_TITULO_MAX_PALAVRAS):
        return None
    if problema_capa_frase_inteira(limpo) is not None:
        return None
    if not _cabe_na_capa(limpo):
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
    titulo_do_llm = _titulo_para_capa(titulo_llm)
    if titulo_do_llm:
        return titulo_do_llm
    oracao = _primeira_oracao_capa(fala1)
    if oracao:
        return oracao
    titulo_limpo = _titulo_para_capa(titulo)
    if titulo_limpo:
        return titulo_limpo
    return _cortar_para_capa(fala1) or _cortar_para_capa(titulo) or capa_mod.SERIE_PADRAO


def _titulo_valido(titulo: object, descricao: object) -> str | None:
    limpo = _limpar_aspas(_normalizar_espacos(str(titulo or "")))
    if not limpo or len(limpo) > TITULO_MAX:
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


def _descricao_da_fala(fala: str) -> str:
    return _cortar_em_palavra(_frases_da_fala(fala, 2), DESCRICAO_MAX)


def _titulo_post(titulo: str) -> str:
    from . import capa
    limpo = _normalizar_espacos(_ID_TEMPORADA.sub(" ", titulo)).strip()
    return f"{limpo} | {capa.SERIE_PADRAO}" if limpo else capa.SERIE_PADRAO


def _hashtag_da_serie() -> str:
    from . import capa
    return "#" + "".join(parte.capitalize() for parte in capa.SERIE_PADRAO.split())


def _hashtags(fala: str, evidencia: str) -> list[str]:
    vistas = [_hashtag_da_serie(), *HASHTAGS_CANAL]
    achada = entidade(f"{fala}\n{evidencia}")
    if achada:
        vistas.append("#" + "".join(parte.capitalize() for parte in achada.split()))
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


def _descricao_da_tomada(tomada: dict, cultura: str | None = None) -> str:
    prompt = _normalizar_espacos(str(tomada.get("prompt_imagem") or ""))
    assunto = _normalizar_espacos(str(tomada.get("assunto") or ""))
    if TERMOS_TELA.search(prompt) or TERMOS_TELA.search(assunto):
        prompt = _sem_tela(prompt)
        if not prompt:
            assunto = _sem_tela(assunto)
    base = (prompt or assunto).rstrip(".")
    contexto = _contexto_cultural(cultura)
    if base:
        return f"{base}{contexto}{SUFIXO_IMAGEM}"
    return f"{contexto.lstrip(', ')}{SUFIXO_IMAGEM}" if contexto else SUFIXO_IMAGEM.lstrip(", ")


def _descricao_frame0(imagem: dict) -> str:
    if imagem.get("tipo") == "cartela":
        return f"on-screen text card: {imagem.get('texto', '')}".strip()
    descricao = str(imagem.get("descricao") or "")
    if descricao.endswith(SUFIXO_IMAGEM):
        return descricao[:-len(SUFIXO_IMAGEM)].rstrip(" ,")
    return descricao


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
                   capa: str | None = None) -> dict:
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
    cenas: list[dict] = []
    for indice, grupo in enumerate(grupos):
        fala = " ".join(aplicar_trocas(frase["texto"], trocas) for frase in grupo)
        inicio = grupo[0]["inicio_s"]
        fim = grupo[-1]["fim_s"]
        cenas.append({
            "fala": _normalizar_espacos(fala),
            "estilo_voz": (ESTILO_VOZ_FINAL if indice == len(grupos) - 1 else ESTILO_VOZ),
            "imagens": _imagens_da_cena(tomadas, inicio, fim, cultura, trocas),
        })
    if not cenas:
        raise ValueError("referencia sem cenas")
    descricao_viral = str(ref.get("descricao") or "")
    titulo_llm = _titulo_valido(titulo, descricao_viral)
    titulo_proprio = titulo_llm or _titulo_da_fala(cenas[0]["fala"])
    nomes_trocados = [troca["de"] for troca in trocas]
    texto_capa = texto_da_capa(
        capa, cenas[0]["fala"], titulo_proprio,
        titulo_llm=titulo_llm, nomes_inventados=nomes_trocados,
    )
    descricao = _descricao_da_fala(cenas[0]["fala"])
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
            "descricao": descricao,
            "hashtags": _hashtags(" ".join(cena["fala"] for cena in cenas),
                                  evidencia_da_referencia(ref)),
            "comentario_fixado": "Would you have followed?",
            "formato_titulo": _formato_titulo(titulo_proprio),
            "folklore_note": descricao,
        },
        "trocas_de_nome": trocas,
        "cenas": cenas,
    }
    virada = _cena_virada(grupos)
    if virada is not None:
        roteiro["cena_virada"] = virada
    return roteiro


def conferir_literal(ref: dict, roteiro: dict) -> None:
    """A fala do roteiro e a historia do viral com as trocas aplicadas, nada mais."""
    esperado = _normalizar_espacos(aplicar_trocas(
        " ".join(frase["texto"] for frase in frases_da_historia(ref)),
        roteiro.get("trocas_de_nome") or []))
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
