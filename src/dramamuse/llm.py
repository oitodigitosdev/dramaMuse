"""Roteiro + cenas via Muse Spark (tier contributor, OpenAI-compatible).

Com dry_run=True usa um roteiro modelo deterministico, para o pipeline ser
testavel offline; fora do dry-run a falta de META_API_KEY aborta.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Callable

import requests

from .contrato import CONTRATO

SYSTEM = (
    "Voce e o roteirista de um canal dark de terror brasileiro (publico 18-34, "
    "viciado em mistério e casos estranhos). Escreve para RETENCAO maxima em shorts: "
    "hook de 0-3s com pergunta proibida ou afirmação impossível; um micro-cliffhanger "
    "a cada ~8 segundos (open loops, nunca entregue tudo de uma vez); payoff inquietante "
    "no final + CTA de comentario embutido na ultima frase (pergunta que divide opinioes). "
    "Tom: depoimento em primeira pessoa de quem viveu a noite ('eu vi', 'eu ouvi'), com a "
    "conviccao de uma testemunha, mas a historia e 100% original e NUNCA se diz real: sem "
    "datas reais, sem lugares reais com nome, sem pessoas reais, nada de 'caso real', "
    "'historia real', 'aconteceu de verdade' ou 'fato real'. Tambem PROIBIDA a metalinguagem "
    "que quebra a imersao: nunca diga que a historia e inventada, ficticia, 'para arrepiar' "
    "ou similar. A historia inteira se passa a noite ou de madrugada, antes do amanhecer. "
    "Todo personagem humano e adulto; nada de criancas ou adolescentes. "
    "Regras de monetizacao (TikTok Rewards, YPP Shorts): SEM gore explícito, tortura ou "
    "violencia grafica; SEM desinformacao, SEM discurso de odio; linguagem advertiser-friendly; "
    "estrutura variada a cada roteiro (nada de formula repetida). "
    "Responda SOMENTE JSON valido, sem markdown extra."
)

METALINGUAGEM_BANIDA = ("inventad", "fictici", "fictíci", "para arrepiar",
                        "conto inventado", "conto fict", "e ficcao", "é ficção",
                        "e ficção", "isso e fic")


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


# checagens baratas; o texto chega minusculo e sem acento
PROIBIDOS = {
    "metalinguagem": ("falas", "|".join(sorted({re.escape(_sem_acento(t))
                                                for t in METALINGUAGEM_BANIDA}))),
    "alegacao de caso real": ("falas", r"\b(casos? rea(l|is)|historias? rea(l|is)|fatos? rea(l|is)"
                                       r"|aconteceu de verdade|baseado em fatos)\b"),
    "cena de dia": ("falas", r"\b(de manha|pela manha|a tarde|de tarde|meio-dia|meio dia)\b"),
    "menor de idade": ("tudo", r"\b(child|children|kids?|teens?|teenagers?|minors?|young (girl|boy)s?"
                               r"|little (girl|boy)s?|meninas?|meninos?|criancas?|adolescentes?)\b"),
}
ESTILO_FIXO = "cinematic dark horror, photorealistic, night, fog, 9:16 vertical"
PERSONAGENS_FIXOS = (
    "Recorrencia visual: descreva o mesmo ambiente/personagem com as mesmas palavras "
    "em todas as cenas (ex: mesma enfermeira, mesmo corredor, mesma paleta) para continuidade."
)


def _extrair_json(texto: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", texto, re.S)
    blob = m.group(1) if m else texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(blob)


def _alvos() -> tuple[int, int]:
    """Cenas no meio do CONTRATO e palavras por cena para o alvo (6 x ~20)."""
    cenas = sum(CONTRATO.cenas) // 2
    return cenas, round(CONTRATO.palavras_alvo / cenas)


def _prompt_usuario(tema: str) -> str:
    (lo, hi), (min_c, max_c) = CONTRATO.palavras, CONTRATO.cenas
    cenas, por_cena = _alvos()
    return (
        f'Tema: "{tema}"\n'
        "Gere JSON com: titulo (curto, clickbait honesto); "
        f"cenas (array de {cenas} itens, cada um com FALA de cerca de {por_cena} palavras, "
        f"cerca de {cenas * por_cena} palavras no total (limite {lo}-{hi}), cerca de 40 segundos "
        "narrados, PT-BR, sem emojis; "
        f"aceito {min_c}-{max_c} cenas se a historia pedir, mantendo o total; "
        "e prompt_imagem em ingles). "
        "A historia se passa a noite ou de madrugada: deixe isso claro nas falas. "
        f"Prefixe todo prompt_imagem com: {ESTILO_FIXO}. {PERSONAGENS_FIXOS} "
        "Todo humano no prompt_imagem e adulto com idade explicita "
        "(ex: 'a 30-year-old woman', 'a 60-year-old doorman'); nunca child, kid, teen, "
        "young girl ou young boy. Se o tema citar crianca, conte com um adulto no lugar. "
        "Cada prompt_imagem deve ilustrar o beat da sua FALA (sincronia semantica). "
        "metadados: titulo_post (ate 100 caracteres, com gancho), descricao (2-3 linhas + CTA), "
        "hashtags (5-8, mistura de amplas #terror #mistério e nicho), comentario_fixado "
        "(pergunta curta que gera debate)."
    )


def _feedback(dados: dict, erro: AssertionError) -> str:
    (lo, hi), (min_c, max_c) = CONTRATO.palavras, CONTRATO.cenas
    cenas = [c for c in dados.get("cenas", []) if isinstance(c, dict)]
    palavras = sum(len(str(c.get("fala", "")).split()) for c in cenas)
    _, por_cena = _alvos()
    return (f"Voce escreveu {palavras} palavras e {len(cenas)} cenas ({erro}). "
            f"Reescreva mantendo a historia com {lo}-{hi} palavras e {min_c}-{max_c} cenas "
            f"(cerca de {por_cena} palavras por cena), seguindo todas as regras, "
            "e responda so o JSON completo.")


def feedback_duracao(palavras: int, duracao: float) -> str:
    """Pedido de reescrita quando nem o ajuste de ritmo leva a narracao a 38-42s;
    `duracao` e a medida no ritmo base, que da as palavras/s deste roteiro."""
    lo, hi = CONTRATO.palavras
    alvo = max(lo, min(hi, round(palavras / duracao * CONTRATO.duracao_alvo_s)))
    cenas, _ = _alvos()
    d_lo, d_hi = CONTRATO.duracao_s
    return (f"A narracao de {palavras} palavras durou {duracao:.1f}s".replace(".", ",")
            + f"; precisa de {d_lo:g}-{d_hi:g}s. Reescreva mantendo a historia com ~{alvo} "
            f"palavras (cerca de {round(alvo / cenas)} por cena), seguindo todas as regras, "
            "e responda so o JSON completo.")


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
    textos = {"falas": _sem_acento(falas),
              "tudo": _sem_acento(falas + " " + " ".join(c["prompt_imagem"] for c in cenas))}
    for regra, (onde, padrao) in PROIBIDOS.items():
        achado = re.search(padrao, textos[onde])
        assert not achado, f"LLM quebrou regra ({regra}): {achado.group(0)!r}"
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


def gerar_roteiro(tema: str, dry_run: bool = False,
                  medir: Callable[[dict], str | None] | None = None) -> dict:
    """Roteiro no CONTRATO. `medir` recebe cada roteiro valido e devolve None se ele
    serve ou o pedido de reescrita, que volta na mesma conversa (mesmas 3 tentativas)."""
    from .utils import sem_bearer

    chave = sem_bearer(os.getenv("META_API_KEY", "") or os.getenv("MUSE", ""))
    if dry_run:
        return _modelo_local(tema)
    if not chave:
        raise RuntimeError("META_API_KEY ausente: sem --dry-run o roteiro exige o Muse Spark")
    base = os.getenv("META_API_BASE", "https://api.meta.ai/v1").rstrip("/")
    model = os.getenv("MUSE_SPARK_MODEL", "muse-spark-1.3")
    mensagens = [{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": _prompt_usuario(tema)}]
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            texto = _chamar_llm(base, model, chave, mensagens)
            dados = _extrair_json(texto)
        except Exception as e:  # rede ou JSON truncado/invalido: transiente, tenta de novo
            ultimo_erro = e
            print(f"LLM tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
            continue
        try:
            dados = _normalizar(dados, tema)
        except AssertionError as e:  # fora do contrato: devolve o erro medido na conversa
            ultimo_erro, pedido = e, _feedback(dados, e)
        else:
            pedido = medir(dados) if medir else None
            if pedido is None:
                return dados
            ultimo_erro = RuntimeError(pedido)
        print(f"LLM tentativa {tentativa + 1} recusada ({ultimo_erro}), pedindo reescrita...",
              flush=True)
        mensagens = mensagens + [{"role": "assistant", "content": texto},
                                 {"role": "user", "content": pedido}]
    raise RuntimeError(f"Muse Spark falhou 3x: {ultimo_erro}")


def _chamar_llm(base: str, model: str, chave: str, mensagens: list[dict]) -> str:
    r = requests.post(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {chave}"},
        json={
            "model": model,
            "messages": mensagens,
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
    return texto
