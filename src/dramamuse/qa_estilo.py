"""Juiz de visão do estilo dos recortes do T2 comparados ao mascote.

O canal T2 tem um mascote (menino de moletom verde) com linguagem visual
própria: forma gráfica 2D de suspense juvenil, traço preto grosso e uniforme,
cel shading e cor chapada. Cada recorte de personagem/animal/monstro/objeto
gerado é comparado com a pose de referência do mascote por um modelo de visão
barato do Gemini, que também aponta defeitos concretos (anatomia, braços,
sombra/base/chão, correspondência ao sujeito e estilo); abaixo de
`NOTA_MINIMA` ou com defeito concreto o piloto gera de novo uma vez com o
prompt reforçado.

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
CINZA_NEUTRO = (128, 128, 128)


class Indisponivel(RuntimeError):
    """Sem chave ou sem resposta utilizável: o chamador pula a checagem."""


def modelo_ativo() -> str:
    return (os.getenv("DRAMAMUSE_QA_ESTILO_MODEL") or MODELO_PADRAO).strip()


def _imagem_b64(caminho: str | os.PathLike) -> str:
    with Image.open(caminho) as imagem:
        if imagem.mode in ("RGBA", "LA", "PA") or "transparency" in imagem.info:
            rgba = imagem.convert("RGBA")
            fundo = Image.new("RGBA", rgba.size, (*CINZA_NEUTRO, 255))
            rgb = Image.alpha_composite(fundo, rgba).convert("RGB")
        else:
            rgb = imagem.convert("RGB")
        largura, altura = rgb.size
        if largura > LARGURA_MAX:
            nova_altura = max(1, int(round(altura * (LARGURA_MAX / largura))))
            rgb = rgb.resize((LARGURA_MAX, nova_altura), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        rgb.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def montar_prompt(sujeito: str | None = None) -> str:
    pedido = (f" The requested subject is: {sujeito.strip()}."
              if isinstance(sujeito, str) and sujeito.strip() else "")
    return (
        "You are a strict art-style and quality judge. Image 1 is a new asset "
        "generated for our animated horror short; Image 2 is the channel mascot "
        "reference (a boy in a green hoodie drawn in a 2D graphic teen suspense "
        "style with thick uniform black outline and cel shading), shown over a "
        "neutral gray background." + pedido + "\n"
        "Inspect concrete defects objectively, not only style:\n"
        "1. anatomia: is the anatomy coherent and complete (correct number of "
        "limbs, hands, feet and body parts, no extra, missing or deformed "
        "limbs, natural proportions, no oversized head)?\n"
        "2. bracos: are the arms anatomically correct (exactly two when the "
        "subject is humanoid, attached to the shoulders, normal length and "
        "shape, no extra, missing or twisted arms)?\n"
        "3. sombra: true ONLY if the asset has NO cast shadow, NO drop shadow, "
        "NO base and NO ground or floor under/behind the subject; false if any "
        "shadow, base or ground is visible (the transparent area shows neutral "
        "gray, not black).\n"
        "4. corresponde_ao_sujeito: does the image depict the requested subject "
        "faithfully (same species/object, not replaced by a different creature; "
        "objects must not be anthropomorphized with faces or limbs)?\n"
        "5. estilo: is it in the same 2D graphic teen suspense style as the "
        "mascot, with thick uniform black outline, cel shading and flat fill "
        "colors (not thin/realistic lines, not painterly, not oversized heads "
        "or baby proportions)?\n"
        "6. nota: 0-10, where 7+ means it belongs to the same style with no "
        "concrete defect and below 7 means it looks out of place or defective.\n"
        'Reply with JSON only: {"anatomia": bool, "bracos": bool, '
        '"sombra": bool, "corresponde_ao_sujeito": bool, "estilo": bool, '
        '"nota": number, "motivo": "short reason"}.'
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


def _bool_se_presente(dados: dict, nomes: tuple[str, ...], padrao: bool) -> bool:
    for nome in nomes:
        valor = dados.get(nome)
        if isinstance(valor, bool):
            return valor
    return padrao


def avaliar(imagem: str | os.PathLike, referencia: str | os.PathLike, *,
            postar=None, sujeito: str | None = None) -> dict:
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
            {"text": montar_prompt(sujeito)},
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
    estilo_antigo = [dados[k] for k in ("mesmo_traco", "cor_chapada")
                     if isinstance(dados.get(k), bool)]
    padrao_estilo = all(estilo_antigo) if estilo_antigo else True
    estilo = _bool_se_presente(dados, ("estilo",), padrao_estilo)
    sombra = _bool_se_presente(dados, ("sem_sombra", "sombra"), True)
    if isinstance(dados.get("tem_sombra"), bool) and dados["tem_sombra"]:
        sombra = False
    if isinstance(dados.get("sombra_visivel"), bool) and dados["sombra_visivel"]:
        sombra = False
    return {
        "nota": max(0.0, min(10.0, float(nota))),
        "anatomia": _bool_se_presente(dados, ("anatomia",), True),
        "bracos": _bool_se_presente(dados, ("bracos",), True),
        "sombra": sombra,
        "sem_sombra": sombra,
        "corresponde_ao_sujeito": _bool_se_presente(
            dados, ("corresponde_ao_sujeito", "correspondencia", "corresponde"),
            True),
        "estilo": estilo,
        "mesmo_traco": _bool_se_presente(dados, ("mesmo_traco",), estilo),
        "cor_chapada": _bool_se_presente(dados, ("cor_chapada",), estilo),
        "proporcao_cartoon": _bool_se_presente(
            dados, ("proporcao_cartoon",), True),
        "motivo": str(dados.get("motivo") or ""),
        "modelo": modelo,
    }
