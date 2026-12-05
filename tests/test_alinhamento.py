"""Testes offline do alinhamento Whisper, integracao no TTS Gemini, verificador e relegendar."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from dramamuse import alinhamento, audiovisual, subs, tts, verificar
from dramamuse.audiovisual import PoliticaAV


@pytest.fixture(autouse=True)
def alinhamento_ligado(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_ALINHAR_WHISPER", raising=False)


def _preparar_modelo(tmp_path: Path, monkeypatch, modelo: str = "base.en",
                     *, usar_xdg: bool = False) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    if usar_xdg:
        xdg = tmp_path / "xdg-cache"
        monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
        pasta = xdg / "whisper"
    else:
        monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
        pasta = tmp_path / ".cache" / "whisper"
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / f"{modelo}.pt"
    arq.write_bytes(b"modelo-fake")
    return arq


def _audio_sintetico(destino: Path, partes: list[tuple[str, float]]) -> Path:
    entradas, rotulos = [], []
    for i, (tipo, dur) in enumerate(partes):
        fonte = ("anullsrc=r=24000:cl=mono" if tipo == "silencio"
                 else "sine=f=330:r=24000")
        entradas += ["-f", "lavfi", "-i", f"{fonte}:d={dur}"]
        rotulos.append(f"[{i}:a]")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex",
         "".join(rotulos) + f"concat=n={len(partes)}:v=0:a=1[out]",
         "-map", "[out]", "-c:a", "pcm_s16le", "-f", "wav", str(destino)],
        check=True,
    )
    return destino


def _simular_whisper(monkeypatch, payload_por_stem: dict, *, returncode: int = 0,
                     chamadas: list[tuple[list[str], dict]] | None = None,
                     erro: Exception | None = None):
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if Path(str(cmd[0])).name in ("ffprobe", "ffmpeg"):
            return real_run(cmd, *args, **kwargs)
        if chamadas is not None:
            chamadas.append((list(cmd), dict(kwargs)))
        if erro is not None:
            raise erro
        if returncode == 0 and "--output_dir" in cmd:
            outdir = Path(cmd[cmd.index("--output_dir") + 1])
            audios = []
            for arg in cmd[1:]:
                if str(arg).startswith("--"):
                    break
                audios.append(Path(arg))
            for audio in audios:
                if "segments" in payload_por_stem:
                    dados = payload_por_stem
                else:
                    dados = payload_por_stem.get(audio.stem)
                if dados is not None:
                    (outdir / f"{audio.stem}.json").write_text(
                        json.dumps(dados), encoding="utf-8"
                    )
        return subprocess.CompletedProcess(cmd, returncode, stdout="", stderr="")

    monkeypatch.setattr(alinhamento.subprocess, "run", fake_run)


def test_casamento_exato(tmp_path, monkeypatch):
    modelo_arq = _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala-01.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[tuple[list[str], dict]] = []
    payload = {
        "segments": [{
            "start": 0.0,
            "end": 1.6,
            "words": [
                {"word": " Don't", "start": 0.12, "end": 0.45},
                {"word": " open", "start": 0.48, "end": 0.80},
                {"word": " the", "start": 0.82, "end": 0.95},
                {"word": " door!", "start": 1.00, "end": 1.45},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload, chamadas=chamadas)

    marcas = alinhamento.alinhar_palavras("Don\u2019t open the door.", str(audio))

    assert marcas == [
        {"word": "Don\u2019t", "start_ms": 120, "end_ms": 450},
        {"word": "open", "start_ms": 480, "end_ms": 800},
        {"word": "the", "start_ms": 820, "end_ms": 950},
        {"word": "door.", "start_ms": 1000, "end_ms": 1450},
    ]
    assert len(chamadas) == 1
    cmd, kw = chamadas[0]
    assert cmd[0] == "/fake/whisper"
    assert cmd[1] == str(audio)
    assert cmd[cmd.index("--model_dir") + 1] == str(modelo_arq.parent)
    assert kw["timeout"] == alinhamento.TIMEOUT_WHISPER_S == 900
    for flag in ("--model", "base.en", "--model_dir", "--language", "en",
                 "--word_timestamps", "True", "--output_format", "json",
                 "--fp16", "False", "--output_dir"):
        assert flag in cmd


def test_normalizacao_acentos_e_peso_numeros(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    assert alinhamento._normalizar("Silb\u00f3n!") == "silbon"
    assert alinhamento._peso_palavra("1920") == 4

    payload = {
        "segments": [{
            "start": 0.0,
            "end": 2.0,
            "words": [
                {"word": " Silbon", "start": 0.10, "end": 0.40},
                {"word": " walked", "start": 0.45, "end": 0.70},
                {"word": " foo", "start": 0.80, "end": 1.00},
                {"word": " bar", "start": 1.10, "end": 1.40},
                {"word": " night", "start": 1.50, "end": 1.90},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload)
    # Lacuna [700, 1500] (800 ms) dividida entre "in" (2) e "1920" (4) -> ~266 ms / ~534 ms
    marcas = alinhamento.alinhar_palavras("Silb\u00f3n walked in 1920 night", str(audio))
    assert marcas is not None
    assert marcas[0] == {"word": "Silb\u00f3n", "start_ms": 100, "end_ms": 400}
    assert marcas[2] == {"word": "in", "start_ms": 700, "end_ms": 966}
    assert marcas[3] == {"word": "1920", "start_ms": 966, "end_ms": 1500}


def test_palavra_errada_interpolada_entre_vizinhas_e_bordas(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "cena.wav"
    audio.write_bytes(b"nao-audio")

    payload = {
        "segments": [{
            "start": 0.0,
            "end": 2.0,
            "words": [
                {"word": " the", "start": 0.10, "end": 0.20},
                {"word": " weird", "start": 0.25, "end": 0.55},
                {"word": " giant", "start": 0.60, "end": 1.30},
                {"word": " shadow", "start": 1.40, "end": 1.70},
                {"word": " falls", "start": 1.72, "end": 1.95},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload)

    marcas = alinhamento.alinhar_palavras("the tiny enormous shadow falls", str(audio))

    assert marcas is not None
    assert [m["word"] for m in marcas] == ["the", "tiny", "enormous", "shadow", "falls"]
    assert marcas[0] == {"word": "the", "start_ms": 100, "end_ms": 200}
    assert marcas[1] == {"word": "tiny", "start_ms": 200, "end_ms": 600}
    assert marcas[2] == {"word": "enormous", "start_ms": 600, "end_ms": 1400}
    assert marcas[3] == {"word": "shadow", "start_ms": 1400, "end_ms": 1700}
    assert marcas[4] == {"word": "falls", "start_ms": 1720, "end_ms": 1950}

    payload_bordas = {
        "segments": [{
            "start": 0.0,
            "end": 2.2,
            "words": [
                {"word": " foo", "start": 0.05, "end": 0.25},
                {"word": " old", "start": 0.30, "end": 0.60},
                {"word": " wooden", "start": 0.65, "end": 1.10},
                {"word": " door", "start": 1.15, "end": 1.50},
                {"word": " bar", "start": 1.60, "end": 1.90},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload_bordas)
    marcas_bordas = alinhamento.alinhar_palavras("that old wooden door creaked", str(audio))
    assert marcas_bordas is not None
    assert marcas_bordas[0] == {"word": "that", "start_ms": 0, "end_ms": 300}
    assert marcas_bordas[-1] == {"word": "creaked", "start_ms": 1500, "end_ms": 2200}
    assert all(
        a["end_ms"] <= b["start_ms"]
        for a, b in zip(marcas_bordas[:-1], marcas_bordas[1:], strict=True)
    )


def test_alinhar_respeita_duracao_real_monotonicidade_e_travessao(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = _audio_sintetico(tmp_path / "real.wav", [("tom", 2.0)])

    payload = {
        "segments": [{
            "start": 0.0,
            "end": 1.4,
            "words": [
                {"word": " hello", "start": 0.10, "end": 0.55},
                {"word": " world", "start": 0.50, "end": 1.20},
                {"word": " noise", "start": 1.30, "end": 1.40},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload)

    marcas = alinhamento.alinhar_palavras("hello \u2014 world tonight", str(audio))

    assert marcas is not None
    assert [m["word"] for m in marcas] == ["hello", "\u2014", "world", "tonight"]
    assert marcas[0] == {"word": "hello", "start_ms": 100, "end_ms": 550}
    # Travessao recebe duracao minima sem quebrar a ordem nem sobrepor world
    assert marcas[1]["start_ms"] == 550
    assert marcas[1]["end_ms"] - marcas[1]["start_ms"] >= alinhamento.DURACAO_MINIMA_PALAVRA_MS
    assert marcas[2]["start_ms"] >= marcas[1]["end_ms"]
    assert marcas[2]["end_ms"] == 1200
    assert marcas[3]["start_ms"] == 1200
    assert marcas[3]["end_ms"] == pytest.approx(2000, abs=30)
    assert all(
        0 <= a["start_ms"] < a["end_ms"] <= b["start_ms"]
        for a, b in zip(marcas[:-1], marcas[1:], strict=True)
    )


def test_duracao_minima_integrado_ass_casos_criticos(tmp_path, monkeypatch):
    """Casos que antes quebravam subs._planejar geram SRT/ASS sem ValueError."""
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = _audio_sintetico(tmp_path / "casos.wav", [("tom", 2.0)])
    dur_ms = int(round(tts.duracao_audio(str(audio)) * 1000))

    casos = [
        (
            "something extraordinary whispered underneath the floorboards",
            [
                {"word": " something", "start": 0.10, "end": 0.50},
                {"word": " extraordinary", "start": 0.52, "end": 0.52},  # start == end
                {"word": " whispered", "start": 0.51, "end": 0.52},      # recuo + 10ms
                {"word": " underneath", "start": 0.515, "end": 0.53},    # sobreposta
                {"word": " the", "start": 0.60, "end": 0.61},            # 10ms
            ],
        ),
        (
            "something extraordinary disappeared",
            [
                {"word": " something", "start": 0.10, "end": 1.00},
                {"word": " extraordinary", "start": 1.00, "end": 2.50},  # termina apos dur_ms; ultima palavra fica apos dur_ms
            ],
        ),
        (
            "shadows lingered behind",
            [
                {"word": " shadows", "start": 0.10, "end": 1.20},
                {"word": " lingered", "start": 1.10, "end": 2.00},       # ancora sobreposta ate dur_ms; ultima sem espaco
            ],
        ),
    ]

    for idx, (fala, words) in enumerate(casos):
        _simular_whisper(monkeypatch, {"segments": [{"start": 0.0, "end": 2.0, "words": words}]})
        marcas = alinhamento.alinhar_palavras(fala, str(audio))
        assert marcas is not None
        assert len(marcas) == len(fala.split())
        assert marcas[-1]["end_ms"] <= dur_ms
        for m in marcas:
            assert m["end_ms"] - m["start_ms"] >= alinhamento.DURACAO_MINIMA_PALAVRA_MS
        for a, b in zip(marcas[:-1], marcas[1:], strict=True):
            assert a["end_ms"] <= b["start_ms"]
        frases = subs.eventos_de_frases([{"inicio": 0.0, "fim": dur_ms / 1000.0, "palavras": marcas}])
        ass_path = subs.escrever_ass(frases, str(tmp_path / f"caso-{idx}.ass"))
        assert Path(ass_path).is_file()


def test_marcas_invalidas_caem_no_estimado(tmp_path, capsys):
    audio = _audio_sintetico(tmp_path / "fala-01.wav", [("tom", 1.2)])
    invalidas = [
        {"word": "something", "start_ms": 0, "end_ms": 600},
        {"word": "extraordinary", "start_ms": 600, "end_ms": 1190},
        {"word": "disappeared", "start_ms": 1191, "end_ms": 1195},  # bloco dividido < 20ms
    ]
    marcas, origem = tts._resolver_marcas_cena(
        "something extraordinary disappeared", str(audio),
        tts.duracao_audio(str(audio)), invalidas)
    assert origem == "estimated_acoustic_distribution"
    assert [m["word"] for m in marcas] == ["something", "extraordinary", "disappeared"]
    assert "Aviso:" in capsys.readouterr().out


def test_fracao_baixa_retorna_none(tmp_path, monkeypatch, capsys):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    payload = {
        "segments": [{
            "start": 0.0,
            "end": 1.5,
            "words": [
                {"word": " one", "start": 0.1, "end": 0.3},
                {"word": " wrong", "start": 0.4, "end": 0.6},
                {"word": " words", "start": 0.7, "end": 0.9},
                {"word": " here", "start": 1.0, "end": 1.2},
                {"word": " five", "start": 1.2, "end": 1.4},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload)

    assert alinhamento.alinhar_palavras("one two three four five", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out


def test_binario_ausente_retorna_none(tmp_path, monkeypatch, capsys):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.delenv("DRAMAMUSE_WHISPER", raising=False)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: None)
    monkeypatch.setattr(alinhamento, "_CANDIDATOS_WHISPER", ())
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[tuple[list[str], dict]] = []
    _simular_whisper(monkeypatch, {}, chamadas=chamadas)

    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert chamadas == []
    assert "Aviso:" in capsys.readouterr().out

    monkeypatch.setenv("DRAMAMUSE_WHISPER", str(tmp_path / "nao-existe-whisper"))
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert chamadas == []


def test_binario_whisper_fallback_cron_path(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_WHISPER", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))

    # Simula ambiente cron onde shutil.which("whisper") retorna None
    local_sys = tmp_path / "usr_local_bin_whisper"
    local_sys.write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(local_sys, 0o755)

    local_home_dir = tmp_path / ".local" / "bin"
    local_home_dir.mkdir(parents=True)
    local_home = local_home_dir / "whisper"
    local_home.write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(local_home, 0o644)  # nao executavel ainda

    monkeypatch.setattr(
        alinhamento,
        "_CANDIDATOS_WHISPER",
        (local_sys, Path("~/.local/bin/whisper")),
    )
    assert alinhamento._binario_whisper() == str(local_sys)

    # Sem o binario de sistema, cai em ~/.local/bin/whisper apenas se executavel
    local_sys.unlink()
    assert alinhamento._binario_whisper() is None
    os.chmod(local_home, 0o755)
    assert alinhamento._binario_whisper() == str(local_home)

    # DRAMAMUSE_WHISPER tem precedencia
    custom = tmp_path / "custom-whisper"
    custom.write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(custom, 0o755)
    monkeypatch.setenv("DRAMAMUSE_WHISPER", str(custom))
    assert alinhamento._binario_whisper() == str(custom)


def test_cache_modelo_xdg_e_model_dir(tmp_path, monkeypatch):
    modelo_xdg = _preparar_modelo(tmp_path, monkeypatch, usar_xdg=True)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala-01.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[tuple[list[str], dict]] = []
    payload = {
        "segments": [{
            "start": 0.0,
            "end": 1.0,
            "words": [
                {"word": " hello", "start": 0.1, "end": 0.4},
                {"word": " world", "start": 0.5, "end": 0.9},
            ],
        }]
    }
    _simular_whisper(monkeypatch, payload, chamadas=chamadas)

    marcas = alinhamento.alinhar_palavras("hello world", str(audio))
    assert marcas is not None
    cmd, _ = chamadas[0]
    assert cmd[cmd.index("--model_dir") + 1] == str(modelo_xdg.parent)


def test_modelo_ausente_retorna_none_sem_chamar_subprocess(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[tuple[list[str], dict]] = []
    _simular_whisper(monkeypatch, {}, chamadas=chamadas)

    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert chamadas == []
    assert "Aviso:" in capsys.readouterr().out


def test_timeout_e_falhas_retornam_none(tmp_path, monkeypatch, capsys):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    _simular_whisper(monkeypatch, {}, erro=subprocess.TimeoutExpired("whisper", 900))
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out

    _simular_whisper(monkeypatch, {}, returncode=2)
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out

    _simular_whisper(monkeypatch, {"text": "sem segments"})
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out


def test_alinhar_varias_em_lote_e_fallback_por_cena(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    a1 = tmp_path / "fala-01.wav"
    a2 = tmp_path / "fala-02.wav"
    a3 = tmp_path / "fala-03.wav"
    for a in (a1, a2, a3):
        a.write_bytes(b"nao-audio")

    chamadas: list[tuple[list[str], dict]] = []
    payloads = {
        "fala-01": {
            "segments": [{"start": 0.0, "end": 1.0, "words": [
                {"word": " one", "start": 0.1, "end": 0.4},
                {"word": " two", "start": 0.5, "end": 0.9},
            ]}],
        },
        "fala-02": {
            "segments": [{"start": 0.0, "end": 1.0, "words": [
                {"word": " mismatch", "start": 0.1, "end": 0.4},
                {"word": " completely", "start": 0.5, "end": 0.9},
            ]}],
        },
        "fala-03": {
            "segments": [{"start": 0.0, "end": 1.0, "words": [
                {"word": " five", "start": 0.1, "end": 0.4},
                {"word": " six", "start": 0.5, "end": 0.9},
            ]}],
        },
    }
    _simular_whisper(monkeypatch, payloads, chamadas=chamadas)

    resultados = alinhamento.alinhar_varias([
        ("one two", str(a1)),
        ("three four", str(a2)),
        ("five six", str(a3)),
    ])
    fracoes = alinhamento.ultimas_fracoes(resultados)

    assert len(chamadas) == 1
    cmd, kw = chamadas[0]
    assert cmd[1:4] == [str(a1), str(a2), str(a3)]
    assert kw["timeout"] == 900
    assert resultados[0] is not None and [m["word"] for m in resultados[0]] == ["one", "two"]
    assert resultados[1] is None
    assert resultados[2] is not None and [m["word"] for m in resultados[2]] == ["five", "six"]
    assert fracoes == [1.0, 0.0, 1.0]


def test_tts_gemini_com_alinhamento_em_lote_e_fallback(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")

    ordem_eventos: list[str] = []

    def fake_sintetizar(fala, destino, estilo=None, voz=None):
        ordem_eventos.append(f"tts:{Path(destino).name}")
        _audio_sintetico(Path(destino), [("tom", 0.8)])

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", fake_sintetizar)

    chamadas: list[tuple[list[str], dict]] = []
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if Path(str(cmd[0])).name in ("ffprobe", "ffmpeg"):
            return real_run(cmd, *args, **kwargs)
        ordem_eventos.append("whisper")
        chamadas.append((list(cmd), dict(kwargs)))
        outdir = Path(cmd[cmd.index("--output_dir") + 1])
        (outdir / "fala-01.json").write_text(json.dumps({
            "segments": [{"start": 0.0, "end": 0.8, "words": [
                {"word": " Hello", "start": 0.05, "end": 0.35},
                {"word": " there.", "start": 0.40, "end": 0.70},
            ]}],
        }), encoding="utf-8")
        (outdir / "fala-02.json").write_text(json.dumps({
            "segments": [{"start": 0.0, "end": 0.8, "words": [
                {"word": " Wrong", "start": 0.05, "end": 0.35},
                {"word": " text.", "start": 0.40, "end": 0.70},
            ]}],
        }), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(alinhamento.subprocess, "run", fake_run)

    pasta1 = tmp_path / "lote"
    pasta1.mkdir()
    _, marcas, sentencas, _, _ = tts._sintetizar_gemini(
        ["Hello there.", "Watch out."], str(pasta1), None
    )
    # Todos os wavs sao gerados e cortados antes da unica chamada ao whisper
    assert ordem_eventos == ["tts:fala-01.wav", "tts:fala-02.wav", "whisper"]
    assert len(chamadas) == 1
    assert [s["origem_tempos"] for s in sentencas] == [
        "whisper_word_alignment",
        "estimated_acoustic_distribution",
    ]
    assert marcas[0] == {"word": "Hello", "start_ms": 50, "end_ms": 350}

    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    chamou = []
    monkeypatch.setattr(alinhamento, "alinhar_varias", lambda *a: chamou.append(a) or [])
    pasta3 = tmp_path / "desligado"
    pasta3.mkdir()
    _, _, sentencas_off, _, _ = tts._sintetizar_gemini(
        ["Hello there."], str(pasta3), None
    )
    assert chamou == []
    assert [s["origem_tempos"] for s in sentencas_off] == ["estimated_acoustic_distribution"]


def test_tts_gemini_cena_1_alinha_arquivo_depois_do_corte(tmp_path, monkeypatch):
    def fake_sintetizar(fala, destino, estilo=None, voz=None):
        _audio_sintetico(Path(destino), [("silencio", 0.6), ("tom", 1.0)])

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", fake_sintetizar)

    observado: list[tuple[str, float, float]] = []

    def fake_alinhar_varias(pares):
        for _, caminho_audio in pares:
            dur = tts.duracao_audio(caminho_audio)
            inicio = verificar._inicio_da_fala(caminho_audio)
            observado.append((Path(caminho_audio).name, dur, inicio))
        return [None] * len(pares)

    monkeypatch.setattr(alinhamento, "alinhar_varias", fake_alinhar_varias)
    pasta = tmp_path / "corte"
    pasta.mkdir()
    _, marcas, sentencas, durs, _ = tts._sintetizar_gemini(
        ["First scene words.", "Second scene words."], str(pasta), None
    )

    assert [nome for nome, _, _ in observado] == ["fala-01.wav", "fala-02.wav"]
    assert observado[0][2] <= 0.1
    assert abs(observado[0][1] - durs[0]) < 0.02
    assert durs[0] < 1.2
    assert sentencas[0]["palavras"][-1]["end_ms"] <= round(durs[0] * 1000) + 1
    assert marcas[-1]["end_ms"] <= round(sum(durs) * 1000) + 1


def _video_teste(tmp_path: Path) -> Path:
    mp4 = tmp_path / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "color=c=black:s=360x640:r=24:d=2",
         "-f", "lavfi", "-i", "sine=f=330:r=24000:d=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
         str(mp4)],
        check=True,
    )
    return mp4


def _episodio_alinhado(pasta: Path) -> dict:
    pasta.mkdir(exist_ok=True)
    _video_teste(pasta)
    (pasta / "fala-01.wav").write_bytes(b"wav-1")
    (pasta / "fala-02.wav").write_bytes(b"wav-2")
    (pasta / "legendas.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("[Events]\n", encoding="utf-8")
    roteiro = {
        "narracao": "First line Second line",
        "cenas": [{"fala": "First line"}, {"fala": "Second line"}],
    }
    alinhamento.gravar_alinhamento(
        pasta,
        [
            {"cena": 1, "arquivo_audio": "fala-01.wav", "origem_tempos": "whisper_word_alignment", "fracao_casamento": 1.0},
            {"cena": 2, "arquivo_audio": "fala-02.wav", "origem_tempos": "whisper_word_alignment", "fracao_casamento": 0.9},
        ],
    )
    return roteiro


def test_verificador_pass_com_alinhamento_json_e_nao_forjavel(tmp_path):
    pasta = tmp_path / "ep_ok"
    roteiro = _episodio_alinhado(pasta)
    manifesto = {"tomadas": [{"duracao_s": 2.0}]}
    eventos = [(0.0, 2.0, "hello world")]

    checks_whisper, det_w = audiovisual.medir(
        str(pasta),
        roteiro,
        manifesto,
        eventos,
        PoliticaAV(alinhamento_obrigatorio=False),
    )
    al_w = next(c for c in checks_whisper if c.nome == "alinhamento_audio_legenda")
    assert al_w.estado == "PASS"
    assert al_w.ok is True
    assert "whisper_word_alignment" in al_w.valor
    assert det_w["origens_tempos"] == ["whisper_word_alignment"]
    assert not any("nao mede alinhamento" in lim for lim in det_w["limites"])

    # Forjar roteiro["narracao"]["sentencas"] sem alinhamento.json valido nao da PASS
    pasta_forjada = tmp_path / "ep_forjado"
    pasta_forjada.mkdir()
    _video_teste(pasta_forjada)
    checks_forj, det_forj = audiovisual.medir(
        str(pasta_forjada),
        {"cenas": [{"fala": "a"}], "narracao": {"sentencas": [{"origem_tempos": "whisper_word_alignment"}]}},
        manifesto,
        eventos,
        PoliticaAV(alinhamento_obrigatorio=True),
    )
    al_forj = next(c for c in checks_forj if c.nome == "alinhamento_audio_legenda")
    assert al_forj.estado == "NOT_MEASURED"
    assert al_forj.ok is False
    assert any("nao mede" in lim and "alinhamento" in lim for lim in det_forj["limites"])

    # Alterar um arquivo (fala-01.wav, legendas.srt ou legendas.ass) invalida o recibo
    for nome_alvo, novo_conteudo in (
        ("fala-01.wav", b"wav-adulterado"),
        ("legendas.srt", b"srt-adulterado"),
        ("legendas.ass", b"ass-adulterado"),
    ):
        pasta_tamper = tmp_path / f"ep_{nome_alvo.replace('.', '_')}"
        rot_t = _episodio_alinhado(pasta_tamper)
        (pasta_tamper / nome_alvo).write_bytes(novo_conteudo)
        checks_t, _ = audiovisual.medir(
            str(pasta_tamper), rot_t, manifesto, eventos, PoliticaAV(alinhamento_obrigatorio=True)
        )
        al_t = next(c for c in checks_t if c.nome == "alinhamento_audio_legenda")
        assert al_t.estado == "NOT_MEASURED"
        assert al_t.ok is False

    # Numero de cenas diferente ou origem estimada cai para NOT_MEASURED
    pasta_est = tmp_path / "ep_est"
    rot_e = _episodio_alinhado(pasta_est)
    alinhamento.gravar_alinhamento(
        pasta_est,
        [
            {"cena": 1, "arquivo_audio": "fala-01.wav", "origem_tempos": "whisper_word_alignment", "fracao_casamento": 1.0},
            {"cena": 2, "arquivo_audio": "fala-02.wav", "origem_tempos": "estimated_acoustic_distribution", "fracao_casamento": 0.3},
        ],
    )
    checks_e, _ = audiovisual.medir(
        str(pasta_est), rot_e, manifesto, eventos, PoliticaAV(alinhamento_obrigatorio=True)
    )
    assert next(c for c in checks_e if c.nome == "alinhamento_audio_legenda").estado == "NOT_MEASURED"

    pasta_num = tmp_path / "ep_num"
    rot_n = _episodio_alinhado(pasta_num)
    rot_n["cenas"].append({"fala": "Extra scene"})
    checks_n, _ = audiovisual.medir(
        str(pasta_num), rot_n, manifesto, eventos, PoliticaAV(alinhamento_obrigatorio=True)
    )
    assert next(c for c in checks_n if c.nome == "alinhamento_audio_legenda").estado == "NOT_MEASURED"


def test_verificar_bundle_inclui_alinhamento_json(tmp_path):
    from dramamuse import artifacts
    pasta = tmp_path / "ep_bundle"
    _episodio_alinhado(pasta)
    (pasta / "roteiro.json").write_text(json.dumps({
        "narracao": "First line Second line",
        "cenas": [{"fala": "First line"}, {"fala": "Second line"}],
    }), encoding="utf-8")
    (pasta / "manifesto.json").write_text(json.dumps({"perfil": "pt_40s"}), encoding="utf-8")
    bundle, _ = artifacts.snapshot(pasta)
    assert (bundle / "alinhamento.json").is_file()
    roteiro = json.loads((bundle / "roteiro.json").read_text(encoding="utf-8"))
    checks, _ = audiovisual.medir(str(bundle), roteiro, {"tomadas": []}, [], PoliticaAV())
    assert next(c for c in checks if c.nome == "alinhamento_audio_legenda").estado == "PASS"


def test_script_relegendar_gera_srt_ass_alinhamento_e_erro_cli(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "relegendar", Path(__file__).resolve().parents[1] / "scripts" / "relegendar.py"
    )
    assert spec is not None and spec.loader is not None
    relegendar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relegendar)

    ep = tmp_path / "ep"
    ep.mkdir()
    roteiro_bytes = json.dumps({
        "cenas": [{"fala": "First line."}, {"fala": "Second line."}],
    }).encode("utf-8")
    (ep / "roteiro.json").write_bytes(roteiro_bytes)
    (ep / "short.mp4").write_bytes(b"video-original")
    (ep / "legendas.srt").write_bytes(b"srt-original")
    _audio_sintetico(ep / "fala-01.wav", [("tom", 1.0)])
    _audio_sintetico(ep / "fala-02.wav", [("tom", 1.5)])

    pares_vistos = []

    def fake_alinhar_varias(pares):
        pares_vistos.append(pares)
        return [
            [
                {"word": w, "start_ms": i * 400 + 100, "end_ms": i * 400 + 350}
                for i, w in enumerate(fala.split())
            ]
            for fala, _ in pares
        ]

    monkeypatch.setattr(alinhamento, "alinhar_varias", fake_alinhar_varias)

    rc = relegendar.main([str(ep)])
    assert rc == 0
    assert len(pares_vistos) == 1
    assert all(os.path.isabs(caminho) for _, caminho in pares_vistos[0])

    saida = ep / "relegendado"
    assert (saida / "legendas.srt").is_file()
    assert (saida / "legendas.ass").is_file()
    assert (saida / "alinhamento.json").is_file()
    assert (saida / "marcas.json").is_file()
    recibo = json.loads((saida / "alinhamento.json").read_text(encoding="utf-8"))
    assert recibo["num_cenas"] == 2
    assert recibo["legendas"]["legendas.srt"] == alinhamento.sha256_arquivo(saida / "legendas.srt")
    assert recibo["legendas"]["legendas.ass"] == alinhamento.sha256_arquivo(saida / "legendas.ass")
    assert recibo["cenas"][0]["sha256_audio"] == alinhamento.sha256_arquivo(ep / "fala-01.wav")
    assert recibo["cenas"][1]["sha256_audio"] == alinhamento.sha256_arquivo(ep / "fala-02.wav")
    dados = json.loads((saida / "marcas.json").read_text(encoding="utf-8"))
    assert dados["origens_tempos"] == ["whisper_word_alignment"]
    dur1_ms = int(tts.duracao_audio(str(ep / "fala-01.wav")) * 1000)
    assert dados["marcas"][2]["word"] == "Second"
    assert dados["marcas"][2]["start_ms"] == dur1_ms + 100
    assert (ep / "roteiro.json").read_bytes() == roteiro_bytes
    assert (ep / "short.mp4").read_bytes() == b"video-original"
    assert (ep / "legendas.srt").read_bytes() == b"srt-original"

    out_custom = tmp_path / "custom_out"
    monkeypatch.setattr(alinhamento, "alinhar_varias", lambda pares: [None] * len(pares))
    rc2 = relegendar.main([str(ep), "--saida", str(out_custom)])
    assert rc2 == 0
    assert (out_custom / "legendas.srt").is_file()
    assert (out_custom / "legendas.ass").is_file()
    assert (out_custom / "alinhamento.json").is_file()
    dados2 = json.loads((out_custom / "marcas.json").read_text(encoding="utf-8"))
    assert dados2["origens_tempos"] == ["estimated_acoustic_distribution"]
    assert (ep / "roteiro.json").read_bytes() == roteiro_bytes

    # CalledProcessError no main sai com codigo 1 sem traceback nao tratado
    def _erro_proc(*_a):
        raise subprocess.CalledProcessError(1, ["ffprobe"])

    monkeypatch.setattr(tts, "duracao_audio", _erro_proc)
    assert relegendar.main([str(ep), "--saida", str(tmp_path / "erro_out")]) == 1


@pytest.mark.parametrize(("renderer", "falha"), [
    ("ffmpeg", False), ("remotion_m4", False), ("remotion_m4", True),
])
def test_pipeline_grava_alinhamento_json_sem_alterar_roteiro(tmp_path, monkeypatch, renderer, falha):
    from PIL import Image
    from conftest import CRED_PADRAO
    from dramamuse import capa, llm, minimax, musica, pipeline, remotion_m4, render, verificar

    monkeypatch.setenv("DRAMAMUSE_RENDERER", renderer)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")

    faixa = tmp_path / "trilha.mp3"
    faixa.write_bytes(b"trilha")
    (tmp_path / "trilha.credito.txt").write_text(
        "Trilha — " + CRED_PADRAO, encoding="utf-8"
    )
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: str(faixa))
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    roteiro_bruto = {
        "titulo": "t",
        "narracao": "First scene text. Second scene text.",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [
            {"fala": " ".join(["noite"] * 22), "prompt_imagem": "a 40-year-old man"},
        ] * 6,
    }
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: json.dumps(roteiro_bruto))

    def fake_sintetizar_cenas(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        sentencas = []
        marcas = []
        durs = []
        t_acum = 0.0
        for idx, fala in enumerate(falas, 1):
            wav = Path(pasta) / f"fala-{idx:02d}.wav"
            wav.write_bytes(f"audio-{idx}".encode("utf-8"))
            dur = 6.8
            palavras = [{"word": w, "start_ms": int(t_acum * 1000) + k * 200, "end_ms": int(t_acum * 1000) + k * 200 + 180}
                        for k, w in enumerate(fala.split())]
            sentencas.append({"inicio": t_acum, "fim": t_acum + dur, "palavras": palavras,
                              "cena": idx, "arquivo_audio": wav.name,
                              "origem_tempos": "whisper_word_alignment",
                              "fracao_casamento": 0.95, "ritmo": ritmo})
            marcas.extend(palavras)
            durs.append(dur)
            t_acum += dur
        dest = Path(pasta) / "narracao.mp3"
        dest.write_bytes(b"RIFF")
        return str(dest), marcas, sentencas, durs, {
            "provedor_tts": "gemini",
            "sinteses_tts": 1,
            "pausas_cortadas_s": 0.0,
        }

    monkeypatch.setattr(tts, "sintetizar_cenas", fake_sintetizar_cenas)

    def fake_png(prompt, destino, dry_run=False, **kwargs):
        Image.new("RGB", (8, 8), (30, 30, 30)).save(destino, "PNG")
        return "minimax"

    monkeypatch.setattr(minimax, "gerar_imagem", fake_png)
    def montar_ffmpeg(images, audio, ass, destino, **kwargs):
        Path(destino).write_bytes(b"ffmpeg")
        return destino

    def montar_remotion(pasta, roteiro, imagens, audio, srt, destino, **kwargs):
        if falha:
            raise subprocess.TimeoutExpired("mix", 600)
        Path(destino).write_bytes(b"remotion_m4")
        return {"mp4": "short.mp4", "renderer": "remotion_m4"}

    monkeypatch.setattr(render, "montar", montar_ffmpeg)
    monkeypatch.setattr(remotion_m4, "montar_remotion_m4", montar_remotion)
    monkeypatch.setattr(verificar, "motivo_fallback_remotion", lambda pasta: None)
    monkeypatch.setattr(capa, "queimar_no_frame0", lambda v_in, c, v_out: (Path(v_out).write_bytes(Path(v_in).read_bytes()), v_out)[1])

    out_dir = tmp_path / "out"
    res = pipeline.rodar_tema("o porteiro da noite", str(out_dir))
    ep_dir = Path(res["pasta"])
    manifesto = json.loads((ep_dir / "manifesto.json").read_text())
    esperado = "ffmpeg" if falha else renderer
    assert manifesto["renderer"] == esperado
    assert (ep_dir / "short.mp4").read_bytes() == esperado.encode()
    assert ("renderer_fallback" in manifesto) == falha
    assert manifesto["duracoes_cenas"] == [6.8] * 6
    assert "tomadas" not in manifesto
    recibo_path = ep_dir / "alinhamento.json"
    assert recibo_path.is_file()
    recibo = json.loads(recibo_path.read_text(encoding="utf-8"))
    assert recibo["num_cenas"] == 6
    assert recibo["legendas"]["legendas.srt"] == alinhamento.sha256_arquivo(ep_dir / "legendas.srt")
    assert recibo["legendas"]["legendas.ass"] == alinhamento.sha256_arquivo(ep_dir / "legendas.ass")
    assert all(c["origem_tempos"] == "whisper_word_alignment" for c in recibo["cenas"])
    assert all(c["fracao_casamento"] == 0.95 for c in recibo["cenas"])
    assert recibo["cenas"][0]["sha256_audio"] == alinhamento.sha256_arquivo(ep_dir / "fala-01.wav")
    roteiro_salvo = json.loads((ep_dir / "roteiro.json").read_text(encoding="utf-8"))
    assert isinstance(roteiro_salvo["narracao"], str)

