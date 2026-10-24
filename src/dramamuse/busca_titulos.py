"""Sugestao SHADOW de titulo/tags por demanda real (OIT-63).

Antes do titulo/hashtags serem fechados, consulta o autocomplete publico do
YouTube (`suggestqueries...client=firefox&ds=yt`, sem chave, sem API paga,
timeout de 5 s) com sementes tiradas do proprio episodio (titulo, criatura,
tags) e, quando existir, uma lista local de termos de busca do canal. Do
resultado monta, por heuristica deterministica, `titulo_sugerido` e
`tags_sugeridas` e registra a comparacao com o que o episodio usa hoje.

SHADOW: nada aqui muda o titulo/tags usados pelo render, pelo `post.md`, pelo
`manifesto.json` ou pela publicacao. O unico efeito e uma linha JSON em
`<dados>/out/titulos-sugeridos.jsonl` e uma linha `titulos(shadow): ...` no
stdout (que vai para o job.log/aviso do job). Qualquer erro de rede vira
`busca indisponivel` e o job segue; dry-run e testes nao abrem socket.

Fonte de termos do canal: o app nao tem leitura de "search terms" do YouTube
Analytics (o `yt-analytics.py` de rotinas-vps so traz views/retencao), entao o
unico insumo extra aceito e um arquivo local de termos, um por linha, em
`DRAMAMUSE_BUSCA_TERMOS` ou `<dados>/out/termos-busca.txt`. Ausente = ignora.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata

URL_PADRAO = "https://suggestqueries.google.com/complete/search"
TIMEOUT_S = 5
MAX_SUGESTOES = 40
MAX_SEMENTES = 4
MAX_TAGS_NOVAS = 3
MAX_TAGS = 8
TITULO_MAX = 100
PARADO = {"0", "false", "nao", "off"}
VARIAVEL_LIGA = "DRAMAMUSE_TITULOS"
LOG_PADRAO = "titulos-sugeridos.jsonl"
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "to", "my", "i", "it",
    "is", "was", "with", "at", "for", "that", "this", "from", "under", "his",
    "her", "its", "as", "by", "be", "not", "no", "you", "your", "me", "we",
}


def _ligado() -> bool:
    valor = (os.environ.get(VARIAVEL_LIGA, "") or "").strip().lower()
    if valor in PARADO:
        return False
    return True


def _em_teste() -> bool:
    """pytest marca PYTEST_CURRENT_TEST; a suite nunca abre socket (CI sem rede)."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def _sem_acento(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def tokens(texto: str) -> list[str]:
    """Palavras distintivas (sem acento, minusculas, >= 3 letras, sem stopword)."""
    limpo = _sem_acento(texto).lower()
    return [t for t in re.findall(r"[a-z0-9]+", limpo)
            if len(t) >= 3 and t not in STOPWORDS]


def _normalizar_termo(termo: str) -> str:
    return re.sub(r"\s+", " ", str(termo)).strip()


def ler_resposta(dados) -> list[str]:
    """Sugestoes do corpo do autocomplete: `["q", ["a", "b"]]` (JSON do firefox)."""
    if isinstance(dados, (bytes, bytearray)):
        try:
            dados = dados.decode("utf-8", "replace")
        except Exception:
            return []
    if isinstance(dados, str):
        try:
            dados = json.loads(dados)
        except (ValueError, TypeError):
            return []
    if isinstance(dados, list) and len(dados) >= 2 and isinstance(dados[1], list):
        saida = []
        for item in dados[1]:
            if isinstance(item, str) and _normalizar_termo(item):
                saida.append(_normalizar_termo(item))
        return saida
    return []


