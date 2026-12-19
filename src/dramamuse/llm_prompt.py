"""Prompts e roteiros de exemplo do roteiro (lado "texto" do llm.py).

Aqui mora o que e dado para o modelo e nao transporte: o SYSTEM/SYSTEM_EN de cada
perfil, os PROIBIDOS/PROIBIDOS_EN (regex medidos no roteiro pronto), o estilo fixo de
imagem, as regras de estrutura OIT-75 (rehook de meio, loop invisivel e o filtro
anti-slop `validacao.FRASES_PROIBIDAS_SLOP`), os pedidos do usuario e das reescritas (duracao, qualidade, campo vazio) e
os roteiros deterministicos do --dry-run.

`llm.py` importa daqui e reexporta os nomes, entao `from .llm import SYSTEM_EN` e
`monkeypatch.setattr(llm, "ESTILO_FIXO", ...)` continuam valendo. A cadeia de
providers, o retry HTTP, a configuracao e a validacao de contrato ficam em `llm.py`.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import TYPE_CHECKING

from . import capa
from .contrato import perfil_ativo
from .validacao import FRASES_PROIBIDAS_SLOP

if TYPE_CHECKING:  # so para a anotacao de `_pedido_campo_vazio`; import tardio evita ciclo
    from .llm import CampoVazio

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

SYSTEM_EN = (
    f'You write standalone English-language folklore horror shorts for "{capa.SERIE_PADRAO}". '
    "Each story is complete and understandable on its own, with its own named adult protagonist. "
    "No shared narrator, truck driver, season, canon, callback, previous chapter or sequel hook. "
    "Choose a culturally grounded folklore creature and setting appropriate to the brief. "
    "Tell original fiction without claiming true events, real people or explicit years. "
    "All humans are adults. Night or before dawn. No gore, torture, hate or graphic violence. "
    "Write for retention on a single causal chain: open on the wrong thing already happening, "
    "keep one concrete question unanswered until the twist, make every scene change the "
    "situation, and close on a changed image of the opening or on a new present threat. "
    "Return only valid JSON."
)

# Variante do T2: o mascote é o narrador em 1ª pessoa (menino de ~10 anos), então
# o sistema não pode exigir protagonista adulto nem "todos os humanos adultos".
# O T1 continua com `SYSTEM_EN` byte a byte igual.
SYSTEM_EN_ANIMADO = (
    f'You write standalone English-language folklore horror shorts for "{capa.SERIE_PADRAO}". '
    "Each story is complete and understandable on its own, with its own setting and creature. "
    "The story is told in the first person by the narrator, a boy about 10 years old who "
    "lives the events; adult characters (grandmother, father, neighbor) may appear only as "
    "secondary characters. "
    "No season, canon, callback, previous chapter or sequel hook. "
    "Choose a culturally grounded folklore creature and setting appropriate to the brief. "
    "Tell original fiction without claiming true events, real people or explicit years. "
    "Night or before dawn. No gore, torture, hate or graphic violence. "
    "Return only valid JSON."
)

REGRAS_GANCHO_EN = (
    "HOOK (first two seconds, judged): the first spoken sentence shows the wrong "
    "thing (the concrete threat or anomaly) or immediate danger with stakes, in at "
    "most 10 words; never open with a generic warning (never, don't, do not, "
    "beware), a rhetorical question or a scenery/setup line. gancho_tela.imagem_frame0 "
    "and the anchor-0 image of scene 1 show a concrete physical clue tied to the "
    "named creature or anomaly as the main subject, in close-up or medium shot, "
    "with the deep red accent on the wrong detail; a scenery-only or "
    "atmosphere-only shot is not a hook image, and show the creature body only "
    "after its spoken presentation. Name the creature or the concrete threat in "
    "both image descriptions using its exact name. "
    "The first three seconds also say who is in danger and what they lose if the "
    "rule is broken; no backstory and no establishing shot before that. "
)

REGRAS_GANCHO_SOBREVIVENCIA_EN = (
    "HOOK (first 0-3 seconds, survival rule): open immediately with a concrete "
    "survival rule or uncanny physical anomaly in at most 10 words (for example: "
    "'If the whistle sounds distant, he stands right behind you.'). Zero backstory, "
    "zero location setup ('In rural...', 'Legend says...', 'One night...'), zero "
    "generic warnings starting with never/don't/beware, and zero rhetorical questions. "
    "A country or legend region named by the brief is allowed once as grounded "
    "context, never as a travel description. "
    "Follow in seconds 3-5 with a concrete sensory escalation that opens a mystery "
    "loop. gancho_tela.imagem_frame0 and the anchor-0 image of scene 1 show a "
    "concrete physical clue tied to the named creature or anomaly, never its "
    "body, in tight close-up with deep red accent on the wrong detail. "
    "Name the creature or the concrete threat in both image descriptions. Use "
    "its exact name in both. "
    "Show the creature only after its spoken presentation. "
)


def gancho_sobrevivencia_ativo() -> bool:
    """Ativa a abertura de regra de sobrevivencia via `DRAMAMUSE_GANCHO_SOBREVIVENCIA=1`."""
    return os.getenv("DRAMAMUSE_GANCHO_SOBREVIVENCIA", "").strip().lower() in {
        "1", "true", "sim", "on",
    }


def regras_gancho_en(*, sobrevivencia: bool | None = None) -> str:
    """Regras de gancho EN ativas (padrao ou regra de sobrevivencia)."""
    ativo = gancho_sobrevivencia_ativo() if sobrevivencia is None else bool(sobrevivencia)
    return REGRAS_GANCHO_SOBREVIVENCIA_EN if ativo else REGRAS_GANCHO_EN


REGRAS_PLANO_CAUSAL_EN = (
    "CAUSAL PLAN BEFORE PROSE (same reply, no extra call): return the "
    "top-level object `plano_causal` using EXACTLY this mini-schema (field "
    "names are literal, including the nested `ganchos[].texto` and "
    "`promessas[].texto`): "
    "plano_causal={fato_central:'...', ameaca:'...', regra:'...', "
    "virada:'...', preco:'...', "
    "ganchos:[{tipo:'consequencia', texto:'<=10 words', "
    "prova_visivel:'visible proof in words (text field, NOT a score)', "
    "notas:{especificidade:1-5, prova_visivel:1-5, viabilidade:1-5, "
    "vinculo_fecho:1-5}}, {tipo:'contradicao', ...same fields...}, "
    "{tipo:'escolha_urgente', ...same fields...}], "
    "escolha:{tipo:'<winning tipo>', texto:'<exact copy of that "
    "ganchos[].texto>', justificativa:'...'}, "
    "continuacao:{prova_frase:'<exact >=3-word phrase>', "
    "preco_frase:'<exact >=3-word phrase>'}, "
    "cenas:[{agente:'...', objetivo:'...', informacao_conhecida:'...', "
    "informacao_oculta:'...', acao:'...', mudanca:'...', "
    "consequencia:'...', ancora_fala:'<exact >=3-word phrase>'}], "
    "promessas:[{texto:'...', ancora_fala:'<exact >=3-word phrase>', "
    "cena_pagamento:<later scene number>, ancora_pagamento:'<exact "
    ">=3-word phrase>'}]}. "
    "Note the disambiguation: `ganchos[].prova_visivel` is TEXT naming the "
    "visible proof; `ganchos[].notas.prova_visivel` is the 1-5 SCORE. "
    "From ONE `fato_central` propose the 3 hooks above (consequencia = "
    "consequence first, contradicao = contradiction, escolha_urgente = "
    "urgent choice), score each in `notas` (`viabilidade` scores high only "
    "when the beat is stageable with simple assets at low cost), and choose "
    "the highest total "
    "(ties at the top are allowed) in `escolha`. `escolha.texto` must be "
    "CHARACTER-FOR-CHARACTER the winning `ganchos[].texto` AND, normalized, "
    "EQUAL to the whole first spoken sentence of scene 1 — not a substring "
    "in the middle of that sentence. "
    "OPENING RHYTHM (editorial targets for pacing, never measured seconds "
    "and never a reason to pad or distort a line): 0-2s the chosen hook is a "
    "concrete, aggressive event already happening; 2-5s "
    "`continuacao.prova_frase` is immediate proof that kills the obvious "
    "explanation; 5-10s `continuacao.preco_frase` shows the price or choice "
    "closing a way out. prova_frase and preco_frase are exact contiguous "
    "WHOLE-WORD phrases (>=3 words each, never a fragment inside a word), "
    "in that order, after the hook and never overlapping each other nor "
    "embedded in the hook sentence. `cenas` has exactly one record per "
    "spoken scene; `cenas[].ancora_fala` is an exact >=3-word contiguous "
    "phrase from that scene's own fala. A later scene may repeat an "
    "`acao` only with a NEW `mudanca` AND a NEW `consequencia`; never "
    "repeat an `acao`+`mudanca` pair, a whole scene record, or the "
    "previous scene's fala word-for-word. `promessas` lists what opens in "
    "scene 1 (plus any later promise): `promessas[].texto` names the "
    "promise, `promessas[].ancora_fala` is its exact >=3-word opening "
    "phrase, `promessas[].cena_pagamento` is a LATER scene and "
    "`promessas[].ancora_pagamento` its exact >=3-word phrase there — "
    "every promise is paid later in speech. "
    "EDITORIAL CAUSALITY: justify each decisive choice by a visible "
    "motivation in speech (who wants what, what they stand to lose) before "
    "the act; keep chronology and the narrator's knowledge consistent (the "
    "narrator knows only what they have witnessed or learned by then, never "
    "information still hidden); show the origin of every object used (where "
    "it came from, who held it) before it matters; prepare any supernatural "
    "exception to the rule before it breaks it and charge it with a visible "
    "consequence; make the resolution resignify the particular object or "
    "clue opened in scene 1, so the ending could not close another legend "
    "— land that resignification BEFORE the mandatory closing question, "
    "if any (the format close below still governs the last line). "
    "RESPECT EACH FORMAT'S OWN CLOSE AND OPENING: atlas/R5 (fecho=ordem) "
    "states the UPPERCASE order in scene 1, repeats the exact order in the "
    "PENULTIMATE scene, and leaves the consequence for the final scene "
    "(do not repeat the order a third time in the final scene); "
    "ficha/roleta/R1 (fecho=pergunta) end the last fala with '?'; on "
    "roleta the chosen `ganchos[].texto`/`escolha.texto` is the physical-"
    "danger sentence WITHOUT '?', scene 1 then asks its short survival "
    "question (<=10 words before the '?'), and prova_frase/preco_frase "
    "come only in scene 2, after the wheel; R4 pesadelo never closes "
    "with a question — end on a short present-threat phrase; R2 top5 and "
    "R3 duelo close with their final question. "
)

REGRAS_NARRADOR_ANIMADO = (
    "T2 ANIMATED NARRATOR (overrides the default adult-protagonist guidance): "
    "the story is told in the first person by the narrator, a boy about 10 years "
    "old in a green hoodie. He is the protagonist who lives every beat; never "
    "make an adult the protagonist, and adults (grandmother, father, neighbor) "
    "may appear only as secondary characters. Keep the first-person voice ('I', "
    "'my') throughout. Do not state his age and never use child/boy/kid/teen "
    "words in the spoken lines or image descriptions: the T2 visuals already use "
    "the brand mascot. "
)

# Direção editorial do T1 (template de vídeo `dossie` com roteiro `espelho`).
# Substitui a referência genérica ao "modelo Pontianak": o que o modelo precisa
# saber é o motor de retenção, não o nome da pesquisa.
DIRECAO_T1_EN = (
    "T1 STORY ENGINE (one night, one narrator, one place, one rule): "
    "(1) 0-3s: the first spoken sentence shows the wrong thing already in motion, "
    "at most 10 words, with a concrete physical clue to the named threat in "
    "frame 0 and the creature body shown only after its spoken presentation. "
    "(2) 3-10s: say who is in danger and what they lose; no biography. "
    "(3) Every 6-8s open a concrete question and answer the previous one; each "
    "scene ends on a small turn, never on a summary. "
    "(4) Include one failed physical attempt that makes the danger worse. "
    "(5) Plant one concrete clue in the first third and pay it off at the twist "
    "through an action, not an explanation. "
    "(6) The narrator makes an active choice with a cost. "
    "(7) Close on a new present threat or on the opening image with a changed "
    "meaning; the final line must not restate the title or ask the viewer a "
    "generic question. "
    "COHESION: one causal chain from hook to ending; keep objects, access, "
    "geography and the supernatural rule consistent; state the rule before it is "
    "used; no new entity or ability after the midpoint; cause "
    "before effect; never repeat a beat with different words. "
)

# Batidas dos pilotos em inglês editorial. O catálogo mistura PT e EN e não é
# alterado: aqui a mesma ordem de batidas vira direção executável e compatível
# com `abertura.py` e com os validadores de formato.
_BATIDAS_POR_ROTEIRO: dict[str, tuple[str, ...]] = {
    "sobreviva": (
        "hook 0-3s with a concrete physical clue tied to the named creature, "
        "never its body, and show the creature only after its spoken "
        "presentation. would_you = a concrete threat "
        "closing in, then 'Would you survive this? One of the monsters has "
        "escaped: the <creature> of <place>'. atlas = 'In <country>, <signal>' "
        "then the survival order in CAPS.",
        "appearance in 2-3 concrete traits and where it lives",
        "how it hunts: one sensory signal that it is near; if it fits, it "
        "imitates someone trusted",
        "survival rule with a ritual protection: 'If you hear X, do Y. Never Z.'",
        "close: the question 'Would you have survived?' or an order in CAPS",
    ),
    "top5": (
        "hook 0-3s: a concrete in-scene threat or a concrete physical clue tied "
        "to a named creature, then 'Five Brazilian legends that...' with each "
        "creature shown only after its card's spoken presentation",
        "5 cards of 15-18s in rising fear order: name and place, one visual "
        "trait, the lethal detail, the protection rule",
        "the last card is the strongest and must not introduce a new rule",
        "close: 'Which one would you not survive?'",
    ),
    "duelo": (
        "X vs Y. Who wins? opening on a concrete physical clue tied to one "
        "named fighter, never its body (a Brazilian legend "
        "against a famous outside one when possible); show each creature only "
        "after its spoken presentation in its own round",
        "round 1 X: power, how it hunts, traditional weakness",
        "round 2 Y: the same three beats",
        "clash in 3 action beats that exploit the stated weaknesses",
        "verdict with a turn decided by the folklore weakness",
        "close: 'Who do you think wins?'",
    ),
    "pesadelo": (
        "0-5s: a concrete physical clue tied to the named creature, never its "
        "body, plus 'In <place>, <who> learns one rule: <rule>', showing the "
        "creature only after its spoken presentation",
        "lore 5-30s: 2-3 traits, what it does, the traditional protection",
        "encounter 30s-2:30: a broken rule, danger imitating a known voice, an "
        "adult protecting with the ritual",
        "escape 2:30-2:50: the protection works only barely, with a physical sign",
        "last 5s: the threat returns today, close to the narrator; one short "
        "sentence, no question",
    ),
}

_ABERTURA_POR_ROTEIRO: dict[str, str] = {
    "sobreviva": (
        "OPENING (sobreviva): sentence 1 is a concrete physical threat closing in "
        "on the viewer, at most 10 words. would_you variant: put the exact "
        "challenge 'Would you survive this?' and 'One of the monsters has escaped' "
        "in sentences 2-3, never as sentence 1; name the creature and the place "
        "by the third sentence. atlas variant: after the action say 'In <country>, "
        "<signal>.' with the country and the concrete signal, at most 10 words; "
        "when the country begins with an article (for example 'the Philippines'), "
        "do not start with 'In the' — lead with the signal and name the country "
        "later in the same sentence, because the local opening gate rejects a "
        "scenery prefix. Next give the exact survival order in CAPS; "
        "show what happens to someone who breaks it. Do not use "
        "'Would you survive this?' or 'One of the monsters has escaped' in the "
        "atlas variant; those belong only to the other variant. Make the threat "
        "act on the viewer within 7 seconds. "
    ),
    "top5": (
        "OPENING (top5): sentence 1 is a concrete in-scene threat or strange "
        "track, at most 10 words. The count line 'Five Brazilian legends' and, "
        "in the question variant, the question come after that first concrete "
        "statement, never as sentence 1. Put a concrete physical clue tied to "
        "the creature named in the hook (exact name, no visible body) in both "
        "gancho_tela.imagem_frame0 and the anchor-0 image of scene 1, and show "
        "each creature only after its card's spoken presentation. Then "
        "run the five cards in rising fear order; each card says its name, "
        "place, one visual, the lethal detail and the protection out loud, and "
        "the last card is the strongest without adding a new rule. "
    ),
    "duelo": (
        "OPENING (duelo): sentence 1 is a concrete clash image, at most 10 "
        "words. Sentence 2 names both fighters and asks 'Who wins?'. Never open "
        "on the question or on a tale framing. Put a concrete physical clue "
        "tied to one named fighter (exact name, no visible body) in both "
        "gancho_tela.imagem_frame0 and the anchor-0 image of scene 1, and show "
        "each creature only after its spoken presentation in its round. State each "
        "side's power, hunt and weakness in its own round before the clash, and "
        "make every clash move exploit a weakness already stated. "
    ),
    "pesadelo": (
        "OPENING (pesadelo): sentence 1 is the concrete threat or the trusted "
        "voice at the door, at most 10 words. Serie variant: put 'Who is it "
        "tonight?' as the next sentence, inside the first 95 characters, never "
        "as sentence 1. Then say 'In <place>, you learn one rule: <rule>' in the "
        "same opening scene; when the place begins with an article (for example "
        "'a backland town'), never make that the first sentence, because the "
        "local opening gate rejects a scenery prefix. The opening scene shows "
        "only a concrete physical clue tied to the named creature (exact name, "
        "no visible body), and the creature appears only after its spoken "
        "presentation in the lore. Make the threat act within 7 seconds. "
    ),
}

_RETENCAO_POR_ROTEIRO: dict[str, str] = {
    "sobreviva": (
        "RETENTION: one creature, one place, one night. State the rule before it "
        "is tested, show one signal of approach and one failed escape, and let "
        "the ending answer the opening rule: the viewer must be able to replay "
        "the first line with a new meaning. "
    ),
    "top5": (
        "RETENTION: each card is a closed loop (name, place, one visual, one "
        "lethal detail, one protection) and the fear must rise card by card; no "
        "two cards may share the same rule; the last card is the strongest, not "
        "a new mechanism. "
    ),
    "duelo": (
        "RETENTION: each round states power, hunt and weakness; every clash beat "
        "exploits a weakness already stated; the verdict turns on the folklore "
        "weakness, never on a new power, and the losing side must have a real "
        "chance until the last clash. "
    ),
    "pesadelo": (
        "RETENTION: one broken rule drives the whole night; the danger escalates "
        "by imitating a trusted voice; the protection works only barely; the "
        "last line brings the threat to today, close to the narrator. "
    ),
}

_CAMPOS_POR_ROTEIRO: dict[str, str] = {
    "sobreviva": (
        "REQUIRED JSON FIELDS: criatura, local, gancho, desfecho, gancho_tela; "
        "atlas variant also needs pais, sinal and ordem (ordem in CAPS). "
    ),
    "top5": (
        "REQUIRED JSON FIELDS: criatura list is not needed; include each card's "
        "facts in its spoken scene (name, place, visual, lethal detail, "
        "protection, fear rank 1-5) and the exact closing question. "
    ),
    "duelo": (
        "REQUIRED JSON FIELDS: duelo with x and y, each having nome, poder, "
        "caca, fraqueza, fraqueza_detalhe; veredito with vencedor and virada. "
    ),
    "pesadelo": (
        "REQUIRED JSON FIELDS: criatura, local, quem, regra, gancho_tela; the "
        "spoken beats are abertura, lore, encontro, fuga, fecho. "
    ),
}

_CENAS_POR_ROTEIRO: dict[str, str] = {
    "sobreviva": (
        "SCENES: spread the five beats across the scene count; keep the hook in "
        "scene 1 and the closing line in the last scene. "
    ),
    "top5": (
        "SCENES: exactly seven — one hook, five cards, one closing question; "
        "each card is its own scene. "
    ),
    "duelo": (
        "SCENES: exactly eight — hook, round X, round Y, three clash beats, "
        "verdict, closing question. "
    ),
    "pesadelo": (
        "SCENES: spread the five beats across the scene count; the opening scene "
        "holds the rule and the series question, while the creature waits for "
        "its spoken presentation in the lore. "
    ),
}

_REGRA_FORMATO_COMUM = (
    "COHESION: one causal chain from hook to ending; every scene changes the "
    "situation; keep objects, access, geography and the rule consistent; plant "
    "the clue before the twist; no new entity or ability after the midpoint; "
    "cause before effect; never repeat a beat with different words. "
    "State the rule before it is used and never make the first spoken sentence a "
    "restatement of the title. "
)

_REGRA_PISTA_QUADRO_ZERO = (
    "FRAME-ZERO AND ANCHOR-ZERO IMAGES: gancho_tela.imagem_frame0 and the "
    "anchor-0 image of scene 1 must each use the exact creature name "
    "and show a concrete "
    "physical clue tied to that named creature instead of its body (for "
    "example, 'Fire Snake tracks'), in close-up or medium shot with the deep "
    "red accent on the wrong detail; no scenery-only image and no visible body "
    "in frame 0 or anchor 0. Show each creature only after its spoken "
    "presentation. "
)


def _regras_abertura_formato(formato: dict) -> str:
    """Abertura compatível com o formato e com o portão local de `abertura.py`."""
    return _ABERTURA_POR_ROTEIRO.get(formato["template"], REGRAS_GANCHO_EN)


def _rubrica_formato(formato: dict) -> str:
    return (
        f"Judge this {formato['nome']} episode as a {formato['template']} "
        "format, not as a single-protagonist story: score the opening friction, "
        "how fast the concrete threat escalates, whether every rule is stated "
        "before it is used, whether each beat adds new information, and how the "
        "ending earns the comment. Do not reject for word count or duration; "
        "reject vague hooks, repeated beats and contradictions."
    )


def _instrucoes_formato(formato: dict) -> tuple[str, str]:
    """Duracao/alvo de palavras e bloco editorial de um roteiro piloto."""
    from .roteiros import registro as roteiros_registro

    duracao = formato.get("duracao_s")
    alvo = roteiros_registro.alvo_palavras(formato)
    if duracao and alvo:
        lo, hi = duracao
        instrucao = (
            f"For this format aim for {alvo[0]}-{alvo[1]} words so the narration "
            f"lands in its {lo:g}-{hi:g}s target, replacing the generic duration "
            "reference. The word band is the enforced pre-render proxy; the "
            "seconds stay flexible, so never trade causality, clarity or natural "
            "speech for an exact count. ")
    elif duracao:
        lo, hi = duracao
        instrucao = (
            f"For this format aim for a narration of {lo:g}-{hi:g}s, replacing the "
            "generic duration reference. Keep the seconds flexible and protect the "
            "causal chain over an exact count. ")
    else:
        instrucao = ("Keep the narration natural; this format has no fixed duration. ")
    template = formato["template"]
    linhas = [f"FORMAT {formato['nome']} ({template} "
              f"v{formato['versao']}):"]
    batidas = _BATIDAS_POR_ROTEIRO.get(template, tuple(formato.get("batidas") or ()))
    if batidas:
        texto_batidas = " ".join(f"({i}) {b}"
                                 for i, b in enumerate(batidas, 1))
        linhas.append("Follow these story beats in order, spreading them across "
                      "the scenes; split a beat across two scenes only to give "
                      "each image a distinct visible moment: " + texto_batidas)
    if formato.get("variantes"):
        variantes = ", ".join(f"{slot}={opcao}"
                              for slot, opcao in formato["variantes"].items())
        linhas.append("Use these chosen variants exactly: " + variantes + ".")
    linhas.append(_regras_abertura_formato(formato))
    linhas.append(_RETENCAO_POR_ROTEIRO.get(template, ""))
    linhas.append(_CENAS_POR_ROTEIRO.get(template, ""))
    linhas.append(_REGRA_FORMATO_COMUM)
    linhas.append(_REGRA_PISTA_QUADRO_ZERO)
    linhas.append(_CAMPOS_POR_ROTEIRO.get(template, ""))
    linhas.append(
        "Start each of the first two scenes with a sentence of at most ten words. "
        "Within seven seconds show a consequence of the threat, and bring that "
        "same detail back in the ending with a changed meaning.")
    return instrucao, " ".join(linha for linha in linhas if linha)


def _prompt_avulso(tema: str, ct, template_video: str | None = None,
                   formato: dict | None = None) -> str:
    from .estilo_xilogravura import ESTILO

    if formato is not None:
        duracao_alvo, bloco_formato = _instrucoes_formato(formato)
    else:
        duracao_alvo = (
            f"Aim for {ct.palavras[0]}-{ct.palavras[1]} words, about "
            f"{ct.duracao_alvo_s:g}s; these are flexible references, never "
            "sacrifice coherence or natural narration. ")
        bloco_formato = ""
    if template_video == "atlas":
        bloco_formato += (
            " Use seven or eight scenes. Scene one starts with immediate action, "
            "then names the country and the audible signal and states a short "
            "UPPERCASE command. Scene two demonstrates the signal. Show three "
            "or four escalating encounters, repeat the exact command in the "
            "penultimate scene and close with its consequence.")
    elif template_video == "ficha":
        bloco_formato += (
            " Give three visible identifying details. In the penultimate scene "
            "state one survival rule in under 65 characters. End with a single "
            "spoken question under 65 characters.")
    elif template_video == "roleta":
        bloco_formato += (
            " In scene one start with 3-5 words of physical danger, then ask "
            "'Would you survive this?' End the scene there. Wait for the wheel "
            "spin before showing the creature; until then show only the named "
            "creature's concrete physical clue, never its body. Introduce the "
            "escaped creature by name and place in scene two. Reveal its body "
            "only once the spin ends and the name is spoken.")
    narrador = REGRAS_NARRADOR_ANIMADO
    rubrica = ct.regras.rubrica
    if formato:
        rubrica = _rubrica_formato(formato)
        narrador = ("The green hoodie mascot appears on screen. Do not mention age "
                    "in narration. Other human characters are adults. ")
    abertura = (_regras_abertura_formato(formato) if formato
                else f"{regras_gancho_en()} {DIRECAO_T1_EN}")
    return (
        f"Write one new standalone story. Brief or job identity: {tema}. "
        "If only an avulso date is provided, invent the premise, creature and location yourself. "
        + (bloco_formato + " " if formato else "")
        + "Keep possession of objects, geography, access, rules and cause/effect consistent. "
        "Natural spoken prose with and/so/then/but transitions and varied sentence lengths. "
        "Avoid more than two isolated short sentences, encyclopedia definitions, exposition "
        "dumps, colon reveals, announcing the scare, suddenly as a shortcut, mechanical "
        "first/second/third repetition, literal mirrored endings, abstract adjectives without "
        "physical action, or a hook that assumes a previous viewer. "
        + (narrador if template_video in ("animado", "roleta") else "")
        + ("" if formato else abertura)
        + "Frame-zero hook text (gancho_tela.texto) is a complete, self-contained phrase or "
        "clause, no spoiler, up to six words, never ending on a function word (article, "
        "preposition, conjunction or open contraction). Put a physical action in every scene. "
        f"{rubrica} {REGRAS_ANTI_SLOP_EN} {REGRAS_PLANO_CAUSAL_EN}"
        f"{duracao_alvo}"
        f"Use {ct.cenas[0]}-{ct.cenas[1]} scenes, each with fala (English), estilo_voz and "
        "exactly two imagens objects: ancora (0 to 1), descricao, personagens ("
        + ("adult characters apart from the brand mascot, who is never a separate asset"
           if formato and template_video in ("animado", "roleta") else
           "adult ages for adult characters; the first-person narrator is the brand "
           "mascot, a boy about 10, and is never described as a separate character"
           if template_video in ("animado", "roleta") else "adult ages")
        + "), enquadramento. Each image depicts its spoken beat; maintain character appearances "
        f"within this story. All descriptions start with {ESTILO}. "
        "Palette exclusively black, off-white and deep red; no photographic or amber palette. "
        "Other JSON fields: titulo, estrutura, criatura, local, gancho, tipo_twist, desfecho, "
        "cena_virada (1-based number of the scene where the twist lands, between 2 and the "
        "scene count), "
        + ("" if formato else
           "rehook (actual spoken line), loop_fim_inicio, loop_bridge, ")
        + "humor_bgm (one of "
        "relato_sobrenatural, caso_estranho, terror_psicologico, noturno_neutro), "
        "gancho_tela (object with texto and imagem_frame0 in the same woodcut style). "
        f'metadados: titulo_post (up to 100 characters, format "<Title> | {capa.SERIE_PADRAO}", '
        "no season numbering), "
        "descricao (story caption and optional question), hashtags (3-5), comentario_fixado, "
        "formato_titulo and folklore_note. No image-prompt words in viewer captions. "
        "Do not return serial continuity fields. Put `cenas` BEFORE `plano_causal` in the JSON output "
        "so every `ancora_fala`, `prova_frase`, `preco_frase` and `ancora_pagamento` is copied "
        "character-for-character (3-5 contiguous words) from the final `cenas[].fala` you just wrote. "
        "Retention, narrative, natural prose, anti-AI "
        "cliches, emotional involvement and viral potential are editorial judgments, not "
        "claims about measured audience behavior."
    )


METALINGUAGEM_BANIDA = ("inventad", "fictici", "fictíci", "para arrepiar",
                        "conto inventado", "conto fict", "e ficcao", "é ficção",
                        "e ficção", "isso e fic")


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


_MENOR_RE = (r"\b(child|children|kids?|teens?|teenagers?|minors?|young (girl|boy)s?"
             r"|little (girl|boy)s?|meninas?|meninos?|criancas?|adolescentes?)\b")

PROIBIDOS = {
    "metalinguagem": ("falas", "|".join(sorted({re.escape(_sem_acento(t))
                                                for t in METALINGUAGEM_BANIDA}))),
    "alegacao de caso real": ("falas", r"\b(casos? rea(l|is)|historias? rea(l|is)|fatos? rea(l|is)"
                                       r"|aconteceu de verdade|baseado em fatos)\b"),
    "cena de dia": ("falas", r"\b(de manha|pela manha|a tarde|de tarde|meio-dia|meio dia)\b"),
    "menor de idade": ("tudo", _MENOR_RE),
}
PROIBIDOS_EN = {
    "metalinguagem": ("falas", r"\b(fictional|made up|not a true story|this is fiction|just a story)\b"),
    "alegacao de fato real": ("tudo", r"\b(true story|real story|based on true events"
                                      r"|based on a true story|this really happened|actual case)\b"),
    "menor de idade": ("tudo", _MENOR_RE),
    "gore": ("tudo", r"\b(gore|dismember\w*|decapitat\w*|mutilat\w*|blood-soaked)\b"),
    "ano explicito": ("tudo", r"\b(19|20)\d{2}\b"),
}
ESTILO_FIXO = "cinematic dark horror, photorealistic, night, fog, 9:16 vertical"
PERSONAGENS_FIXOS = (
    "Recorrencia visual: descreva o mesmo ambiente/personagem com as mesmas palavras "
    "em todas as cenas (ex: mesma enfermeira, mesmo corredor, mesma paleta) para continuidade."
)
# O perfil PT histórico conserva a estrutura OIT-75. O EN usa ct.regras.rubrica.
_LISTA_SLOP = ", ".join(f'"{frase}"' for frase in FRASES_PROIBIDAS_SLOP)
REGRAS_ESTRUTURA = (
    "Regras de estrutura (obrigatorias, nao sao opcionais): "
    "REHOOK DE MEIO (cena 3 ou 4, por volta de 15-20 s): uma frase afiada que "
    "contradiz a primeira suspeita do espectador e reabre a tensao antes do "
    "climax; LOOP INVISIVEL (ultima cena -> cena 1): a ultima frase precisa "
    "emendar, no sentido ou na gramatica, na primeira frase, para o replay "
    "parecer continuo; SEM CLICHE DE IA: nunca use " + _LISTA_SLOP + "."
)
REGRAS_ANTI_SLOP_EN = "NO AI CLICHES: never use " + _LISTA_SLOP + "."
SYSTEM = f"{SYSTEM} {REGRAS_ESTRUTURA}"
SYSTEM_EN = f"{SYSTEM_EN} {REGRAS_ANTI_SLOP_EN}"
SYSTEM_EN_ANIMADO = f"{SYSTEM_EN_ANIMADO} {REGRAS_ANTI_SLOP_EN}"


def _alvos(ct) -> tuple[int, int]:
    """Cenas no meio do contrato e palavras por cena para o alvo."""
    cenas = sum(ct.cenas) // 2
    return cenas, round(ct.palavras_alvo / cenas)


def _prompt_usuario(tema: str, ct) -> str:
    (lo, hi), (min_c, max_c) = ct.palavras, ct.cenas
    cenas, por_cena = _alvos(ct)
    return (
        f'Tema: "{tema}"\n'
        "Gere JSON com: titulo (curto, clickbait honesto); "
        f"cenas (array de {cenas} itens, cada um com FALA de cerca de {por_cena} palavras, "
        f"cerca de {cenas * por_cena} palavras no total (limite {lo}-{hi}), cerca de 40 segundos "
        "narrados, PT-BR, sem emojis; "
        f"aceito {min_c}-{max_c} cenas se a historia pedir, mantendo o total; "
        "e prompt_imagem em ingles). "
        "Inclua tambem rehook (a frase da cena 3 ou 4 que contradiz a primeira "
        "suspeita) e loop_fim_inicio (o objeto ou frase concreta que a ultima fala "
        "divide com a primeira, para o replay fechar). "
        "A historia se passa a noite ou de madrugada: deixe isso claro nas falas. "
        f"{REGRAS_ESTRUTURA} "
        f"Prefixe todo prompt_imagem com: {ESTILO_FIXO}. {PERSONAGENS_FIXOS} "
        "Todo humano no prompt_imagem e adulto com idade explicita "
        "(ex: 'a 30-year-old woman', 'a 60-year-old doorman'); nunca child, kid, teen, "
        "young girl ou young boy. Se o tema citar crianca, conte com um adulto no lugar. "
        "Cada prompt_imagem deve ilustrar o beat da sua FALA (sincronia semantica). "
        "metadados: titulo_post (ate 100 caracteres, com gancho), descricao (2-3 linhas + CTA), "
        "hashtags (5-8, mistura de amplas #terror #mistério e nicho), comentario_fixado "
        "(pergunta curta que gera debate)."
    )


def _prompt_usuario_en(tema: str, ct, template_video: str | None = None,
                       formato: dict | None = None) -> str:
    """Pedido do roteiro EN independente (2 imagens por cena e ancora)."""
    return _prompt_avulso(tema, ct, template_video=template_video, formato=formato)


def feedback_duracao(palavras: int, duracao: float, ct=None) -> str:
    """Pedido de reescrita quando nem o ajuste de ritmo leva a narracao ao alvo do
    contrato do perfil; `duracao` e a medida no ritmo base, que da as palavras/s
    deste roteiro."""
    ct = ct or perfil_ativo()
    if ct.regras.duracao_flexivel:
        return (f"The narration lasted {duracao:.1f}s. Duration is an editorial target, "
                "not a rejection criterion. Preserve the coherent story and natural "
                "narration; do not rewrite solely to fit a time window.")
    lo, hi = ct.palavras
    alvo = max(lo, min(hi, round(palavras / duracao * ct.duracao_alvo_s)))
    cenas, _ = _alvos(ct)
    d_lo, d_hi = ct.duracao_s
    if ct.tomadas:  # perfil EN: feedback no idioma do roteiro
        return (f"The narration of {palavras} words lasted {duracao:.1f}s; it must be "
                f"{d_lo:g}-{d_hi:g}s. Rewrite keeping the story at ~{alvo} words "
                f"(about {round(alvo / cenas)} per scene), following all the rules, "
                "and reply with the complete JSON only.")
    return (f"A narracao de {palavras} palavras durou {duracao:.1f}s".replace(".", ",")
            + f"; precisa de {d_lo:g}-{d_hi:g}s. Reescreva mantendo a historia com ~{alvo} "
            f"palavras (cerca de {round(alvo / cenas)} por cena), seguindo todas as regras, "
            "e responda so o JSON completo.")


_PAYOFF_FECHAMENTO_RE = re.compile(
    r"\b(?:payoff|fechamento|fecho|closing|ending|desfecho|resolution|resolucao|"
    r"conclusion|conclusao|final)\b",
    re.IGNORECASE)

_ORIENTACAO_PAYOFF_EN = (
    "Concrete fix for a weak payoff: make the final scenes resolve the central "
    "mystery through a visible action or reveal that pays off the opening setup, "
    "instead of explaining it away. Concrete fix for a weak closing: end on a new "
    "present threat or a sharp unsettling ambiguity tied to the opening loop, with "
    "the last spoken line landing as a clear hook, not a mechanical repeat or summary."
)
_ORIENTACAO_PAYOFF_PT = (
    "Orientacao concreta para payoff fraco: faca as ultimas cenas resolverem o "
    "misterio central com uma acao ou revelacao visivel que pague a preparacao da "
    "abertura, em vez de apenas explicar. Orientacao concreta para fechamento fraco: "
    "termine com uma ameaca nova e presente ou uma ambiguidade inquietante ligada ao "
    "inicio, com a ultima fala fechando como gancho claro, sem repeticao mecanica "
    "nem resumo."
)


def _pede_orientacao_payoff(motivo: str) -> bool:
    normalizado = _sem_acento(motivo or "")
    return bool(_PAYOFF_FECHAMENTO_RE.search(normalizado))


def feedback_qualidade(nota: float, motivo: str, ct=None) -> str:
    """Pedido de reescrita quando o Jev reprova o roteiro pronto (corte 8/10)."""
    ct = ct or perfil_ativo()
    if ct.tomadas:
        motivo = (motivo or "below cut").strip() or "below cut"
        orientacao = (f" {_ORIENTACAO_PAYOFF_EN}"
                      if _pede_orientacao_payoff(motivo) else "")
        if "causal reconstruction" in motivo.casefold():
            orientacao += (
                " CAUSAL RECONSTRUCTION FIX: a blind reader who never saw "
                "your plan must rebuild the story from the spoken lines "
                "alone. Rewrite `plano_causal` and the falas together so "
                "the threat, the rule, the turn and its price are each "
                "evidenced by a specific spoken line (not implied, not "
                "supplied by prior knowledge of the legend), with no gap "
                "or contradiction in causality, time, objects or "
                "narrator, and nothing so generic it could belong to any "
                "legend. Keep the format's own opening and close. Emit `cenas` "
                "before `plano_causal` in the JSON and copy every `ancora_fala`, "
                "`prova_frase`, `preco_frase` and `ancora_pagamento` verbatim "
                "(3-5 contiguous words) from your rewritten `cenas[].fala`."
            )
        return (f"The quality judge scored this script {nota:.1f}/10 (minimum 8). "
                f"Reason: {motivo}.{orientacao} Rewrite the story fixing that, keep "
                "every rule, and reply with the complete JSON only.")
    motivo = (motivo or "abaixo do corte").strip() or "abaixo do corte"
    orientacao = (f" {_ORIENTACAO_PAYOFF_PT}"
                  if _pede_orientacao_payoff(motivo) else "")
    return (f"O juiz de qualidade deu {nota:.1f}/10 a este roteiro (minimo 8). "
            f"Motivo: {motivo}.{orientacao} Reescreva a historia corrigindo esse ponto, "
            "mantenha todas as regras, e responda so o JSON completo.")


def _pedido_campo_vazio(erro: CampoVazio, ct) -> str:
    """Pedido da reescrita unica: nomeia o campo vazio no idioma do perfil."""
    if ct.tomadas:
        onde = (f"image {erro.imagem} of scene {erro.cena}" if erro.imagem
                else f"scene {erro.cena}")
        return (f"The field '{erro.campo}' of {onde} came back empty. Rewrite it and "
                "reply with the complete JSON only, with that field filled and the "
                "rest unchanged.")
    onde = (f"da imagem {erro.imagem} da cena {erro.cena}" if erro.imagem
            else f"da cena {erro.cena}")
    return (f"O campo '{erro.campo}' {onde} veio vazio. Reescreva e responda so o JSON "
            "completo, com esse campo preenchido e o resto igual.")


def _modelo_local(tema: str) -> dict:
    from .llm import _normalizar  # validacao mora em llm.py (patch de teste vale aqui)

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


def _modelo_local_en(tema: str) -> dict:
    """Roteiro modelo EN do --dry-run: 7 cenas dentro de 270-290 palavras.
    terror noturno original (o roteiro real do en_folclore, com biblia e estruturas, e o
    M2/M4 da spec). O modelo acompanha o contrato para o dry-run ter a forma do episodio
    real, mesmo sem gastar nada."""
    from .llm import _normalizar  # validacao mora em llm.py (patch de teste vale aqui)

    if re.fullmatch(r"avulso-\d{4}-\d{2}-\d{2}", tema):
        tema = "The Passenger Beneath the Bridge"

    from .estilo_xilogravura import ESTILO
    estilo = ESTILO
    cenas = [
        ("I took the night shift on the river road because the day bus stopped running it, "
         "and the dispatcher pays double for that route after dark. No one around here "
         "rides this line after midnight. I mark the mile.",
         [("Fog over a narrow river road at night, an old bus with its headlights on",
           "wide shot", "one 40-year-old bus driver", 0.25),
          ("A dented bus dashboard at night, a saint card and the route sheet on it",
           "close-up", "none", 0.6)]),
        ("The first hour is just fog and frogs. Then, near the old wooden bridge, a woman "
         "in a white dress waved for me to stop. I did not. The headlights found only wet "
         "asphalt and tall reeds. I mark the mile.",
         [("A woman in a white dress waving by a wooden bridge at night",
           "medium shot", "one 30-year-old woman", 0.3),
          ("An old wooden bridge over dark water at night, a small figure far ahead",
           "wide shot", "none", 0.65)]),
        ("She was not standing there anymore when I checked the mirror, but her wet "
         "handprints stayed on the glass all the way to the fork. I turned the radio down "
         "to hear the engine. I mark the mile.",
         [("Wet handprints on a bus rearview mirror, dark cab at night",
           "close-up", "none", 0.4),
          ("An empty bus aisle at night lit by a weak ceiling light",
           "medium shot", "none", 0.7)]),
        ("Every night after that, she waited a little closer to the road, and the radio "
         "played one song I had never heard, always at the same bend. I stopped counting "
         "the nights I drove that bend. I mark the mile.",
         [("An empty bend of the night road, a radio glowing green in the dark bus",
           "wide shot", "none", 0.35),
          ("A radio dial glowing in a dark bus cab at night",
           "close-up", "none", 0.6)]),
        ("I asked the older drivers about her. They only said the river takes one "
         "passenger a year, and that is why the dispatcher pays double. They looked at the "
         "river and said nothing else. I mark the mile.",
         [("Weathered bus drivers talking outside a small depot at night",
           "medium shot", "three 50-year-old drivers", 0.5),
          ("A garage wall with pinned route maps under a yellow lamp at night",
           "wide shot", "none", 0.7)]),
        ("Last Friday she climbed aboard while I was parked, dripping river water on the "
         "aisle, and told me, in my own mother's voice, to drive. The doors closed by "
         "themselves before I touched anything. I mark the mile.",
         [("A dripping figure standing in the aisle of a parked bus at night",
           "medium shot", "one 30-year-old woman", 0.45),
          ("River water on the bus floor reflecting a ceiling light at night",
           "close-up", "none", 0.75)]),
        ("I drove. At the terminal she was gone, the seats were dry, and the radio "
         "asked if I would take the same shift tomorrow night. Tomorrow night the route "
         "sheet shows the same shift again. I mark the mile.",
         [("An empty bus terminal at night under a single flickering lamp",
           "wide shot", "none", 0.3),
          ("A bus steering wheel and empty seats at night, first light far away",
           "medium shot", "none", 0.6)]),
    ]
    estilos: tuple[str, ...] = ("low and measured", "hushed and urgent", "close and uneasy",
               "calm, dread building", "quiet, matter-of-fact", "close and tense",
               "slow and unsettling")
    return _normalizar({
        "titulo": tema[:60], "narracao": "", "cenas": [
            {"fala": fala, "estilo_voz": estilo_voz, "imagens": [
                {"ancora": ancora, "descricao": f"{desc}, {estilo}",
                 "personagens": personagens, "enquadramento": enquadramento}
                for desc, enquadramento, personagens, ancora in imgs]}
            for (fala, imgs), estilo_voz in zip(cenas, estilos)],
        "metadados": {
            "titulo_post": f"{tema[:70]} (would you drive it?)",
            "descricao": (f"{tema}.\nOriginal fiction inspired by Brazilian folklore.\n"
                          "AI-assisted visuals and voice."),
            "hashtags": ["#horror", "#folklore", "#brazilianfolklore", "#shorts", "#ghoststories"],
            "comentario_fixado": "Would you take the same shift tomorrow night?",
        },
        "humor_bgm": "noturno_neutro",
    }, tema)

SYSTEM_EN_PILOTO = (
    f'Write a standalone English folklore short for "{capa.SERIE_PADRAO}". '
    "Use the requested story format, point of view and ending. Ground the "
    "fiction in local folklore. The first spoken sentence is concrete and "
    "in-scene, at most ten words; when the format requires a country, list or "
    "question line, it must still carry the signal or the threat, come after a "
    "concrete statement, and never become a travel or encyclopedia line. Keep "
    "one causal chain, one night and a consistent geography; every scene must "
    "change the situation; state a rule before using it and introduce no new "
    "entity after the midpoint. No real people, true-event claims, explicit years, "
    "gore, torture, hate or graphic violence. Set it at night or before dawn. "
    "All humans except the animated brand mascot are adults. Return only valid JSON. "
    + REGRAS_ANTI_SLOP_EN
)
