#!/usr/bin/env python3
"""Monitor da Fase 1 do dramaMuse: mede se os experimentos estao funcionando e avisa.

Uso:

    .venv/bin/python scripts/monitor_fase1.py \\
        --metricas /root/hermes-work/dramamuse-metricas \\
        --out /projetos/dramaMuse-dados/out \\
        --exp-desde "2026-12-05 08:30 BRT" \\
        --estado /root/hermes-work/monitor-fase1-estado.json \\
        --notificar

Classifica a Fase 1 em um status unico:
- FASE1_VALIDADA: bateu a meta (views >= 1000 e (watch >= 12s ou retencao >= 35%))
- SUBINDO: melhorou em >= 1 metrica sem piorar a outra (abaixo da meta ainda)
- AGUARDANDO: menos de 3 posts TikTok >= 48 h desde --exp-desde
- ABORTAR_CEDO: 3 a 5 posts >= 48 h e ambas as metricas abaixo da base (early stopping)
- REPROVAR: >= 6 posts >= 48 h e ambas as metricas abaixo da base
- PARADO: sem snapshot de metricas ou sem episodio aprovado/agendado recente

Com `--notificar`, envia resumo via `dramamuse.aviso.enviar` (Slack/Telegram via
`avisar.sh`) apenas quando o status ou snapshot muda (ou com `--forcar-aviso`).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any, Sequence

EARLY_STOPPING_MIN_POSTS = 3
EXPERIMENTO_MIN_POSTS = 6
FASE1_META_WATCH_S = 12.0
FASE1_META_RETENCAO = 0.35
FASE1_META_VIEWS = 1000
BASE_WATCH_PADRAO = 4.2
BASE_RETENCAO_PADRAO = 0.0425
BASE_VIEWS_PADRAO = 137

FLAGS_FASE1 = (
    "DRAMAMUSE_EDICAO_IMPACTO",
    "DRAMAMUSE_ESTILO",
    "DRAMAMUSE_VOZ_EQ",
    "DRAMAMUSE_GANCHO_SOBREVIVENCIA",
)

_RE_DATA = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?")
_RE_SNAPSHOT = re.compile(r"^\d{8}T\d{4}Z\.json$")


def _numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        n = float(valor)
    elif isinstance(valor, str):
        try:
            n = float(valor.strip().replace(",", "."))
        except ValueError:
            return None
    else:
        return None
    return n if math.isfinite(n) else None


def parse_data_brt(valor: Any) -> datetime | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    m = _RE_DATA.search(valor.strip())
    if not m:
        return None
    ano, mes, dia, hora, minuto, seg = m.groups()
    try:
        return datetime(int(ano), int(mes), int(dia), int(hora), int(minuto), int(seg or 0))
    except ValueError:
        return None


def _ler_json(caminho: Path) -> Any:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def escolher_snapshot(pasta: Path) -> Path | None:
    if not pasta.is_dir():
        return None
    candidatos = [
        p for p in pasta.glob("*.json")
        if p.is_file() and _RE_SNAPSHOT.match(p.name)
    ]
    return max(candidatos, key=lambda p: p.name) if candidatos else None


def _duracao_episodio(out_dir: Path | None, episodio: Any) -> float | None:
    """Le `duracao_narracao_s` ou soma de `tomadas` em `out/<episodio>/manifesto.json`."""
    if out_dir is None or not isinstance(episodio, str) or not episodio.strip():
        return None
    manifesto = _ler_json(out_dir / episodio.strip() / "manifesto.json")
    if not isinstance(manifesto, dict):
        return None
    dur = _numero(manifesto.get("duracao_narracao_s"))
    if dur is not None and dur > 0:
        return dur
    tomadas = manifesto.get("tomadas")
    if isinstance(tomadas, list) and tomadas:
        soma = sum(_numero(t.get("duracao_s")) or 0.0 for t in tomadas if isinstance(t, dict))
        if soma > 0:
            return soma
    return None


def _extrair_metricas_tiktok(post: dict[str, Any], out_dir: Path | None) -> tuple[float | None, float | None, float | None]:
    """Extrai (watch_s, retencao, views) do post plano ou de `buffer_metricas`."""
    bm = post.get("buffer_metricas") if isinstance(post.get("buffer_metricas"), dict) else {}
    watch = _numero(post.get("watch_medio_s"))
    if watch is None:
        watch = _numero(bm.get("averageTimeWatched"))
    views = _numero(post.get("views"))
    if views is None:
        views = _numero(bm.get("views"))
    ret = _numero(post.get("retencao"))
    if ret is None and watch is not None:
        dur = _duracao_episodio(out_dir, post.get("episodio"))
        if dur is not None and dur > 0:
            ret = watch / dur
    return watch, ret, views


def _mediana(valores: list[float]) -> float | None:
    return float(median(valores)) if valores else None


def checar_saude_out(out_dir: Path | None, *, agora: datetime | None = None,
                     max_horas_sem_ep: float = 36.0) -> dict[str, Any]:
    """Confere episodios `avulso-*` recentes em `out/`: aprovados e agendados."""
    if out_dir is None or not out_dir.is_dir():
        return {"ok": True, "ultimo_episodio": None, "aprovados_recentes": 0,
                "agendados_recentes": 0, "aviso": None}
    ref = agora or datetime.now()
    limite = ref - timedelta(hours=max_horas_sem_ep)
    pastas = sorted(
        (p for p in out_dir.iterdir() if p.is_dir() and p.name.startswith("avulso-")),
        key=lambda p: p.name,
        reverse=True,
    )
    if not pastas:
        return {"ok": False, "ultimo_episodio": None, "aprovados_recentes": 0,
                "agendados_recentes": 0, "aviso": "nenhum episodio avulso-* em out/"}

    aprovados = 0
    agendados = 0
    for pasta in pastas[:10]:
        mtime = datetime.fromtimestamp(pasta.stat().st_mtime)
        if mtime < limite:
            continue
        verif = _ler_json(pasta / "verificacao.json")
        if isinstance(verif, dict) and verif.get("ok") is True:
            aprovados += 1
        journal = _ler_json(pasta / "journal_publicacao.json")
        if isinstance(journal, dict):
            estado = str(journal.get("resumo") or journal.get("estado") or "").lower()
            if estado in {"agendado", "publicado", "sent", "ok"}:
                agendados += 1

    aviso = None
    if aprovados == 0 and agendados == 0:
        aviso = f"nenhum episodio aprovado ou agendado nas ultimas {max_horas_sem_ep:g}h"
    return {
        "ok": aviso is None,
        "ultimo_episodio": pastas[0].name,
        "aprovados_recentes": aprovados,
        "agendados_recentes": agendados,
        "aviso": aviso,
    }


def flags_ativas() -> dict[str, str]:
    """Devolve as variaveis de experimento da Fase 1 definidas no ambiente."""
    return {k: v for k in FLAGS_FASE1 if (v := os.getenv(k, "").strip())}


def avaliar_fase1(
    pasta_metricas: Path,
    *,
    out_dir: Path | None = None,
    min_horas: float = 48.0,
    exp_desde: str | None = None,
    base_watch_s: float = BASE_WATCH_PADRAO,
    base_retencao: float = BASE_RETENCAO_PADRAO,
    agora: datetime | None = None,
) -> dict[str, Any]:
    """Le o snapshot mais recente e devolve o diagnostico completo da Fase 1."""
    saude = checar_saude_out(out_dir, agora=agora)
    snapshot = escolher_snapshot(pasta_metricas)
    if snapshot is None:
        return {
            "status": "PARADO",
            "motivo": f"nenhum snapshot YYYYMMDDTHHMMZ.json em {pasta_metricas}",
            "snapshot": None,
            "lido_em": None,
            "n_posts_tiktok": 0,
            "mediana_watch_s": None,
            "mediana_retencao": None,
            "mediana_views": None,
            "base_watch_s": base_watch_s,
            "base_retencao": base_retencao,
            "saude_out": saude,
            "flags": flags_ativas(),
        }

    dados = _ler_json(snapshot)
    if not isinstance(dados, dict):
        return {
            "status": "PARADO",
            "motivo": f"snapshot invalido: {snapshot.name}",
            "snapshot": snapshot.name,
            "lido_em": None,
            "n_posts_tiktok": 0,
            "mediana_watch_s": None,
            "mediana_retencao": None,
            "mediana_views": None,
            "base_watch_s": base_watch_s,
            "base_retencao": base_retencao,
            "saude_out": saude,
            "flags": flags_ativas(),
        }

    lido_str = dados.get("lido_em_brt")
    lido = parse_data_brt(lido_str)
    inicio = parse_data_brt(exp_desde) if exp_desde else None
    if exp_desde and inicio is None:
        raise ValueError(f"--exp-desde invalido: {exp_desde!r}")

    posts = dados.get("posts") if isinstance(dados.get("posts"), list) else []
    watches: list[float] = []
    retencoes: list[float] = []
    views: list[float] = []
    n_validos = 0

    for post in posts:
        if not isinstance(post, dict):
            continue
        if str(post.get("rede") or "").strip().lower() != "tiktok":
            continue
        pub = parse_data_brt(post.get("publicado_brt"))
        if pub is None:
            continue
        if lido is not None and (lido - pub).total_seconds() / 3600.0 < min_horas:
            continue
        if inicio is not None and pub < inicio:
            continue
        n_validos += 1
        w, r, v = _extrair_metricas_tiktok(post, out_dir)
        if w is not None:
            watches.append(w)
        if r is not None:
            retencoes.append(r)
        if v is not None:
            views.append(v)

    med_w = _mediana(watches)
    med_r = _mediana(retencoes)
    med_v = _mediana(views)

    pior_ambas = (
        med_w is not None and med_r is not None
        and med_w < base_watch_s and med_r < base_retencao
    )
    melhor_sem_piorar = (
        med_w is not None and med_r is not None
        and ((med_w > base_watch_s and med_r >= base_retencao)
             or (med_r > base_retencao and med_w >= base_watch_s))
    )
    meta_batida = bool(
        n_validos >= EARLY_STOPPING_MIN_POSTS
        and med_v is not None and med_v >= FASE1_META_VIEWS
        and ((med_w is not None and med_w >= FASE1_META_WATCH_S)
             or (med_r is not None and med_r >= FASE1_META_RETENCAO))
    )

    if not saude["ok"] and n_validos == 0:
        status = "PARADO"
        motivo = str(saude["aviso"])
    elif meta_batida:
        status = "FASE1_VALIDADA"
        motivo = "meta da Fase 1 atingida; pronto para escalar para a Fase 2"
    elif n_validos < EARLY_STOPPING_MIN_POSTS:
        status = "AGUARDANDO"
        motivo = f"{n_validos}/{EARLY_STOPPING_MIN_POSTS} posts TikTok com >={min_horas:g}h"
    elif n_validos < EXPERIMENTO_MIN_POSTS:
        if pior_ambas:
            status = "ABORTAR_CEDO"
            motivo = "early stopping: 3+ posts abaixo da linha de base em watch e retencao"
        elif melhor_sem_piorar:
            status = "SUBINDO"
            motivo = f"sinal positivo em {n_validos}/{EXPERIMENTO_MIN_POSTS} posts; seguir ate 6"
        else:
            status = "AGUARDANDO"
            motivo = f"empatado em {n_validos}/{EXPERIMENTO_MIN_POSTS} posts; seguir ate 6"
    else:
        if pior_ambas:
            status = "REPROVAR"
            motivo = "6+ posts abaixo da linha de base em watch e retencao; reverter"
        elif melhor_sem_piorar:
            status = "SUBINDO"
            motivo = "melhorou sobre a linha de base; manter e partir para o proximo salto"
        else:
            status = "AGUARDANDO"
            motivo = "empate com a linha de base em 6+ posts; manter e testar proximo salto"

    return {
        "status": status,
        "motivo": motivo,
        "snapshot": snapshot.name,
        "lido_em": lido_str,
        "exp_desde": exp_desde,
        "n_posts_tiktok": n_validos,
        "mediana_watch_s": med_w,
        "mediana_retencao": med_r,
        "mediana_views": med_v,
        "base_watch_s": base_watch_s,
        "base_retencao": base_retencao,
        "saude_out": saude,
        "flags": flags_ativas(),
    }


def _fmt_s(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:.1f}s".replace(".", ",")


def _fmt_pct(valor: float | None) -> str:
    return "—" if valor is None else f"{valor * 100:.2f}%".replace(".", ",")


def _fmt_int(valor: float | None) -> str:
    return "—" if valor is None else f"{round(valor)}"


def formatar_mensagem(relatorio: dict[str, Any]) -> str:
    """Resumo curto para terminal, Slack ou Telegram."""
    linhas = [
        f"[dramaMuse Fase 1] {relatorio['status']} — {relatorio['motivo']}",
        (
            f"TikTok (n={relatorio['n_posts_tiktok']}): "
            f"watch {_fmt_s(relatorio['mediana_watch_s'])} "
            f"(base {_fmt_s(relatorio['base_watch_s'])}, meta 12,0s) | "
            f"retencao {_fmt_pct(relatorio['mediana_retencao'])} "
            f"(base {_fmt_pct(relatorio['base_retencao'])}, meta 35%) | "
            f"views {_fmt_int(relatorio['mediana_views'])} (meta 1000)"
        ),
    ]
    saude = relatorio.get("saude_out") or {}
    if saude.get("aviso"):
        linhas.append(f"Alerta operacional: {saude['aviso']}")
    if relatorio.get("flags"):
        flags_txt = ", ".join(f"{k}={v}" for k, v in sorted(relatorio["flags"].items()))
        linhas.append(f"Flags ativas: {flags_txt}")
    if relatorio.get("snapshot"):
        linhas.append(f"Snapshot: {relatorio['snapshot']}")
    return "\n".join(linhas)


def _deve_notificar(relatorio: dict[str, Any], estado_path: Path | None,
                    forcar: bool) -> bool:
    if forcar:
        return True
    if estado_path is None:
        return True
    anterior = _ler_json(estado_path)
    chave_atual = {
        "status": relatorio["status"],
        "snapshot": relatorio["snapshot"],
        "n_posts_tiktok": relatorio["n_posts_tiktok"],
    }
    return anterior != chave_atual


def _gravar_json(caminho: Path, dados: dict[str, Any]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, caminho)


def _enviar_aviso(mensagem: str) -> bool:
    # Importa dramamuse.aviso do pacote instalado ou do src/ local.
    raiz = Path(__file__).resolve().parents[1]
    src = str(raiz / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from dramamuse import aviso
    return aviso.enviar(mensagem)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Monitor da Fase 1 do dramaMuse (offline + aviso opcional via avisar.sh)."
    )
    parser.add_argument("--metricas", required=True, type=Path,
                        help="pasta dos snapshots YYYYMMDDTHHMMZ.json")
    parser.add_argument("--out", type=Path, default=None,
                        help="pasta out/ dos episodios para checar saude operacional")
    parser.add_argument("--min-horas", type=float, default=48.0,
                        help="idade minima do post em horas (padrao: 48)")
    parser.add_argument("--exp-desde", default=None,
                        help="data/hora BRT do inicio do experimento ativo")
    parser.add_argument("--base-watch", type=float, default=BASE_WATCH_PADRAO)
    parser.add_argument("--base-retencao", type=float, default=BASE_RETENCAO_PADRAO)
    parser.add_argument("--saida", type=Path, default=None,
                        help="arquivo JSON onde salvar o diagnostico")
    parser.add_argument("--estado", type=Path, default=None,
                        help="arquivo de deduplicacao para nao repetir aviso igual")
    parser.add_argument("--notificar", action="store_true",
                        help="envia aviso via dramamuse.aviso (Slack/Telegram)")
    parser.add_argument("--forcar-aviso", action="store_true",
                        help="envia aviso mesmo se o estado nao mudou")
    parser.add_argument("--strict", action="store_true",
                        help="sai com codigo 2 em ABORTAR_CEDO, REPROVAR ou PARADO")
    args = parser.parse_args(argv)

    try:
        relatorio = avaliar_fase1(
            args.metricas,
            out_dir=args.out,
            min_horas=args.min_horas,
            exp_desde=args.exp_desde,
            base_watch_s=args.base_watch,
            base_retencao=args.base_retencao,
        )
    except ValueError as erro:
        print(f"monitor_fase1: {erro}", file=sys.stderr)
        return 1

    mensagem = formatar_mensagem(relatorio)
    print(mensagem)

    if args.saida is not None:
        _gravar_json(args.saida, relatorio)

    if args.notificar and _deve_notificar(relatorio, args.estado, args.forcar_aviso):
        entregue = _enviar_aviso(mensagem)
        if entregue and args.estado is not None:
            _gravar_json(args.estado, {
                "status": relatorio["status"],
                "snapshot": relatorio["snapshot"],
                "n_posts_tiktok": relatorio["n_posts_tiktok"],
            })

    if args.strict and relatorio["status"] in {"ABORTAR_CEDO", "REPROVAR", "PARADO"}:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
