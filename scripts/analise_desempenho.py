#!/usr/bin/env python3
"""Cruza as metricas dos posts com as caracteristicas dos episodios (offline).

Uso:

    .venv/bin/python scripts/analise_desempenho.py \\
        --metricas /root/hermes-work/dramamuse-metricas \\
        --out /projetos/dramaMuse-dados/out \\
        --saida /tmp/analise-teste

Le o snapshot `*.json` mais recente pelo nome (ex.: `20261130T1226Z.json`),
descarta posts publicados ha menos de `--min-horas` em relacao a `lido_em_brt`,
junta `roteiro.json`, `manifesto.json` e `template.json` de cada episodio e
grava `analise.json` + `analise.md` em `--saida`.

Nao usa rede nem API paga. O `ffprobe`, quando existe, so mede `short.mp4` como
ultimo recurso para a duracao que o manifesto nao traz.

Saida:
- `analise.json`: episodios (caracteristicas e metricas por rede),
  correlacoes de Spearman (n >= 5) e medianas por grupo.
- `analise.md`: tabela por views no TikTok, correlacoes e grupos, em pt-BR.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any, Sequence

METRICAS = ("views", "watch_medio_s", "retencao")
CARACTERISTICAS_NUMERICAS = ("duracao_s", "palavras", "n_cenas", "n_imagens")
CATEGORICAS = ("modo", "turno", "humor", "template", "roteiro")
MIN_AMOSTRA_CORRELACAO = 5
MIN_AMOSTRA_AVISO = 10
TRUNCAR_FRASE = 80
EARLY_STOPPING_MIN_POSTS = 3
EXPERIMENTO_MIN_POSTS = 6
ROTEIRO_BASE = "espelho"
FASE1_META_WATCH_S = 12.0
FASE1_META_RETENCAO = 0.35
FASE1_META_VIEWS = 1000

_RE_DATA = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?")
_RE_TURNO = re.compile(r"-(manha|noite)$", re.IGNORECASE)
_RE_SNAPSHOT = re.compile(r"^\d{8}T\d{4}Z\.json$")


# --------------------------------------------------------------------------- #
# Leitura tolerante: campo ausente, null ou de tipo errado vira None.
# --------------------------------------------------------------------------- #

def _texto(valor: Any) -> str | None:
    if isinstance(valor, str):
        texto = valor.strip()
        return texto or None
    return None


def _numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        numero = float(valor)
    elif isinstance(valor, str):
        try:
            numero = float(valor.strip().replace(",", "."))
        except ValueError:
            return None
    else:
        return None
    return numero if math.isfinite(numero) else None


def _inteiro(valor: Any) -> int | None:
    numero = _numero(valor)
    if numero is None or not numero.is_integer():
        return None
    return int(numero)


def parse_data_brt(valor: Any) -> datetime | None:
    """Le `2026-11-30 09:26 BRT` (com ou sem segundos); None se nao der."""
    texto = _texto(valor)
    if texto is None:
        return None
    achado = _RE_DATA.search(texto)
    if achado is None:
        return None
    ano, mes, dia, hora, minuto, segundo = achado.groups()
    try:
        return datetime(
            int(ano), int(mes), int(dia), int(hora), int(minuto), int(segundo or 0)
        )
    except ValueError:
        return None


def _ler_json(caminho: Path) -> Any:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _dict(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


# --------------------------------------------------------------------------- #
# Snapshot de metricas
# --------------------------------------------------------------------------- #

def escolher_snapshot(pasta: Path) -> Path | None:
    """O snapshot `YYYYMMDDTHHMMZ.json` mais recente pelo nome; outros arquivos ficam de fora."""
    if not pasta.is_dir():
        return None
    candidatos = [
        caminho
        for caminho in pasta.glob("*.json")
        if caminho.is_file() and _RE_SNAPSHOT.match(caminho.name)
    ]
    if not candidatos:
        return None
    return max(candidatos, key=lambda caminho: caminho.name)


def _passa_no_corte(post: dict[str, Any], lido: datetime | None, min_horas: float) -> bool:
    publicado = parse_data_brt(post.get("publicado_brt"))
    if publicado is None:
        # Sem data nao da para provar a idade; so entra se nao ha corte a aplicar.
        return lido is None or min_horas <= 0
    if lido is None:
        return True
    horas = (lido - publicado).total_seconds() / 3600.0
    return horas >= min_horas


# --------------------------------------------------------------------------- #
# Caracteristicas do episodio
# --------------------------------------------------------------------------- #

def _duracao_por_ffprobe(video: Path) -> float | None:
    if not video.is_file():
        return None
    executavel = shutil.which("ffprobe")
    if executavel is None:
        return None
    try:
        resultado = subprocess.run(
            [executavel, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(video)],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if resultado.returncode != 0:
        return None
    return _numero(resultado.stdout.strip())


def _primeira_frase(fala: Any) -> str | None:
    texto = _texto(fala)
    if texto is None:
        return None
    texto = " ".join(texto.split())
    fim = re.search(r"[.!?](?=\s|$)", texto)
    return texto[: fim.end()].strip() if fim is not None else texto


def _gancho(roteiro: dict[str, Any]) -> str | None:
    gancho = roteiro.get("gancho_tela")
    if isinstance(gancho, dict):
        return _texto(gancho.get("texto"))
    return _texto(gancho)


def _soma_imagens(cena: Any) -> int | None:
    if not isinstance(cena, dict):
        return None
    imagens = cena.get("imagens")
    if isinstance(imagens, list):
        return len(imagens)
    if _texto(cena.get("prompt_imagem")) is not None:
        return 1
    return None


def caracteristicas_do_episodio(episodio: str, pasta_out: Path) -> dict[str, Any] | None:
    """Le roteiro + manifesto; sem roteiro legivel devolve None (nada a descrever)."""
    pasta = pasta_out / episodio
    roteiro = _ler_json(pasta / "roteiro.json")
    manifesto = _ler_json(pasta / "manifesto.json")
    if not isinstance(roteiro, dict):
        return None
    dados = _dict(manifesto)

    cenas = roteiro.get("cenas")
    cenas = cenas if isinstance(cenas, list) else []
    falas = [(cena.get("fala") if isinstance(cena, dict) else None) for cena in cenas]
    palavras = sum(
        len(texto.split()) for texto in (_texto(fala) for fala in falas) if texto is not None
    )
    primeira = _primeira_frase(falas[0]) if falas else None

    duracao = _numero(dados.get("duracao_narracao_s"))
    if duracao is None:
        duracao = _duracao_por_ffprobe(pasta / "short.mp4")

    contagens_imagens = [
        contagem
        for cena in cenas
        if (contagem := _soma_imagens(cena)) is not None
    ]
    n_imagens = sum(contagens_imagens) if contagens_imagens else None

    turno = _RE_TURNO.search(episodio)
    escolha = _dict(_ler_json(pasta / "template.json"))
    escolha_roteiro = _dict(_ler_json(pasta / "roteiro_template.json"))
    variantes_roteiro = escolha_roteiro.get("variantes")
    variantes_roteiro = variantes_roteiro if isinstance(variantes_roteiro, dict) else {}
    return {
        "modo": _texto(roteiro.get("modo")) or "inventado",
        "titulo": _texto(roteiro.get("titulo")),
        "gancho_tela": _gancho(roteiro),
        "primeira_frase": primeira,
        "palavras": palavras,
        "n_cenas": len(cenas),
        "n_imagens": n_imagens,
        "turno": turno.group(1).lower() if turno is not None else None,
        "hora_publicacao": None,
        "duracao_s": duracao,
        "provedor_tts": _texto(dados.get("provedor_tts")),
        "humor": _texto(dados.get("humor")),
        "template": _texto(dados.get("template")) or "dossie",
        "template_rotacao": (
            _texto(escolha.get("template")) if escolha.get("origem") == "rotacao" else None
        ),
        "roteiro": _texto(escolha_roteiro.get("template")) or "espelho",
        "roteiro_rotacao": (
            _texto(escolha_roteiro.get("template"))
            if escolha_roteiro.get("origem") == "rotacao" else None
        ),
        "roteiro_variantes": variantes_roteiro,
        "origem_roteiro": _texto(escolha_roteiro.get("origem")),
        "trilha": _texto(dados.get("trilha")),
    }


# --------------------------------------------------------------------------- #
# Metricas por post/rede
# --------------------------------------------------------------------------- #

def metricas_da_rede(post: dict[str, Any], duracao_s: float | None) -> dict[str, Any]:
    buffer = _dict(post.get("buffer_metricas"))
    youtube = _dict(post.get("youtube_api"))

    views: int | None = None
    if _texto(post.get("rede")) == "youtube":
        views = _inteiro(youtube.get("viewCount"))
    if views is None:
        views = _inteiro(buffer.get("views"))

    watch = _numero(buffer.get("averageTimeWatched"))
    retencao = (
        watch / duracao_s
        if watch is not None and duracao_s is not None and duracao_s > 0
        else None
    )
    return {
        "views": views,
        "watch_medio_s": watch,
        "retencao": retencao,
        "likes": _inteiro(buffer.get("reactions")),
        "comentarios": _inteiro(buffer.get("comments")),
        "shares": _inteiro(buffer.get("shares")),
        "saves": _inteiro(buffer.get("saves")),
    }


def _episodios_dos_posts(
    posts: list[Any], out_dir: Path, lido: datetime | None, min_horas: float
) -> list[dict[str, Any]]:
    registros: dict[str, dict[str, Any]] = {}
    publicados: dict[str, datetime] = {}
    caracteristicas: dict[str, dict[str, Any] | None] = {}

    for bruto in posts:
        if not isinstance(bruto, dict):
            continue
        episodio = _texto(bruto.get("episodio"))
        rede = _texto(bruto.get("rede"))
        if episodio is None or rede is None:
            continue
        if not _passa_no_corte(bruto, lido, min_horas):
            continue

        if episodio not in caracteristicas:
            caracteristicas[episodio] = caracteristicas_do_episodio(episodio, out_dir)
        carac = caracteristicas[episodio]
        duracao = _numero(carac.get("duracao_s")) if carac is not None else None

        registro = registros.setdefault(episodio, {"episodio": episodio, "redes": {}})
        registro["redes"][rede] = metricas_da_rede(bruto, duracao)

        publicado = parse_data_brt(bruto.get("publicado_brt"))
        if publicado is not None:
            anterior = publicados.get(episodio)
            if anterior is None or publicado < anterior:
                publicados[episodio] = publicado

    episodios: list[dict[str, Any]] = []
    for episodio in sorted(registros):
        carac = caracteristicas[episodio]
        if carac is not None:
            carac = dict(carac)
            data = publicados.get(episodio)
            carac["hora_publicacao"] = data.strftime("%H:%M") if data is not None else None
        episodios.append({
            "episodio": episodio,
            "caracteristicas": carac,
            "redes": registros[episodio]["redes"],
        })
    return episodios


# --------------------------------------------------------------------------- #
# Spearman e agregacoes
# --------------------------------------------------------------------------- #

def postos_medios(valores: Sequence[float]) -> list[float]:
    """Postos 1..n com empates dividindo a media dos postos."""
    ordem = sorted(range(len(valores)), key=lambda indice: valores[indice])
    postos = [0.0] * len(valores)
    inicio = 0
    while inicio < len(ordem):
        fim = inicio
        while (
            fim + 1 < len(ordem)
            and valores[ordem[fim + 1]] == valores[ordem[inicio]]
        ):
            fim += 1
        media = (inicio + fim) / 2.0 + 1.0
        for posicao in range(inicio, fim + 1):
            postos[ordem[posicao]] = media
        inicio = fim + 1
    return postos


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Correlacao de Spearman (Pearson sobre postos medios); None se indefinida."""
    if len(xs) != len(ys):
        raise ValueError("spearman exige sequencias de mesmo tamanho")
    if len(xs) < 2:
        return None
    postos_x = postos_medios(xs)
    postos_y = postos_medios(ys)
    media_x = sum(postos_x) / len(postos_x)
    media_y = sum(postos_y) / len(postos_y)
    numerador = sum((x - media_x) * (y - media_y) for x, y in zip(postos_x, postos_y, strict=True))
    soma_x = sum((x - media_x) ** 2 for x in postos_x)
    soma_y = sum((y - media_y) ** 2 for y in postos_y)
    if soma_x <= 0 or soma_y <= 0:
        return None
    correlacao = numerador / math.sqrt(soma_x * soma_y)
    return max(-1.0, min(1.0, correlacao))


