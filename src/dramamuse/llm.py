"""Roteiro + cenas via Muse Spark (tier contributor, OpenAI-compatible).

Com dry_run=True usa um roteiro modelo deterministico, para o pipeline ser
testavel offline; fora do dry-run a falta de META_API_KEY aborta.
"""
from __future__ import annotations

import json
import os
import re

import requests

from .contrato import CONTRATO

SYSTEM = (
    "Voce e o roteirista de um canal dark de terror brasileiro (publico 18-34, "
    "viciado em mistério e casos estranhos). Escreve para RETENCAO maxima em shorts: "
    "hook de 0-3s com pergunta proibida ou afirmação impossível; um micro-cliffhanger "
    "a cada ~8 segundos (open loops, nunca entregue tudo de uma vez); payoff inquietante "
    "no final + CTA de comentario embutido na ultima frase (pergunta que divide opinioes). "
    "Regras de monetizacao (TikTok Rewards, YPP Shorts): historia 100% ORIGINAL e inventada, "
    "nunca apresentada como fato real; SEM gore explícito, tortura ou violencia grafica; "
    "SEM desinformacao, SEM discurso de odio; linguagem advertiser-friendly; estrutura variada "
    "a cada roteiro (nada de formula repetida). PROIBIDO na narracao e nas falas "
    "qualquer metalinguagem que quebre a imersao: nunca escreva que a historia "
    "e inventada, ficticia, 'para arrepiar' ou similar ('historia inventada', "
    "'conto inventado/ficticio', 'isso e ficcao' etc.). A narracao deve soar "
    "como relato real; quem conta acredita no que viu. "
    "Responda SOMENTE JSON valido, sem markdown extra."
)

METALINGUAGEM_BANIDA = ("inventad", "fictici", "fictíci", "para arrepiar",
                        "conto inventado", "conto fict", "e ficcao", "é ficção",
                        "e ficção", "isso e fic")
ESTILO_FIXO = "cinematic dark horror, photorealistic, night, fog, 9:16 vertical"
PERSONAGENS_FIXOS = (
    "Recorrencia visual: descreva o mesmo ambiente/personagem com as mesmas palavras "
    "em todas as cenas (ex: mesma enfermeira, mesmo corredor, mesma paleta) para continuidade."
)


