"""Juiz de visão do estilo dos recortes do T2 comparados ao mascote.

O canal T2 tem um mascote (menino de moletom verde) com linguagem visual
própria: cabeça grande, traço preto grosso e uniforme, cor chapada com uma
sombra, formas arredondadas e olhos grandes. Cada recorte de
personagem/animal/monstro gerado é comparado com a pose de referência do
mascote por um modelo de visão barato do Gemini; abaixo de `NOTA_MINIMA` o
piloto gera de novo uma vez com o prompt reforçado.

Reusa a mesma chave (`GEMINI_API_KEY`), o mesmo transporte HTTP
(`utils.executar_http`/`verificar_http`) e o mesmo registro de gasto
(`gasto_gemini`) do restante do projeto. Falha de chave, 429, rede ou resposta
inválida levanta; quem chama trata como juiz indisponível e nunca derruba o
episódio.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re

import requests
from PIL import Image

from . import gasto_gemini
from .tts_gemini import chave as chave_gemini
from .utils import executar_http, redigir, verificar_http

BASE_PADRAO = "https://generativelanguage.googleapis.com"
MODELO_PADRAO = "gemini-3.5-flash-lite"
TIMEOUT_S = 90
NOTA_MINIMA = 7.0
LARGURA_MAX = 512


class Indisponivel(RuntimeError):
    """Sem chave ou sem resposta utilizável: o chamador pula a checagem."""


def modelo_ativo() -> str:
    return (os.getenv("DRAMAMUSE_QA_ESTILO_MODEL") or MODELO_PADRAO).strip()


def _imagem_b64(caminho: str | os.PathLike) -> str:
    with Image.open(caminho) as imagem:
        rgb = imagem.convert("RGB")
        largura, altura = rgb.size
        if largura > LARGURA_MAX:
            nova_altura = max(1, int(round(altura * (LARGURA_MAX / largura))))
            rgb = rgb.resize((LARGURA_MAX, nova_altura), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        rgb.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def montar_prompt() -> str:
    return (
        "You are a strict art-style judge. Image 1 is a new asset generated for "
        "our animated horror short; Image 2 is the channel mascot reference (a "
        "cartoon child in a green hoodie). The subject may differ (a character, "
        "an animal, a monster or an object); judge ONLY the drawing style.\n"
        "Answer these questions objectively:\n"
        "1. mesmo_traco: is the outline the same thick, uniform black line as the "
        "mascot (not a thin or realistic line)?\n"
        "2. cor_chapada: are the colors flat fills with at most one soft shadow "
        "shape (not gradients, not painterly rendering)?\n"
        "3. proporcao_cartoon: is the proportion cartoon-like, with a big round "
        "head and big expressive eyes (not realistic adult proportions)?\n"
        "4. nota: 0-10, where 7+ means it clearly belongs to the same children's "
        "cartoon mascot style and below 7 means it looks out of place.\n"
        'Reply with JSON only: {"mesmo_traco": bool, "cor_chapada": bool, '
        '"proporcao_cartoon": bool, "nota": number, "motivo": "short reason"}.'
    )


def _texto_da_resposta(corpo: dict) -> str:
    candidatos = corpo.get("candidates") if isinstance(corpo, dict) else None
    textos: list[str] = []
    for candidato in candidatos or []:
        conteudo = (candidato or {}).get("content") or {}
        for parte in conteudo.get("parts") or []:
            if not isinstance(parte, dict) or parte.get("thought"):
                continue
            texto = parte.get("text")
            if isinstance(texto, str):
                textos.append(texto)
    if not textos:
        raise Indisponivel("juiz de estilo sem texto na resposta")
    return "\n".join(textos)


def _json_do_texto(texto: str) -> dict:
    limpo = texto.strip()
    cerca = re.search(r"```(?:json)?\s*(\{.*\})\s*```", limpo, re.S)
    if cerca:
        limpo = cerca.group(1)
    else:
        ini, fim = limpo.find("{"), limpo.rfind("}")
        if ini < 0 or fim <= ini:
            raise Indisponivel("juiz de estilo sem objeto JSON")
        limpo = limpo[ini:fim + 1]
    try:
        dados = json.loads(limpo)
    except ValueError as erro:
        raise Indisponivel("juiz de estilo devolveu JSON inválido") from erro
    if not isinstance(dados, dict):
        raise Indisponivel("juiz de estilo devolveu JSON que não é objeto")
    return dados


def avaliar(imagem: str | os.PathLike, referencia: str | os.PathLike, *,
            postar=None) -> dict:
    """Nota 0-10 do recorte contra o mascote; levanta se o juiz não responder."""
    chave = chave_gemini()
    if not chave:
        raise Indisponivel("GEMINI_API_KEY ausente: juiz de estilo indisponível")
    modelo = modelo_ativo()
    corpo = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "image/png",
                             "data": _imagem_b64(imagem)}},
            {"inline_data": {"mime_type": "image/png",
                             "data": _imagem_b64(referencia)}},
            {"text": montar_prompt()},
        ]}],
        "generationConfig": {"responseMimeType": "application/json",
                             "temperature": 0.0},
    }
    url = f"{BASE_PADRAO}/v1beta/models/{modelo}:generateContent"
    cabecalhos = {"x-goog-api-key": chave, "Content-Type": "application/json"}
    try:
        if postar is not None:
            resposta = postar(url, headers=cabecalhos, json=corpo, timeout=TIMEOUT_S)
        else:
            resposta = executar_http(
                requests.post, url, headers=cabecalhos, json=corpo,
                timeout=TIMEOUT_S, _servico="qa_estilo")
        verificar_http(resposta)
        devolvido = resposta.json()
    except Exception as erro:  # noqa: BLE001 - qualquer falha é indisponibilidade
        raise Indisponivel(redigir(
            f"juiz de estilo falhou ({type(erro).__name__})")) from erro
    try:
        gasto_gemini.registrar(
            modelo, "qa_estilo",
            devolvido.get("usageMetadata") if isinstance(devolvido, dict) else None)
    except Exception:  # noqa: BLE001 - medir o gasto nunca derruba
        pass
    dados = _json_do_texto(_texto_da_resposta(devolvido))
    nota = dados.get("nota")
    if not isinstance(nota, (int, float)) or isinstance(nota, bool):
        raise Indisponivel("juiz de estilo sem nota numérica")
    return {
        "nota": max(0.0, min(10.0, float(nota))),
        "mesmo_traco": bool(dados.get("mesmo_traco")),
        "cor_chapada": bool(dados.get("cor_chapada")),
        "proporcao_cartoon": bool(dados.get("proporcao_cartoon")),
        "motivo": str(dados.get("motivo") or ""),
        "modelo": modelo,
    }