def correlacoes(episodios: list[dict[str, Any]]) -> dict[str, Any]:
    redes = sorted({rede for ep in episodios for rede in ep["redes"]})
    resultado: dict[str, Any] = {}
    for rede in redes:
        por_metrica: dict[str, Any] = {}
        for metrica in METRICAS:
            achados: dict[str, Any] = {}
            for caracteristica in CARACTERISTICAS_NUMERICAS:
                pares: list[tuple[float, float]] = []
                for ep in episodios:
                    carac = _dict(ep.get("caracteristicas"))
                    met = _dict(_dict(ep.get("redes")).get(rede))
                    x = _numero(carac.get(caracteristica))
                    y = _numero(met.get(metrica))
                    if x is not None and y is not None:
                        pares.append((x, y))
                if len(pares) < MIN_AMOSTRA_CORRELACAO:
                    continue
                xs = [par[0] for par in pares]
                ys = [par[1] for par in pares]
                rho = spearman(xs, ys)
                achados[caracteristica] = {
                    "spearman": round(rho, 6) if rho is not None else None,
                    "n": len(pares),
                }
            if achados:
                por_metrica[metrica] = achados
        if por_metrica:
            resultado[rede] = por_metrica
    return resultado


def _mediana(valores: list[float]) -> float | None:
    return median(valores) if valores else None


