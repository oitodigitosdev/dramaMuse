"""Abastece a fila de temas.txt: candidatos do Muse Spark julgados pelo Jev (TypeSafe).

Fluxo: o LLM gera candidatos em lote (regras virais + historico no prompt) ->
piso deterministico de similaridade (difflib) -> o Jev responde Choice/Score/Noul
com probabilidades calibradas -> nota composta em codigo decide o que entra na
fila. Sem META_API_KEY usa um conjunto modelo; sem TYPESAFE_API_KEY o juiz cai
para a heuristica local (dedup apenas), para o job diario nunca travar.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from difflib import SequenceMatcher

import requests

from .contrato import CONTRATO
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


def _perguntas() -> dict:
    return {
        "nicho": {
            "type": "choice",
            "instructions": "Em que nicho este tema de short se encaixa melhor?",
            "criteria": {
                "relato_sobrenatural": "Relato sobrenatural cotidiano (assombracao, casa mal-assombrada, morto que aparece)",
                "caso_estranho": "Caso estranho ou misterio inquietante sem explicacao (desaparecimentos, anomalias, coincidencias impossiveis)",
                "terror_psicologico": "Terror psicologico do cotidiano (obsessao, perseguido, paranoia de casa/trabalho)",
                "fora_do_nicho": "Comedia, drama, acao, noticia, autoajuda ou qualquer coisa que nao seja terror/misterio",
                "outro": "Fora dos padroes acima",
            },
        },
        "gancho": {
            "type": "score",
            "instructions": "Quao forte e o gancho de 0-3s deste tema (pergunta proibida ou afirmacao impossivel que prende no primeiro segundo)?",
            "criteria": ["generico ou sem tensao",
                         "interessante mas previsivel",
                         "gancho impossivel que obriga a continuar"],
        },
        "open_loop": {
            "type": "score",
            "instructions": "Quantos loops abertos e cliffhangers o tema permite desdobrar em ~40s sem entregar a resposta?",
            "criteria": ["entrega tudo de imediato",
                         "um misterio sustentado ate o fim",
                         "varios micro-cliffhangers ate o payoff final"],
        },
        "monetizacao": {
            "type": "noul",
            "instructions": ("O tema e seguro para monetizacao: sem gore, tortura ou violencia "
                             "grafica; nao se passa por fato real; sem desinformacao ou discurso de odio"),
            "criteria": {"true": "dentro das regras", "false": "viola alguma regra"},
        },
        "repete_historico": {
            "type": "noul",
            "instructions": "Este tema repete premissa, gancho, cenario ou personagem de algum dos temas ja usados listados no estado",
            "criteria": {"true": "e variacao de um tema ja usado", "false": "premissa nova"},
        },
        "viabilidade": {
            "type": "noul",
            "instructions": f"O tema cabe num short de {FORMATO}",
            "criteria": {"true": "cabe", "false": "exige tempo ou contexto demais"},
        },
    }


def consultar_jev(estado, perguntas: dict) -> dict:
    """Uma chamada ao Jev (state + questions tipadas) -> answers com probabilidades."""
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
            r = requests.post(url,
                              headers={"Authorization": f"Bearer {chave}",
                                       "Content-Type": "application/json"},
                              json=corpo, timeout=30)
            r.raise_for_status()
            return r.json().get("answers", {})
        except requests.RequestException as e:  # 5xx/timeout: transitório
            ultimo_erro = e
            print(f"Jev: tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
    raise RuntimeError(f"Jev falhou 3x: {ultimo_erro}")


CRITERIOS_QUALIDADE_ROTEIRO = [
    "impublicavel: incoerente, fora do nicho ou inseguro para monetizar",
    "muito fraco: sem gancho e sem historia",
    "fraco: premissa generica, tensao nenhuma",
    "abaixo do corte: anda, mas o gancho nao prende",
    "mediano: terror correto e previsivel",
    "aceitavel: um misterio, payoff ainda frouxo",
    "bom: gancho e loops, ritmo irregular",
    "muito bom: quase pronto, falta um aperto no payoff",
    "excelente: gancho, loops e payoff prontos para narrar",
    "excepcional: o canal publicaria sem ressalva",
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


def _pergunta_qualidade_roteiro() -> dict:
    """Uma nota numerica do roteiro pronto. Niveis 0..9; o pipeline projeta em 0-10."""
    return {
        "qualidade": {
            "type": "score",
            "instructions": (
                "Qual a qualidade deste roteiro pronto de short de terror "
                "(gancho, open loops, payoff, originalidade e seguranca de "
                "monetizacao)? Escala do pior ao melhor."
            ),
            "criteria": CRITERIOS_QUALIDADE_ROTEIRO,
        }
    }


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
    tipo = str(resposta.get("type") or "").lower()
    if not tipo and resposta.get("noul") is not None and resposta.get("score") is None:
        tipo = "noul"
    topo = _topo_escala(resposta, niveis) if tipo != "noul" else None
    motivo = _motivo_curto(resposta, numero, topo)
    if not motivo:
        choice = resposta.get("choice")
        motivo = choice.strip() if isinstance(choice, str) else ""
    if not motivo:
        motivo = "nota informada pelo Jev"
    return _projetar_nota(numero, topo, tipo), motivo


def julgar_roteiro(estado: str) -> tuple[float, str]:
    """Julga o texto do roteiro pronto. Sem TYPESAFE_API_KEY nao passa: levanta.

    O estado enviado ao Jev e o texto do roteiro (nao um tema da fila).
    """
    if not os.getenv("TYPESAFE_API_KEY"):
        raise RuntimeError(
            "TYPESAFE_API_KEY ausente: roteiro sem julgamento do Jev, episodio parado")
    if not isinstance(estado, str) or not estado.strip():
        raise RuntimeError("roteiro vazio: Jev nao julgou, episodio parado")
    respostas = consultar_jev(estado, _pergunta_qualidade_roteiro())
    return mapear_nota_0_a_10(respostas, niveis=len(CRITERIOS_QUALIDADE_ROTEIRO))


def _jev(tema: str, historico: list[str]) -> dict:
    return consultar_jev({"tema": tema, "temas_ja_usados": historico}, _perguntas())


def avaliar(tema: str, historico: list[str]) -> tuple[float, list[str]]:
    if not os.getenv("TYPESAFE_API_KEY"):
        return 0.75, []
    return combinar(_jev(tema, historico))


def _candidatos_modelo() -> list[str]:
    return [
        "O ascensorista do prédio antigo jura que o elevador desce sozinho à meia-noite e volta com um passageiro a mais que ninguém reconhece",
        "A professora corrigia provas à noite e sempre aparecia uma questão escrita por uma letra que ela conhecia de um aluno que faleceu",
        "O cachorro do casal latia para a janela fechada do quarto às 3h e hoje a janela abriu sozinha antes do latido",
    ]


def gerar_candidatos(quantidade: int, historico: list[str], dry_run: bool = False) -> list[str]:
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
            r = requests.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {chave}"},
                json={"model": model,
                      "messages": [{"role": "system", "content": PROMPT_SISTEMA},
                                   {"role": "user", "content": usuario}],
                      "temperature": 0.9, "max_tokens": 2000,
                      "reasoning_effort": "minimal"},
                timeout=180,
            )
            r.raise_for_status()
            texto = r.json()["choices"][0]["message"].get("content") or ""
            dados = _extrair_json(texto)
            temas = [re.sub(r"\s+", " ", str(t)).strip() for t in dados.get("temas", [])]
            temas = [t for t in temas
                     if len(t.split()) >= 8
                     and not any(b in t.lower() for b in METALINGUAGEM_BANIDA)]
            if temas:
                return temas[:quantidade]
            raise RuntimeError("LLM sem temas aproveitaveis")
        except Exception as e:
            ultimo_erro = e
            print(f"Temas: tentativa {tentativa + 1} falhou "
                  f"({type(e).__name__}), repetindo...", flush=True)
    raise RuntimeError(f"Muse Spark falhou 3x: {ultimo_erro}")


def abastecer(qtd: int, temas_txt: str = "temas.txt",
              historico_txt: str = "temas_historico.txt",
              dry_run: bool = False) -> list[str]:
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
        nota, motivos = avaliar(tema, historico)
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
