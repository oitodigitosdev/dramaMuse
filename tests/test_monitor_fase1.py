"""Testes do monitor da Fase 1 (`scripts/monitor_fase1.py`)."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "monitor_fase1.py"


def _carregar():
    spec = importlib.util.spec_from_file_location("monitor_fase1_teste", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _carregar()


def _gravar_snapshot(pasta: Path, nome: str, lido_em: str, posts: list[dict]) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / nome
    arq.write_text(
        json.dumps({"lido_em_brt": lido_em, "posts": posts}, ensure_ascii=False),
        encoding="utf-8",
    )
    return arq


def _post_tt(pub: str, views: int, watch: float, ret: float) -> dict:
    return {
        "rede": "tiktok",
        "publicado_brt": pub,
        "views": views,
        "watch_medio_s": watch,
        "retencao": ret,
    }


def test_monitor_detecta_abortar_cedo_em_3_posts_piores(tmp_path: Path):
    metricas = tmp_path / "metricas"
    _gravar_snapshot(
        metricas,
        "20261209T1200Z.json",
        "2026-12-09 09:00 BRT",
        [
            _post_tt("2026-12-05 08:30 BRT", 90, 3.0, 0.03),
            _post_tt("2026-12-05 21:00 BRT", 105, 3.5, 0.035),
            _post_tt("2026-12-06 08:30 BRT", 80, 3.2, 0.031),
        ],
    )
    res = MOD.avaliar_fase1(metricas, exp_desde="2026-12-05 08:30 BRT")
    assert res["status"] == "ABORTAR_CEDO"
    assert res["n_posts_tiktok"] == 3


def test_monitor_detecta_fase1_validada_e_subindo(tmp_path: Path):
    metricas = tmp_path / "metricas"
    _gravar_snapshot(
        metricas,
        "20261210T1100Z.json",
        "2026-12-10 08:00 BRT",
        [
            _post_tt("2026-12-05 08:30 BRT", 1400, 13.5, 0.36),
            _post_tt("2026-12-06 08:30 BRT", 1800, 15.0, 0.40),
            _post_tt("2026-12-07 08:30 BRT", 1200, 12.2, 0.34),
        ],
    )
    res = MOD.avaliar_fase1(metricas, exp_desde="2026-12-05 08:30 BRT")
    assert res["status"] == "FASE1_VALIDADA"

    metricas2 = tmp_path / "metricas2"
    _gravar_snapshot(
        metricas2,
        "20261210T1100Z.json",
        "2026-12-10 08:00 BRT",
        [
            _post_tt("2026-12-05 08:30 BRT", 450, 7.5, 0.12),
            _post_tt("2026-12-06 08:30 BRT", 500, 8.0, 0.14),
            _post_tt("2026-12-07 08:30 BRT", 420, 7.2, 0.11),
        ],
    )
    res2 = MOD.avaliar_fase1(metricas2, exp_desde="2026-12-05 08:30 BRT")
    assert res2["status"] == "SUBINDO"


def test_monitor_parado_sem_snapshot(tmp_path: Path):
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    res = MOD.avaliar_fase1(vazio)
    assert res["status"] == "PARADO"


def test_monitor_cli_notifica_via_avisar_e_deduplica(tmp_path: Path):
    metricas = tmp_path / "metricas"
    _gravar_snapshot(
        metricas,
        "20261209T1200Z.json",
        "2026-12-09 09:00 BRT",
        [
            _post_tt("2026-12-05 08:30 BRT", 95, 3.0, 0.03),
            _post_tt("2026-12-05 21:00 BRT", 100, 3.1, 0.031),
            _post_tt("2026-12-06 08:30 BRT", 88, 2.9, 0.029),
        ],
    )
    log_avisos = tmp_path / "avisos.log"
    avisar_fake = tmp_path / "avisar.sh"
    avisar_fake.write_text(
        f"#!/usr/bin/env bash\necho \"CANAL=$1\" >> {log_avisos}\ncat >> {log_avisos}\necho '---' >> {log_avisos}\n",
        encoding="utf-8",
    )
    avisar_fake.chmod(avisar_fake.stat().st_mode | stat.S_IEXEC)

    estado = tmp_path / "estado.json"
    saida = tmp_path / "relatorio.json"
    env = {
        **os.environ,
        "DRAMAMUSE_AVISO": "1",
        "DRAMAMUSE_AVISAR": str(avisar_fake),
        "DRAMAMUSE_AVISO_CANAL": "dramamuse-avisos",
    }
    cmd = [
        sys.executable, str(SCRIPT),
        "--metricas", str(metricas),
        "--exp-desde", "2026-12-05 08:30 BRT",
        "--estado", str(estado),
        "--saida", str(saida),
        "--notificar",
        "--strict",
    ]

    r1 = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert r1.returncode == 2
    assert "ABORTAR_CEDO" in r1.stdout
    assert saida.is_file()
    texto_log_1 = log_avisos.read_text(encoding="utf-8")
    assert "CANAL=dramamuse-avisos" in texto_log_1
    assert "[dramaMuse Fase 1] ABORTAR_CEDO" in texto_log_1
    assert texto_log_1.count("---") == 1

    # Segunda execucao com mesmo snapshot/status nao repete o aviso
    r2 = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert r2.returncode == 2
    assert log_avisos.read_text(encoding="utf-8").count("---") == 1


def test_monitor_le_schema_real_buffer_metricas_e_calcula_retencao(tmp_path: Path):
    metricas = tmp_path / "metricas"
    out = tmp_path / "out"
    for i, (views, watch, dur) in enumerate(((150, 4.5, 90.0), (140, 4.2, 100.0), (130, 4.0, 100.0)), 1):
        ep = f"avulso-2026-12-0{i}-manha"
        (out / ep).mkdir(parents=True)
        (out / ep / "manifesto.json").write_text(
            json.dumps({"duracao_narracao_s": dur}), encoding="utf-8",
        )
        (out / ep / "verificacao.json").write_text(json.dumps({"ok": True}), encoding="utf-8")

    _gravar_snapshot(
        metricas,
        "20261209T1200Z.json",
        "2026-12-09 09:00 BRT",
        [
            {
                "episodio": "avulso-2026-12-01-manha",
                "rede": "tiktok",
                "publicado_brt": "2026-12-05 08:30 BRT",
                "buffer_metricas": {"views": 150, "averageTimeWatched": 4.5},
            },
            {
                "episodio": "avulso-2026-12-02-manha",
                "rede": "tiktok",
                "publicado_brt": "2026-12-06 08:30 BRT",
                "buffer_metricas": {"views": 140, "averageTimeWatched": 4.2},
            },
            {
                "episodio": "avulso-2026-12-03-manha",
                "rede": "tiktok",
                "publicado_brt": "2026-12-07 08:30 BRT",
                "buffer_metricas": {"views": 130, "averageTimeWatched": 4.0},
            },
        ],
    )
    res = MOD.avaliar_fase1(metricas, out_dir=out, exp_desde="2026-12-05 08:30 BRT")
    assert res["n_posts_tiktok"] == 3
    assert res["mediana_views"] == 140.0
    assert res["mediana_watch_s"] == 4.2
    assert abs(res["mediana_retencao"] - 0.042) < 1e-6
