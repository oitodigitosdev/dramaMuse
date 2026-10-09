import base64
import io
import json
import subprocess
import wave
from unittest.mock import patch

import pytest
import requests
from requests.adapters import BaseAdapter

from dramamuse import custo, musica, tts, tts_gemini, utils


def wav_bytes():
    out = io.BytesIO()
    with wave.open(out, 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(b'\0\0' * 2400)
    return out.getvalue()


class Redirect(BaseAdapter):
    def __init__(self):
        self.calls = []
    def send(self, request, **kwargs):
        self.calls.append(request.url)
        r = requests.Response()
        r.request = request
        r.url = request.url
        r._content = b'ok'
        r.status_code = 307 if len(self.calls) == 1 else 200
        r.headers['Location'] = 'https://fixture.invalid/final'
        return r
    def close(self):
        pass


def test_redirect_never_sends_second_unreserved_request(tmp_path):
    adapter = Redirect()
    session = requests.Session()
    session.trust_env = False
    session.mount('https://', adapter)
    with custo.execucao(tmp_path / 'episode', limite=1):
        with pytest.raises(requests.HTTPError, match='Redirecionamento'):
            utils.executar_http(session.post, 'https://fixture.invalid/start', _servico='llm')
        assert adapter.calls == ['https://fixture.invalid/start']
        assert custo.contagens() == {'llm': 1}


@pytest.mark.parametrize('body', [{'steps': []}, {'steps': [{'type': 'model_output', 'content': [{'type': 'audio', 'data': base64.b64encode(b'garbage').decode()}]}]}])
def test_gemini_invalid_audio_preserves_previous(tmp_path, monkeypatch, body):
    monkeypatch.setenv('GEMINI_API_KEY', 'fixture')
    r = requests.Response()
    r.status_code = 200
    r._content = json.dumps(body).encode()
    monkeypatch.setattr(requests, 'post', lambda *a, **k: r)
    dest = tmp_path / 'speech.wav'
    dest.write_bytes(b'previous literal bytes')
    with pytest.raises((RuntimeError, ValueError, subprocess.CalledProcessError)):
        tts_gemini.sintetizar('literal', str(dest))
    assert dest.read_bytes() == b'previous literal bytes'
    assert list(tmp_path.iterdir()) == [dest]


def test_edge_exhaustion_preserves_previous(tmp_path):
    dest = tmp_path / 'speech.mp3'
    dest.write_bytes(b'previous literal bytes')
    with custo.execucao(tmp_path / 'episode', limite=1):
        custo.reservar('llm')
        with pytest.raises(custo.OrcamentoEsgotado):
            tts._sintetizar_um('literal', str(dest), 'voice', False)
        assert custo.contagens() == {'llm': 1}
    assert dest.read_bytes() == b'previous literal bytes'
    assert not list(tmp_path.glob('*.part*'))


def test_music_video_only_rejected_without_sidecar_changes(tmp_path, monkeypatch):
    payload = tmp_path / 'video.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=black:s=16x16:d=1', '-an', '-c:v', 'libx264', str(payload)], check=True)
    dest = tmp_path / 'library'
    dest.mkdir()
    old = dest / 'track.credito.txt'
    old.write_bytes(b'previous credit')
    response = requests.Response()
    response.status_code = 200
    response._content = payload.read_bytes()
    response._content_consumed = True
    monkeypatch.setattr(requests, 'get', lambda *a, **k: response)
    with pytest.raises(ValueError, match='audio valido'):
        musica._baixar_faixa({'title': 'Track', 'filename': 'track.mp3'}, str(dest))
    assert old.read_bytes() == b'previous credit'
    assert list(dest.iterdir()) == [old]
