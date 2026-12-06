"""Cliente Gemini TTS (M5): payload do /v1beta/interactions e leitura do WAV.

Tudo mockado: nenhuma chamada real (nem paga) sai destes testes; a chave usada
e sempre um valor falso.
"""
import base64

import pytest
import requests

from dramamuse import tts_gemini


class _Resposta:
    def __init__(self, corpo, status=200):
        self._corpo = corpo
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} erro simulado")

    def json(self):
        return self._corpo


def _corpo_audio(*blocos: bytes):
    steps = [{"type": "model_output", "content": [
        {"type": "audio", "data": base64.b64encode(b).decode()}]} for b in blocos]
    return {"steps": steps}


def _capturar(monkeypatch, resposta):
    capturado = {}

    def post_falso(url, headers=None, json=None, timeout=None, allow_redirects=True):
        capturado.update({"url": url, "headers": headers, "json": json, "timeout": timeout, "allow_redirects": allow_redirects})
        return resposta

    monkeypatch.setattr(tts_gemini.requests, "post", post_falso)
    return capturado


def _ambiente_limpo(monkeypatch):
    for nome in ("GEMINI_TTS_VOZ", "GEMINI_TTS_MODELO", "GEMINI_TTS_BASE"):
        monkeypatch.delenv(nome, raising=False)


def test_payload_e_wav(monkeypatch, tmp_path, audio_wav):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _ambiente_limpo(monkeypatch)
    capturado = _capturar(monkeypatch, _Resposta(_corpo_audio(audio_wav)))
    destino = str(tmp_path / "fala-01.wav")

    tts_gemini.sintetizar("Have a wonderful day!", destino, "hushed and close")

    assert open(destino, "rb").read() == audio_wav
    assert capturado["url"] == ("https://generativelanguage.googleapis.com"
                                "/v1beta/interactions")
    assert capturado["allow_redirects"] is False
    assert capturado["headers"]["x-goog-api-key"] == "chave-fake"
    corpo = capturado["json"]
    assert corpo["model"] == "gemini-3.8-flash-tts"
    conteudo = corpo["input"][0]["content"][0]
    assert conteudo["type"] == "text"
    assert conteudo["text"] == "Have a wonderful day!"
    assert conteudo["annotations"] == [{"type": "speech_metadata", "style": "hushed and close"}]
    assert corpo["response_format"] == {"type": "audio"}
    assert corpo["generation_config"]["speech_config"] == [{"voice": "Kore"}]


def test_voz_e_modelo_por_env(monkeypatch, tmp_path, audio_wav):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    monkeypatch.setenv("GEMINI_TTS_VOZ", "Puck")
    monkeypatch.setenv("GEMINI_TTS_MODELO", "gemini-3.8-flash-tts-experimental")
    monkeypatch.setenv("GEMINI_TTS_BASE", "https://exemplo.test/")
    capturado = _capturar(monkeypatch, _Resposta(_corpo_audio(audio_wav)))

    tts_gemini.sintetizar("x", str(tmp_path / "x.wav"))

    assert capturado["url"] == "https://exemplo.test/v1beta/interactions"
    assert capturado["json"]["model"] == "gemini-3.8-flash-tts-experimental"
    assert capturado["json"]["generation_config"]["speech_config"] == [{"voice": "Puck"}]
    assert "annotations" not in capturado["json"]["input"][0]["content"][0]


def test_usa_o_ultimo_bloco_de_audio(monkeypatch, tmp_path, audio_wav):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _capturar(monkeypatch, _Resposta(_corpo_audio(b"primeiro", audio_wav)))
    destino = str(tmp_path / "x.wav")

    tts_gemini.sintetizar("x", destino)

    assert open(destino, "rb").read() == audio_wav


def test_sem_chave_erro_claro(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY ausente"):
        tts_gemini.sintetizar("x", str(tmp_path / "x.wav"))


def test_resposta_sem_audio_erro_claro(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _capturar(monkeypatch, _Resposta({"steps": [{"type": "user_input", "content": []}]}))

    with pytest.raises(RuntimeError, match="sem audio na resposta"):
        tts_gemini.sintetizar("x", str(tmp_path / "x.wav"))


def test_erro_http_propaga(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _capturar(monkeypatch, _Resposta({}, status=503))

    with pytest.raises(requests.HTTPError):
        tts_gemini.sintetizar("x", str(tmp_path / "x.wav"))


def test_recusa_wav_silencioso(monkeypatch, tmp_path):
    import subprocess
    from dramamuse import utils

    silencio = tmp_path / "silencio.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=24000:cl=mono:d=2", "-c:a", "pcm_s16le", str(silencio)],
        check=True,
    )
    with pytest.raises(ValueError, match="audio valido"):
        utils.validar_audio(str(silencio), "wav")

    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _capturar(monkeypatch, _Resposta(_corpo_audio(silencio.read_bytes())))
    destino = tmp_path / "fala-01.wav"
    with pytest.raises(ValueError, match="audio valido"):
        tts_gemini.sintetizar("hello", str(destino))
    assert not destino.exists()


def test_aceita_fala_atenuada_a_62_dbfs_com_aviso(tmp_path, capsys):
    import subprocess
    from dramamuse import utils

    atenuada = tmp_path / "atenuada.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "aevalsrc=0.5*sin(2*PI*440*t):s=24000:d=1",
         "-af", "volume=-56dB", "-c:a", "pcm_s16le", str(atenuada)],
        check=True,
    )
    assert utils.validar_audio(str(atenuada), "wav") == pytest.approx(1.0, abs=0.05)
    assert "pico baixo (-62.0 dBFS)" in capsys.readouterr().out

    # Abaixo de -90 dBFS já não é fala atenuada: é silêncio digital.
    muda = tmp_path / "abaixo-de-90.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "aevalsrc=0.5*sin(2*PI*440*t):s=24000:d=1",
         "-af", "volume=-90dB", "-c:a", "pcm_s16le", str(muda)],
        check=True,
    )
    with pytest.raises(ValueError, match="audio valido"):
        utils.validar_audio(str(muda), "wav")


