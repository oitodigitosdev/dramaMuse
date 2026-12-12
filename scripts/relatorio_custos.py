#!/usr/bin/env python3
"""Relatorio offline de custos, tempos e reprovacoes de um diretorio `out`.

Uso:

    .venv/bin/python scripts/relatorio_custos.py /caminho/out
    .venv/bin/python scripts/relatorio_custos.py /caminho/out \
        --desde 2026-12-01 --ate 2026-12-11

Somente leitura: nao chama API, nao renderiza, nao executa ffmpeg/ffprobe e
nao altera nenhum arquivo do `out`. O JSON vai para o stdout (ou para
`--saida`, quando informado). A unica escrita opcional e o arquivo de saida.

Fontes lidas por episodio (todas opcionais):

- `gastos.jsonl`: recibos futuros, um JSON por linha. A agregacao deduplica
  pelo `id` (a ultima linha de cada id vence), igual a `gastos.recibos`.
- `manifesto.json`: historico `custo_runware.{real_usd,estimado_usd}`,
  `custo_m4_usd`, `m4_usage` e `render_duracao_s`.
- `recuperacao.json`: `custo_runware` de tentativas preservadas sem manifesto.
- `<tentativa>.custo-runware.json`: sidecar legado do Runware.
- `verificacao.json`: aprovacao local (`state == "approved" and ok is True`)
  amarrada a um `short_sha256` valido e igual ao SHA-256 do `short.mp4`.
- `prechecagem_visual.json`: `ocupacao_mediana` medida nos stills.

Regras de dinheiro:

- Recibos vencem o manifesto por provedor quando trazem custo conhecido.
  O manifesto continua sendo lido para provedores sem recibo (Runware legado).
- Manifesto e recibos do mesmo provedor nunca sao somados.
- `None` significa desconhecido e nunca vira zero. Um valor parcial e
  reportado como parcial, com a contagem de tentativas desconhecidas.
- Nenhum payload de API, prompt, resposta, URL ou texto de erro entra na saida.
- Recibo `minimax` de `imagens` e agrupado como `minimax_imagem`: nao vira
  chamada, tempo nem truncamento M4 e nao apaga o `custo_m4_usd` legado.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = 1
NOME_GASTOS = "gastos.jsonl"
NOME_MANIFESTO = "manifesto.json"
NOME_VERIFICACAO = "verificacao.json"
NOME_PRECHECAGEM = "prechecagem_visual.json"
NOME_RECUPERACAO = "recuperacao.json"
SUFIXO_SIDECAR = ".custo-runware.json"
IGNORAR_DIRS = frozenset({".bundles", ".budgets"})
ARTEFATOS = frozenset({
    NOME_GASTOS, NOME_MANIFESTO, NOME_VERIFICACAO, NOME_PRECHECAGEM,
    NOME_RECUPERACAO, "roteiro.json", "short.mp4",
})
PROVEDOR_M4 = "minimax"
PROVEDOR_M4_IMAGEM = "minimax_imagem"
PROVEDOR_RUNWARE = "runware"
ETAPA_IMAGENS = "imagens"
LIMIAR_OCUPACAO = 0.30
FINS_TRUNCADOS = frozenset({"length", "max_tokens", "truncated", "incomplete"})
STATUS_TRUNCADO = "truncado"
_RE_SHA = re.compile(r"^[0-9a-f]{64}$")
_RE_DATA_AVULSO = re.compile(r"(?:^|\.)avulso-(\d{4})-(\d{2})-(\d{2})")
_RE_NUMERO = re.compile(r"^\s*(-?\d+(?:\.\d+)?)")


# --------------------------------------------------------------------------- #
# Leitura tolerante: erro vira entrada visivel, nunca payload ou traceback.
# --------------------------------------------------------------------------- #

def _ler_json(caminho: Path, erros: list[dict[str, str]], rotulo: str) -> dict | None:
    try:
        with caminho.open(encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        erros.append({"arquivo": rotulo, "erro": f"JSON invalido (linha {exc.lineno})"})
        return None
    except (OSError, UnicodeDecodeError) as exc:
        erros.append({"arquivo": rotulo, "erro": type(exc).__name__})
        return None
    if not isinstance(dados, dict):
        erros.append({"arquivo": rotulo, "erro": "JSON nao e objeto"})
        return None
    return dados


def _numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    if not math.isfinite(numero) or numero < 0:
        return None
    return numero


def _numero_do_campo(
    dados: dict, campo: str, erros: list[dict[str, str]], rotulo: str,
) -> float | None:
    if campo not in dados or dados[campo] is None:
        return None
    numero = _numero(dados[campo])
    if numero is None:
        erros.append({"arquivo": rotulo, "erro": f"{campo} invalido"})
    return numero


def _ler_recibos(pasta: Path, erros: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Recibos deduplicados pelo id; linhas invalidas contam, sem mostrar conteudo."""
    alvo = pasta / NOME_GASTOS
    if not alvo.is_file():
        return []
    itens: dict[str, dict[str, Any]] = {}
    invalidas = 0
    try:
        with alvo.open(encoding="utf-8") as arquivo:
            for linha in arquivo:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    item = json.loads(linha)
                except (ValueError, TypeError):
                    invalidas += 1
                    continue
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    invalidas += 1
                    continue
                itens[item["id"]] = item
    except (OSError, UnicodeDecodeError) as exc:
        erros.append({"arquivo": NOME_GASTOS, "erro": type(exc).__name__})
        return []
    if invalidas:
        erros.append({"arquivo": NOME_GASTOS, "erro": f"{invalidas} linha(s) invalida(s)"})
    return list(itens.values())