def taxas_por_1k(met: dict[str, Any]) -> tuple[float | None, float | None]:
    """Comentarios e compartilhamentos por 1k views; post sem views fica de fora."""
    views = _numero(met.get("views"))
    if views is None or views <= 0:
        return None, None
    comentarios = _numero(met.get("comentarios"))
    shares = _numero(met.get("shares"))
    return (
        comentarios / views * 1000 if comentarios is not None else None,
        shares / views * 1000 if shares is not None else None,
    )


def medianas_por_grupo(
    episodios: list[dict[str, Any]], campos: tuple[str, ...] = CATEGORICAS,
) -> dict[str, Any]:
    redes = sorted({rede for ep in episodios for rede in ep["redes"]})
    resultado: dict[str, Any] = {}
    for rede in redes:
        por_categoria: dict[str, Any] = {}
        for campo in campos:
            grupos: dict[str, dict[str, Any]] = {}
            for ep in episodios:
                met = _dict(_dict(ep.get("redes")).get(rede))
                if not met:
                    continue
                carac = _dict(ep.get("caracteristicas"))
                valor = _texto(carac.get(campo)) or "desconhecido"
                grupo = grupos.setdefault(
                    valor, {"n": 0, "views": [], "watch": [], "retencao": [],
                            "comentarios_1k": [], "shares_1k": []})
                grupo["n"] += 1
                views = _numero(met.get("views"))
                watch = _numero(met.get("watch_medio_s"))
                retencao = _numero(met.get("retencao"))
                if views is not None:
                    grupo["views"].append(views)
                if watch is not None:
                    grupo["watch"].append(watch)
                if retencao is not None:
                    grupo["retencao"].append(retencao)
                com_1k, sha_1k = taxas_por_1k(met)
                if com_1k is not None:
                    grupo["comentarios_1k"].append(com_1k)
                if sha_1k is not None:
                    grupo["shares_1k"].append(sha_1k)
            por_categoria[campo] = {
                nome: {
                    "n": dados["n"],
                    "mediana_views": _mediana(dados["views"]),
                    "mediana_watch": _mediana(dados["watch"]),
                    "mediana_retencao": _mediana(dados["retencao"]),
                    "comentarios_1k": _mediana(dados["comentarios_1k"]),
                    "shares_1k": _mediana(dados["shares_1k"]),
                }
                for nome, dados in sorted(grupos.items())
            }
        if por_categoria:
            resultado[rede] = por_categoria
    return resultado


