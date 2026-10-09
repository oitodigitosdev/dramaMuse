"""Abastece a fila de temas.txt: candidatos do Muse Spark julgados pelo Jev (TypeSafe).

Fluxo: o LLM gera candidatos em lote (regras virais + historico no prompt) ->
piso deterministico de similaridade (difflib) -> o Jev responde Choice/Score/Noul
com probabilidades calibradas -> nota composta em codigo decide o que entra na
fila. Sem META_API_KEY usa um conjunto modelo; sem TYPESAFE_API_KEY o juiz cai
para a heuristica local (dedup apenas), para o job diario nunca travar.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
from pathlib import Path
import re
import unicodedata
from difflib import SequenceMatcher

import requests

from .custo import OrcamentoEsgotado, limite_requests, operacao
from .utils import executar_http, redigir, verificar_http
from .contrato import CONTRATO, perfil_ativo
from .llm import METALINGUAGEM_BANIDA, _extrair_json

BASE_JEV_PADRAO = "https://api.typesafe.ai/v1"  # na Vercel: https://ai-gateway.vercel.sh/typesafe/v1
MODELO_JEV_PADRAO = "jev-1.13.0"  # na Vercel: typesafe-ai/jev
LIMIAR_DUPLICIDADE = 0.5
CORTE_NOTA = 0.6
NICHOS_OK = ("relato_sobrenatural", "caso_estranho", "terror_psicologico")
FORMATO = (f"{CONTRATO.duracao_s[0]:g}-{CONTRATO.duracao_s[1]:g}s, "
           f"{CONTRATO.cenas[0]}-{CONTRATO.cenas[1]} cenas, "
           f"~{CONTRATO.palavras_alvo} palavras de narracao")

PROMPT_SISTEMA = (
    "Voce e o editor de um canal dark de terror brasileiro (publico 18-34, "
    "viciado em mistério e casos estranhos). Sua tarefa e sugerir TEMAS de shorts "
    f"de {FORMATO}. Cada tema e UMA frase de "
    "15-30 palavras no formato 'personagem cotidiano + acontecimento impossivel', "
    "soando relato real, terminando num gancho que e pergunta proibida ou "
    "afirmacao impossivel (hook de 0-3s) e sem entregar a resposta (open loop). "
    "Regras de monetizacao: tema 100% original e inventado (nunca fato real), "
    "SEM gore, tortura ou violencia grafica, sem desinformacao ou discurso de odio. "
    "PROIBIDO metalinguagem ('historia inventada', 'para arrepiar', 'conto ficticio'). "
    "Varie ambientes e estruturas a cada chamada (predio/elevador, trabalho, casa, "
    "carro/aplicativo, hospital, escola, rua de noite, obra, hotel, praia) e misture "
    "temas de serie (personagem recorrente, ex: Seu Naldo o porteiro) com temas avulsos. "
    "Nao repita premissa, gancho, cenario ou personagem dos temas ja usados. "
    'Responda SOMENTE JSON valido, sem markdown extra: {"temas": ["...", "..."]}'
)


def _sem_acentos(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto.lower())
    return re.sub(r"\s+", " ", "".join(c for c in base if not unicodedata.combining(c))).strip()


def similaridade(a: str, b: str) -> float:
    return SequenceMatcher(None, _sem_acentos(a), _sem_acentos(b)).ratio()


def maior_similaridade(tema: str, historico: list[str]) -> tuple[float, str]:
    melhor, alvo = 0.0, ""
    for usado in historico:
        ratio = similaridade(tema, usado)
        if ratio > melhor:
            melhor, alvo = ratio, usado
    return melhor, alvo


def ler_historico(caminhos: list[str]) -> list[str]:
    linhas: list[str] = []
    for caminho in caminhos:
        if not os.path.exists(caminho):
            continue
        with open(caminho, encoding="utf-8") as f:
            linhas += [l.strip() for l in f if l.strip() and not l.startswith("#")]
    return linhas


def _nota_score(resposta: dict | None, escala: int) -> float:
    """Score do Jev: media ponderada dos niveis (0-based), 0..len(criteria)-1."""
    nota = float((resposta or {}).get("score", 0) or 0)
    return min(max(nota / max(escala - 1, 1), 0.0), 1.0)


def combinar(respostas: dict) -> tuple[float, list[str]]:
    """Nota composta 0-1 + motivos de rejeicao (porta liga/desliga)."""
    motivos: list[str] = []
    nicho = (respostas.get("nicho") or {}).get("choice")
    if nicho not in NICHOS_OK:
        motivos.append(f"nicho={nicho}")
    for porta, minimo in (("monetizacao", 0.5), ("viabilidade", 0.5)):
        valor = float((respostas.get(porta) or {}).get("noul", 0) or 0)
        if valor < minimo:
            motivos.append(f"{porta}={valor:.2f}")
    repete = float((respostas.get("repete_historico") or {}).get("noul", 0) or 0)
    if repete > 0.5:
        motivos.append(f"repete={repete:.2f}")
    gancho = _nota_score(respostas.get("gancho"), 3)
    loops = _nota_score(respostas.get("open_loop"), 3)
    nota = 0.4 * gancho + 0.3 * loops + 0.3 * (1 - repete)
    return nota, motivos


def jev_offline(dry_run: bool = False) -> bool:
    """Simula so com dry_run explicito; flag conflitante ou invalida recusa."""
    flag = (os.getenv("DRAMAMUSE_EN_DRY") or "").strip().lower()
    if flag not in {"", "0", "false", "no", "off", "1", "true", "yes", "on"}:
        raise RuntimeError("DRAMAMUSE_EN_DRY invalido; execucao recusada")
    if flag in {"1", "true", "yes", "on"} and not dry_run:
        raise RuntimeError("DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada")
    return bool(dry_run)


def _perguntas() -> dict:
    """Theme-judge questions in English (Jev docs: concrete distinct criteria)."""
    return {
        "nicho": {
            "type": "choice",
            "instructions": "Which niche does this short theme fit best?",
            "criteria": {
                "relato_sobrenatural": "Everyday supernatural account (haunting, haunted house, the dead returning)",
                "caso_estranho": "Strange case or unexplained mystery (vanishings, anomalies, impossible coincidences)",
                "terror_psicologico": "Everyday psychological horror (obsession, being followed, home/work paranoia)",
                "fora_do_nicho": "Comedy, drama, action, news, self-help, or anything that is not horror/mystery",
                "outro": "Does not match the options above",
            },
        },
        "gancho": {
            "type": "score",
            "instructions": ("How strong is the 0-3s hook of this theme "
                             "(forbidden question or impossible claim that forces a watch)?"),
            "criteria": ["generic or no tension",
                         "interesting but predictable",
                         "impossible hook that forces the viewer to continue"],
        },
        "open_loop": {
            "type": "score",
            "instructions": ("How many open loops and cliffhangers can this theme sustain "
                             "in about 40s without delivering the answer?"),
            "criteria": ["delivers everything immediately",
                         "one mystery held to the end",
                         "several micro-cliffhangers until the final payoff"],
        },
        "monetizacao": {
            "type": "noul",
            "instructions": ("The theme is safe to monetize: no gore, torture, or graphic violence; "
                             "not presented as a real event; no disinformation or hate speech"),
            "criteria": {"true": "within the rules", "false": "breaks a rule"},
        },
        "repete_historico": {
            "type": "noul",
            "instructions": ("This theme repeats premise, hook, setting, or character from one of "
                             "the already-used themes listed in state"),
            "criteria": {"true": "variation of an already-used theme", "false": "new premise"},
        },
        "viabilidade": {
            "type": "noul",
            "instructions": (f"The theme fits a short of {FORMATO} "
                             "(duration, scene count, narration length)"),
            "criteria": {"true": "fits", "false": "needs too much time or context"},
        },
    }


def consultar_jev(estado, perguntas: dict) -> dict:
    """Uma chamada ao Jev (state + questions tipadas) -> answers com probabilidades."""
    from .utils import executar_http, verificar_http
    chave = os.environ["TYPESAFE_API_KEY"]
    corpo = {
        "state": estado,
        "model": os.getenv("TYPESAFE_MODELO", MODELO_JEV_PADRAO),
        "questions": perguntas,
    }
    url = os.getenv("TYPESAFE_BASE", BASE_JEV_PADRAO).rstrip("/") + "/systemone"
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            r = executar_http(requests.post, url,
                              headers={"Authorization": f"Bearer {chave}",
                                       "Content-Type": "application/json"},
                              json=corpo, timeout=30, _servico="jev")
            verificar_http(r)
            return r.json().get("answers", {})
        except requests.RequestException as e:  # 5xx/timeout: transitório
            ultimo_erro = e
            print(f"Jev: tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
    raise RuntimeError(f"Jev falhou 3x: {ultimo_erro}")


CRITERIOS_QUALIDADE_ROTEIRO = [
    "unpublishable: incoherent, off-niche, or unsafe to monetize",
    "very weak: no hook and no story",
    "weak: generic premise, no tension",
    "below cut: moves, but the hook does not hold",
    "average: correct but predictable horror",
    "acceptable: one mystery, payoff still loose",
    "good: hook and loops, uneven pacing",
    "very good: almost ready, payoff needs one tighten",
    "excellent: hook, loops and payoff ready to narrate",
    "exceptional: the channel would publish without reservation",
]
CORTE_QUALIDADE_ROTEIRO = 8.0


def nota_julgada(nota: float) -> float:
    """Nota na mesma casa do log (1 decimal). O corte usa este valor, nao o float cru.

    7.96 e impresso como 8.0 e passa; 7.94 aparece como 7.9 e fica abaixo.
    """
    return float(f"{float(nota):.1f}")


def passa_corte(nota: float, corte: float = CORTE_QUALIDADE_ROTEIRO) -> bool:
    """True se a nota exibida e >= corte. 8.0 exibido passa, inclusive o limite."""
    return nota_julgada(nota) >= corte


def _perguntas_qualidade_roteiro() -> dict:
    """Batch: quality score + publish/rewrite nouls in one Jev call (docs best practice)."""
    return {
        "qualidade": {
            "type": "score",
            "instructions": (
                "Rate this ready horror short script on hook strength, open loops, "
                "payoff, originality, and monetization safety. Ordered worst to best."
            ),
            "criteria": CRITERIOS_QUALIDADE_ROTEIRO,
        },
        "publish_ready": {
            "type": "noul",
            "instructions": (
                "This script is publish-ready for a dark horror Shorts channel: "
                "strong 0-3s hook, sustained open loops, unsettling payoff, "
                "original fiction that is safe to monetize."
            ),
        },
        "needs_rewrite": {
            "type": "noul",
            "instructions": (
                "This script should be rewritten once before narration: weak hook, "
                "early payoff, generic premise, broken continuity, or monetization risk."
            ),
        },
    }


def montar_estado_roteiro(roteiro) -> dict:
    """Structured EN state for Jev: only what the decision needs (not loose prose)."""
    if isinstance(roteiro, str):
        texto = roteiro.strip()
        return {
            "hook": texto[:240],
            "tension": "",
            "twist": "",
            "payoff": "",
            "continuity": "",
            "cliffhanger": texto[-240:] if len(texto) > 240 else texto,
            "structure": "",
            "title": "",
            "word_count": len(texto.split()),
            "scenes": [{"index": 1, "speech": texto}] if texto else [],
            "channel": "dark horror short",
        }
    if not isinstance(roteiro, dict):
        raise RuntimeError("roteiro vazio: Jev nao julgou, episodio parado")
    if "hook" in roteiro and "scenes" in roteiro and "cenas" not in roteiro:
        return roteiro
    cenas = roteiro.get("cenas") or []
    falas = []
    for cena in cenas:
        if isinstance(cena, dict):
            fala = str(cena.get("fala") or "").strip()
            if fala:
                falas.append(fala)
    narracao = str(roteiro.get("narracao") or "").strip()
    if not falas and narracao:
        falas = [narracao]
    n = len(falas)
    meio = falas[n // 2] if n else ""
    meta = roteiro.get("metadados") if isinstance(roteiro.get("metadados"), dict) else {}
    return {
        "title": str(roteiro.get("titulo") or ""),
        "hook": falas[0] if falas else "",
        "tension": " ".join(falas[1:3]) if n > 1 else "",
        "twist": meio,
        "payoff": falas[-2] if n >= 2 else (falas[-1] if falas else ""),
        "cliffhanger": falas[-1] if falas else "",
        "continuity": str(
            roteiro.get("continuidade")
            or roteiro.get("desfecho")
            or meta.get("continuidade")
            or ""
        ),
        "structure": str(roteiro.get("estrutura") or ""),
        "creature": str(roteiro.get("criatura") or ""),
        "word_count": len((narracao or " ".join(falas)).split()),
        "scenes": [{"index": i + 1, "speech": f} for i, f in enumerate(falas)],
        "channel": "dark horror short",
    }


def _sha256_json(objeto) -> str:
    return hashlib.sha256(json.dumps(
        objeto, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode("utf-8")).hexdigest()


def vinculo_jev(roteiro: dict, dry_run: bool = False) -> dict:
    """Identidade local, nao assinatura: so o registro top-level Jev fica fora.

    Mudanca semantica do mapeamento exige incrementar sua versao nas regras.
    """
    regras = {
        "versao": "dramamuse.jev.rules.v2",
        "perguntas": _perguntas_qualidade_roteiro(),
        "corte": CORTE_QUALIDADE_ROTEIRO,
        "arredondamento": "nota_julgada-1-decimal-v1",
        "mapeamento": "mapear_nota_0_a_10-v1",
        "perfil": dataclasses.asdict(perfil_ativo()),
    }
    base = os.getenv("TYPESAFE_BASE", BASE_JEV_PADRAO).rstrip("/")
    return {
        "schema": "dramamuse.jev.v1",
        "roteiro_sha256": _sha256_json({k: v for k, v in roteiro.items() if k != "jev"}),
        "estado_sha256": _sha256_json(montar_estado_roteiro(roteiro)),
        "regras_sha256": _sha256_json(regras),
        "modelo": os.getenv("TYPESAFE_MODELO", MODELO_JEV_PADRAO),
        "provedor_sha256": hashlib.sha256(base.encode("utf-8")).hexdigest(),
        "origem": "dry-run" if dry_run else "jev",
    }


def _nota_jev_valida(nota: object) -> bool:
    return (type(nota) in (int, float) and 0 <= nota <= 10
            and math.isfinite(nota))


def recibo_jev_valido(jev: object, roteiro: dict, dry_run: bool = False) -> bool:
    """Cache aprovado so vale para o mesmo roteiro e contexto, inclusive simulacao."""
    if not isinstance(jev, dict) or jev.get("aprovado") is not True:
        return False
    nota, corte = jev.get("nota"), jev.get("corte")
    if (not _nota_jev_valida(nota) or not passa_corte(nota)
            or type(corte) not in (int, float) or corte != CORTE_QUALIDADE_ROTEIRO
            or not math.isfinite(corte)):
        return False
    vinculo = jev.get("vinculo")
    if not isinstance(vinculo, dict):
        return False
    try:
        esperado = vinculo_jev(roteiro, dry_run)
    except (TypeError, ValueError, RuntimeError, OverflowError):
        return False
    return (vinculo.keys() == esperado.keys()
            and all(type(v) is str for v in vinculo.values())
            and vinculo == esperado)


def _como_float(valor):
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    if isinstance(valor, str):
        try:
            return float(valor.strip().replace(",", "."))
        except ValueError:
            return None
    return None


def _topo_escala(resposta: dict, niveis: int) -> float | None:
    legend = resposta.get("legend")
    indices = []
    if isinstance(legend, dict):
        for chave in legend:
            numero = _como_float(chave)
            if numero is not None:
                indices.append(numero)
    if indices:
        return max(indices)
    criterios = resposta.get("criteria")
    if isinstance(criterios, list) and len(criterios) >= 2:
        return float(len(criterios) - 1)
    if str(resposta.get("type") or "").lower() == "score" and niveis >= 2:
        return float(niveis - 1)
    return None


def _escala_nota(resposta: dict, niveis: int) -> tuple[str, float | None]:
    tipo = str(resposta.get("type") or "").lower()
    if not tipo and resposta.get("noul") is not None and resposta.get("score") is None:
        tipo = "noul"
    topo = _topo_escala(resposta, niveis) if tipo != "noul" else None
    return tipo, topo


def _motivo_curto(resposta: dict, numero: float, topo: float | None) -> str:
    legend = resposta.get("legend") if isinstance(resposta.get("legend"), dict) else {}
    criterios = resposta.get("criteria") if isinstance(resposta.get("criteria"), list) else []
    texto = ""
    if topo is not None and topo >= 0:
        idx = int(round(min(max(numero, 0.0), topo)))
        texto = str(legend.get(str(idx)) or legend.get(idx) or "")
        if not texto and 0 <= idx < len(criterios):
            texto = str(criterios[idx])
    return re.sub(r"\s+", " ", texto).strip()[:160]


def _projetar_nota(numero: float, topo: float | None, tipo: str) -> float:
    """Score 0..topo vira 0..10. Noul ou numero em [0, 1] vezes 10. Resto clamp."""
    if not math.isfinite(numero):
        raise RuntimeError("nota Jev invalida: numero nao finito")
    if tipo == "noul" or (tipo != "score" and topo is None and 0.0 <= numero <= 1.0):
        nota = numero * 10.0
    elif topo is not None and topo > 0 and tipo != "noul":
        nota = numero / topo * 10.0
    elif 0.0 <= numero <= 10.0:
        nota = numero
    elif numero <= 100.0:
        nota = numero / 10.0
    else:
        nota = 10.0
    return round(min(max(nota, 0.0), 10.0), 2)


def mapear_nota_0_a_10(resposta, niveis: int = 10) -> tuple[float, str]:
    """Qualquer formato devolvido pelo Jev vira nota 0-10 e um motivo curto.

    Sem numero utilizavel a nota e 0 (nao passa no corte). Nao inventa aprovacao.
    """
    if isinstance(resposta, dict) and isinstance(resposta.get("answers"), dict):
        resposta = resposta["answers"]
    if isinstance(resposta, dict) and "qualidade" in resposta and not any(
            chave in resposta for chave in ("score", "noul", "nota")):
        resposta = resposta["qualidade"]
    if not isinstance(resposta, dict):
        numero = _como_float(resposta)
        if numero is None:
            return 0.0, "resposta do Jev sem nota numerica"
        return _projetar_nota(numero, None, ""), "nota informada pelo Jev"
    numero = None
    for chave in ("score", "nota", "noul", "value", "rating"):
        numero = _como_float(resposta.get(chave))
        if numero is not None:
            break
    if numero is None:
        for valor in resposta.values():
            if isinstance(valor, dict):
                nota, motivo = mapear_nota_0_a_10(valor, niveis=niveis)
                if motivo != "resposta do Jev sem nota numerica":
                    return nota, motivo
        choice = resposta.get("choice")
        if isinstance(choice, str) and choice.strip():
            return 0.0, re.sub(r"\s+", " ", choice).strip()[:160]
        return 0.0, "resposta do Jev sem nota numerica"
    tipo, topo = _escala_nota(resposta, niveis)
    nota = _projetar_nota(numero, topo, tipo)
    motivo = _motivo_curto(resposta, numero, topo)
    if not motivo:
        choice = resposta.get("choice")
        motivo = choice.strip() if isinstance(choice, str) else ""
    if not motivo:
        motivo = "nota informada pelo Jev"
    return nota, motivo


def julgar_roteiro(roteiro, dry_run: bool = False) -> tuple[float, str]:
    """Julga o roteiro pronto com state estruturado EN. Sem chave nao passa.

    Aceita o dict do roteiro, um state ja montado, ou string (legado).
    So dry_run explicito simula sem rede; DRAMAMUSE_EN_DRY nao ativa simulacao.
    """
    if jev_offline(dry_run):
        return 9.0, "dry-run: Jev skipped"
    if not os.getenv("TYPESAFE_API_KEY"):
        raise RuntimeError(
            "TYPESAFE_API_KEY ausente: roteiro sem julgamento do Jev, episodio parado")
    estado = montar_estado_roteiro(roteiro)
    falas = estado.get("scenes") or []
    if not falas and not str(estado.get("hook") or "").strip():
        raise RuntimeError("roteiro vazio: Jev nao julgou, episodio parado")
    try:
        respostas = consultar_jev(estado, _perguntas_qualidade_roteiro())
        if not isinstance(respostas, dict) or "qualidade" not in respostas:
            raise ValueError("campo qualidade ausente")
        qualidade = respostas["qualidade"]
        if isinstance(qualidade, dict):
            valores = (qualidade.get(chave) for chave in ("score", "nota", "noul", "value", "rating"))
        else:
            valores = (qualidade,)
        numero = next((n for valor in valores if (n := _como_float(valor)) is not None), None)
        if numero is None or not math.isfinite(numero):
            raise ValueError("qualidade sem nota numerica finita")
        tipo, topo = (_escala_nota(qualidade, len(CRITERIOS_QUALIDADE_ROTEIRO))
                      if isinstance(qualidade, dict) else ("", None))
        limite = 1 if tipo == "noul" else topo if topo is not None else 100
        if not math.isfinite(limite) or not 0 <= numero <= limite:
            raise ValueError("qualidade fora da escala")
        nota, motivo = mapear_nota_0_a_10(qualidade, niveis=len(CRITERIOS_QUALIDADE_ROTEIRO))
        probabilidades = []
        for campo in ("publish_ready", "needs_rewrite"):
            if campo not in respostas:
                probabilidades.append(0.0)
                continue
            resposta = respostas[campo]
            valor = _como_float(resposta.get("noul")) if isinstance(resposta, dict) else None
            if valor is None or not math.isfinite(valor) or not 0 <= valor <= 1:
                raise ValueError(f"{campo} sem probabilidade valida")
            probabilidades.append(valor)
        publish, rewrite = probabilidades
    except (ValueError, TypeError, AttributeError, OverflowError) as e:
        raise RuntimeError("resposta Jev invalida: roteiro sem julgamento utilizavel, episodio parado") from e
    extras = []
    if publish:
        extras.append(f"publish_ready={publish:.2f}")
    if rewrite:
        extras.append(f"needs_rewrite={rewrite:.2f}")
    if extras:
        motivo = f"{motivo} ({', '.join(extras)})"
    return nota, motivo


def _jev(tema: str, historico: list[str]) -> dict:
    return consultar_jev(
        {"theme": tema, "themes_already_used": historico},
        _perguntas(),
    )


def avaliar(tema: str, historico: list[str], dry_run: bool = False) -> tuple[float, list[str]]:
    if jev_offline(dry_run) or not os.getenv("TYPESAFE_API_KEY"):
        return 0.75, []
    return combinar(_jev(tema, historico))


def _candidatos_modelo() -> list[str]:
    return [
        "O ascensorista do prédio antigo jura que o elevador desce sozinho à meia-noite e volta com um passageiro a mais que ninguém reconhece",
        "A professora corrigia provas à noite e sempre aparecia uma questão escrita por uma letra que ela conhecia de um aluno que faleceu",
        "O cachorro do casal latia para a janela fechada do quarto às 3h e hoje a janela abriu sozinha antes do latido",
    ]


def _preflight_candidatos(dry_run):
    from .utils import sem_bearer
    limite_requests()
    if not dry_run and not sem_bearer(os.getenv("META_API_KEY", "") or os.getenv("MUSE", "")):
        raise RuntimeError("META_API_KEY ausente: gerar candidatos exige o Muse Spark")


def gerar_candidatos(quantidade: int, historico: list[str], dry_run: bool = False) -> list[str]:
    _preflight_candidatos(dry_run)
    registro = Path(os.getenv("DRAMAMUSE_OPERATION_STATE_DIR", ".operations")) / "temas-candidatos"
    with operacao(registro, dry_run):
        return _gerar_candidatos(quantidade, historico, dry_run)


def _gerar_candidatos(quantidade: int, historico: list[str], dry_run: bool = False) -> list[str]:
    from .utils import sem_bearer

    chave = sem_bearer(os.getenv("META_API_KEY", "") or os.getenv("MUSE", ""))
    if dry_run or not chave:
        return _candidatos_modelo()[:quantidade]
    base = os.getenv("META_API_BASE", "https://api.meta.ai/v1").rstrip("/")
    model = os.getenv("MUSE_SPARK_MODEL", "muse-spark-1.3")
    usuario = (
        "Temas ja usados (PROIBIDO repetir premissa, gancho, cenario ou personagem):\n"
        + ("\n".join(f"- {t}" for t in historico) if historico else "(nenhum)")
        + f'\n\nGere {quantidade} temas novos em JSON {{"temas": [...]}}.'
    )
    ultimo_erro: Exception | None = None
    for tentativa in range(3):
        try:
            r = executar_http(requests.post,
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {chave}"},
                json={"model": model,
                      "messages": [{"role": "system", "content": PROMPT_SISTEMA},
                                   {"role": "user", "content": usuario}],
                      "temperature": 0.9, "max_tokens": 2000,
                      "reasoning_effort": "minimal"},
                timeout=180, _servico="llm_temas",
            )
            verificar_http(r)
            texto = r.json()["choices"][0]["message"].get("content") or ""
            dados = _extrair_json(texto)
            temas = [re.sub(r"\s+", " ", str(t)).strip() for t in dados.get("temas", [])]
            temas = [t for t in temas
                     if len(t.split()) >= 8
                     and not any(b in t.lower() for b in METALINGUAGEM_BANIDA)]
            if temas:
                return temas[:quantidade]
            raise RuntimeError("LLM sem temas aproveitaveis")
        except OrcamentoEsgotado:
            raise
        except Exception as e:
            ultimo_erro = e
            print(f"Temas: tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
    raise RuntimeError(redigir(f"Muse Spark falhou 3x: {ultimo_erro}")) from None


def abastecer(qtd: int, temas_txt: str = "temas.txt",
              historico_txt: str = "temas_historico.txt",
              dry_run: bool = False) -> list[str]:
    jev_offline(dry_run)
    _preflight_candidatos(dry_run)
    with operacao(temas_txt, dry_run):
        return _abastecer(qtd, temas_txt, historico_txt, dry_run)


def _abastecer(qtd: int, temas_txt: str = "temas.txt",
               historico_txt: str = "temas_historico.txt",
               dry_run: bool = False) -> list[str]:
    jev_offline(dry_run)
    historico = ler_historico([historico_txt, temas_txt])
    candidatos = gerar_candidatos(max(qtd * 3, 6), historico, dry_run=dry_run)
    juiz = "Jev (TypeSafe)" if os.getenv("TYPESAFE_API_KEY") else "heuristica local"
    elegiveis: list[tuple[float, str]] = []
    for tema in candidatos:
        ratio, proximo = maior_similaridade(tema, historico + [t for _, t in elegiveis])
        baixo, motivos = _sem_acentos(tema).lower(), []
        if any(b in baixo for b in METALINGUAGEM_BANIDA):
            motivos.append("metalinguagem")
        if ratio >= LIMIAR_DUPLICIDADE:
            motivos.append(f"parecido {ratio:.2f} de: {proximo[:60]}")
        if motivos:
            print(f"  x {tema[:70]}  [{'; '.join(motivos)}]")
            continue
        nota, motivos = avaliar(tema, historico, dry_run=dry_run)
        if motivos or nota < CORTE_NOTA:
            print(f"  x {tema[:70]}  [nota {nota:.2f}; {'; '.join(motivos) or 'abaixo do corte'}]")
            continue
        elegiveis.append((nota, tema))
    elegiveis.sort(reverse=True)
    aceitos = elegiveis[:qtd]
    with open(temas_txt, "a", encoding="utf-8") as f:
        for nota, tema in aceitos:
            f.write(tema + "\n")
            print(f"  + [{nota:.2f}] {tema}")
    print(f"Abastecido ({juiz}): {len(aceitos)} tema(s) na fila de {len(candidatos)} candidatos.")
    return [t for _, t in aceitos]