def _rotulo_seguro(valor: Any, padrao: str) -> str:
    """Rotulo de etapa/provedor sem espaco livre: nada de payload no JSON."""
    if not isinstance(valor, str):
        return padrao
    texto = " ".join(valor.split()).lower()
    texto = re.sub(r"[^a-z0-9_.-]+", "-", texto).strip("-.")[:60]
    return texto or padrao


def _provedor(recibo: dict) -> str:
    return _rotulo_seguro(recibo.get("provedor"), "desconhecido")


def _etapa(recibo: dict) -> str:
    return _rotulo_seguro(recibo.get("etapa"), "desconhecida")


def _tentativa(recibo: dict) -> int:
    valor = recibo.get("tentativa")
    if isinstance(valor, bool) or not isinstance(valor, int):
        return 1
    return max(1, valor)


def _grupo_provedor(recibo: dict) -> str:
    """Agrupa a imagem do MiniMax a parte do texto do M4 (custo e etapas proprios)."""
    provedor = _provedor(recibo)
    if provedor == PROVEDOR_M4 and _etapa(recibo) == ETAPA_IMAGENS:
        return PROVEDOR_M4_IMAGEM
    return provedor


def _truncado(recibo: dict) -> bool:
    return (str(recibo.get("status") or "").strip().lower() == STATUS_TRUNCADO
            or str(recibo.get("finish_reason") or "").strip().lower() in FINS_TRUNCADOS)


def _etapa_de_correcao(etapa: str, tentativa: int = 1) -> bool:
    if etapa == "correcao" or etapa.endswith("_correcao"):
        return True
    # O plano visual corrigido grava etapa `plano_visual` com tentativa 2.
    return etapa == "plano_visual" and tentativa > 1


def _parcial() -> dict[str, Any]:
    return {
        "real_usd": None,
        "estimado_usd": None,
        "desconhecido": False,
        "tentativas": 0,
        "duracao_s": None,
    }


def _somar(parcial: dict[str, Any], campo: str, valor: float | None) -> None:
    if valor is None:
        return
    parcial[campo] = round((parcial[campo] or 0.0) + valor, 5)


def _acumular_recibo(
    parcial: dict[str, Any], recibo: dict, *, contar_tentativa: bool = True,
) -> bool:
    real = _numero(recibo.get("custo_real_usd"))
    estimado = _numero(recibo.get("custo_estimado_usd"))
    desconhecido = bool(recibo.get("custo_desconhecido")) or (
        real is None and estimado is None)
    if contar_tentativa:
        parcial["tentativas"] += 1
    _somar(parcial, "real_usd", real)
    _somar(parcial, "estimado_usd", estimado)
    _somar(parcial, "duracao_s", _numero(recibo.get("duracao_s")))
    parcial["desconhecido"] = parcial["desconhecido"] or desconhecido
    return desconhecido


def _tem_custo_conhecido(parcial: dict[str, Any]) -> bool:
    return parcial.get("real_usd") is not None or parcial.get("estimado_usd") is not None


def _somar_tempo(destino: dict[str, float], chave: str, valor: float | None) -> None:
    if valor is None:
        return
    destino[chave] = round(destino.get(chave, 0.0) + valor, 3)