def _situacao_do_roteiro(
    nome: str,
    dados: dict[str, Any],
    *,
    tem_base: bool,
    base_watch: float | None,
    base_retencao: float | None,
    lider: str | None,
) -> str:
    """base/coletando/cortar/lider/continuar/sem base, rede a rede."""
    if nome == ROTEIRO_BASE:
        return "base"
    n = dados.get("n") or 0
    if not tem_base:
        return "sem base"
    retencao = _numero(dados.get("mediana_retencao"))
    watch = _numero(dados.get("mediana_watch"))
    cortar = (
        n >= EARLY_STOPPING_MIN_POSTS
        and retencao is not None and watch is not None
        and base_retencao is not None and base_watch is not None
        and retencao < base_retencao / 2 and watch < base_watch / 2
    )
    if cortar:
        return "cortar"
    if n < EXPERIMENTO_MIN_POSTS:
        return "coletando"
    if nome == lider:
        return "lider"
    return "continuar"


def medianas_por_roteiro(episodios: list[dict[str, Any]]) -> dict[str, Any]:
    """Medianas e situacao por roteiro escolhido na rotacao, com o espelho de base.

    Entram apenas os episodios cujo `roteiro_template.json` veio da rotacao
    (origem == "rotacao"), inclusive o espelho quando a rede o rotacionou.
    Episodios antigos sem `roteiro_template.json` caem no padrao "espelho", mas
    nao entram na base: comparariam periodos diferentes. Se o espelho nao tiver
    origem de rotacao em uma rede, os demais ficam "sem base".
    """
    filtrados: list[dict[str, Any]] = []
    for ep in episodios:
        carac = _dict(ep.get("caracteristicas"))
        roteiro = _texto(carac.get("roteiro_rotacao"))
        if not roteiro:
            continue
        filtrados.append({
            **ep,
            "caracteristicas": {**carac, "roteiro_rotacao": roteiro},
        })

    grupos = medianas_por_grupo(filtrados, ("roteiro_rotacao",))
    resultado: dict[str, Any] = {}
    for rede, categorias in grupos.items():
        do_roteiro = categorias.get("roteiro_rotacao", {})
        base = do_roteiro.get(ROTEIRO_BASE)
        base_suficiente = base is not None and base["n"] >= EXPERIMENTO_MIN_POSTS
        base_watch = _numero(base.get("mediana_watch")) if base else None
        base_retencao = _numero(base.get("mediana_retencao")) if base else None
        elegiveis = {
            nome for nome, dados in do_roteiro.items()
            if base_suficiente and nome != ROTEIRO_BASE
            and (dados.get("n") or 0) >= EXPERIMENTO_MIN_POSTS
            and base_watch is not None
            and (_numero(dados.get("mediana_watch")) or -1.0) > base_watch
            and _numero(dados.get("mediana_retencao")) is not None
        }
        # Maior retencao, depois maior watch, depois primeiro nome em ordem alfabetica.
        lider = min(
            elegiveis,
            key=lambda nome: (
                -(_numero(do_roteiro[nome].get("mediana_retencao")) or 0.0),
                -(_numero(do_roteiro[nome].get("mediana_watch")) or 0.0),
                nome,
            ),
            default=None,
        )
        resultado[rede] = {
            nome: {
                **dados,
                "situacao": _situacao_do_roteiro(
                    nome, dados, tem_base=base is not None,
                    base_watch=base_watch, base_retencao=base_retencao, lider=lider),
            }
            for nome, dados in sorted(do_roteiro.items())
        }
    return resultado


