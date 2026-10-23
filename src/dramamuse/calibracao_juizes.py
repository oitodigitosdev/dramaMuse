"""Calibracao shadow dos juizes contra as metricas reais do YouTube (OIT-62).

Responde uma pergunta que o repo ainda nao respondia com numero: as notas dos
juizes (`juizes_llm`) andam junto com a retencao/views de verdade? Este modulo
so LE e CRUZA. Nao muda o pipeline, nao regera roteiro, nao publica e nao
consome orcamento de gate.

De onde vem cada ponta:

- notas dos juizes: `juizes.julgar_episodio`/`julgar_arco` devolvem as notas em
  memoria, e o unico artefato que as guarda por episodio e a tabela markdown do
  `scripts/julgar_temporada.py` (`notas.md`, colunas gancho_3s, reviravolta,
  loop_aberto, autenticidade; o arco vem da secao `## Arco`). Este modulo le
  essa tabela ou um JSON com a mesma informacao (formato em `ler_notas`);
- metricas reais: YouTube Analytics (`youtubeanalytics.googleapis.com/v2/reports`,
  metricas views/averageViewDuration/averageViewPercentage/likes/shares), pelo
  mesmo fluxo de refresh token que o `yt-analytics.py` da VPS ja usa. Sem token,
  com token vencido ou sem video_id, o relatorio ainda sai: a nota diz
  `analytics indisponivel: <motivo>` e so as views entram, quando a Data API
  publica responde (`YOUTUBE_API_KEY`).

Juizes do relatorio (pedido do OIT-62), mapeados para as chaves reais:

    gancho        -> gancho_3s
    reviravolta   -> reviravolta
    arco          -> coerencia_arco (nota do LOTE, nao do episodio)
    toque_humano  -> autenticidade_youtube

Correlacao e Spearman com empates (posto medio), em Python puro: sem numpy,
sem scipy. O veredito tem piso de amostra (`MIN_AMOSTRA`) e limiar de
moderacao (`RHO_MIN`), os dois nomeados abaixo para o teste apontar o numero.

Nada aqui abre socket sozinho nos testes: `http` e injetavel.

Uso (quebrado por largura; na shell e uma linha so):

    dramamuse --out DADOS/out --calibrar-juizes
        --calibracao-notas /root/work/fechamento3/notas.md
        --calibracao-metricas metricas.json

JSON de metricas (opcional; sem ele o Analytics e consultado pelos video_ids
que o cerebro tiver):

    {"episodios": {"S01E16": {"video_id": "Au3Lur-Gkss", "views": 53}}}
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timedelta, timezone

JUIZES = ("gancho", "reviravolta", "arco", "toque_humano")

# Chaves aceitas na fonte, na ordem de preferencia. `arco` tambem aparece como
# `coerencia_arco`; `toque_humano` e o `autenticidade_youtube` do juiz LLM.
CHAVES_DE_NOTA = {
    "gancho": ("gancho", "gancho_3s"),
    "reviravolta": ("reviravolta",),
    "arco": ("arco", "coerencia_arco"),
    "toque_humano": ("toque_humano", "autenticidade_youtube", "autenticidade"),
}

# Colunas da tabela do `scripts/julgar_temporada.py`.
COLUNAS_TABELA = {
    "gancho_3s": "gancho",
    "reviravolta": "reviravolta",
    "autenticidade": "toque_humano",
    "autenticidade_youtube": "toque_humano",
}

COLUNAS_DE_METRICA = {
    "retencao": ("retencao", "averageViewPercentage", "average_view_percentage",
                 "retencao_pct"),
    "views": ("views", "visualizacoes", "viewCount"),
    "duracao_media": ("duracao_media", "averageViewDuration"),
    "video_id": ("video_id", "videoId", "youtube_id"),
}

MIN_AMOSTRA = 5
RHO_MIN = 0.5
MOTIVO_SEM_TOKEN = "sem token do YouTube Analytics"

# Mesmo par que o `/root/hermes-work/rotinas-vps/yt-analytics.py` usa. Os
# valores nunca sao impressos nem copiados: so viram header de requisicao.
CLIENTE_PADRAO = "/root/hermes-work/rotinas-vps/.google-oauth-client.json"
TOKEN_PADRAO = "/root/hermes-work/rotinas-vps/.yt-analytics-token.json"

URL_TOKEN = "https://oauth2.googleapis.com/token"
URL_ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
URL_DATA_API = "https://www.googleapis.com/youtube/v3/videos"

# Temporada unica do canal; so entra para "E16" virar "S01E16".
TEMPORADA_PADRAO = "S01"

_RE_EP = re.compile(r"^S?(\d{1,2})?E(\d{1,3})$")
_RE_YOUTUBE = re.compile(
    r"(?:youtube\.com/(?:shorts/|watch\?v=|embed/|live/)|youtu\.be/)([\w-]{6,})")
_RE_SEGREDO = re.compile(r"(?i)\b(key|token|secret|authorization|bearer)\b\s*[=:]\s*\S+")


# --- numeros e postos --------------------------------------------------------

def _numero(valor) -> float | None:
    """Nota/metrica numerica; vazio, `—`, booleano e texto nao contam."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().replace("%", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return None