def autocompletar(termo: str, *, get=None, timeout: float = TIMEOUT_S) -> list[str]:
    """Uma consulta ao autocomplete. Levanta em erro de rede (quem chama decide)."""
    params = {"client": "firefox", "ds": "yt", "q": termo}
    if get is None:
        import requests
        resposta = requests.get(URL_PADRAO, params=params, timeout=timeout,
                                headers={"User-Agent": "dramamuse-shadow-titulos/1"})
    else:
        resposta = get(URL_PADRAO, params=params, timeout=timeout)
    if isinstance(resposta, (list, dict, str, bytes)):
        return ler_resposta(resposta)
    status = getattr(resposta, "status_code", 200)
    if isinstance(status, int) and status >= 400:
        raise RuntimeError(f"autocomplete HTTP {status}")
    texto = getattr(resposta, "text", None)
    if texto is None:
        return ler_resposta(getattr(resposta, "json", lambda: None)())
    return ler_resposta(texto)


def sementes(titulo: str, tags, criatura: str = "", extras=None) -> list[str]:
    """Sementes deterministicas: titulo, tokens do titulo, criatura e tags."""
    candidatas = []
    base = _normalizar_termo(titulo)
    if base:
        candidatas.append(base.lower())
    toks = tokens(titulo)
    if toks:
        candidatas.append(" ".join(toks[:3]))
    if _normalizar_termo(criatura):
        candidatas.append(_normalizar_termo(criatura).lower())
    etiquetas = " ".join(str(t).lstrip("#") for t in (tags or []))
    if tokens(etiquetas):
        candidatas.append(" ".join(tokens(etiquetas)[:3]))
    for extra in extras or []:
        if _normalizar_termo(extra):
            candidatas.append(_normalizar_termo(extra).lower())
    vistos, saida = set(), []
    for c in candidatas:
        c = _normalizar_termo(c)
        if not c or c in vistos:
            continue
        vistos.add(c)
        saida.append(c)
        if len(saida) >= MAX_SEMENTES:
            break
    return saida


def _cauda(termo: str, prefixo: str) -> str:
    """Parte do termo que vai alem do titulo (vira titulo/tag legivel)."""
    normalizado = " ".join(re.findall(r"[a-z0-9]+", _sem_acento(termo).lower()))
    if prefixo and normalizado.startswith(prefixo):
        resto = normalizado.split()[len(prefixo.split()):]
        if resto:
            return " ".join(resto)
    return normalizado


def _hashtag(termo: str, prefixo: str = "") -> str:
    cauda = _cauda(termo, prefixo)
    toks = [t for t in re.findall(r"[a-z0-9]+", cauda) if t not in STOPWORDS]
    if not toks:
        return ""
    nome = ""
    for tok in toks[:4]:
        if len(nome) + len(tok) > 26:
            break
        nome += tok.capitalize()
    return "#" + nome if nome else ""


def _titulo_sugerido(titulo: str, ranque: list[dict], prefixo: str) -> str:
    """Sugere titulo so com termo que CONTINUA o titulo real; senao nao mexe."""
    base = _normalizar_termo(titulo)
    if not base:
        return ""
    for item in ranque:
        if not item["continua_titulo"]:
            continue
        resto = _cauda(item["termo"], prefixo)
        if not resto or resto in base.lower():
            continue
        cauda = resto[:1].upper() + resto[1:]
        if len(base) + 3 + len(cauda) > TITULO_MAX:
            continue
        return f"{base} | {cauda}"
    return base


def _tags_sugeridas(tags, ranque: list[dict], prefixo: str) -> list[str]:
    atuais, vistos = [], set()
    for tag in tags or []:
        texto = _normalizar_termo(tag)
        if not texto:
            continue
        chave = texto.lower().lstrip("#")
        if chave in vistos:
            continue
        vistos.add(chave)
        atuais.append(texto if texto.startswith("#") else "#" + chave)
    novas = 0
    for item in ranque:
        if novas >= MAX_TAGS_NOVAS or len(atuais) >= MAX_TAGS:
            break
        if not item["usavel"]:
            continue
        tag = _hashtag(item["termo"], prefixo)
        if not tag or tag.lstrip("#").lower() in vistos:
            continue
        vistos.add(tag.lstrip("#").lower())
        atuais.append(tag)
        novas += 1
    return atuais


def _prefixo(titulo: str) -> str:
    """Primeiras palavras do titulo normalizadas (o que a audiencia digitaria)."""
    palavras = re.findall(r"[a-z0-9]+", _sem_acento(titulo).lower())
    return " ".join(palavras[:3])