def _agregar_recibos(recibos: list[dict[str, Any]]) -> dict[str, Any]:
    por_provedor: dict[str, dict[str, Any]] = {}
    tempo_etapa: dict[str, float] = {}
    tempo_provedor: dict[str, float] = {}
    truncamentos = 0
    m4_chamadas = 0
    m4_correcoes = 0
    for recibo in recibos:
        provedor = _grupo_provedor(recibo)
        etapa = _etapa(recibo)
        parcial = por_provedor.setdefault(provedor, _parcial())
        _acumular_recibo(parcial, recibo)
        duracao = _numero(recibo.get("duracao_s"))
        _somar_tempo(tempo_etapa, etapa, duracao)
        _somar_tempo(tempo_provedor, provedor, duracao)
        if provedor != PROVEDOR_M4:
            continue
        if _truncado(recibo):
            truncamentos += 1
        m4_chamadas += 1
        if _etapa_de_correcao(etapa, _tentativa(recibo)):
            m4_correcoes += 1
    return {
        "por_provedor": por_provedor,
        "tempo_etapa": tempo_etapa,
        "tempo_provedor": tempo_provedor,
        "truncamentos": truncamentos,
        "m4_chamadas": m4_chamadas,
        "m4_correcoes": m4_correcoes,
    }


def _custo_do_manifesto_runware(
    manifesto: dict, rotulo: str, erros: list[dict[str, str]],
) -> dict[str, Any] | None:
    if "custo_runware" not in manifesto or manifesto.get("custo_runware") is None:
        return None
    dados = manifesto.get("custo_runware")
    if not isinstance(dados, dict):
        erros.append({"arquivo": rotulo, "erro": "custo_runware nao e objeto"})
        return None
    real = _numero_do_campo(dados, "real_usd", erros, rotulo)
    estimado = _numero_do_campo(dados, "estimado_usd", erros, rotulo)
    return {
        "real_usd": real,
        "estimado_usd": estimado,
        "desconhecido": real is None and estimado is None,
        "tentativas": None,
        "duracao_s": None,
        "fonte": "manifesto",
    }


def _custo_da_recuperacao(
    recuperacao: dict | None, rotulo: str, erros: list[dict[str, str]],
) -> dict[str, Any] | None:
    if not isinstance(recuperacao, dict):
        return None
    return _custo_do_manifesto_runware(recuperacao, rotulo, erros)


def _selecionar_provedores(
    por_recibo: dict[str, dict[str, Any]],
    manifesto: dict | None,
    recuperacao: dict | None,
    erros: list[dict[str, str]],
) -> dict[str, dict[str, Any]]:
    """Um unico valor por provedor: recibo conhecido > manifesto > recibo desconhecido."""
    selecionados: dict[str, dict[str, Any]] = {}
    for provedor, parcial in por_recibo.items():
        selecionados[provedor] = {
            **parcial,
            "fonte": "recibos",
        }

    runware_manifesto = None
    if isinstance(manifesto, dict):
        runware_manifesto = _custo_do_manifesto_runware(manifesto, NOME_MANIFESTO, erros)
    if runware_manifesto is None:
        runware_manifesto = _custo_da_recuperacao(recuperacao, NOME_RECUPERACAO, erros)

    atual = selecionados.get(PROVEDOR_RUNWARE)
    if runware_manifesto is not None:
        if atual is None or (
            not _tem_custo_conhecido(atual)
            and (runware_manifesto["real_usd"] is not None
                 or runware_manifesto["estimado_usd"] is not None)
        ):
            # Recibos do Runware sem custo nao apagam o historico legado do manifesto.
            if atual is not None:
                runware_manifesto["tentativas"] = atual.get("tentativas")
                runware_manifesto["duracao_s"] = atual.get("duracao_s")
            selecionados[PROVEDOR_RUNWARE] = runware_manifesto

    atual_m4 = selecionados.get(PROVEDOR_M4)
    if atual_m4 is None or not _tem_custo_conhecido(atual_m4):
        tem_custo_m4 = isinstance(manifesto, dict) and "custo_m4_usd" in manifesto
        tem_uso_m4 = isinstance(manifesto, dict) and "m4_usage" in manifesto
        if tem_custo_m4:
            estimado = _numero_do_campo(
                manifesto, "custo_m4_usd", erros, NOME_MANIFESTO)
            if atual_m4 is None:
                selecionados[PROVEDOR_M4] = {
                    "real_usd": None,
                    "estimado_usd": estimado,
                    "desconhecido": estimado is None,
                    "tentativas": None,
                    "duracao_s": None,
                    "fonte": "manifesto",
                }
            else:
                # Mantem tentativas/duracao dos recibos; o custo vem do manifesto.
                atual_m4["estimado_usd"] = estimado
                atual_m4["desconhecido"] = estimado is None
                atual_m4["fonte"] = "manifesto"
        elif atual_m4 is None and tem_uso_m4:
            selecionados[PROVEDOR_M4] = {
                "real_usd": None,
                "estimado_usd": None,
                "desconhecido": True,
                "tentativas": None,
                "duracao_s": None,
                "fonte": "manifesto",
            }
    return selecionados