def _postos(valores: list[float]) -> list[float]:
    """Postos 1..n com empate no posto medio (o que o Spearman exige)."""
    ordem = sorted(range(len(valores)), key=lambda i: valores[i])
    postos = [0.0] * len(valores)
    i = 0
    while i < len(ordem):
        j = i
        while j + 1 < len(ordem) and valores[ordem[j + 1]] == valores[ordem[i]]:
            j += 1
        medio = (i + j) / 2 + 1
        for k in range(i, j + 1):
            postos[ordem[k]] = medio
        i = j + 1
    return postos


def spearman(xs, ys) -> float | None:
    """Spearman entre duas listas, pareando por posicao e ignorando pares vazios.

    Devolve None com menos de 3 pares validos ou quando um dos lados e
    constante (correlacao indefinida). Aproximacao de Pearson sobre os postos.
    """
    pares = []
    for x, y in zip(xs, ys, strict=False):
        nx, ny = _numero(x), _numero(y)
        if nx is not None and ny is not None:
            pares.append((nx, ny))
    n = len(pares)
    if n < 3:
        return None
    px = _postos([p[0] for p in pares])
    py = _postos([p[1] for p in pares])
    mx = sum(px) / n
    my = sum(py) / n
    numerador = sum((a - mx) * (b - my) for a, b in zip(px, py, strict=True))
    dx = math.sqrt(sum((a - mx) ** 2 for a in px))
    dy = math.sqrt(sum((b - my) ** 2 for b in py))
    if dx == 0 or dy == 0:
        return None
    return round(numerador / (dx * dy), 4)


def veredito(n: int, rho: float | None) -> str:
    """Uma linha por juiz: amostra pequena, prevê, nao prevê ou nao se aplica."""
    if n < MIN_AMOSTRA:
        return "amostra pequena"
    if rho is None:
        return "não se aplica"
    return "prevê" if rho >= RHO_MIN else "não prevê"


# --- leitura das notas dos juizes -------------------------------------------

def normalizar_ep(valor) -> str:
    """`E16`, `s01e16` e `S01E16` viram `S01E16` (temporada padrao S01)."""
    texto = str(valor or "").strip().upper().replace("_", "").replace("-", "")
    achado = _RE_EP.match(texto)
    if not achado:
        return texto
    temporada = achado.group(1) or TEMPORADA_PADRAO.lstrip("S")
    return f"S{int(temporada):02d}E{int(achado.group(2)):02d}"


def _nota_do_episodio(dados: dict) -> dict:
    """Aplica `CHAVES_DE_NOTA` a um dict de notas; ignora o que nao for numero."""
    notas = {}
    for juiz, chaves in CHAVES_DE_NOTA.items():
        for chave in chaves:
            valor = _numero(dados.get(chave))
            if valor is not None:
                notas[juiz] = valor
                break
    return notas