def _afeito(termo: str, prefixo: str, vocabulario: set[str]) -> tuple[bool, bool]:
    """(usavel, continua_o_titulo). Fora disso o autocomplete devolve ruido
    (`last night tape ball match` para "The Last Tape"), que nao vira sugestao."""
    toks = tokens(termo)
    if not toks:
        return False, False
    normalizado = " ".join(re.findall(r"[a-z0-9]+", _sem_acento(termo).lower()))
    continua = bool(prefixo) and normalizado.startswith(prefixo)
    return (continua or set(toks) <= vocabulario), continua


def ranquear(por_semente: dict[str, list[str]], titulo: str, tags,
             criatura: str = "") -> list[dict]:
    """Ranking deterministico: mais sementes + tokens em comum + melhor posicao
    no autocomplete. `usavel` marca o que passa do filtro de relevancia."""
    texto = titulo + " " + " ".join(str(t) for t in (tags or []))
    alvo = set(tokens(texto))
    vocabulario = alvo | set(tokens(criatura))
    prefixo = _prefixo(titulo)
    visto: dict[str, dict] = {}
    for semente, sugestoes in por_semente.items():
        for pos, termo in enumerate(sugestoes):
            chave = termo.lower()
            if not chave or len(termo) > 90:
                continue
            reg = visto.setdefault(chave, {"termo": termo, "sementes": set(),
                                           "posicao": pos})
            reg["sementes"].add(semente)
            reg["posicao"] = min(reg["posicao"], pos)
    ranque = []
    for chave, reg in visto.items():
        compartilhados = len(alvo & set(tokens(chave)))
        nota = 3.0 * len(reg["sementes"]) + 1.0 * compartilhados + 0.1 * max(0, 10 - reg["posicao"])
        usavel, continua = _afeito(reg["termo"], prefixo, vocabulario)
        ranque.append({"termo": reg["termo"], "sementes": sorted(reg["sementes"]),
                       "posicao": reg["posicao"], "tokens_em_comum": compartilhados,
                       "usavel": usavel, "continua_titulo": continua,
                       "nota": round(nota, 2)})
    ranque.sort(key=lambda r: (-r["nota"], r["termo"].lower()))
    return ranque


def _termos_do_canal(caminho: str | None = None) -> list[str]:
    """Termos locais do canal, um por linha (opcional; ausente = lista vazia)."""
    caminho = caminho or os.environ.get("DRAMAMUSE_BUSCA_TERMOS") or os.path.join(
        os.environ.get("DRAMAMUSE_DADOS", "."), "out", "termos-busca.txt")
    try:
        with open(caminho, encoding="utf-8") as f:
            return [_normalizar_termo(linha) for linha in f if _normalizar_termo(linha)][:10]
    except OSError:
        return []


def sugerir(titulo: str, tags, *, criatura: str = "", extras=None, get=None,
            timeout: float = TIMEOUT_S) -> dict:
    """Compara o episodio com a demanda real. Nunca levanta por erro de rede:
    sem nenhuma resposta, devolve `busca: "indisponivel"`."""
    titulo = _normalizar_termo(titulo)
    lista = [str(t) for t in (tags or [])]
    seeds = sementes(titulo, lista, criatura=criatura, extras=extras)
    out: dict = {"busca": "indisponivel", "sementes": seeds, "falhas": [],
                 "titulo_atual": titulo, "tags_atuais": lista,
                 "titulo_sugerido": titulo, "tags_sugeridas": list(lista),
                 "sugestoes": []}
    if not seeds:
        out["falhas"].append("sem semente utilizavel")
        return out
    por_semente: dict[str, list[str]] = {}
    for semente in seeds:
        try:
            achados = autocompletar(semente, get=get, timeout=timeout)
        except Exception as e:  # rede/parse: registra e tenta a proxima semente
            out["falhas"].append(f"{semente}: {type(e).__name__}")
            continue
        if achados:
            por_semente[semente] = achados[:MAX_SUGESTOES]
    if not por_semente:
        return out
    ranque = ranquear(por_semente, titulo, lista, criatura=criatura)
    out["busca"] = "ok"
    out["sugestoes"] = ranque[:10]
    if ranque:
        out["titulo_sugerido"] = _titulo_sugerido(titulo, ranque, _prefixo(titulo))
        out["tags_sugeridas"] = _tags_sugeridas(lista, ranque, _prefixo(titulo))
    out["mudaria_titulo"] = out["titulo_sugerido"] != titulo
    out["mudaria_tags"] = [t for t in out["tags_sugeridas"] if t not in lista]
    return out