def _custo_do_episodio(selecionados: dict[str, dict[str, Any]]) -> dict[str, Any]:
    reais = [p["real_usd"] for p in selecionados.values() if p["real_usd"] is not None]
    estimados = [
        p["estimado_usd"] for p in selecionados.values()
        if p["estimado_usd"] is not None
    ]
    desconhecidos = sum(1 for p in selecionados.values() if p["desconhecido"])
    sem_fonte = not selecionados
    return {
        "real_usd": round(sum(reais), 5) if reais else None,
        "estimado_usd": round(sum(estimados), 5) if estimados else None,
        "desconhecido": sem_fonte or desconhecidos > 0,
        "provedores_desconhecidos": desconhecidos,
        "por_provedor": selecionados,
    }


# --------------------------------------------------------------------------- #
# Verificacao local e pre-checagem visual.
# --------------------------------------------------------------------------- #

def _sha_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _aprovacao(
    pasta: Path,
    verificacao: dict | None,
    erros: list[dict[str, str]],
    cache_sha: dict[Path, str | None],
) -> dict[str, Any]:
    resultado: dict[str, Any] = {
        "status": "sem_verificacao",
        "aprovado": False,
        "sha_declarado_valido": False,
        "sha_confere": False,
        "falhas": [],
    }
    if verificacao is None:
        return resultado
    estado = str(verificacao.get("state") or "").strip()
    falhas = verificacao.get("checagens")
    if isinstance(falhas, list):
        resultado["falhas"] = [
            _rotulo_seguro(item.get("nome"), "?")
            for item in falhas
            if isinstance(item, dict) and item.get("ok") is False
        ][:20]
    if estado == "rejected":
        resultado["status"] = "reprovado"
        return resultado
    if (estado != "approved" or verificacao.get("ok") is not True
            or ("schema" in verificacao and verificacao.get("schema") != 2)):
        resultado["status"] = "verificacao_invalida"
        return resultado

    declarado = verificacao.get("short_sha256")
    if not isinstance(declarado, str) or not _RE_SHA.fullmatch(declarado):
        resultado["status"] = "verificacao_invalida"
        resultado["erro"] = "short_sha256 ausente ou invalido"
        return resultado
    resultado["sha_declarado_valido"] = True

    short = pasta / "short.mp4"
    if short not in cache_sha:
        try:
            cache_sha[short] = _sha_arquivo(short) if short.is_file() else None
        except OSError as exc:
            cache_sha[short] = None
            erros.append({"arquivo": "short.mp4", "erro": type(exc).__name__})
    medido = cache_sha[short]
    if medido is None:
        resultado["status"] = "verificacao_invalida"
        resultado["erro"] = "short.mp4 ausente ou ilegivel"
        return resultado
    if medido != declarado:
        resultado["status"] = "verificacao_invalida"
        resultado["erro"] = "short_sha256 nao confere com short.mp4"
        return resultado
    resultado["sha_confere"] = True
    resultado["status"] = "aprovado"
    resultado["aprovado"] = True
    return resultado


def _ocupacao_do_mp4(verificacao: dict | None) -> float | None:
    """Le a metrica `ocupacao_palco` ja medida pelo --verificar (sem reexecutar)."""
    if not isinstance(verificacao, dict):
        return None
    checagens = verificacao.get("checagens")
    if not isinstance(checagens, list):
        return None
    for item in checagens:
        if not isinstance(item, dict) or item.get("nome") != "ocupacao_palco":
            continue
        encontrado = _RE_NUMERO.match(str(item.get("valor") or "").replace(",", "."))
        if encontrado:
            return _numero(float(encontrado.group(1)))
    return None


def _comparar_prechecagem(
    prechecagem: dict | None, verificacao: dict | None,
) -> dict[str, Any]:
    resultado: dict[str, Any] = {
        "prechecagem_mediana": None,
        "mp4_ocupacao": None,
        "diferenca": None,
        "prechecagem_abaixo_limiar": None,
        "mp4_abaixo_limiar": None,
        "concordam": None,
    }
    if isinstance(prechecagem, dict):
        resultado["prechecagem_mediana"] = _numero(prechecagem.get("ocupacao_mediana"))
    resultado["mp4_ocupacao"] = _ocupacao_do_mp4(verificacao)
    pre = resultado["prechecagem_mediana"]
    mp4 = resultado["mp4_ocupacao"]
    if pre is None or mp4 is None:
        return resultado
    resultado["diferenca"] = round(pre - mp4, 4)
    resultado["prechecagem_abaixo_limiar"] = pre < LIMIAR_OCUPACAO
    resultado["mp4_abaixo_limiar"] = mp4 < LIMIAR_OCUPACAO
    resultado["concordam"] = (
        resultado["prechecagem_abaixo_limiar"] == resultado["mp4_abaixo_limiar"])
    return resultado


