"""Testes offline do alinhamento Whisper, integracao no TTS Gemini, verificador e relegendar."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from dramamuse import alinhamento, audiovisual, tts, verificar
from dramamuse.audiovisual import PoliticaAV


@pytest.fixture(autouse=True)
def alinhamento_ligado(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_ALINHAR_WHISPER", raising=False)


def _preparar_modelo(tmp_path: Path, monkeypatch, modelo: str = "base.en") -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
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


def _simular_whisper(monkeypatch, payload: dict, *, returncode: int = 0,
                     chamadas: list[list[str]] | None = None,
                     erro: Exception | None = None):
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if Path(str(cmd[0])).name == "ffprobe" or cmd[0] == "ffprobe":
            return real_run(cmd, *args, **kwargs)
        if chamadas is not None:
            chamadas.append(list(cmd))
        if erro is not None:
            raise erro
        if returncode == 0 and "--output_dir" in cmd:
            outdir = Path(cmd[cmd.index("--output_dir") + 1])
            stem = Path(cmd[1]).stem
            (outdir / f"{stem}.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
        return subprocess.CompletedProcess(cmd, returncode, stdout="", stderr="")

    monkeypatch.setattr(alinhamento.subprocess, "run", fake_run)


def test_casamento_exato(tmp_path, monkeypatch):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala-01.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[list[str]] = []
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
    cmd = chamadas[0]
    assert cmd[0] == "/fake/whisper"
    assert cmd[1] == str(audio)
    for flag in ("--model", "base.en", "--language", "en",
                 "--word_timestamps", "True", "--output_format", "json",
                 "--fp16", "False", "--output_dir"):
        assert flag in cmd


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
    # 1200 ms entre 200 e 1400 dividido 4:8 (tiny=4 letras, enormous=8 letras)
    assert marcas[1] == {"word": "tiny", "start_ms": 200, "end_ms": 600}
    assert marcas[2] == {"word": "enormous", "start_ms": 600, "end_ms": 1400}
    assert marcas[3] == {"word": "shadow", "start_ms": 1400, "end_ms": 1700}
    assert marcas[4] == {"word": "falls", "start_ms": 1720, "end_ms": 1950}

    # Bordas: primeira e ultima palavras nao casadas (3/5 = 0.6 casadas)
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
    assert marcas[1] == {"word": "\u2014", "start_ms": 550, "end_ms": 550}
    assert marcas[2] == {"word": "world", "start_ms": 550, "end_ms": 1200}
    # Ultima palavra nao casada interpola ate a duracao real medida pelo ffprobe (~2000 ms)
    assert marcas[3]["start_ms"] == 1200
    assert marcas[3]["end_ms"] == pytest.approx(2000, abs=30)
    assert all(
        0 <= a["start_ms"] <= a["end_ms"] <= b["start_ms"]
        for a, b in zip(marcas[:-1], marcas[1:], strict=True)
    )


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
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[list[str]] = []
    _simular_whisper(monkeypatch, {}, chamadas=chamadas)

    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert chamadas == []
    assert "Aviso:" in capsys.readouterr().out

    monkeypatch.setenv("DRAMAMUSE_WHISPER", str(tmp_path / "nao-existe-whisper"))
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None


def test_modelo_ausente_retorna_none_sem_chamar_subprocess(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    chamadas: list[list[str]] = []
    _simular_whisper(monkeypatch, {}, chamadas=chamadas)

    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert chamadas == []
    assert "Aviso:" in capsys.readouterr().out


def test_timeout_e_falhas_retornam_none(tmp_path, monkeypatch, capsys):
    _preparar_modelo(tmp_path, monkeypatch)
    monkeypatch.setattr(alinhamento.shutil, "which", lambda _: "/fake/whisper")
    audio = tmp_path / "fala.wav"
    audio.write_bytes(b"nao-audio")

    _simular_whisper(monkeypatch, {}, erro=subprocess.TimeoutExpired("whisper", 600))
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out

    _simular_whisper(monkeypatch, {}, returncode=2)
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out

    _simular_whisper(monkeypatch, {"text": "sem segments"})
    assert alinhamento.alinhar_palavras("hello world", str(audio)) is None
    assert "Aviso:" in capsys.readouterr().out


def test_tts_gemini_com_alinhamento_e_fallback(tmp_path, monkeypatch):
    def fake_sintetizar(fala, destino, estilo=None, voz=None):
        _audio_sintetico(Path(destino), [("tom", 0.8)])

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", fake_sintetizar)

    def fake_alinhar(fala, caminho_audio):
        return [
            {"word": w, "start_ms": i * 300 + 50, "end_ms": i * 300 + 250}
            for i, w in enumerate(fala.split())
        ]

    monkeypatch.setattr(alinhamento, "alinhar_palavras", fake_alinhar)
    pasta1 = tmp_path / "com_whisper"
    pasta1.mkdir()
    _, marcas, sentencas, _, _ = tts._sintetizar_gemini(
        ["Hello there.", "Watch out."], str(pasta1), None
    )
    assert [s["origem_tempos"] for s in sentencas] == [
        "whisper_word_alignment",
        "whisper_word_alignment",
    ]
    assert marcas[0] == {"word": "Hello", "start_ms": 50, "end_ms": 250}

    monkeypatch.setattr(alinhamento, "alinhar_palavras", lambda *a: None)
    pasta2 = tmp_path / "sem_whisper"
    pasta2.mkdir()
    _, _, sentencas_est, _, _ = tts._sintetizar_gemini(
        ["Hello there."], str(pasta2), None
    )
    assert [s["origem_tempos"] for s in sentencas_est] == ["estimated_acoustic_distribution"]

    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    chamou = []
    monkeypatch.setattr(alinhamento, "alinhar_palavras", lambda *a: chamou.append(a))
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

    def fake_alinhar(fala, caminho_audio):
        dur = tts.duracao_audio(caminho_audio)
        inicio = verificar._inicio_da_fala(caminho_audio)
        observado.append((Path(caminho_audio).name, dur, inicio))
        return None

    monkeypatch.setattr(alinhamento, "alinhar_palavras", fake_alinhar)
    pasta = tmp_path / "corte"
    pasta.mkdir()
    _, marcas, sentencas, durs, _ = tts._sintetizar_gemini(
        ["First scene words.", "Second scene words."], str(pasta), None
    )

    assert observado[0][0] == "fala-01.wav"
    assert observado[0][2] <= 0.1
    assert abs(observado[0][1] - durs[0]) < 0.02
    assert durs[0] < 1.2
    # Tambem no caminho estimado as marcas respeitam o audio ja cortado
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


def test_verificador_pass_com_whisper_e_not_measured_com_estimado(tmp_path):
    mp4 = str(_video_teste(tmp_path))
    manifesto = {"tomadas": [{"duracao_s": 2.0}]}
    eventos = [(0.0, 2.0, "hello world")]

    checks_whisper, det_w = audiovisual.medir(
        mp4,
        {"narracao": {"sentencas": [
            {"origem_tempos": "whisper_word_alignment"},
            {"origem_tempos": "whisper_word_alignment"},
        ]}},
        manifesto,
        eventos,
        PoliticaAV(alinhamento_obrigatorio=False),
    )
    al_w = next(c for c in checks_whisper if c.nome == "alinhamento_audio_legenda")
    assert al_w.estado == "PASS"
    assert al_w.ok is True
    assert "whisper_word_alignment" in al_w.valor
    assert det_w["origens_tempos"] == ["whisper_word_alignment"]

    for origens in (
        [{"origem_tempos": "estimated_acoustic_distribution"}],
        [{"origem_tempos": "whisper_word_alignment"}, {"origem_tempos": "estimated_acoustic_distribution"}],
        [],
    ):
        checks_est, _ = audiovisual.medir(
            mp4,
            {"narracao": {"sentencas": origens}},
            manifesto,
            eventos,
            PoliticaAV(alinhamento_obrigatorio=True),
        )
        al_est = next(c for c in checks_est if c.nome == "alinhamento_audio_legenda")
        assert al_est.estado == "NOT_MEASURED"
        assert al_est.ok is False


def test_script_relegendar_gera_srt_e_marcas_sem_alterar_episodio(tmp_path, monkeypatch):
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

    def fake_alinhar(fala, _caminho):
        palavras = fala.split()
        return [
            {"word": w, "start_ms": i * 400 + 100, "end_ms": i * 400 + 350}
            for i, w in enumerate(palavras)
        ]

    monkeypatch.setattr(alinhamento, "alinhar_palavras", fake_alinhar)

    rc = relegendar.main([str(ep)])
    assert rc == 0

    saida = ep / "relegendado"
    assert (saida / "legendas.srt").is_file()
    assert (saida / "marcas.json").is_file()
    dados = json.loads((saida / "marcas.json").read_text(encoding="utf-8"))
    assert dados["origens_tempos"] == ["whisper_word_alignment"]
    dur1_ms = int(tts.duracao_audio(str(ep / "fala-01.wav")) * 1000)
    assert dados["marcas"][2]["word"] == "Second"
    assert dados["marcas"][2]["start_ms"] == dur1_ms + 100
    assert (ep / "roteiro.json").read_bytes() == roteiro_bytes
    assert (ep / "short.mp4").read_bytes() == b"video-original"
    assert (ep / "legendas.srt").read_bytes() == b"srt-original"

    out_custom = tmp_path / "custom_out"
    monkeypatch.setattr(alinhamento, "alinhar_palavras", lambda *a: None)
    rc2 = relegendar.main([str(ep), "--saida", str(out_custom)])
    assert rc2 == 0
    assert (out_custom / "legendas.srt").is_file()
    dados2 = json.loads((out_custom / "marcas.json").read_text(encoding="utf-8"))
    assert dados2["origens_tempos"] == ["estimated_acoustic_distribution"]
    assert (ep / "roteiro.json").read_bytes() == roteiro_bytes