# --------------------------------------------------------------------------- #
# Montagem e escrita
# --------------------------------------------------------------------------- #

def analisar(metricas_dir: Path, out_dir: Path, min_horas: float) -> dict[str, Any]:
    snapshot = escolher_snapshot(metricas_dir)
    if snapshot is None:
        raise FileNotFoundError(f"nenhum snapshot *.json em {metricas_dir}")
    dados = _ler_json(snapshot)
    if not isinstance(dados, dict):
        raise ValueError(f"snapshot ilegivel: {snapshot}")

    lido_texto = _texto(dados.get("lido_em_brt")) or _texto(dados.get("lido_em"))
    lido = parse_data_brt(lido_texto)
    posts = dados.get("posts")
    posts = posts if isinstance(posts, list) else []

    episodios = _episodios_dos_posts(posts, out_dir, lido, min_horas)
    return {
        "lido_em": lido_texto,
        "snapshot": snapshot.name,
        "min_horas": min_horas,
        "n_episodios": len(episodios),
        "episodios": episodios,
        "correlacoes": correlacoes(episodios),
        "grupos": medianas_por_grupo(episodios),
        "por_roteiro": medianas_por_roteiro(episodios),
    }


def _fmt_int(valor: Any) -> str:
    numero = _inteiro(valor)
    return "—" if numero is None else str(numero)


def _fmt_numero(valor: Any, casas: int = 1) -> str:
    numero = _numero(valor)
    if numero is None:
        return "—"
    if numero.is_integer():
        return str(int(numero))
    return f"{numero:.{casas}f}".replace(".", ",")


def _fmt_segundos(valor: Any) -> str:
    numero = _numero(valor)
    return "—" if numero is None else f"{_fmt_numero(numero)} s"


def _fmt_pct(valor: Any) -> str:
    numero = _numero(valor)
    return "—" if numero is None else f"{_fmt_numero(numero * 100)}%"


def _fmt_rho(valor: Any) -> str:
    numero = _numero(valor)
    return "—" if numero is None else f"{numero:.2f}".replace(".", ",")


def _celula(texto: Any) -> str:
    if texto is None:
        return "—"
    return str(texto).replace("|", "\\|").replace("\n", " ")


def _truncar(texto: Any, limite: int = TRUNCAR_FRASE) -> str:
    if texto is None:
        return "—"
    limpo = " ".join(str(texto).split())
    if len(limpo) <= limite:
        return _celula(limpo)
    return _celula(limpo[: limite - 1].rstrip() + "…")


def _views_tiktok(ep: dict[str, Any]) -> int | None:
    met = _dict(_dict(ep.get("redes")).get("tiktok"))
    return _inteiro(met.get("views"))


def _mediana_ou_none(valores: list[float]) -> float | None:
    return float(median(valores)) if valores else None


def avaliar_experimento(
    episodios: list[dict[str, Any]],
    *,
    desde_brt: str,
    base_watch_s: float,
    base_retencao: float,
) -> dict[str, Any]:
    """Avalia experimento ativo no TikTok com early stopping (n>=3) e meta Fase 1."""
    inicio = parse_data_brt(desde_brt)
    if inicio is None:
        raise ValueError(f"data de inicio do experimento invalida: {desde_brt!r}")

    amostra: list[dict[str, Any]] = []
    watches: list[float] = []
    retencoes: list[float] = []
    views: list[float] = []
    for ep in episodios:
        tiktok = _dict(_dict(ep.get("redes")).get("tiktok"))
        if not tiktok:
            continue
        pub = parse_data_brt(tiktok.get("publicado_brt"))
        if pub is None or pub < inicio:
            continue
        amostra.append(ep)
        w = _numero(tiktok.get("watch_medio_s"))
        r = _numero(tiktok.get("retencao"))
        v = _numero(tiktok.get("views"))
        if w is not None:
            watches.append(w)
        if r is not None:
            retencoes.append(r)
        if v is not None:
            views.append(v)

    n = len(amostra)
    med_w = _mediana_ou_none(watches)
    med_r = _mediana_ou_none(retencoes)
    med_v = _mediana_ou_none(views)

    pior_ambas = (
        med_w is not None and med_r is not None
        and med_w < base_watch_s and med_r < base_retencao
    )
    melhor_sem_piorar = (
        med_w is not None and med_r is not None
        and ((med_w > base_watch_s and med_r >= base_retencao)
             or (med_r > base_retencao and med_w >= base_watch_s))
    )

    if n < EARLY_STOPPING_MIN_POSTS:
        decisao = "aguardar"
    elif n < EXPERIMENTO_MIN_POSTS:
        decisao = "abortar_cedo" if pior_ambas else "continuar"
    else:
        if pior_ambas:
            decisao = "reverter"
        elif melhor_sem_piorar:
            decisao = "manter"
        else:
            decisao = "empate_manter"

    fase1_validada = bool(
        med_v is not None and med_v >= FASE1_META_VIEWS
        and ((med_w is not None and med_w >= FASE1_META_WATCH_S)
             or (med_r is not None and med_r >= FASE1_META_RETENCAO))
    )
    return {
        "desde_brt": desde_brt,
        "n_posts_tiktok": n,
        "base_watch_s": base_watch_s,
        "base_retencao": base_retencao,
        "mediana_watch_s": med_w,
        "mediana_retencao": med_r,
        "mediana_views": med_v,
        "decisao": decisao,
        "early_stopping": decisao == "abortar_cedo",
        "fase1_validada": fase1_validada,
    }