# --------------------------------------------------------------------------- #
# M4, tempos de manifesto e montagem do episodio.
# --------------------------------------------------------------------------- #

def _m4_do_manifesto(
    manifesto: dict | None, erros: list[dict[str, str]],
) -> dict[str, Any]:
    resultado: dict[str, Any] = {
        "chamadas": None,
        "correcoes": None,
        "taxa_correcao": None,
        "truncamentos": None,
        "fonte": None,
    }
    if not isinstance(manifesto, dict) or "m4_usage" not in manifesto:
        return resultado
    usos = manifesto.get("m4_usage")
    if not isinstance(usos, list):
        erros.append({"arquivo": NOME_MANIFESTO, "erro": "m4_usage nao e lista"})
        return resultado
    validos = [uso for uso in usos if isinstance(uso, dict)]
    if len(validos) != len(usos):
        erros.append({"arquivo": NOME_MANIFESTO,
                      "erro": f"{len(usos) - len(validos)} uso(s) M4 invalido(s)"})
    correcoes = sum(1 for uso in validos if _etapa_de_correcao(
        _rotulo_seguro(uso.get("etapa"), ""), _tentativa(uso)))
    truncados = sum(1 for uso in validos if (
        str(uso.get("finish_reason") or "").strip().lower() in FINS_TRUNCADOS
        or str(uso.get("revisao_rejeitada") or "").strip().lower()
        == "finish_reason_length"))
    resultado.update({
        "chamadas": len(validos),
        "correcoes": correcoes,
        "taxa_correcao": round(correcoes / len(validos), 4) if validos else None,
        "truncamentos": truncados,
        "fonte": "manifesto",
    })
    return resultado


def _m4_do_episodio(
    recibos: list[dict[str, Any]], manifesto: dict | None,
    erros: list[dict[str, str]],
) -> dict[str, Any]:
    tem_recibo_m4 = any(_grupo_provedor(r) == PROVEDOR_M4 for r in recibos)
    if tem_recibo_m4:
        agregado = _agregar_recibos(recibos)
        chamadas = agregado["m4_chamadas"]
        correcoes = agregado["m4_correcoes"]
        return {
            "chamadas": chamadas,
            "correcoes": correcoes,
            "taxa_correcao": round(correcoes / chamadas, 4) if chamadas else None,
            "truncamentos": agregado["truncamentos"],
            "fonte": "recibos",
        }
    return _m4_do_manifesto(manifesto, erros)


def _tempos(
    recibos: list[dict[str, Any]], manifesto: dict | None,
    erros: list[dict[str, str]],
) -> dict[str, Any]:
    agregado = _agregar_recibos(recibos)
    tempo_etapa = dict(agregado["tempo_etapa"])
    tempo_provedor = dict(agregado["tempo_provedor"])
    tem_recibo_m4 = any(_grupo_provedor(r) == PROVEDOR_M4 for r in recibos)
    if not tem_recibo_m4 and isinstance(manifesto, dict):
        usos = manifesto.get("m4_usage")
        if isinstance(usos, list):
            for uso in usos:
                if not isinstance(uso, dict):
                    continue
                duracao = _numero(uso.get("elapsed_sec"))
                _somar_tempo(tempo_etapa, _rotulo_seguro(uso.get("etapa"), "m4"), duracao)
                _somar_tempo(tempo_provedor, PROVEDOR_M4, duracao)
    render_duracao = None
    if isinstance(manifesto, dict):
        render_duracao = _numero_do_campo(
            manifesto, "render_duracao_s", erros, NOME_MANIFESTO)
        if render_duracao is not None and not any(
            _etapa(r) == "render" for r in recibos
        ):
            renderer = _rotulo_seguro(manifesto.get("renderer"), "desconhecido")
            _somar_tempo(tempo_etapa, "render", render_duracao)
            _somar_tempo(tempo_provedor, renderer, render_duracao)
    return {
        "por_etapa": tempo_etapa,
        "por_provedor": tempo_provedor,
        "render_duracao_s": render_duracao,
    }


def _tentativas(recibos: list[dict[str, Any]]) -> int | None:
    return len(recibos) if recibos else None


