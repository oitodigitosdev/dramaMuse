"""Fixtures compartilhadas: nenhum teste deve ler o clone real do segundo cerebro."""
import pytest


@pytest.fixture
def temporada_en(tmp_path, monkeypatch):
    """Temporada minima para o portao do EN: sem `DRAMAMUSE_TEMPORADA` o app le a
    pasta real do segundo cerebro; o teste nao depende da maquina ter o clone."""
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e11.md").write_text(
        "Status: feito\n\n# S01E11\n- continuity: the shadow by the corral gate\n",
        encoding="utf-8")
    (pasta / "s01e12.md").write_text(
        "Status: proximo\n\n# S01E12 (draft outline)\n"
        "- the night bus on the river road at midnight\n",
        encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    return pasta


@pytest.fixture
def audio_wav():
    import io
    import wave
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(b"\0\0" * 2400)
    return out.getvalue()


@pytest.fixture
def audio_mp3(tmp_path):
    import subprocess
    destino = tmp_path / "fixture-audio.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "sine=f=440:d=0.1", "-c:a", "libmp3lame", str(destino)], check=True)
    audio = destino.read_bytes()
    destino.unlink()
    return audio