def _arco_da_secao(texto: str) -> float | None:
    """Nota do arco na secao `## Arco` (`- LLM: PASS (nota 8, minimo 7)`)."""
    inicio = texto.find("## Arco")
    if inicio < 0:
        return None
    resto = texto[inicio + len("## Arco"):]
    proxima = resto.find("\n## ")
    if proxima >= 0:
        resto = resto[:proxima]
    for linha in resto.splitlines():
        if "llm" not in linha.casefold():
            continue
        achado = re.search(r"nota\s+([\d.,]+)", linha)
        if achado:
            return _numero(achado.group(1))
    return None


def _ler_tabela_markdown(texto: str) -> dict[str, dict]:
    """Le a tabela `| ep | ... |` do `julgar_temporada.py` e a secao do arco."""
    linhas = texto.splitlines()
    cabecalho = None
    episodios: dict[str, dict] = {}
    arco = _arco_da_secao(texto)
    for linha in linhas:
        celulas = [c.strip() for c in linha.strip().strip("|").split("|")]
        if not celulas:
            continue
        if cabecalho is None and celulas and celulas[0].casefold() == "ep":
            cabecalho = [c.casefold() for c in celulas]
            continue
        if cabecalho is None or linha.strip().startswith("|---"):
            continue
        if not celulas[0] or celulas[0].startswith("#"):
            continue
        if len(celulas) != len(cabecalho):
            continue
        coluna = dict(zip(cabecalho, celulas, strict=True))
        ep = normalizar_ep(coluna.get("ep"))
        if not ep:
            continue
        notas = {}
        for coluna_tabela, juiz in COLUNAS_TABELA.items():
            valor = _numero(coluna.get(coluna_tabela))
            if valor is not None:
                notas[juiz] = valor
        if arco is not None:
            notas["arco"] = arco
        if notas:
            episodios[ep] = notas
    return episodios


def _episodios_do_json(dados) -> dict[str, dict]:
    """JSON das notas: dict de episodios, lista de linhas ou dict {ep: notas}."""
    if isinstance(dados, dict) and isinstance(dados.get("episodios"), (dict, list)):
        dados = dados["episodios"]
    if isinstance(dados, dict):
        itens = [dict(valor, ep=valor.get("ep") or chave)
                 if isinstance(valor, dict) else (chave, valor)
                 for chave, valor in dados.items()]
    elif isinstance(dados, list):
        itens = dados
    else:
        return {}
    episodios: dict[str, dict] = {}
    for item in itens:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            ep, notas = item
            if isinstance(notas, dict):
                episodios[normalizar_ep(ep)] = _nota_do_episodio(notas)
            continue
        if not isinstance(item, dict):
            continue
        ep = item.get("ep") or item.get("episodio") or item.get("id")
        notas = _nota_do_episodio(item)
        if notas:
            episodios[normalizar_ep(ep)] = notas
    return {ep: notas for ep, notas in episodios.items() if ep and notas}


def ler_notas(caminho: str) -> dict[str, dict]:
    """Notas por episodio de um `notas.md` do julgar_temporada ou de um JSON.

    JSON aceito (qualquer um):

        {"episodios": {"S01E16": {"gancho": 9, "reviravolta": 8, ...}}}
        {"episodios": [{"ep": "S01E16", "gancho_3s": 9, ...}]}
        [{"ep": "S01E16", "gancho": 9, ...}]

    Markdown: tabela `| ep | ... | gancho_3s | reviravolta | ... |` e, se
    houver, a linha do arco em `## Arco`.
    """
    with open(caminho, encoding="utf-8") as f:
        texto = f.read()
    if caminho.lower().endswith(".json"):
        try:
            return _episodios_do_json(json.loads(texto))
        except ValueError:
            return {}
    return _ler_tabela_markdown(texto)


# --- leitura das metricas ----------------------------------------------------

def _metrica(dados: dict, nome: str) -> float | None:
    for chave in COLUNAS_DE_METRICA[nome]:
        valor = _numero(dados.get(chave))
        if valor is not None:
            return valor
    return None