def _ordenar_por_tiktok(episodios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def chave(ep: dict[str, Any]) -> tuple[bool, int, str]:
        views = _views_tiktok(ep)
        return (views is None, -(views or 0), ep["episodio"])

    return sorted(episodios, key=chave)


def _secao_por_template(linhas: list[str], analise: dict[str, Any]) -> None:
    """Compara somente posts de episodios escolhidos pela rotacao."""
    episodios = [
        ep for ep in analise.get("episodios", [])
        if _dict(ep.get("caracteristicas")).get("template_rotacao")
    ]
    grupos = medianas_por_grupo(episodios, ("template_rotacao",))
    por_rede = {rede: categorias["template_rotacao"] for rede, categorias in grupos.items()}
    usados = {nome for do_template in por_rede.values() for nome in do_template}
    if not usados:
        return

    linhas.append("## Por template")
    linhas.append("")
    linhas.append(
        "| rede | template | n | mediana views | mediana watch | mediana retenção "
        "| coment./1k views | compart./1k views |")
    linhas.append("|---|---|---|---|---|---|---|---|")
    pequenos: list[str] = []
    for rede, do_template in sorted(por_rede.items()):
        for nome in sorted(usados - do_template.keys()):
            pequenos.append(f"{nome} em {rede} (0)")
        if len(usados) == 1:
            pequenos.append(f"outro template em {rede} (0)")
        for nome, dados in sorted(do_template.items()):
            n = dados.get("n") or 0
            linhas.append(
                f"| {_celula(rede)} | {_celula(nome)} | {n} | "
                f"{_fmt_numero(dados.get('mediana_views'))} | "
                f"{_fmt_segundos(dados.get('mediana_watch'))} | "
                f"{_fmt_pct(dados.get('mediana_retencao'))} | "
                f"{_fmt_numero(dados.get('comentarios_1k'))} | "
                f"{_fmt_numero(dados.get('shares_1k'))} |"
            )
            if n < EXPERIMENTO_MIN_POSTS:
                pequenos.append(f"{nome} em {rede} ({n})")
    linhas.append("")
    if pequenos:
        linhas.append(
            f"Amostra pequena por template (<{EXPERIMENTO_MIN_POSTS} posts): "
            + ", ".join(pequenos)
            + ". Trate como pista, não conclusão."
        )
        linhas.append("")


def _secao_combinacoes(linhas: list[str], analise: dict[str, Any]) -> None:
    """Inclui também os vídeos com um único roteiro compatível, sem atribuir efeito causal."""
    pares = []
    for ep in analise.get("episodios", []):
        carac = _dict(ep.get("caracteristicas"))
        video = _texto(carac.get("template_rotacao"))
        roteiro = _texto(carac.get("roteiro"))
        if not video or not roteiro or carac.get("origem_roteiro") not in ("rotacao", "rotacao_unica"):
            continue
        variantes = _dict(carac.get("roteiro_variantes"))
        if (roteiro == "sobreviva" and variantes.get("gancho") == "atlas"
                and variantes.get("fecho") == "ordem"):
            roteiro = "R5 Atlas"
        pares.append({**ep, "caracteristicas": {"par": f"{video} / {roteiro}"}})
    grupos = medianas_por_grupo(pares, ("par",))
    if not grupos:
        return
    linhas.extend([
        "## Vídeo e roteiro na rotação", "",
        "Medianas por combinação. Quando só um roteiro cabe no vídeo, os dados não separam os dois efeitos.",
        "", "| rede | vídeo / roteiro | posts | views | tempo assistido | retenção |",
        "|---|---|---|---|---|---|",
    ])
    for rede, categorias in sorted(grupos.items()):
        for par, dados in sorted(categorias["par"].items()):
            linhas.append(
                f"| {_celula(rede)} | {_celula(par)} | {dados['n']} | "
                f"{_fmt_numero(dados['mediana_views'])} | {_fmt_segundos(dados['mediana_watch'])} | "
                f"{_fmt_pct(dados['mediana_retencao'])} |")
    linhas.append("")


def _secao_por_roteiro(linhas: list[str], analise: dict[str, Any]) -> None:
    """Compara os roteiros da rotacao contra o espelho de base, rede a rede."""
    por_rede = analise.get("por_roteiro") or {}
    if not por_rede:
        return

    linhas.append("## Por roteiro")
    linhas.append("")
    linhas.append(
        "| rede | roteiro | n | mediana views | mediana watch | mediana retenção "
        "| coment./1k views | compart./1k views | situação |")
    linhas.append("|---|---|---|---|---|---|---|---|---|")
    for rede, do_roteiro in sorted(por_rede.items()):
        for nome, dados in sorted(do_roteiro.items()):
            n = dados.get("n") or 0
            linhas.append(
                f"| {_celula(rede)} | {_celula(nome)} | {n} | "
                f"{_fmt_numero(dados.get('mediana_views'))} | "
                f"{_fmt_segundos(dados.get('mediana_watch'))} | "
                f"{_fmt_pct(dados.get('mediana_retencao'))} | "
                f"{_fmt_numero(dados.get('comentarios_1k'))} | "
                f"{_fmt_numero(dados.get('shares_1k'))} | "
                f"{_celula(dados.get('situacao'))} |"
            )
    linhas.append("")
    _secao_variantes(linhas, analise.get("episodios", []))


def _secao_variantes(linhas: list[str], episodios: list[dict[str, Any]]) -> None:
    """Retencao por opcao de variante escolhida no `roteiro_template.json`."""
    grupos: dict[tuple[str, str, str], list[float]] = {}
    for ep in episodios:
        carac = _dict(ep.get("caracteristicas"))
        roteiro = carac.get("roteiro_rotacao")
        if not roteiro:
            continue
        variantes = _dict(carac.get("roteiro_variantes"))
        retencoes = [
            retencao
            for met in _dict(ep.get("redes")).values()
            if (retencao := _numero(_dict(met).get("retencao"))) is not None
        ]
        for slot, opcao in variantes.items():
            if not isinstance(opcao, str) or not opcao.strip():
                continue
            grupos.setdefault((roteiro, slot, opcao.strip()), []).extend(retencoes)
    if not grupos:
        return

    linhas.append("### Variantes")
    linhas.append("")
    linhas.append("| roteiro | slot | opção | n | mediana retenção |")
    linhas.append("|---|---|---|---|---|")
    for (roteiro, slot, opcao), valores in sorted(grupos.items()):
        linhas.append(
            f"| {_celula(roteiro)} | {_celula(slot)} | {_celula(opcao)} | "
            f"{len(valores)} | {_fmt_pct(_mediana(valores))} |"
        )
    linhas.append("")
    linhas.append("Só vale depois que um roteiro vencer.")
    linhas.append("")


def montar_md(analise: dict[str, Any]) -> str:
    linhas: list[str] = ["# Análise de desempenho — dramaMuse", ""]
    lido = analise.get("lido_em") or "—"
    corte = _fmt_numero(analise.get("min_horas", 0))
    linhas.append(
        f"Leitura: {lido} · episódios: {analise['n_episodios']} · corte: {corte} h"
    )
    linhas.append("")

    linhas.append("## Episódios (ordem: views no TikTok)")
    linhas.append("")
    linhas.append(
        "| episódio | modo | duração | 1ª frase | views TT | watch TT | "
        "retenção TT | views YT | views IG |"
    )
    linhas.append("|---|---|---|---|---|---|---|---|---|")
    for ep in _ordenar_por_tiktok(analise["episodios"]):
        carac = _dict(ep.get("caracteristicas"))
        redes = _dict(ep.get("redes"))
        tiktok = _dict(redes.get("tiktok"))
        youtube = _dict(redes.get("youtube"))
        instagram = _dict(redes.get("instagram"))
        linhas.append(
            "| {episodio} | {modo} | {duracao} | {frase} | {tt_views} | "
            "{tt_watch} | {tt_ret} | {yt_views} | {ig_views} |".format(
                episodio=_celula(ep["episodio"]),
                modo=_celula(carac.get("modo")),
                duracao=_fmt_segundos(carac.get("duracao_s")),
                frase=_truncar(carac.get("primeira_frase")),
                tt_views=_fmt_int(tiktok.get("views")),
                tt_watch=_fmt_segundos(tiktok.get("watch_medio_s")),
                tt_ret=_fmt_pct(tiktok.get("retencao")),
                yt_views=_fmt_int(youtube.get("views")),
                ig_views=_fmt_int(instagram.get("views")),
            )
        )
    linhas.append("")

    linhas.append("## Correlações (Spearman)")
    linhas.append("")
    if analise["correlacoes"]:
        linhas.append("| rede | métrica | característica | spearman | n |")
        linhas.append("|---|---|---|---|---|")
        for rede, por_metrica in sorted(analise["correlacoes"].items()):
            for metrica, por_caracteristica in sorted(por_metrica.items()):
                for caracteristica, dados in sorted(por_caracteristica.items()):
                    linhas.append(
                        f"| {_celula(rede)} | {_celula(metrica)} | "
                        f"{_celula(caracteristica)} | {_fmt_rho(dados.get('spearman'))} | "
                        f"{dados.get('n')} |"
                    )
    else:
        linhas.append(f"Sem pares suficientes (n>={MIN_AMOSTRA_CORRELACAO}).")
    linhas.append("")

    linhas.append("## Grupos (medianas)")
    linhas.append("")
    if analise["grupos"]:
        linhas.append("| rede | grupo | valor | n | mediana views | mediana watch |")
        linhas.append("|---|---|---|---|---|---|")
        for rede, por_categoria in sorted(analise["grupos"].items()):
            for campo, grupos in sorted(por_categoria.items()):
                for valor, dados in sorted(grupos.items()):
                    linhas.append(
                        f"| {_celula(rede)} | {_celula(campo)} | {_celula(valor)} | "
                        f"{dados.get('n')} | {_fmt_numero(dados.get('mediana_views'))} | "
                        f"{_fmt_segundos(dados.get('mediana_watch'))} |"
                    )
    else:
        linhas.append("Sem grupos com métricas.")
    linhas.append("")

    _secao_por_template(linhas, analise)
    _secao_por_roteiro(linhas, analise)
    _secao_combinacoes(linhas, analise)

    exp = analise.get("experimento")
    if isinstance(exp, dict):
        linhas.append("## Experimento em curso")
        linhas.append("")
        linhas.append(
            f"- Desde: {exp.get('desde_brt')} · posts TikTok ≥ corte: "
            f"{exp.get('n_posts_tiktok')}/{EXPERIMENTO_MIN_POSTS}"
        )
        linhas.append(
            f"- Mediana: watch {_fmt_segundos(exp.get('mediana_watch_s'))} "
            f"(base {_fmt_segundos(exp.get('base_watch_s'))}), "
            f"retenção {_fmt_pct(exp.get('mediana_retencao'))} "
            f"(base {_fmt_pct(exp.get('base_retencao'))}), "
            f"views {_fmt_numero(exp.get('mediana_views'))}"
        )
        linhas.append(
            f"- Decisão: **{exp.get('decisao')}** · "
            f"meta Fase 1 atingida: {'sim' if exp.get('fase1_validada') else 'não'}"
        )
        linhas.append("")

    if analise["n_episodios"] < MIN_AMOSTRA_AVISO:
        linhas.append("Amostra pequena (n<10): trate como pista, não conclusão.")
        linhas.append("")
    return "\n".join(linhas)


def _gravar_texto(destino: Path, texto: str) -> None:
    temporario = destino.with_name(f".{destino.name}.{os.getpid()}.tmp")
    temporario.write_text(texto, encoding="utf-8")
    os.replace(temporario, destino)


def gravar_analise(saida: Path, analise: dict[str, Any]) -> None:
    saida.mkdir(parents=True, exist_ok=True)
    _gravar_texto(
        saida / "analise.json",
        json.dumps(analise, ensure_ascii=False, indent=2) + "\n",
    )
    _gravar_texto(saida / "analise.md", montar_md(analise))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cruza métricas dos posts com as características dos episódios (offline)."
    )
    parser.add_argument("--metricas", required=True, type=Path,
                        help="pasta com os snapshots *.json (usa o mais recente pelo nome)")
    parser.add_argument("--out", required=True, type=Path,
                        help="pasta dos episódios (roteiro.json/manifesto.json)")
    parser.add_argument("--min-horas", type=float, default=48.0,
                        help="idade mínima do post em horas (padrão: 48)")
    parser.add_argument("--saida", required=True, type=Path,
                        help="pasta onde gravar analise.json e analise.md")
    parser.add_argument("--exp-desde", default=None,
                        help="data/hora BRT do início do experimento (ex.: '2026-12-05 08:30 BRT')")
    parser.add_argument("--base-watch", type=float, default=4.2,
                        help="linha de base do watch médio em segundos (padrão: 4.2)")
    parser.add_argument("--base-retencao", type=float, default=0.0425,
                        help="linha de base da retenção em fração (padrão: 0.0425)")
    args = parser.parse_args(argv)

    try:
        analise = analisar(args.metricas, args.out, args.min_horas)
        if args.exp_desde:
            analise["experimento"] = avaliar_experimento(
                analise["episodios"],
                desde_brt=args.exp_desde,
                base_watch_s=args.base_watch,
                base_retencao=args.base_retencao,
            )
        gravar_analise(args.saida, analise)
    except (OSError, ValueError) as erro:
        print(f"analise_desempenho: {erro}", file=sys.stderr)
        return 1

    print(
        f"analise_desempenho: {analise['n_episodios']} episódios de "
        f"{analise['snapshot']} -> {args.saida}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