def _analisar_diretorio(
    pasta: Path, cache_sha: dict[Path, str | None],
) -> dict[str, Any]:
    erros: list[dict[str, str]] = []
    manifesto = _ler_json(pasta / NOME_MANIFESTO, erros, NOME_MANIFESTO)
    verificacao = _ler_json(pasta / NOME_VERIFICACAO, erros, NOME_VERIFICACAO)
    prechecagem = _ler_json(pasta / NOME_PRECHECAGEM, erros, NOME_PRECHECAGEM)
    recuperacao = _ler_json(pasta / NOME_RECUPERACAO, erros, NOME_RECUPERACAO)
    recibos = _ler_recibos(pasta, erros)

    agregado = _agregar_recibos(recibos)
    selecionados = _selecionar_provedores(
        agregado["por_provedor"], manifesto, recuperacao, erros)
    custo = _custo_do_episodio(selecionados)
    m4 = _m4_do_episodio(recibos, manifesto, erros)
    tempos = _tempos(recibos, manifesto, erros)
    aprovacao = _aprovacao(pasta, verificacao, erros, cache_sha)
    comparacao = _comparar_prechecagem(prechecagem, verificacao)

    return {
        "slug": pasta.name,
        "pasta": str(pasta),
        "sem_manifesto": manifesto is None,
        "tem_recibos": bool(recibos),
        "tem_verificacao": verificacao is not None,
        "aprovado": aprovacao["aprovado"],
        "aprovacao": aprovacao,
        "custos": custo,
        "tentativas": _tentativas(recibos),
        "truncamentos": m4["truncamentos"],
        "m4": m4,
        "tempos": tempos,
        "prechecagem": comparacao,
        "erros": erros,
    }


def _analisar_sidecar(
    arquivo: Path, erros: list[dict[str, str]],
) -> dict[str, Any]:
    locais: list[dict[str, str]] = []
    dados = _ler_json(arquivo, locais, arquivo.name)
    slug = arquivo.name[: -len(SUFIXO_SIDECAR)]
    parcial = _parcial()
    if dados is not None:
        real = _numero_do_campo(dados, "real_usd", locais, arquivo.name)
        estimado = _numero_do_campo(dados, "estimado_usd", locais, arquivo.name)
        parcial.update({
            "real_usd": real,
            "estimado_usd": estimado,
            "desconhecido": real is None and estimado is None,
            "tentativas": 1,
            "fonte": "sidecar",
        })
    custo = _custo_do_episodio(
        {PROVEDOR_RUNWARE: parcial} if dados is not None else {})
    return {
        "slug": slug,
        "pasta": str(arquivo),
        "sem_manifesto": True,
        "tentativa_legada": True,
        "tem_recibos": False,
        "tem_verificacao": False,
        "aprovado": False,
        "aprovacao": {"status": "sem_verificacao", "aprovado": False,
                      "sha_declarado_valido": False, "sha_confere": False,
                      "falhas": []},
        "custos": custo,
        "tentativas": None,
        "truncamentos": None,
        "m4": {"chamadas": None, "correcoes": None, "taxa_correcao": None,
               "truncamentos": None, "fonte": None},
        "tempos": {"por_etapa": {}, "por_provedor": {}, "render_duracao_s": None},
        "prechecagem": _comparar_prechecagem(None, None),
        "erros": locais,
    }


# --------------------------------------------------------------------------- #
# Filtro de datas pelo slug do avulso.
# --------------------------------------------------------------------------- #

def _data_do_slug(nome: str) -> date | None:
    achado = _RE_DATA_AVULSO.search(nome)
    if not achado:
        return None
    try:
        return date(int(achado.group(1)), int(achado.group(2)), int(achado.group(3)))
    except ValueError:
        return None


def _passa_datas(nome: str, desde: date | None, ate: date | None) -> bool:
    if desde is None and ate is None:
        return True
    dia = _data_do_slug(nome)
    if dia is None:
        return False
    if desde is not None and dia < desde:
        return False
    if ate is not None and dia > ate:
        return False
    return True


# --------------------------------------------------------------------------- #
# Totais e saida.
# --------------------------------------------------------------------------- #

def _somar_dinheiro(destino: dict[str, Any], campo: str, valor: float | None) -> None:
    if valor is None:
        return
    destino[campo] = round((destino.get(campo) or 0.0) + valor, 5)


