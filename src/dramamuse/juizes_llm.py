"""Juizes LLM da fabrica de roteiro: nota por criterio, com portao deterministico antes.

Os juizes de `juizes.py` medem o que da para medir sem modelo (palavras, loop,
coesao, molde). Este modulo cobre o que so se mede lendo o episodio inteiro,
com uma chamada de modelo por julgamento:

- `julgar_episodio`: gancho_3s, reviravolta, loop_aberto e autenticidade_youtube
  num objeto JSON estrito com as 4 chaves (marcador literal `JUIZES_LLM_JSON`
  no prompt);
- `julgar_arco`: coerencia do lote contra o canon/arco (marcador
  `COERENCIA_ARCO`);
- `reescrever_guiado`: pede o roteiro corrigido inteiro (marcador
  `REESCRITA_GUIADA`) e devolve o dict do roteiro, nunca o envelope do juiz.

`llm.completar` NUNCA e importado no topo: o lookup acontece dentro de
`_completar`, para teste/monkeypatch trocar o modelo sem rede.

Antes (e alem) do modelo, o modulo mede sozinho e nao aceita a palavra dele:

- `escolhas_criativas` obrigatorio (ritmo, detalhe_imperfeito, persona,
  decisao_visual, tipo_gancho), persona da fonte unica (`fabrica_roteiros`) e
  `tipo_gancho` diferente do episodio anterior; sem isso o modelo nem e chamado;
- cliche de IA no texto falado reprova autenticidade mesmo com nota 10;
- desvio padrao do tamanho das frases < 1.5 reprova autenticidade (molde);
- nota fora de 0-10 ou ausente reprova aquele juiz.

Saida no mesmo formato dos juizes deterministicos:

    {"ok": bool, "notas": [{"nome", "ok", "nota", "motivo", "evidencia", "detalhe"}],
     "problemas": [str]}

Sem rede por conta propria: quem chama decide o provider (o default e `llm`).
"""
from __future__ import annotations

import json
import re
import statistics

from . import juizes
from .abertura import MAX_PALAVRAS_FRASE
from .fabrica_roteiros import PERSONA_NARRADOR
from .validacao import FRASES_PROIBIDAS_SLOP

# Limiares de nota (0-10), nomeados para o teste apontar o numero medido.
GANCHO_MIN = 7
REVIRAVOLTA_MIN = 6
LOOP_MIN = 7
ARCO_MIN = 7
AUTENTICIDADE_MIN = 7
# Mesmo piso de `juizes.DESVIO_MINIMO`: frase metronomo e molde.
DESVIO_MINIMO = juizes.DESVIO_MINIMO

CHAVES_ESCOLHAS = ("ritmo", "detalhe_imperfeito", "persona", "decisao_visual",
                   "tipo_gancho")

# Frases de IA que o modelo costuma deixar passar: medidas no texto falado.
CLICHES_IA = (
    "little did they know",
    "chills down",
    "something sinister",
    "in the dead of night",
    "but here is the thing",
    "but here's the thing",
)
FLAG_TEMPLATE = "template"

MARCADOR_JULGAMENTO = "JUIZES_LLM_JSON"
MARCADOR_REESCRITA = "REESCRITA_GUIADA"
MARCADOR_ARCO = "COERENCIA_ARCO"

MAX_ANTERIORES = 5
MAX_CARACTERES_CANON = 4000

_CERCA_JSON = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S | re.I)

_SISTEMA = (
    "You are the editorial judge of a short first-person horror series for "
    "YouTube. You never invent facts about the episode: every reason must quote "
    "the text you received. You answer with one strict JSON object and nothing "
    "else, no prose, no markdown fence."
)


# --- modelo (lookup dentro da funcao, para monkeypatch) -----------------------

def _completar(mensagens: list[dict], completar=None) -> str:
    """Chama o provider: `completar=` do teste ou `llm.completar` (nunca no topo)."""
    fn = completar
    if fn is None:
        from . import llm

        fn = llm.completar
    return fn(mensagens)


# --- leitura do roteiro -------------------------------------------------------

def _texto_falado(roteiro: dict) -> str:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return ""
    falas = [str(c.get("fala") or "").strip() for c in cenas if isinstance(c, dict)]
    return " ".join(f for f in falas if f)


