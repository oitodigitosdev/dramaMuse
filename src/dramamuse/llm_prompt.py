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
    "and the anchor-0 image of scene 1 show that threat or anomaly as the main "
    "subject, in close-up or medium shot, with the deep red accent on the wrong "
    "detail; a scenery-only or atmosphere-only shot is not a hook image. Name the "
    "creature or the concrete threat in both image descriptions. "
)

REGRAS_GANCHO_SOBREVIVENCIA_EN = (
    "HOOK (first 0-3 seconds, survival rule): open immediately with a concrete "
    "survival rule or uncanny physical anomaly in at most 10 words (for example: "
    "'If the whistle sounds distant, he stands right behind you.'). Zero backstory, "
    "zero location setup ('In rural...', 'Legend says...', 'One night...'), zero "
    "generic warnings starting with never/don't/beware, and zero rhetorical questions. "
    "Follow in seconds 3-5 with a concrete sensory escalation that opens a mystery "
    "loop. gancho_tela.imagem_frame0 and the anchor-0 image of scene 1 show the "
    "creature or anomaly in tight close-up with deep red accent on the wrong detail. "
    "Name the creature or the concrete threat in both image descriptions. "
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


def _instrucoes_formato(formato: dict) -> tuple[str, str]:
    """Duracao/alvo de palavras e bloco de batidas/variantes de um roteiro piloto."""
    from .roteiros import registro as roteiros_registro

    duracao = formato.get("duracao_s")
    alvo = roteiros_registro.alvo_palavras(formato)
    if duracao and alvo:
        lo, hi = duracao
        instrucao = (
            f"For this format aim for {alvo[0]}-{alvo[1]} words so the narration "
            f"lands in its {lo:g}-{hi:g}s target, replacing the generic duration "
            "reference. ")
    elif duracao:
        lo, hi = duracao
        instrucao = (
            f"For this format aim for a narration of {lo:g}-{hi:g}s, replacing the "
            "generic duration reference. ")
    else:
        instrucao = ("This format has no extra duration reference; keep the "
                     "flexible target above. ")
    linhas = [f"FORMAT {formato['nome']} ({formato['template']} "
              f"v{formato['versao']}):"]
    if formato.get("batidas"):
        batidas = " ".join(f"({i}) {b}"
                           for i, b in enumerate(formato["batidas"], 1))
        linhas.append("Follow these story beats in order: " + batidas)
    if formato.get("variantes"):
        variantes = ", ".join(f"{slot}={opcao}"
                              for slot, opcao in formato["variantes"].items())
        linhas.append("Use these chosen variants exactly: " + variantes + ".")
    linhas.append(
        "Open on a visible threat already in motion. Put any required question or "
        "introduction after that first statement. Start each of the first two scenes "
        "with at most ten words. Within seven seconds show a consequence. Bring that "
        "same detail back in the ending with a changed meaning.")
    return instrucao, " ".join(linhas)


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
    narrador = REGRAS_NARRADOR_ANIMADO
    rubrica = ct.regras.rubrica
    if formato:
        rubrica = ("Open with a physical threat. Put any series question, challenge or "
                   "country introduction immediately after this first spoken sentence. "
                   "Follow the chosen ending and viewpoint.")
        narrador = ("The green hoodie mascot appears on screen. Do not mention age "
                    "in narration. Other human characters are adults. ")
    return (
        f"Write one new standalone story. Brief or job identity: {tema}. "
        "If only an avulso date is provided, invent the premise, creature and location yourself. "
        + (bloco_formato + " " if formato else (
        "Follow the researched Pontianak editorial template: one uncanny rule or concrete event "
        "in the opening; then a named protagonist and stakes; sensory manifestation; a failed "
        "physical attempt, repeated tension and worsening danger; a clue planted early and paid "
        "off in an earned twist near the final quarter, shown through action; an active choice "
        "with a cost; resolution and a new concrete present threat or ambiguity. "
        ))
        + "Keep possession of objects, geography, access, rules and cause/effect consistent. "
        "Natural spoken prose with and/so/then/but transitions and varied sentence lengths. "
        "Avoid more than two isolated short sentences, encyclopedia definitions, exposition "
        "dumps, colon reveals, announcing the scare, suddenly as a shortcut, mechanical "
        "first/second/third repetition, literal mirrored endings, abstract adjectives without "
        "physical action, or a hook that assumes a previous viewer. "
        + (narrador if template_video == "animado" else "")
        + f"{regras_gancho_en()}"
        "Frame-zero hook text (gancho_tela.texto) is a complete, self-contained phrase or "
        "clause, no spoiler, up to six words, never ending on a function word (article, "
        "preposition, conjunction or open contraction). Put a physical action in every scene. "
        f"{rubrica} {REGRAS_ANTI_SLOP_EN} "
        f"{duracao_alvo}"
        f"Use {ct.cenas[0]}-{ct.cenas[1]} scenes, each with fala (English), estilo_voz and "
        "exactly two imagens objects: ancora (0 to 1), descricao, personagens ("
        + ("adult characters apart from the brand mascot, who is never a separate asset"
           if formato and template_video == "animado" else
           "adult ages for adult characters; the first-person narrator is the brand "
           "mascot, a boy about 10, and is never described as a separate character"
           if template_video == "animado" else "adult ages")
        + "), enquadramento. Each image depicts its spoken beat; maintain character appearances "
        f"within this story. All descriptions start with {ESTILO}. "
        "Palette exclusively black, off-white and deep red; no photographic or amber palette. "
        "Other JSON fields: titulo, estrutura, criatura, local, gancho, tipo_twist, desfecho, "
        "cena_virada (1-based number of the scene where the twist lands, between 2 and the "
        "scene count), "
        "rehook (actual spoken line), loop_fim_inicio, loop_bridge, humor_bgm (one of "
        "relato_sobrenatural, caso_estranho, terror_psicologico, noturno_neutro), "
        "gancho_tela (object with texto and imagem_frame0 in the same woodcut style). "
        f'metadados: titulo_post (up to 100 characters, format "<Title> | {capa.SERIE_PADRAO}", '
        "no season numbering), "
        "descricao (story caption and optional question), hashtags (3-5), comentario_fixado, "
        "formato_titulo and folklore_note. No image-prompt words in viewer captions. "
        "Do not return serial continuity fields. Retention, narrative, natural prose, anti-AI "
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


def feedback_qualidade(nota: float, motivo: str, ct=None) -> str:
    """Pedido de reescrita quando o Jev reprova o roteiro pronto (corte 8/10)."""
    ct = ct or perfil_ativo()
    if ct.tomadas:
        motivo = (motivo or "below cut").strip() or "below cut"
        return (f"The quality judge scored this script {nota:.1f}/10 (minimum 8). "
                f"Reason: {motivo}. Rewrite the story fixing that, keep every rule, "
                "and reply with the complete JSON only.")
    motivo = (motivo or "abaixo do corte").strip() or "abaixo do corte"
    return (f"O juiz de qualidade deu {nota:.1f}/10 a este roteiro (minimo 8). "
            f"Motivo: {motivo}. Reescreva a historia corrigindo esse ponto, "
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
    "fiction in local folklore. No real people, true-event claims, explicit years, "
    "gore, torture, hate or graphic violence. Set it at night or before dawn. "
    "All humans except the animated brand mascot are adults. Return only valid JSON. "
    + REGRAS_ANTI_SLOP_EN
)