def _totais(episodios: list[dict[str, Any]], erros_raiz: list[dict[str, str]]) -> dict[str, Any]:
    resumo: dict[str, Any] = {
        "episodios": len(episodios),
        "aprovados": 0,
        "reprovados": 0,
        "sem_verificacao": 0,
        "verificacao_invalida": 0,
        "tentativas_com_recibo_sem_manifesto": 0,
        "custo_real_usd": None,
        "custo_estimado_usd": None,
        "episodios_com_custo_desconhecido": 0,
        "provedores_desconhecidos": 0,
        "tentativas": None,
        "truncamentos": None,
        "m4": {"chamadas": None, "correcoes": None, "taxa_correcao": None},
        "reprovacoes": [],
        "tempo_s": {"por_etapa": {}, "por_provedor": {}},
        "custo_por_provedor": {},
        "prechecagem": {"comparados": 0, "concordam": 0, "divergem": 0,
                        "sem_mp4": 0, "sem_prechecagem": 0},
        "custo_dos_aprovados_usd": {"real_usd": None, "estimado_usd": None},
    }
    for episodio in episodios:
        aprovacao = episodio["aprovacao"]
        status = aprovacao["status"]
        if status == "aprovado":
            resumo["aprovados"] += 1
        elif status == "reprovado":
            resumo["reprovados"] += 1
            resumo["reprovacoes"].append({
                "slug": episodio["slug"],
                "falhas": aprovacao.get("falhas") or [],
            })
        elif status == "verificacao_invalida":
            resumo["verificacao_invalida"] += 1
        else:
            resumo["sem_verificacao"] += 1
        if episodio["sem_manifesto"] and episodio["tem_recibos"]:
            resumo["tentativas_com_recibo_sem_manifesto"] += 1

        custo = episodio["custos"]
        _somar_dinheiro(resumo, "custo_real_usd", custo["real_usd"])
        _somar_dinheiro(resumo, "custo_estimado_usd", custo["estimado_usd"])
        if custo["desconhecido"]:
            resumo["episodios_com_custo_desconhecido"] += 1
        resumo["provedores_desconhecidos"] += custo["provedores_desconhecidos"]
        if status == "aprovado":
            _somar_dinheiro(
                resumo["custo_dos_aprovados_usd"], "real_usd", custo["real_usd"])
            _somar_dinheiro(
                resumo["custo_dos_aprovados_usd"], "estimado_usd", custo["estimado_usd"])

        for provedor, parcial in custo["por_provedor"].items():
            agregado = resumo["custo_por_provedor"].setdefault(provedor, {
                "real_usd": None, "estimado_usd": None,
                "desconhecido": 0, "tentativas": 0, "fontes": [],
            })
            _somar_dinheiro(agregado, "real_usd", parcial["real_usd"])
            _somar_dinheiro(agregado, "estimado_usd", parcial["estimado_usd"])
            if parcial["desconhecido"]:
                agregado["desconhecido"] += 1
            if parcial.get("tentativas"):
                agregado["tentativas"] += parcial["tentativas"]
            fonte = parcial.get("fonte")
            if fonte and fonte not in agregado["fontes"]:
                agregado["fontes"].append(fonte)

        if episodio["tentativas"] is not None:
            resumo["tentativas"] = (resumo["tentativas"] or 0) + episodio["tentativas"]
        if episodio["truncamentos"] is not None:
            resumo["truncamentos"] = (
                (resumo["truncamentos"] or 0) + episodio["truncamentos"])

        m4 = episodio["m4"]
        if m4["chamadas"] is not None:
            resumo["m4"]["chamadas"] = (
                (resumo["m4"]["chamadas"] or 0) + m4["chamadas"])
            resumo["m4"]["correcoes"] = (
                (resumo["m4"]["correcoes"] or 0) + (m4["correcoes"] or 0))

        for etapa, segundos in episodio["tempos"]["por_etapa"].items():
            _somar_tempo(resumo["tempo_s"]["por_etapa"], etapa, segundos)
        for provedor, segundos in episodio["tempos"]["por_provedor"].items():
            _somar_tempo(resumo["tempo_s"]["por_provedor"], provedor, segundos)

        comparacao = episodio["prechecagem"]
        pre = comparacao["prechecagem_mediana"]
        mp4 = comparacao["mp4_ocupacao"]
        if comparacao["concordam"] is not None:
            resumo["prechecagem"]["comparados"] += 1
            if comparacao["concordam"]:
                resumo["prechecagem"]["concordam"] += 1
            else:
                resumo["prechecagem"]["divergem"] += 1
        elif pre is None:
            resumo["prechecagem"]["sem_prechecagem"] += 1
        elif mp4 is None:
            resumo["prechecagem"]["sem_mp4"] += 1

    chamadas = resumo["m4"]["chamadas"]
    if chamadas:
        resumo["m4"]["taxa_correcao"] = round(
            (resumo["m4"]["correcoes"] or 0) / chamadas, 4)
    aprovados = resumo["aprovados"]
    resumo["custo_por_aprovado"] = {
        "aprovados": aprovados,
        "real_usd": (
            round(resumo["custo_real_usd"] / aprovados, 5)
            if aprovados and resumo["custo_real_usd"] is not None else None),
        "estimado_usd": (
            round(resumo["custo_estimado_usd"] / aprovados, 5)
            if aprovados and resumo["custo_estimado_usd"] is not None else None),
        "numerador_inclui_falhas": True,
        "valores_desconhecidos_nao_somados": True,
    }
    resumo["custo_por_aprovado_usd"] = resumo["custo_por_aprovado"]["real_usd"]
    erros = list(erros_raiz)
    for episodio in episodios:
        for erro in episodio["erros"]:
            erros.append({"slug": episodio["slug"], **erro})
    resumo["total_erros"] = len(erros)
    return {"resumo": resumo, "erros": erros}