def _cenas_com_fala(dados) -> bool:
    """Roteiro utilizavel: dict com `cenas` e fala nao vazia em cada cena."""
    if not isinstance(dados, dict):
        return False
    cenas = dados.get("cenas")
    if not isinstance(cenas, list) or not cenas:
        return False
    return all(isinstance(c, dict) and str(c.get("fala") or "").strip()
               for c in cenas)


def _resumo(roteiro) -> str:
    """Resumo curto de um episodio, para o prompt (texto ou roteiro)."""
    if isinstance(roteiro, str):
        return roteiro.strip()[:300]
    dados = roteiro if isinstance(roteiro, dict) else {}
    ident = dados.get("id") or dados.get("episodio") or "?"
    titulo = str(dados.get("titulo") or "").strip()
    partes = [f"{ident}: {titulo}".strip(": ")]
    if dados.get("reviravolta"):
        partes.append(f"twist: {dados['reviravolta']}")
    if dados.get("gancho_proximo"):
        partes.append(f"hook: {dados['gancho_proximo']}")
    narracao = _texto_falado(dados)
    if narracao:
        partes.append("text: " + narracao[:180])
    return " | ".join(p for p in partes if p)


def _texto_do_episodio(roteiro: dict) -> str:
    linhas = []
    campos = ("id", "titulo", "criatura", "estrutura", "local", "reviravolta",
              "loop_fim_inicio", "abre_do_anterior", "fio_que_avanca",
              "gancho_proximo")
    for campo in campos:
        valor = roteiro.get(campo)
        if valor:
            linhas.append(f"{campo}: {valor}")
    gancho = roteiro.get("gancho_tela")
    if isinstance(gancho, dict):
        gancho = gancho.get("texto")
    if gancho:
        linhas.append(f"gancho_tela: {gancho}")
    escolhas = roteiro.get("escolhas_criativas")
    if isinstance(escolhas, dict):
        linhas.append("escolhas_criativas: " + json.dumps(escolhas, ensure_ascii=False))
    for numero, cena in enumerate(roteiro.get("cenas") or [], 1):
        if isinstance(cena, dict):
            linhas.append(f"cena {numero}: {str(cena.get('fala') or '').strip()}")
    return "\n".join(linhas)


# --- resposta do modelo -------------------------------------------------------

def _json_da_resposta(texto) -> dict | None:
    """JSON puro ou dentro de cerca ```json; ilegivel devolve None (nunca levanta)."""
    if not isinstance(texto, str) or not texto.strip():
        return None
    m = _CERCA_JSON.search(texto)
    bloco = m.group(1) if m else texto.strip()
    for candidato in (bloco, bloco[bloco.find("{"): bloco.rfind("}") + 1]):
        if not candidato or "{" not in candidato:
            continue
        try:
            dado = json.loads(candidato)
        except ValueError:
            continue
        if isinstance(dado, dict):
            return dado
    return None


def _item(bruto) -> dict | None:
    """Item do modelo: nota 0-10 numerica, motivo/evidencia/flags opcionais."""
    if not isinstance(bruto, dict):
        return None
    nota = bruto.get("nota")
    if isinstance(nota, bool) or not isinstance(nota, (int, float)):
        return None
    nota = float(nota)
    if not 0 <= nota <= 10:
        return None
    flags = bruto.get("flags")
    return {
        "nota": nota,
        "motivo": str(bruto.get("motivo") or "").strip(),
        "evidencia": str(bruto.get("evidencia") or "").strip(),
        "flags": ([str(f).strip().lower() for f in flags]
                  if isinstance(flags, list) else []),
    }


def _nota_vazia(nome: str, motivo: str) -> dict:
    return {"nome": nome, "ok": False, "nota": None, "motivo": motivo,
            "evidencia": "", "detalhe": motivo}


def _avaliar(nome: str, bruto, minimo: float, problemas: list[str]) -> dict:
    """Uma nota do juiz: sem nota 0-10 reprova; abaixo do limiar reprova."""
    item = _item(bruto)
    if item is None:
        motivo = "resposta sem nota 0-10"
        problemas.append(f"{nome}: {motivo}")
        return _nota_vazia(nome, motivo)
    ok = item["nota"] >= minimo
    detalhe = f"nota {item['nota']:g} (minimo {minimo:g})"
    if item["motivo"]:
        detalhe += f": {item['motivo']}"
    if not ok:
        problemas.append(f"{nome}: {detalhe}")
    return {"nome": nome, "ok": ok, "nota": item["nota"],
            "motivo": item["motivo"], "evidencia": item["evidencia"],
            "detalhe": detalhe}