def _ler_episodio(pasta: str) -> dict:
    """Metadados que o episodio usa hoje (roteiro.json e, se preciso, post.md)."""
    meta: dict = {}
    try:
        with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
            roteiro = json.load(f)
    except (OSError, ValueError):
        roteiro = {}
    if isinstance(roteiro, dict):
        meta["titulo"] = str((roteiro.get("metadados") or {}).get("titulo_post")
                             or roteiro.get("titulo") or "")
        meta["tags"] = [str(t) for t in (roteiro.get("metadados") or {}).get("hashtags") or []]
        meta["criatura"] = str(roteiro.get("criatura") or "")
        meta["id"] = str(roteiro.get("id") or "")
    return meta


def resumo(dado: dict, episodio: str = "") -> str:
    ep = episodio or dado.get("episodio") or "?"
    if dado.get("busca") != "ok":
        falhas = ", ".join(dado.get("falhas") or []) or "sem resposta"
        return f"{ep}: busca indisponivel ({falhas})"
    novas = dado.get("mudaria_tags") or []
    usaveis = [s["termo"] for s in (dado.get("sugestoes") or []) if s.get("usavel")]
    return (f"{ep}: titulo_sugerido={dado.get('titulo_sugerido')!r}"
            f" tags_novas={novas} titulo_muda={bool(dado.get('mudaria_titulo'))}"
            f" termos_uteis={usaveis[:3]}")


def registrar(pasta: str, *, dry_run: bool = False, get=None, log: str | None = None,
              episodio: str = "") -> dict | None:
    """Roda o shadow na pasta do episodio e registra. Nunca levanta, nunca edita
    o episodio, nunca muda o exit do job."""
    if not _ligado():
        print("titulos(shadow): desligado por DRAMAMUSE_TITULOS", flush=True)
        return None
    if dry_run:
        print("titulos(shadow): dry-run, sem rede", flush=True)
        return None
    if get is None and _em_teste():
        print("titulos(shadow): testes, sem rede", flush=True)
        return None
    try:
        meta = _ler_episodio(pasta) if pasta else {}
    except Exception as e:  # defensivo: shadow nunca derruba o job
        print(f"titulos(shadow): aviso {type(e).__name__}", flush=True)
        return None
    if not meta.get("titulo"):
        print(f"titulos(shadow): sem titulo em {os.path.basename(os.path.normpath(pasta or '.'))}, pulando",
              flush=True)
        return None
    try:
        dado = sugerir(meta["titulo"], meta.get("tags") or [],
                       criatura=meta.get("criatura", ""),
                       extras=_termos_do_canal(), get=get)
    except Exception as e:  # qualquer falha inesperada vira "busca indisponivel"
        print(f"titulos(shadow): busca indisponivel ({type(e).__name__})", flush=True)
        return None
    dado.update({"episodio": episodio or meta.get("id") or os.path.basename(
        os.path.normpath(pasta)), "pasta": os.path.normpath(pasta),
        "quando": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "modo": "shadow",
        "fonte": "youtube-autocomplete"})
    print(f"titulos(shadow) {resumo(dado, dado['episodio'])}", flush=True)
    if log is None:
        log = os.path.join(os.environ.get("DRAMAMUSE_DADOS", "."), "out", LOG_PADRAO)
    try:
        os.makedirs(os.path.dirname(log) or ".", exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dado, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"titulos(shadow): log falhou {type(e).__name__}", flush=True)
    return dado