def gerar_relatorio(
    out: str | Path, desde: date | None = None, ate: date | None = None,
) -> dict[str, Any]:
    raiz = Path(out)
    if not raiz.is_dir():
        raise FileNotFoundError(str(raiz))
    erros_raiz: list[dict[str, str]] = []
    cache_sha: dict[Path, str | None] = {}
    episodios: list[dict[str, Any]] = []
    ignorados_fora_do_filtro = 0

    for filho in sorted(raiz.iterdir(), key=lambda p: p.name):
        if filho.is_symlink() or not filho.is_dir():
            continue
        if filho.name in IGNORAR_DIRS:
            continue
        if not any((filho / nome).exists() for nome in ARTEFATOS):
            continue
        if not _passa_datas(filho.name, desde, ate):
            ignorados_fora_do_filtro += 1
            continue
        episodios.append(_analisar_diretorio(filho, cache_sha))

    nomes = {episodio["slug"] for episodio in episodios}
    for arquivo in sorted(raiz.glob("*" + SUFIXO_SIDECAR), key=lambda p: p.name):
        if arquivo.is_symlink() or not arquivo.is_file():
            continue
        slug = arquivo.name[: -len(SUFIXO_SIDECAR)]
        if slug in nomes:
            # Sidecar de staging preservado: o proprio diretorio ja guarda o custo.
            continue
        if not _passa_datas(slug, desde, ate):
            ignorados_fora_do_filtro += 1
            continue
        episodios.append(_analisar_sidecar(arquivo, erros_raiz))
        nomes.add(slug)

    totais = _totais(episodios, erros_raiz)
    return {
        "schema": SCHEMA,
        "gerado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "out": str(raiz),
        "somente_leitura": True,
        "filtro_datas": {
            "desde": desde.isoformat() if desde else None,
            "ate": ate.isoformat() if ate else None,
            "ignorados_fora_do_filtro": ignorados_fora_do_filtro,
        },
        "limiar_ocupacao": LIMIAR_OCUPACAO,
        **totais,
        "episodios": episodios,
    }


def _data_iso(valor: str) -> date:
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"data invalida: {valor!r}; use AAAA-MM-DD") from None


def _montar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Relatorio offline de custos/tempos/reprovacoes de um out.")
    parser.add_argument("out", help="diretorio out com os episodios")
    parser.add_argument("--desde", type=_data_iso, default=None,
                        help="data inicial (AAAA-MM-DD), filtrada pelo slug avulso")
    parser.add_argument("--ate", type=_data_iso, default=None,
                        help="data final (AAAA-MM-DD), filtrada pelo slug avulso")
    parser.add_argument("--saida", default=None,
                        help="grava o JSON neste arquivo alem do stdout")
    parser.add_argument("--indent", type=int, default=2,
                        help="indentacao do JSON impresso (padrao: 2)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _montar_parser()
    args = parser.parse_args(argv)
    if args.desde and args.ate and args.desde > args.ate:
        parser.error("--desde nao pode ser posterior a --ate")
    try:
        relatorio = gerar_relatorio(args.out, args.desde, args.ate)
    except FileNotFoundError:
        print("relatorio_custos: diretorio out inexistente", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"relatorio_custos: falha ao ler o out ({type(exc).__name__})",
              file=sys.stderr)
        return 2
    texto = json.dumps(
        relatorio, ensure_ascii=False, indent=max(0, args.indent))
    if args.saida:
        destino = Path(args.saida)
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(texto + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"relatorio_custos: falha ao gravar --saida ({type(exc).__name__})",
                  file=sys.stderr)
            return 2
    print(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
