"""Regressao offline: timeout por progresso em `_quadros` e recibo do portao (offline).

Cobre dois furos da revisao: (1) o timeout de `_quadros` nao pode contar o tempo
gasto pelo consumidor entre yields, so a falta de dados do subprocesso; (2) o
`verificar` precisa reprovar com recibo (NOT_MEASURED) quando `medir_render`
estoura `TimeoutExpired`, em vez de deixar a excecao escapar.
"""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dramamuse import medir_render as MODULO
from dramamuse import verificar


def _ffmpeg_falso(tmp_path: Path, corpo: str) -> Path:
    caminho = tmp_path / "ffmpeg_falso.py"
    caminho.write_text(f"#!{sys.executable}\n{corpo}")
    caminho.chmod(0o755)
    return caminho


def test_quadros_nao_penaliza_tempo_do_consumidor_entre_yields(tmp_path, monkeypatch):
    # Emite 3 quadros rapido; quem demora e o consumidor entre os yields.
    falso = _ffmpeg_falso(
        tmp_path,
        "import sys, time\n"
        "quadro = bytes([7]) * (16 * 16)\n"
        "for _ in range(3):\n"
        "    sys.stdout.buffer.write(quadro)\n"
        "    sys.stdout.buffer.flush()\n"
        "    time.sleep(0.02)\n",
    )
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))
    monkeypatch.setattr(MODULO, "TIMEOUT_S", 0.3)

    gerador = MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray")
    quadros = []
    for _ in range(3):
        quadros.append(next(gerador))
        time.sleep(0.45)  # > TIMEOUT_S: tempo de consumidor, nao de decode
    with pytest.raises(StopIteration):
        next(gerador)

    assert len(quadros) == 3
    assert all(quadro.size == (16, 16) and quadro.mode == "L" for quadro in quadros)


def test_quadros_timeout_por_falta_de_progresso_recolhe_processo(tmp_path, monkeypatch):
    # Trava no meio de um quadro: o timeout e por falta de dados, nao por total.
    falso = _ffmpeg_falso(
        tmp_path,
        "import sys, time\n"
        "sys.stdout.buffer.write(bytes([7]) * (16 * 16 // 2))\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(30)\n",
    )
    monkeypatch.setattr(MODULO, "FFMPEG", str(falso))
    monkeypatch.setattr(MODULO, "TIMEOUT_S", 0.3)

    original_popen = MODULO.subprocess.Popen
    processos = []

    def popen_registrado(*args, **kwargs):
        processo = original_popen(*args, **kwargs)
        processos.append(processo)
        return processo

    monkeypatch.setattr(MODULO.subprocess, "Popen", popen_registrado)

    inicio = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        list(MODULO._quadros(tmp_path / "video.mp4", "fps=1", 16, 16, pix_fmt="gray"))
    decorrido = time.monotonic() - inicio

    assert decorrido < 5.0
    assert len(processos) == 1
    assert processos[0].poll() is not None


def test_verificar_reprova_com_recibo_quando_medicao_estoura_timeout(tmp_path, monkeypatch):
    def _estourar(_video, *, duracao_s_hint=None, dimensoes_hint=None):
        raise subprocess.TimeoutExpired(["ffmpeg", "-i", "short.mp4"], 900.0)

    monkeypatch.setattr(MODULO, "metricas_do_portao", _estourar)

    checagens = verificar._checar_slideshow_remotion(str(tmp_path))

    assert len(checagens) == 1
    checagem = checagens[0]
    assert checagem.nome == "render_slideshow"
    assert checagem.ok is False
    assert checagem.estado == "NOT_MEASURED"
    assert "TimeoutExpired" in checagem.valor


def test_metricas_do_portao_propaga_timeout_sem_mascarar(tmp_path, monkeypatch):
    # O chamador recebe TimeoutExpired (nao CalledProcessError) para reprovar.
    monkeypatch.setattr(MODULO, "_exigir_ferramentas", lambda: ("ffmpeg", "ffprobe"))
    monkeypatch.setattr(MODULO, "_ffprobe", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("ffprobe nao deveria ser chamado")
    ))
    # Sem registro de montagem o portao cai no detector (`_tempos_scdet`), que
    # estoura: o TimeoutExpired precisa subir sem virar outra excecao.
    monkeypatch.setattr(MODULO, "cortes_da_montagem", lambda *a, **k: None)
    monkeypatch.setattr(
        MODULO,
        "_tempos_scdet",
        lambda *a, **k: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(["ffmpeg"], 900.0)
        ),
    )

    with pytest.raises(subprocess.TimeoutExpired):
        MODULO.metricas_do_portao(
            tmp_path / "short.mp4", duracao_s_hint=1.0, dimensoes_hint=(270, 480),
        )