# --- checagens deterministicas (nao confiar so no modelo) ---------------------

def _clichas_literais(texto: str) -> list[str]:
    """Clichês de IA no texto: a lista local + `validacao.FRASES_PROIBIDAS_SLOP`."""
    normal = str(texto or "").casefold()
    return [c for c in (*CLICHES_IA, *FRASES_PROIBIDAS_SLOP) if c in normal]


def _desvio_das_frases(texto: str) -> float:
    tamanhos = [len(s.split()) for s in juizes._sentencas(texto)]
    return statistics.pstdev(tamanhos) if len(tamanhos) > 1 else 0.0


def checar_escolhas_criativas(roteiro: dict, anterior=None) -> dict:
    """`escolhas_criativas` declaradas e unicas: sem isso o episodio nao passa.

    Exige dict com ritmo, detalhe_imperfeito, persona, decisao_visual e
    tipo_gancho nao vazios, persona igual a `PERSONA_NARRADOR["id"]`, cta
    ausente/None (CTA formula reprova) e tipo_gancho diferente do `anterior`
    (quando `anterior` e um roteiro com escolhas). Nao chama modelo.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}
    escolhas = dados.get("escolhas_criativas")
    notas: list[dict] = []
    problemas: list[str] = []
    if not isinstance(escolhas, dict) or not escolhas:
        problemas.append(
            "escolhas_criativas: ausente (o episodio nao declara as escolhas)")
        notas.append({"nome": "escolhas_criativas", "ok": False, "nota": None,
                      "motivo": "escolhas_criativas ausente", "evidencia": "",
                      "detalhe": "escolhas_criativas ausente"})
        return {"ok": False, "notas": notas, "problemas": problemas}

    for chave in CHAVES_ESCOLHAS:
        valor = escolhas.get(chave)
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            problemas.append(f"escolhas_criativas: campo {chave} vazio ou ausente")

    persona = str(escolhas.get("persona") or "").strip()
    if persona != PERSONA_NARRADOR["id"]:
        problemas.append(
            f"escolhas_criativas: persona {persona or 'ausente'!r} nao e "
            f"{PERSONA_NARRADOR['id']!r}")

    cta = escolhas.get("cta")
    if cta is not None and str(cta).strip():
        problemas.append(
            "escolhas_criativas: cta formula (o episodio nao pede CTA)")

    tipo = str(escolhas.get("tipo_gancho") or "").strip()
    tipo_anterior = ""
    if isinstance(anterior, dict):
        antigas = anterior.get("escolhas_criativas")
        if isinstance(antigas, dict):
            tipo_anterior = str(antigas.get("tipo_gancho") or "").strip()
    if tipo and tipo_anterior and tipo == tipo_anterior:
        problemas.append(
            f"escolhas_criativas: tipo_gancho repetido ({tipo!r} igual ao "
            "episodio anterior)")

    detalhe = f"persona {persona or '?'}, tipo_gancho {tipo or '?'}"
    if problemas:
        detalhe = "; ".join(problemas)
    notas.append({"nome": "escolhas_criativas", "ok": not problemas,
                  "nota": None, "motivo": "" if not problemas else detalhe,
                  "evidencia": "", "detalhe": detalhe})
    return {"ok": not problemas, "notas": notas, "problemas": problemas}


def _autenticidade(bruto, roteiro: dict, problemas: list[str]) -> dict:
    """Nota do modelo + cliche de IA + cadencia; qualquer um reprova."""
    nome = "autenticidade_youtube"
    item = _item(bruto)
    narracao = _texto_falado(roteiro)
    clichas = _clichas_literais(narracao)
    desvio = _desvio_das_frases(narracao)
    falhas: list[str] = []
    flags: list[str] = []
    if item is None:
        falhas.append("resposta sem nota 0-10")
        nota = None
        motivo = ""
        evidencia = ""
    else:
        nota = item["nota"]
        motivo = item["motivo"]
        evidencia = item["evidencia"]
        flags = item["flags"]
        if nota < AUTENTICIDADE_MIN:
            falhas.append(f"nota {nota:g} (minimo {AUTENTICIDADE_MIN})")
        if FLAG_TEMPLATE in flags:
            falhas.append(f"flag {FLAG_TEMPLATE} do modelo")
    if clichas:
        falhas.append("cliche de IA no texto falado: "
                      + ", ".join(repr(c) for c in clichas))
    if desvio < DESVIO_MINIMO:
        falhas.append(
            f"cadencia uniforme: desvio {desvio:.2f} palavras por frase "
            f"(minimo {DESVIO_MINIMO})")
    if falhas:
        problemas.append(f"{nome}: " + "; ".join(falhas))
    partes = []
    if nota is not None:
        partes.append(f"nota {nota:g} (minimo {AUTENTICIDADE_MIN})")
    partes.append(f"desvio {desvio:.2f}")
    if flags:
        partes.append("flags: " + ",".join(flags))
    if motivo:
        partes.append(motivo)
    return {"nome": nome, "ok": not falhas, "nota": nota, "motivo": motivo,
            "evidencia": evidencia, "detalhe": "; ".join(partes)}


# --- prompts ------------------------------------------------------------------

def _prompt_episodio(roteiro: dict, anterior, seguinte, anteriores) -> str:
    linhas = [
        f"MARKER: {MARCADOR_JULGAMENTO}",
        "Judge this episode of the ongoing series The Night Road Tapes. It is "
        "one chapter, first person, night cab, cassette recorder.",
        "",
        "Answer with ONE strict JSON object with exactly these four keys:",
        '{"gancho_3s": {"nota": 0-10, "motivo": "short", "evidencia": "quoted '
        'line", "flags": []}, "reviravolta": {...}, "loop_aberto": {...}, '
        '"autenticidade_youtube": {...}}',
        "",
        "Rules for the scores:",
        "- gancho_3s: does the first sentence (max 10 words, no scenery) open on "
        "an impossible claim, a forbidden rule or a transgression, and does the "
        "second sentence escalate with a concrete strange proof?",
        "- reviravolta: is the twist in the last scene, earned by what came "
        "before, and not delivered early? Also grade the MID-VIDEO REHOOK: "
        "around 15-20s (scene 3 or 4) one sentence must contradict the "
        "viewer's first assumption and reopen the tension before the climax. "
        "An episode that climbs in a straight line to the twist fails this.",
        "- loop_aberto: does the last line leave one concrete thread open for the "
        "next chapter instead of resolving the season? Also grade the SEAMLESS "
        "LOOP: the final sentence must hand the viewer back into the opening "
        "sentence of scene 1, so a replay feels continuous (same object, image "
        "or phrase). A dead sign-off (\"the end\", \"thanks for watching\", "
        "\"subscribe\") fails this.",
        "- autenticidade_youtube: YouTube channel monetization policy on "
        "'inauthentic content' flags templated storylines, the same situation "
        "with the same outcome over and over, generic AI narration and slideshow "
        "with generic voiceover. Compare this episode's skeleton with the "
        "previous episodes below (up to 5). Put \"template\" in flags when the "
        "skeleton repeats. Flag \"slop\" when the text uses AI cliches such as "
        + ", ".join('"' + frase + '"' for frase in FRASES_PROIBIDAS_SLOP[:8])
        + " (or any other phrase from that banned list).",
        "- nota is a number from 0 to 10. No note outside 0-10 and no missing "
        "key: that judge fails.",
        "",
    ]
    if anteriores:
        linhas.append("Previous episodes (summaries):")
        for resumo in list(anteriores)[-MAX_ANTERIORES:]:
            linhas.append(f"- {_resumo(resumo)}")
        linhas.append("")
    if anterior:
        linhas.append("Previous chapter hook / tail:")
        linhas.append(_resumo(anterior) if not isinstance(anterior, str)
                      else anterior.strip()[:600])
        linhas.append("")
    if seguinte:
        linhas.append("Next chapter already written (do not resolve its hook):")
        linhas.append(_resumo(seguinte))
        linhas.append("")
    linhas.append("EPISODE:")
    linhas.append(_texto_do_episodio(roteiro))
    return "\n".join(linhas)


def _prompt_arco(lote: list[dict], canon: str) -> str:
    linhas = [
        f"MARKER: {MARCADOR_ARCO}",
        "Judge the arc of this batch of episodes of The Night Road Tapes: does "
        "it move one continuous story (same narrator, one open thread advanced "
        "per chapter), without repeating creature/place/structure back to back "
        "and without resolving the season?",
        "",
        "Answer with ONE strict JSON object:",
        '{"coerencia_arco": {"nota": 0-10, "motivo": "short", "evidencia": '
        '"quoted line", "flags": []}}',
        "nota below 7 fails. No note outside 0-10 and no missing key fails.",
        "",
        "BATCH:",
    ]
    for roteiro in lote:
        linhas.append(f"- {_resumo(roteiro)}")
    if canon:
        linhas += ["", "CANON / ARC:", str(canon).strip()[:MAX_CARACTERES_CANON]]
    return "\n".join(linhas)


def _prompt_reescrita(roteiro: dict, problemas: list[str]) -> str:
    linhas = [
        f"MARKER: {MARCADOR_REESCRITA}",
        "Rewrite the episode below so it passes the problems listed, keeping "
        "the same story, the same narrator (first person, night cab, cassette "
        "recorder) and the same number of scenes.",
        "",
        "Hard rules:",
        "- Change only what the problems require; keep every field you are not "
        "fixing.",
        f"- Keep {juizes.MIN_CENAS} to {juizes.MAX_CENAS} scenes and "
        f"{juizes.PALAVRAS_MIN} to {juizes.PALAVRAS_MAX} spoken words in total.",
        "- First sentence of the first two scenes: at most "
        f"{MAX_PALAVRAS_FRASE} words, no scenery or frame (no \"on the\", "
        "\"in the\", \"it was\", \"tape\", \"recording\").",
        "- The last spoken sentence must stay the hook the next chapter opens "
        "with.",
        "- No CTA, no call to action, no meta talk, no claim that this is a true "
        "story, no year, no gore.",
        "- When a problem mentions autenticidade/template/authenticity, rewrite "
        "the spoken lines freely (same beats, same facts): give the narrator a "
        "personal stake and one specific, unglamorous detail only a real person "
        "would notice (a smell, a price, a habit, a slip of memory); vary sentence "
        "length and rhythm; avoid the triad pattern, avoid \"X. Y. Z.\" staccato "
        "lists, avoid stock phrases (\"the silence\", \"something was\", "
        "\"I should have\"); do not reuse the opening or closing mold of other "
        "episodes.",
        "- When a problem mentions gancho_3s: the FIRST sentence itself must be "
        "an impossible claim, a forbidden rule or a transgression (not a recap), "
        "and the second sentence a concrete strange proof.",
        "- When a problem lists a word missing from the first or last sentence "
        "(loop_fim_inicio / abre_do_anterior), put exactly that word there.",
        "- When a problem mentions rehook/rehook_meio: put one sharp sentence in "
        "scene 3 or 4, around 15-20s, that contradicts the viewer's first "
        "assumption and reopens the tension before the climax.",
        "- When a problem mentions loop_invisivel or loop: the last sentence must "
        "hand the viewer back into the opening sentence of scene 1 (same object, "
        "image or phrase). Never end on a dead sign-off (\"the end\", \"thanks for "
        "watching\", \"subscribe\").",
        "- Never use an AI cliche from this banned list: "
        + ", ".join('"' + frase + '"' for frase in FRASES_PROIBIDAS_SLOP) + ".",
        "",
        "Answer with ONE strict JSON object: the complete episode, with `cenas` "
        "as a list of {\"fala\": \"...\", \"imagens\": [\"...\", \"...\"]}. "
        "Nothing else.",
        "",
        "PROBLEMS:",
    ]
    linhas += [f"- {p}" for p in (problemas or [])]
    linhas += ["", "EPISODE JSON:", json.dumps(roteiro, ensure_ascii=False, indent=1)]
    return "\n".join(linhas)


def _mensagens(prompt: str) -> list[dict]:
    return [{"role": "system", "content": _SISTEMA},
            {"role": "user", "content": prompt}]


# --- API publica --------------------------------------------------------------

def julgar_episodio(roteiro: dict, anterior: dict | str = "", seguinte=None,
                    anteriores=None, *, completar=None) -> dict:
    """Julga um episodio com uma chamada de modelo (JSON estrito de 4 chaves).

    `anterior` e o gancho/texto do capitulo passado (ou o proprio roteiro, para
    a checagem de tipo_gancho); `seguinte`, o proximo capitulo se ja existir;
    `anteriores`, ate 5 roteiros para comparar o esqueleto. Sem
    `escolhas_criativas` validas o modelo NAO e chamado.
    """
    dados = roteiro if isinstance(roteiro, dict) else {}
    escolhas = checar_escolhas_criativas(
        dados, anterior if isinstance(anterior, dict) else None)
    notas = list(escolhas["notas"])
    problemas = list(escolhas["problemas"])
    if not escolhas["ok"]:
        return {"ok": False, "notas": notas, "problemas": problemas}

    prompt = _prompt_episodio(dados, anterior, seguinte, anteriores)
    resposta = _json_da_resposta(_completar(_mensagens(prompt), completar))
    if resposta is None:
        problemas.append("resposta LLM ilegivel")
        for nome in ("gancho_3s", "reviravolta", "loop_aberto",
                     "autenticidade_youtube"):
            notas.append(_nota_vazia(nome, "resposta LLM ilegivel"))
        return {"ok": False, "notas": notas, "problemas": problemas}

    notas.append(_avaliar("gancho_3s", resposta.get("gancho_3s"),
                          GANCHO_MIN, problemas))
    notas.append(_avaliar("reviravolta", resposta.get("reviravolta"),
                          REVIRAVOLTA_MIN, problemas))
    notas.append(_avaliar("loop_aberto", resposta.get("loop_aberto"),
                          LOOP_MIN, problemas))
    notas.append(_autenticidade(resposta.get("autenticidade_youtube"),
                                dados, problemas))
    return {"ok": not problemas, "notas": notas, "problemas": problemas}


def julgar_arco(lote: list[dict], canon: str = "", *, completar=None) -> dict:
    """Julga o arco do lote com uma chamada de modelo (JSON `coerencia_arco`).

    `canon` e o texto de canon/arco, quando existir; sem ele o juiz so compara
    os resumos do lote. Nota abaixo de `ARCO_MIN` reprova.
    """
    episodios = [r for r in (lote or []) if isinstance(r, dict)]
    nota_vazia = _nota_vazia("coerencia_arco", "lote vazio")
    if not episodios:
        return {"ok": False, "notas": [nota_vazia], "problemas": ["lote vazio"]}
    prompt = _prompt_arco(episodios, canon)
    resposta = _json_da_resposta(_completar(_mensagens(prompt), completar))
    problemas: list[str] = []
    if resposta is None:
        problemas.append("resposta LLM ilegivel")
        return {"ok": False, "notas": [_nota_vazia("coerencia_arco",
                                                   "resposta LLM ilegivel")],
                "problemas": problemas}
    nota = _avaliar("coerencia_arco", resposta.get("coerencia_arco"),
                    ARCO_MIN, problemas)
    return {"ok": not problemas and nota["ok"], "notas": [nota],
            "problemas": problemas}


def reescrever_guiado(roteiro: dict, problemas: list[str], *,
                      completar=None) -> dict:
    """Pede o roteiro inteiro corrigido e devolve o dict do roteiro.

    Resposta sem `cenas` com `fala` (ou JSON ilegivel) devolve o roteiro
    original inalterado, sem levantar. Id, numero do episodio e
    `escolhas_criativas` sobrevivem se a reescrita os derrubar; as imagens de
    cada cena sobrevivem quando a reescrita nao as mandar.
    """
    original = roteiro if isinstance(roteiro, dict) else {}
    prompt = _prompt_reescrita(original, problemas)
    resposta = _json_da_resposta(_completar(_mensagens(prompt), completar))
    if not _cenas_com_fala(resposta):
        return original

    novo = dict(resposta or {})
    for campo in ("id", "episodio", "escolhas_criativas"):
        if not novo.get(campo) and original.get(campo) is not None:
            novo[campo] = original[campo]
    antigas = original.get("cenas")
    if isinstance(antigas, list) and len(antigas) == len(novo["cenas"]):
        for antiga, nova in zip(antigas, novo["cenas"], strict=True):
            if (isinstance(antiga, dict) and not nova.get("imagens")
                    and isinstance(antiga.get("imagens"), list)):
                nova["imagens"] = list(antiga["imagens"])
    return novo