def _episodios_das_metricas(dados) -> dict[str, dict]:
    """JSON das metricas: dict {ep: {...}}, lista de linhas ou {"episodios": ...}."""
    if isinstance(dados, dict) and isinstance(dados.get("episodios"), (dict, list)):
        dados = dados["episodios"]
    if isinstance(dados, dict):
        itens = [(chave, valor) for chave, valor in dados.items()
                 if isinstance(valor, dict)]
    elif isinstance(dados, list):
        itens = [(linha.get("ep") or linha.get("episodio") or linha.get("id"), linha)
                 for linha in dados if isinstance(linha, dict)]
    else:
        return {}
    metricas: dict[str, dict] = {}
    for ep, linha in itens:
        limpo: dict[str, float | str] = {}
        for nome in ("retencao", "views", "duracao_media"):
            valor = _metrica(linha, nome)
            if valor is not None:
                limpo[nome] = valor
        video = None
        for chave in COLUNAS_DE_METRICA["video_id"]:
            if linha.get(chave):
                video = str(linha[chave]).strip()
                break
        if video:
            limpo["video_id"] = video
        if limpo:
            metricas[normalizar_ep(ep)] = limpo
    return {ep: m for ep, m in metricas.items() if ep and m}


def ler_metricas(caminho: str) -> dict[str, dict]:
    """Metricas por episodio de um JSON (uso offline/teste, sem rede)."""
    with open(caminho, encoding="utf-8") as f:
        return _episodios_das_metricas(json.load(f))


def videos_do_cerebro(pasta: str | None = None) -> dict[str, str]:
    """ep -> videoId do YouTube lendo os `sNNeNN.md` com `Status: no ar`.

    So leitura e tolerante: pasta ausente devolve {}. O cerebro e a unica fonte
    local que ja tem o link do video (o `publicacao.json` guarda o id do Buffer).
    """
    if pasta is None:
        try:
            from . import temporada

            pasta = temporada.pasta_temporada()
        except Exception:
            return {}
    mapa: dict[str, str] = {}
    try:
        nomes = sorted(os.listdir(pasta))
    except OSError:
        return {}
    for nome in nomes:
        achado = re.fullmatch(r"(s\d{2}e\d{2})\.md", nome, re.I)
        if not achado:
            continue
        try:
            with open(os.path.join(pasta, nome), encoding="utf-8") as f:
                texto = f.read()
        except OSError:
            continue
        status = ""
        for linha in texto.splitlines():
            if linha.casefold().startswith("status:"):
                status = linha.casefold()
                break
        if "no ar" not in status:
            continue
        link = _RE_YOUTUBE.search(texto)
        if link:
            mapa[normalizar_ep(achado.group(1))] = link.group(1)
    return mapa


# --- YouTube (Analytics + Data API) -----------------------------------------

def _motivo(exc: BaseException) -> str:
    """Mensagem curta e sem segredo para o relatorio."""
    texto = f"{type(exc).__name__}: {exc}"[:200]
    return _RE_SEGREDO.sub(r"\1=***", texto)


def _corpo(resposta) -> dict:
    try:
        dado = resposta.json()
    except ValueError:
        dado = json.loads(getattr(resposta, "text", "") or "{}")
    return dado if isinstance(dado, dict) else {}


def _status(resposta) -> int:
    return int(getattr(resposta, "status_code", 200) or 200)


def token_de_acesso(cliente: str | None = None, token: str | None = None,
                    http=None) -> str:
    """Access token do YouTube Analytics via refresh token (nunca imprime nada).

    Levanta FileNotFoundError quando falta o par de arquivos e RuntimeError
    quando o refresh e recusado; quem chama traduz em motivo curto.
    """
    cliente = cliente or os.environ.get("DRAMAMUSE_YT_CLIENTE") or CLIENTE_PADRAO
    token = token or os.environ.get("DRAMAMUSE_YT_TOKEN") or TOKEN_PADRAO
    sessao = http
    if sessao is None:
        import requests

        sessao = requests
    with open(cliente, encoding="utf-8") as f:
        dados_cliente = (json.load(f) or {}).get("installed") or {}
    with open(token, encoding="utf-8") as f:
        dados_token = json.load(f) or {}
    refresh = dados_token.get("refresh_token")
    if not refresh:
        raise RuntimeError("arquivo de token sem refresh_token")
    resposta = sessao.post(
        URL_TOKEN, timeout=30,
        data={"client_id": dados_cliente.get("client_id"),
              "client_secret": dados_cliente.get("client_secret"),
              "refresh_token": refresh, "grant_type": "refresh_token"})
    corpo = _corpo(resposta)
    if _status(resposta) >= 400 or "access_token" not in corpo:
        erro = corpo.get("error") or f"HTTP {_status(resposta)}"
        raise RuntimeError(f"refresh do token recusado ({erro})")
    return str(corpo["access_token"])


