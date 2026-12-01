"""Voz do canal en_folclore via Gemini TTS (M5 da spec): uma chamada por cena.

REST unary em `/v1beta/interactions` (doc oficial conferida em 02/10/2026): o
transcript vai verbatim no `input` e o estilo da cena vira
`annotations=[{type: speech_metadata, style}]`; a resposta unaria traz WAV
completo (24 kHz mono) em `steps[].content[].data` (base64, ultimo bloco de
audio). A chave vem de `GEMINI_API_KEY` e nunca e lida nem impressa fora
daqui; o teto de chamadas e a decisao de fallback ficam no `tts.py`.
"""
from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

from .utils import executar_http, redigir, verificar_http, validar_audio

BASE_PADRAO = "https://generativelanguage.googleapis.com"
MODELO_PADRAO = "gemini-3.8-flash-tts"
# voz pronta provisoria ate o teste cego (M6) escolher entre as vozes do Gemini;
# trocavel por GEMINI_TTS_VOZ sem mexer no codigo
VOZ_PADRAO = "Kore"
TIMEOUT_S = 180
SAMPLE_RATE_HZ = 24000
CHANNELS = 1


def _ambiente(nome: str, padrao: str) -> str:
    return (os.getenv(nome) or padrao).strip()


def _normalizar_base(base: str) -> str:
    """Base do endpoint sem barra final e com o host em minúsculas.

    A base entra no hash do insumo da cena: trocar de endpoint refaz a fala em
    vez de reaproveitar um wav que veio de outro serviço."""
    base = (base or "").strip().rstrip("/")
    partes = urlsplit(base)
    if not partes.scheme or not partes.netloc:
        return base.lower()
    return urlunsplit((partes.scheme.lower(), partes.netloc.lower(),
                       partes.path, "", ""))


def base_ativa() -> str:
    """Base efetiva (normalizada) do endpoint TTS, a mesma que entra no recibo."""
    return _normalizar_base(_ambiente("GEMINI_TTS_BASE", BASE_PADRAO))


def modelo_ativo() -> str:
    """Modelo TTS da chamada (o mesmo que o recibo por cena registra)."""
    return _ambiente("GEMINI_TTS_MODELO", MODELO_PADRAO)


def voz_ativa() -> str:
    """Voz padrao do servico quando a cena nao escolhe `voz_personagem`."""
    return _ambiente("GEMINI_TTS_VOZ", VOZ_PADRAO)


def chave() -> str:
    from .utils import sem_bearer

    return sem_bearer(os.getenv("GEMINI_API_KEY", ""))


def disponivel() -> bool:
    return bool(chave())


def sintetizar(texto: str, destino: str, estilo: str | None = None,
               voz: str | None = None) -> None:
    """Gera o WAV da cena em `destino`. Uma tentativa; quem chama decide o retry.

    `voz` sobrescreve a voz do `speech_config` (a padrao continua sendo `VOZ_PADRAO`
    ou `GEMINI_TTS_VOZ`). Voz trocada nao muda o `texto` enviado: o custo do TTS e
    por caractere total."""
    if not chave():
        raise RuntimeError("GEMINI_API_KEY ausente: sem ela o TTS do en_folclore "
                           "usa o fallback edge")
    conteudo: dict = {"type": "text", "text": texto}
    if estilo:
        conteudo["annotations"] = [{"type": "speech_metadata", "style": estilo}]
    corpo = {
        "model": modelo_ativo(),
        "input": [{"type": "user_input", "content": [conteudo]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [
            {"voice": voz or voz_ativa()}]},
    }
    r = executar_http(requests.post,
        f"{base_ativa()}/v1beta/interactions",
        headers={"x-goog-api-key": chave(), "Content-Type": "application/json"},
        json=corpo,
        timeout=TIMEOUT_S,
     _servico="tts_gemini")
    verificar_http(r)
    audio = _audio_da_resposta(r.json())
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(dir=Path(destino).parent, suffix=".wav.part", delete=False) as f:
            temporario = f.name
            f.write(audio)
            f.flush()
            os.fsync(f.fileno())
        validar_audio(temporario, "wav", sample_rate=SAMPLE_RATE_HZ, channels=CHANNELS)
        os.replace(temporario, destino)
    finally:
        if temporario and os.path.exists(temporario):
            os.unlink(temporario)


def _audio_da_resposta(corpo: dict) -> bytes:
    """Ultimo bloco de audio dos `steps` de model_output, decodificado do base64."""
    blocos = [item for passo in corpo.get("steps") or []
              if passo.get("type") == "model_output"
              for item in (passo.get("content") or [])
              if item.get("type") == "audio" and item.get("data")]
    if not blocos:
        raise RuntimeError(f"interactions sem audio na resposta: {redigir(str(corpo))[:200]}")
    return base64.b64decode(blocos[-1]["data"], validate=True)