def _extrair_json(texto: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", texto, re.S)
    blob = m.group(1) if m else texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(blob)


def _prompt_usuario(tema: str) -> str:
    (lo, hi), (min_c, max_c) = CONTRATO.palavras, CONTRATO.cenas
    return (
        f'Tema: "{tema}"\n'
        "Gere JSON com: titulo (curto, clickbait honesto); narracao "
        f"({lo}-{hi} palavras, cerca de 40 segundos narrados, PT-BR, sem emojis); "
        f"cenas (array de {min_c}-{max_c} itens, cada um com FALA — o trecho EXATO da narracao "
        "dito naquela cena, na ordem, sem repetir nem faltar palavra — e prompt_imagem em ingles). "
        f"Prefixe todo prompt_imagem com: {ESTILO_FIXO}. {PERSONAGENS_FIXOS} "
        "Cada prompt_imagem deve ilustrar o beat da sua FALA (sincronia semantica). "
        "metadados: titulo_post (ate 100 caracteres, com gancho), descricao (2-3 linhas + CTA), "
        "hashtags (5-8, mistura de amplas #terror #mistério e nicho), comentario_fixado "
        "(pergunta curta que gera debate)."
    )


def _normalizar(dados: dict, tema: str) -> dict:
    cenas = []
    for c in dados.get("cenas", []):
        baixo = {str(k).lower(): v for k, v in c.items()}
        fala = baixo.get("fala", "")
        prompt = baixo.get("prompt_imagem") or baixo.get("prompt") or baixo.get("imagem", "")
        cenas.append({"fala": str(fala).strip(), "prompt_imagem": str(prompt).strip()})
    dados["cenas"] = cenas
    for c in cenas:
        assert c.get("fala") and c.get("prompt_imagem"), "LLM fora do contrato: cena incompleta"
    falas = " ".join(c["fala"] for c in cenas)
    baixo = falas.lower()
    for termo in METALINGUAGEM_BANIDA:
        assert termo not in baixo, f"LLM quebrou imersao: {termo!r} na narracao"
    dados["narracao"] = re.sub(r"\s+", " ", falas).strip()  # fonte unica da verdade
    meta = dados.get("metadados") or {}
    meta.setdefault("titulo_post", dados.get("titulo", tema)[:100])
    meta.setdefault("descricao", dados.get("titulo", tema))
    meta.setdefault("hashtags", ["#terror", "#misterio", "#shorts"])
    meta.setdefault("comentario_fixado", "Voce apagaria a luz?")
    dados["metadados"] = meta
    erros = CONTRATO.erros_roteiro(dados)
    assert not erros, f"LLM fora do contrato: {'; '.join(erros)}"
    return dados


def _modelo_local(tema: str) -> dict:
    cenas = [
        {"fala": "Dizem que o quarto sete do hospital velho está vazio há três anos, "
                 "trancado por fora.",
         "prompt_imagem": f"{ESTILO_FIXO}, abandoned hospital corridor at night, door number 7, fog"},
        {"fala": "Mas toda meia-noite o monitor daquele quarto apita chamando a enfermeira do plantão, "
                 "sempre três vezes.",
         "prompt_imagem": f"{ESTILO_FIXO}, same hospital corridor, heart monitor glowing in the dark"},
        {"fala": "A enfermeira Lúcia foi conferir sozinha e jura que viu um homem deitado, "
                 "imóvel, encarando o teto sem piscar.",
         "prompt_imagem": f"{ESTILO_FIXO}, same corridor room, man lying motionless on hospital bed"},
        {"fala": "Na segunda noite, ela voltou com uma lanterna, "
                 "e ele sussurrou o nome dela sem mover os lábios.",
         "prompt_imagem": f"{ESTILO_FIXO}, close-up of motionless man on bed, nurse shadow on wall"},
        {"fala": "Na terceira, a diretoria revisou as câmeras do corredor, "
                 "e elas mostraram a cama vazia a noite inteira.",
         "prompt_imagem": f"{ESTILO_FIXO}, grainy security camera view of empty hospital bed"},
        {"fala": "Só que Lúcia aparece nas gravações, parada ao lado da cama, conversando com alguém. "
                 "E hoje o monitor apitou de novo. Você atenderia?",
         "prompt_imagem": f"{ESTILO_FIXO}, heart monitor flatline glowing, empty bed, fog"},
    ]
    return _normalizar({
        "titulo": tema[:60], "narracao": "", "cenas": cenas,
        "metadados": {
            "titulo_post": f"{tema[:70]} (voce atenderia?)",
            "descricao": f"{tema}.\nHistoria original de terror em 40 segundos.\nComenta: voce atenderia?",
            "hashtags": ["#terror", "#misterio", "#historiasdeterror", "#shorts", "#medo"],
            "comentario_fixado": "Voce atenderia o chamado da meia-noite?",
        }}, tema)


def gerar_roteiro(tema: str, dry_run: bool = False) -> dict:
    from .utils import sem_bearer

    chave = sem_bearer(os.getenv("META_API_KEY", "") or os.getenv("MUSE", ""))
    if dry_run:
        return _modelo_local(tema)
    if not chave:
        raise RuntimeError("META_API_KEY ausente: sem --dry-run o roteiro exige o Muse Spark")
    base = os.getenv("META_API_BASE", "https://api.meta.ai/v1").rstrip("/")
    model = os.getenv("MUSE_SPARK_MODEL", "muse-spark-1.3")
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            return _chamar_llm(base, model, chave, tema)
        except Exception as e:  # JSON truncado/invalido: transiente, tenta de novo
            ultimo_erro = e
            print(f"LLM tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
    raise RuntimeError(f"Muse Spark falhou 3x: {ultimo_erro}")


def _chamar_llm(base: str, model: str, chave: str, tema: str) -> dict:
    r = requests.post(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {chave}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": _prompt_usuario(tema)},
            ],
            "temperature": 0.9,
            "max_tokens": 4000,
            "reasoning_effort": "minimal",  # raciocinio sempre ligado; minimal economiza ~75%
        },
        timeout=180,
    )
    r.raise_for_status()
    corpo = r.json()
    texto = corpo["choices"][0]["message"].get("content")
    if not texto:
        raise RuntimeError(
            f"Muse Spark sem conteudo (finish={corpo['choices'][0].get('finish_reason')}, "
            f"usage={corpo.get('usage')})"
        )
    return _normalizar(_extrair_json(texto), tema)