def metricas_youtube(video_ids, *, cliente=None, token=None,
                     inicio: str = "2026-09-01", fim: str | None = None,
                     http=None) -> dict:
    """Metricas do Analytics por videoId. Nunca levanta: devolve `erro`.

    {"ok": bool, "metricas": {video_id: {views, retencao, duracao_media, ...}},
     "erro": str | None}
    """
    ids = list(dict.fromkeys(str(v).strip() for v in (video_ids or []) if str(v).strip()))
    if not ids:
        return {"ok": False, "metricas": {}, "erro": "nenhum video_id para consultar"}
    sessao = http
    if sessao is None:
        import requests

        sessao = requests
    try:
        acesso = token_de_acesso(cliente, token, sessao)
    except FileNotFoundError:
        return {"ok": False, "metricas": {}, "erro": MOTIVO_SEM_TOKEN}
    except Exception as exc:  # token recusado, JSON ilegivel, rede
        return {"ok": False, "metricas": {}, "erro": _motivo(exc)}
    fim = fim or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    parametros = {
        "ids": "channel==MINE", "startDate": inicio, "endDate": fim,
        "dimensions": "video",
        "metrics": "views,averageViewDuration,averageViewPercentage,likes,shares",
        "filters": "video==" + ",".join(ids), "maxResults": 200,
    }
    try:
        resposta = sessao.get(URL_ANALYTICS, timeout=30, params=parametros,
                              headers={"Authorization": "Bearer " + acesso})
        corpo = _corpo(resposta)
    except Exception as exc:
        return {"ok": False, "metricas": {}, "erro": _motivo(exc)}
    if _status(resposta) >= 400 or "error" in corpo:
        erro = corpo.get("error")
        detalhe = erro.get("message") if isinstance(erro, dict) else erro
        return {"ok": False, "metricas": {},
                "erro": "YouTube Analytics: " + str(detalhe or f"HTTP {_status(resposta)}")[:180]}
    cabecalhos = [str(c.get("name")) for c in corpo.get("columnHeaders") or []]
    metricas: dict[str, dict] = {}
    for linha in corpo.get("rows") or []:
        if not linha:
            continue
        valores = dict(zip(cabecalhos[1:], linha[1:], strict=False))
        metricas[str(linha[0])] = {
            "views": _numero(valores.get("views")),
            "retencao": _numero(valores.get("averageViewPercentage")),
            "duracao_media": _numero(valores.get("averageViewDuration")),
        }
    return {"ok": True, "metricas": metricas, "erro": None}


def views_data_api(video_ids, *, chave: str | None = None, http=None) -> dict:
    """Views publicas pela Data API (fallback sem retencao). Nunca levanta."""
    ids = list(dict.fromkeys(str(v).strip() for v in (video_ids or []) if str(v).strip()))
    chave = chave or os.environ.get("YOUTUBE_API_KEY")
    if not ids:
        return {"ok": False, "metricas": {}, "erro": "nenhum video_id para consultar"}
    if not chave:
        return {"ok": False, "metricas": {}, "erro": "YOUTUBE_API_KEY ausente"}
    sessao = http
    if sessao is None:
        import requests

        sessao = requests
    metricas: dict[str, dict] = {}
    try:
        for inicio in range(0, len(ids), 50):
            resposta = sessao.get(URL_DATA_API, timeout=30,
                                  params={"part": "statistics",
                                          "id": ",".join(ids[inicio:inicio + 50]),
                                          "key": chave})
            corpo = _corpo(resposta)
            if _status(resposta) >= 400 or "error" in corpo:
                erro = corpo.get("error")
                detalhe = erro.get("message") if isinstance(erro, dict) else erro
                return {"ok": False, "metricas": metricas,
                        "erro": "YouTube Data API: " + str(detalhe or "erro")[:160]}
            for item in corpo.get("items") or []:
                estatisticas = item.get("statistics") or {}
                views = _numero(estatisticas.get("viewCount"))
                if views is not None:
                    metricas[str(item.get("id"))] = {"views": views}
    except Exception as exc:
        return {"ok": False, "metricas": metricas, "erro": _motivo(exc)}
    return {"ok": True, "metricas": metricas, "erro": None}