def test_recusa_wav_8khz_estereo(monkeypatch, tmp_path):
    import subprocess

    errado = tmp_path / "8khz-estereo.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=f=440:r=8000:d=0.5", "-ac", "2", "-c:a", "pcm_s16le", str(errado)],
        check=True,
    )
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    _capturar(monkeypatch, _Resposta(_corpo_audio(errado.read_bytes())))
    destino = tmp_path / "fala-01.wav"
    with pytest.raises(ValueError, match="audio valido"):
        tts_gemini.sintetizar("hello", str(destino))
    assert not destino.exists()


def test_validar_audio_entrega_falha_operacional_sem_mascarar(monkeypatch, tmp_path):
    """Timeout e binário ausente não são áudio inválido: propagam como estão,
    para a etapa retentar sem descartar o recibo de mídia já paga."""
    import subprocess
    from dramamuse import utils

    alvo = str(tmp_path / "fala-01.wav")

    def sem_binario(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "ffprobe")

    monkeypatch.setattr(subprocess, "run", sem_binario)
    with pytest.raises(FileNotFoundError):
        utils.validar_audio(alvo, "wav")

    def estourou(*args, **kwargs):
        raise subprocess.TimeoutExpired(["ffmpeg", "-xerror"], 120)

    monkeypatch.setattr(subprocess, "run", estourou)
    with pytest.raises(subprocess.TimeoutExpired):
        utils.validar_audio(alvo, "wav")


def test_validar_audio_morto_por_sinal_nao_descarta_o_recibo(monkeypatch, tmp_path):
    """Processo morto por sinal (SIGKILL: returncode < 0) é falha operacional,
    não áudio inválido: o recibo da mídia já paga não pode ser descartado."""
    import subprocess
    from dramamuse import utils

    alvo = str(tmp_path / "fala-01.wav")

    def morto_por_sinal(*args, **kwargs):
        raise subprocess.CalledProcessError(-9, ["ffprobe"])

    monkeypatch.setattr(subprocess, "run", morto_por_sinal)
    with pytest.raises(subprocess.CalledProcessError) as exc:
        utils.validar_audio(alvo, "wav")
    assert exc.value.returncode == -9
    assert not isinstance(exc.value, utils.AudioInvalido)

    # A recusa do próprio ffmpeg (código > 0) continua sendo áudio inválido.
    def recusou(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ["ffprobe"])

    monkeypatch.setattr(subprocess, "run", recusou)
    with pytest.raises(utils.AudioInvalido, match="audio valido"):
        utils.validar_audio(alvo, "wav")


def test_validar_audio_arquivo_ilegivel_e_audio_invalido(tmp_path):
    from dramamuse import utils

    assert issubclass(utils.AudioInvalido, ValueError)
    lixo = tmp_path / "lixo.wav"
    lixo.write_bytes(b"isto nao e audio")
    with pytest.raises(utils.AudioInvalido, match="audio valido"):
        utils.validar_audio(str(lixo), "wav")


def test_provedor_tts_en_edge_ignora_gemini_api_key(monkeypatch, tmp_path):
    """Com DRAMAMUSE_TTS_PROVEDOR=edge a narrativa EN nao toca no Gemini, mesmo
    com GEMINI_API_KEY presente: o episodio inteiro vai para o edge e o teto P16
    nao conta sintese paga."""
    from dramamuse import tts

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    monkeypatch.setenv("DRAMAMUSE_TTS_PROVEDOR", "edge")
    edge = []

    def gemini_nao_permitido(*args, **kwargs):
        raise AssertionError(
            "_sintetizar_gemini nao pode ser chamado com DRAMAMUSE_TTS_PROVEDOR=edge")

    def edge_falso(falas, pasta, voz, dry_run, ritmo=tts.RITMO_PCT,
                   boundary=None, estilos=None):
        edge.append({"falas": list(falas), "voz": voz, "boundary": boundary})
        return "narracao.mp3", [], [], [1.0] * len(falas), 0.0

    monkeypatch.setattr(tts, "_sintetizar_gemini", gemini_nao_permitido)
    monkeypatch.setattr(tts, "_sintetizar_edge", edge_falso)

    _, _, _, _, info = tts.sintetizar_cenas(
        ["one two", "three four"], str(tmp_path), dry_run=False)

    assert len(edge) == 1
    assert edge[0]["boundary"] == "WordBoundary"
    assert info["provedor_tts"] == "edge"
    assert info["sinteses_tts"] == 0


def test_provedor_tts_en_invalido_levanta_value_error(monkeypatch, tmp_path):
    from dramamuse import tts

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TTS_PROVEDOR", "invalido")

    with pytest.raises(ValueError, match="DRAMAMUSE_TTS_PROVEDOR invalido"):
        tts.provedor_tts_en()
    with pytest.raises(ValueError, match="DRAMAMUSE_TTS_PROVEDOR invalido"):
        tts.sintetizar_cenas(["one"], str(tmp_path), dry_run=False)
