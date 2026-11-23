"""Prompts e roteiros de exemplo do roteiro (lado "texto" do llm.py).

Aqui mora o que e dado para o modelo e nao transporte: o SYSTEM/SYSTEM_EN de cada
perfil, os PROIBIDOS/PROIBIDOS_EN (regex medidos no roteiro pronto), o estilo fixo de
imagem, as regras de estrutura OIT-75 (rehook de meio, loop invisivel e o filtro
anti-slop `validacao.FRASES_PROIBIDAS_SLOP`), a paleta visual fixa da temporada
(OIT-80), os pedidos do usuario e das reescritas (duracao, qualidade, campo vazio) e
os roteiros deterministicos do --dry-run.

`llm.py` importa daqui e reexporta os nomes, entao `from .llm import SYSTEM_EN` e
`monkeypatch.setattr(llm, "ESTILO_FIXO", ...)` continuam valendo. A cadeia de
providers, o retry HTTP, a configuracao e a validacao de contrato ficam em `llm.py`.
"""
from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING

from . import capa
from .contrato import perfil_ativo
from .temporada import PALETA_TEMPORADA_PADRAO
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

# perfil en_folclore (M3): a voz do canal em ingles. A biblia/universo (M2) entra
# no contexto via temporada.contexto (biblia + plano + o que ja saiu).
SYSTEM_SERIADO = (
    f'You are the writer for "{capa.SERIE_PADRAO}", an English-language horror shorts '
    "channel told as one continuous series. The narrator is the same truck driver in the "
    "same night cab, with the same recorder, collecting testimonies (tapes, radio logs, "
    "diaries) from people across Brazil. Every episode is the next chapter of that one "
    "series: the state of the previous chapter carries over, the first spoken sentence "
    "is a standalone hook, the previous hook is spoken after that sentence, exactly "
    "one open thread advances, and the last spoken line is the hook the next chapter "
    "must open. Never resolve the season. "
    "Write for retention in short-form video: "
    "open with a hook in the first sentence, hold one open loop at a time, land an "
    "unsettling payoff and close with a question that splits opinions. "
    "The story is 100% original fiction and must NEVER sound like a true event: no "
    "\"true story\", \"real story\", \"this really happened\", no real people, no "
    "explicit years. Brazilian regions and real places are allowed and welcome: name "
    "the tradition and the region behind each legend, with Brazilian specificity. The "
    "story happens at night or before dawn. Horror comes from suggestion: no gore, no "
    "torture, no graphic violence; no hate speech; advertiser-friendly language. Every "
    "human character is an adult; never children or teenagers. Vary the narrative "
    "structure between episodes. Respond with ONLY valid JSON, no markdown."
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


def _prompt_avulso(tema: str, ct) -> str:
    from .estilo_xilogravura import ESTILO
    return (
        f"Write one new standalone story. Brief or job identity: {tema}. "
        "If only an avulso date is provided, invent the premise, creature and location yourself. "
        "Follow the researched Pontianak editorial template: one uncanny rule or concrete event "
        "in the opening; then a named protagonist and stakes; sensory manifestation; a failed "
        "physical attempt, repeated tension and worsening danger; a clue planted early and paid "
        "off in an earned twist near the final quarter, shown through action; an active choice "
        "with a cost; resolution and a new concrete present threat or ambiguity. "
        "Keep possession of objects, geography, access, rules and cause/effect consistent. "
        "Natural spoken prose with and/so/then/but transitions and varied sentence lengths. "
        "Avoid more than two isolated short sentences, encyclopedia definitions, exposition "
        "dumps, colon reveals, announcing the scare, suddenly as a shortcut, mechanical "
        "first/second/third repetition, literal mirrored endings, abstract adjectives without "
        "physical action, or a hook that assumes a previous viewer. "
        f"{REGRAS_GANCHO_EN}"
        "Frame-zero hook text (gancho_tela.texto) is a complete, self-contained phrase or "
        "clause, no spoiler, up to six words, never ending on a function word (article, "
        "preposition, conjunction or open contraction). Put a physical action in every scene. "
        f"{ct.regras.rubrica} {REGRAS_ANTI_SLOP_EN} "
        f"Aim for {ct.palavras[0]}-{ct.palavras[1]} words, about {ct.duracao_alvo_s:g}s; "
        "these are flexible references, never sacrifice coherence or natural narration. "
        f"Use {ct.cenas[0]}-{ct.cenas[1]} scenes, each with fala (English), estilo_voz and "
        "exactly two imagens objects: ancora (0 to 1), descricao, personagens (adult ages), "
        "enquadramento. Each image depicts its spoken beat; maintain character appearances "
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
ESTRUTURAS_EN = ("first_person_confession", "found_diary", "rule_list", "interview",
                 "radio_transcript")
PERSONAGENS_FIXOS_EN = (
    "Visual consistency: describe the same setting and characters with the same words "
    "across scenes (same room, same palette, same look) so the shots feel continuous."
)

# O perfil PT histórico conserva a estrutura OIT-75. O EN usa ct.regras.rubrica.
_LISTA_SLOP = ", ".join(f'"{frase}"' for frase in FRASES_PROIBIDAS_SLOP)
REGRAS_ESTRUTURA = (
    "Regras de estrutura (medidas pelos juizes, nao sao opcionais): "
    "REHOOK DE MEIO (cena 3 ou 4, por volta de 15-20 s): uma frase afiada que "
    "contradiz a primeira suspeita do espectador e reabre a tensao antes do "
    "climax; LOOP INVISIVEL (ultima cena -> cena 1): a ultima frase precisa "
    "emendar, no sentido ou na gramatica, na primeira frase, para o replay "
    "parecer continuo; SEM CLICHE DE IA: nunca use " + _LISTA_SLOP + "."
)
REGRAS_ANTI_SLOP_EN = "NO AI CLICHES: never use " + _LISTA_SLOP + "."
SYSTEM = f"{SYSTEM} {REGRAS_ESTRUTURA}"
SYSTEM_EN = f"{SYSTEM_EN} {REGRAS_ANTI_SLOP_EN}"
SYSTEM_SERIADO = f"{SYSTEM_SERIADO} {REGRAS_ANTI_SLOP_EN}"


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


def _prompt_usuario_en(tema: str, ct, continuidade: str | None = None,
                       vozes_personagem: bool = False) -> str:
    """Pedido do roteiro EN: JSON v2 da spec (M3), com 2 imagens por cena e ancora.

    `continuidade` traz os fatos do episodio anterior e o esboco do proximo.
    `vozes_personagem` (opt-in, OIT-67) pede o campo opcional `voz_personagem`."""
    if not continuidade:
        return _prompt_avulso(tema, ct)
    (lo, hi), (min_c, max_c) = ct.palavras, ct.cenas
    cenas, por_cena = _alvos(ct)
    pedido = (
        f'Theme: "{tema}"\n'
        "Write one episode of the channel as JSON with exactly these fields: "
        "titulo (short working title); "
        f"estrutura (pick ONE: {', '.join(ESTRUTURAS_EN)}; the story must actually follow it); "
        "criatura (the Brazilian folklore creature, short id); "
        "local (Brazilian region/place + scene, ex: 'Belem, Para (Ver-o-Peso market at closing time)'); "
        "gancho (one-line hook); tipo_twist; cena_virada (1-based scene where the "
        "twist lands, from 2 to the scene count); desfecho (one-line ending); "
        "abre_do_anterior (the previous chapter's last hook, spoken AFTER the first "
        "sentence, never as that first sentence); fio_que_avanca (the one open thread "
        "this chapter advances); gancho_proximo (the last spoken line: the hook the "
        "next chapter must open); humor_bgm (exactly one of: relato_sobrenatural, "
        "caso_estranho, terror_psicologico, noturno_neutro);\n"
        f"cenas: array of {cenas} scenes (accept {min_c}-{max_c} if the story needs, keeping "
        f"the total), each one with fala (~{por_cena} words, {lo}-{hi} words total as a "
        "reference only; do not sacrifice story quality to word count, "
        f"approximate editorial target {ct.duracao_alvo_s:g}s; duration is flexible, "
        "prioritize a coherent story and natural narration, English, no emojis), "
        "estilo_voz (short delivery note for the narrator's voice, ex: 'hushed and close'), "
        "and imagens: EXACTLY 2 items, each with ancora (number from 0 to 1: where in the "
        "scene this image first shows up), descricao (image prompt), personagens and "
        "enquadramento (shot type);\n"
        f'metadados: titulo_post (max 100 chars, format "<Title> | {capa.SERIE_PADRAO} '
        'S01ENN" with this episode\'s number), descricao (2-3 lines + question CTA), '
        "hashtags (3-5), comentario_fixado (question that splits opinions), "
        "formato_titulo (one of: question, impossible claim, quote, place + creature, "
        "numbered rule), folklore_note (2-3 sentences about the real legend behind the "
        "creature, in your own words, without quotes or dates).\n"
        f"Every image descricao (inside imagens) must start with: {ESTILO_FIXO}. "
        "metadados.descricao is the caption viewers read: write it as story text only, never "
        "with that style prefix or image-prompt words (cinematic, photorealistic, 9:16, close-up). "
        f"{PERSONAGENS_FIXOS_EN} "
        "Every human in an image descricao is an adult with an explicit age (ex: 'a 40-year-old bus "
        "driver', 'a 60-year-old doorman'); never child, kid, teen, young girl or young boy. "
        "Each image must illustrate the beat of its fala. The story happens at night or "
        "before dawn. The first sentence is a standalone hook. "
        f"{REGRAS_GANCHO_EN}"
        "A later sentence speaks "
        "abre_do_anterior. The last sentence of the narration must be gancho_proximo. "
        f"{ct.regras.rubrica} "
        f"{REGRAS_ANTI_SLOP_EN} "
        "Every image descricao ends with the fixed season palette: "
        f"{PALETA_TEMPORADA_PADRAO}."
    )
    if vozes_personagem:
        pedido += (
            "\nOptionally set a per-scene `voz_personagem` (one of: narrador, "
            "protagonista, antagonista) to give that scene's spoken line a distinct "
            "voice; leave it out for the default narrator voice. Never change the fala "
            "text to signal a character."
        )
    if not continuidade:
        return pedido
    return (
        pedido
        + "\n\nSEASON FOLDER (source of truth; write ONLY this episode):\n"
        + continuidade
        + "Keep the end-hook so the viewer wants the next episode. Do not spoil "
        "who speaks next or which creature comes next, and do not restart an "
        "episode that is already em andamento.\n"
    )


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
    motivo = (motivo or "abaixo do corte").strip()
    if ct.tomadas:
        return (f"The quality judge scored this script {nota:.1f}/10 (minimum 8). "
                f"Reason: {motivo}. Rewrite the story fixing that, keep every rule, "
                "and reply with the complete JSON only.")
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


def _modelo_local_en(tema: str, aprovado=None) -> dict:
    """Roteiro modelo EN do --dry-run: 7 cenas dentro de 270-290 palavras.
    terror noturno original (o roteiro real do en_folclore, com biblia e estruturas, e o
    M2/M4 da spec). O modelo acompanha o contrato para o dry-run ter a forma do episodio
    real, mesmo sem gastar nada. Com `aprovado` (roteiro do segundo cerebro), as falas
    sao as aprovadas, palavra por palavra: a previa narra o mesmo texto, com o mesmo
    numero de cenas (o LLM real so escreve imagens, estilo e metadados)."""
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
    if aprovado is not None:
        # Uma cena por fala aprovada, o mesmo par de imagens do modelo; o texto
        # falado vem inteiro do roteiro aprovado.
        pares = [imgs for _, imgs in cenas]
        cenas = [(fala, pares[i % len(pares)]) for i, fala in enumerate(aprovado.falas)]
        estilos = tuple(estilos[i % len(estilos)] for i in range(len(cenas)))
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