# --- cruzamento e relatorio --------------------------------------------------

def calibrar(notas: dict[str, dict], metricas: dict[str, dict]) -> dict:
    """Cruza notas e metricas; devolve a estrutura do relatorio (sem escrever).

    `n` de cada juiz conta episodios com nota; `rho_retencao`/`rho_views` usam
    so os pares completos daquele lado. Veredito: retencao quando ha amostra,
    senao views.
    """
    cruzados = sorted(set(notas) & set(metricas))
    por_juiz: dict[str, dict] = {}
    for juiz in JUIZES:
        com_nota = [ep for ep in cruzados if _numero(notas[ep].get(juiz)) is not None]
        xs = [notas[ep].get(juiz) for ep in com_nota]
        retencao = [metricas[ep].get("retencao") for ep in com_nota]
        views = [metricas[ep].get("views") for ep in com_nota]
        n_retencao = sum(1 for x, y in zip(xs, retencao, strict=True)
                         if _numero(x) is not None and _numero(y) is not None)
        n_views = sum(1 for x, y in zip(xs, views, strict=True)
                      if _numero(x) is not None and _numero(y) is not None)
        rho_retencao = spearman(xs, retencao) if n_retencao >= 3 else None
        rho_views = spearman(xs, views) if n_views >= 3 else None
        if n_retencao >= MIN_AMOSTRA:
            base_n, base_rho = n_retencao, rho_retencao
        else:
            base_n, base_rho = n_views, rho_views
        por_juiz[juiz] = {
            "n": len(com_nota),
            "n_retencao": n_retencao,
            "n_views": n_views,
            "rho_retencao": rho_retencao,
            "rho_views": rho_views,
            "veredito": veredito(base_n, base_rho),
        }
    episodios = []
    for ep in cruzados:
        linha = {"ep": ep}
        linha.update(notas[ep])
        linha.update({f"metrica_{k}": v for k, v in metricas[ep].items()})
        episodios.append(linha)
    so_notas = sorted(set(notas) - set(metricas))
    so_metricas = sorted(set(metricas) - set(notas))
    return {
        "cruzados": cruzados,
        "n_cruzados": len(cruzados),
        "juizes": por_juiz,
        "episodios": episodios,
        "sem_metrica": so_notas,
        "sem_nota": so_metricas,
    }


def _fmt(valor, casas: int = 2) -> str:
    if valor is None:
        return "—"
    return f"{valor:+.{casas}f}"


def _fmt_nota(valor) -> str:
    numero = _numero(valor)
    if numero is None:
        return "—"
    return f"{numero:g}"


def _fmt_metrica(valor) -> str:
    numero = _numero(valor)
    if numero is None:
        return "—"
    return f"{numero:.1f}" if numero % 1 else f"{numero:.0f}"


def resumo_para_aviso(rel: dict) -> str:
    """Uma linha curta para o aviso do job (o job decide se usa; nada aqui falha)."""
    n = rel.get("n_cruzados") or 0
    partes = [f"calibracao juizes: n={n}"]
    juizes = rel.get("juizes") or {}
    if juizes:
        resumo = []
        for juiz in JUIZES:
            dado = juizes.get(juiz) or {}
            rho = dado.get("rho_retencao")
            if rho is None:
                rho = dado.get("rho_views")
            resumo.append(f"{juiz} {_fmt(rho)}")
        partes.append(", ".join(resumo))
    if not n or all((juizes.get(j) or {}).get("veredito") == "amostra pequena"
                    for j in JUIZES):
        partes.append("amostra pequena")
    return " · ".join(partes)


def _markdown(rel: dict, notas_caminho: str | None, metricas_fonte: str,
              avisos: list[str]) -> str:
    gerado = datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d %H:%M BRT")
    linhas = [
        "# Calibracao shadow dos juizes x metricas reais do YouTube (OIT-62)",
        "",
        "- Modo: shadow. Nao muda o pipeline, nao regera roteiro, nao publica.",
        f"- Gerado em: {gerado}",
        f"- Notas dos juizes: `{notas_caminho}`" if notas_caminho else
        "- Notas dos juizes: ausentes (nenhuma tabela/JSON encontrado)",
        f"- Metricas: {metricas_fonte}",
        f"- Episodios cruzados (nota e metrica): {rel['n_cruzados']}"
        + (": " + ", ".join(rel["cruzados"]) if rel["cruzados"] else ""),
    ]
    if rel["sem_metrica"]:
        linhas.append("- Com nota e sem metrica: " + ", ".join(rel["sem_metrica"]))
    if rel["sem_nota"]:
        linhas.append("- Com metrica e sem nota: " + ", ".join(rel["sem_nota"]))
    for aviso in avisos:
        linhas.append(f"- Aviso: {aviso}")
    linhas += [
        "",
        "## Por juiz",
        "",
        "| juiz | n | rho retencao | n retencao | rho views | n views | veredito |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for juiz in JUIZES:
        dado = rel["juizes"][juiz]
        linhas.append(
            f"| {juiz} | {dado['n']} | {_fmt(dado['rho_retencao'])} | "
            f"{dado['n_retencao']} | {_fmt(dado['rho_views'])} | "
            f"{dado['n_views']} | {dado['veredito']} |")
    linhas += [
        "",
        "## Episodios",
        "",
        "| ep | gancho | reviravolta | arco | toque humano | views | retencao % |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for linha in rel["episodios"]:
        linhas.append(
            f"| {linha['ep']} | {_fmt_nota(linha.get('gancho'))} | "
            f"{_fmt_nota(linha.get('reviravolta'))} | {_fmt_nota(linha.get('arco'))} | "
            f"{_fmt_nota(linha.get('toque_humano'))} | "
            f"{_fmt_metrica(linha.get('metrica_views'))} | "
            f"{_fmt_metrica(linha.get('metrica_retencao'))} |")
    if not rel["episodios"]:
        linhas.append("| — | — | — | — | — | — | — |")
    linhas += [
        "",
        "## Como ler",
        "",
        f"- Spearman em Python puro, empates no posto medio. `prevê` exige "
        f"n >= {MIN_AMOSTRA} e rho >= {RHO_MIN:g}; abaixo disso o juiz não "
        "mostra relação com a metrica.",
        f"- `amostra pequena` quando n < {MIN_AMOSTRA} (o caso de hoje: poucos "
        "episodios tem nota de juiz e metrica ao mesmo tempo).",
        "- `arco` e nota do LOTE (`coerencia_arco`), repetida em todo episodio: "
        "sem variacao por episodio, a correlacao nao se aplica.",
        "- `toque humano` = `autenticidade_youtube` do juiz LLM.",
        "- views vem do Analytics (ou da Data API quando so ela responde); "
        "retencao = `averageViewPercentage`.",
        "",
    ]
    return "\n".join(linhas)


def _achar_notas(out: str) -> str | None:
    candidatos = [
        os.path.join(out, "calibracao-juizes", "notas.md"),
        os.path.join(out, "notas-juizes.md"),
        os.path.join(out, "notas.md"),
    ]
    for caminho in candidatos:
        if os.path.isfile(caminho):
            return caminho
    return None


def gerar_relatorio(out: str = "out", *, notas: str | None = None,
                    metricas: str | None = None, saida: str | None = None,
                    usar_youtube: bool = True, cliente: str | None = None,
                    token: str | None = None, http=None,
                    pasta_temporada: str | None = None) -> dict:
    """Gera e grava `relatorio.md` + `relatorio.json`; nunca levanta por dado ausente.

    Devolve {"relatorio", "markdown", "json", "resumo", "avisos"}.
    """
    avisos: list[str] = []
    notas_dados: dict[str, dict] = {}
    metricas_dados: dict[str, dict] = {}

    caminho_notas = notas or _achar_notas(out)
    if caminho_notas:
        try:
            notas_dados = ler_notas(caminho_notas)
            if not notas_dados:
                avisos.append(f"notas sem linha legivel: {caminho_notas}")
        except (OSError, ValueError) as exc:
            avisos.append(f"notas ilegiveis: {_motivo(exc)}")
    else:
        avisos.append("notas dos juizes ausentes: informe --calibracao-notas")

    if metricas:
        try:
            metricas_dados = ler_metricas(metricas)
        except (OSError, ValueError) as exc:
            avisos.append(f"metricas ilegiveis: {_motivo(exc)}")

    fonte = f"arquivo `{metricas}`" if metricas and metricas_dados else "nenhuma (sem arquivo)"
    if usar_youtube:
        videos = {ep: m["video_id"] for ep, m in metricas_dados.items() if m.get("video_id")}
        videos.update({ep: vid for ep, vid in videos_do_cerebro(pasta_temporada).items()
                       if ep not in videos})
        faltando = [ep for ep in notas_dados
                    if ep not in metricas_dados or "retencao" not in metricas_dados[ep]]
        consultar = {ep: videos[ep] for ep in faltando if ep in videos}
        sem_video = [ep for ep in faltando if ep not in videos]
        analitico_falhou = False
        resolvidos: list[str] = []
        if consultar:
            resposta = metricas_youtube(list(consultar.values()), cliente=cliente,
                                        token=token, http=http)
            por_video = resposta.get("metricas") or {}
            for ep, vid in consultar.items():
                dados = por_video.get(vid) or {}
                aproveitado = {k: v for k, v in dados.items() if v is not None}
                if aproveitado:
                    metricas_dados.setdefault(ep, {}).update(aproveitado)
                    resolvidos.append(ep)
            if resposta.get("erro"):
                analitico_falhou = True
                avisos.append(f"analytics indisponivel: {resposta['erro']}")
            if resolvidos:
                fonte = "YouTube Analytics (token do yt-analytics.py)"
            vazios = [ep for ep in consultar if ep not in resolvidos]
            if vazios and not resposta.get("erro"):
                avisos.append("analytics sem dados para: " + ", ".join(sorted(vazios))
                              + " (video novo ou fora da janela do relatorio)")
        if sem_video:
            avisos.append("sem video_id do YouTube para: " + ", ".join(sorted(sem_video)))
        if not consultar and not metricas_dados:
            avisos.append("analytics indisponivel: sem video_id e sem arquivo de metricas")

        # views pela Data API quando o Analytics nao respondeu
        sem_views = [ep for ep in notas_dados
                     if ep not in metricas_dados or "views" not in metricas_dados[ep]]
        consultar_views = {ep: videos[ep] for ep in sem_views if ep in videos}
        if consultar_views and (analitico_falhou or not consultar):
            resposta = views_data_api(list(consultar_views.values()), http=http)
            aproveitadas = 0
            for ep, vid in consultar_views.items():
                dados = (resposta.get("metricas") or {}).get(vid) or {}
                if "views" in dados:
                    metricas_dados.setdefault(ep, {}).update({"views": dados["views"]})
                    aproveitadas += 1
            if resposta.get("erro"):
                avisos.append(f"Data API indisponivel: {resposta['erro']}")
            if aproveitadas and not resolvidos:
                fonte = "YouTube: Analytics indisponivel, views pela Data API"

    rel = calibrar(notas_dados, metricas_dados)
    destino = os.path.abspath(saida or os.path.join(out, "calibracao-juizes"))
    os.makedirs(destino, exist_ok=True)
    markdown = os.path.join(destino, "relatorio.md")
    json_path = os.path.join(destino, "relatorio.json")
    with open(markdown, "w", encoding="utf-8") as f:
        f.write(_markdown(rel, caminho_notas, fonte, avisos))
    pacote = {
        "schema": 1,
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fonte_notas": caminho_notas,
        "fonte_metricas": fonte,
        "avisos": avisos,
        "juizes": rel["juizes"],
        "episodios": rel["episodios"],
        "sem_metrica": rel["sem_metrica"],
        "sem_nota": rel["sem_nota"],
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(pacote, f, ensure_ascii=False, indent=2)
    return {"relatorio": rel, "markdown": markdown, "json": json_path,
            "resumo": resumo_para_aviso(rel), "avisos": avisos}
