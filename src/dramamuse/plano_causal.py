"""E1 · Plano causal antes da prosa (roteiro novo EN inventado).

Contrato do campo `plano_causal` do roteiro (mesma chamada de autoria, sem
chamada paga extra)::

    plano_causal = {
      "fato_central": str, "ameaca": str, "regra": str, "virada": str,
      "preco": str,
      "ganchos": [3 x {"tipo": "consequencia"|"contradicao"|"escolha_urgente",
                       "texto": str (<=10 palavras),
                       "prova_visivel": str,
                       "notas": {"especificidade": 1..5, "prova_visivel": 1..5,
                                 "viabilidade": 1..5, "vinculo_fecho": 1..5}}],
      "escolha": {"tipo": <um dos tres>, "texto": <texto do candidato>,
                  "justificativa": str},
      "continuacao": {"prova_frase": <ancora literal>, "preco_frase": <ancora>},
      "cenas": [1 por cena falada: {"agente", "objetivo",
                  "informacao_conhecida", "informacao_oculta", "acao",
                  "mudanca", "consequencia", "ancora_fala"}],
      "promessas": [{"texto", "ancora_fala", "cena_pagamento",
                     "ancora_pagamento"}],
    }

A validacao e local e roda no portao do pipeline ANTES de Jev/TTS/imagem,
reusando o limite de correcoes corrente: retorno invalido volta como pedido
de reescrita pontual e e revalidado a cada versao. So vale para geracao nova
inventada do `en_folclore` (todos os templates compativeis) na via real do
pipeline — nunca para modelado, avulso legado/retomada, PT ou dry-run, e nao
e cobrada em chamadas genericas de `llm` sem o pipeline. O plano nunca entra
no estado que o Jev ve (ver `temas.montar_estado_roteiro`); o Jev recebe, no
mesmo julgamento ja existente, a pergunta de reconstrucao causal.

A copia estrutural (mesma historia com nomes trocados) e detectada pela
assinatura de tipos/acoes/mecanismo por cena, sem nomes proprios, comparando
roteiros irmaos aprovados recentes e excluindo o proprio episodio. A
comparacao e like-with-like: falas x falas sempre (inclui irmao pre-E1 sem
plano) e plano x plano quando ambos tem plano.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata

from .abertura import primeira_frase
from .contrato import eh_modelado

TIPOS_GANCHO = ("consequencia", "contradicao", "escolha_urgente")
_ALIASES_TIPO = {
    "consequence": "consequencia", "consequencia": "consequencia",
    "contradiction": "contradicao", "contradicao": "contradicao",
    "urgent_choice": "escolha_urgente", "escolha_urgente": "escolha_urgente",
    "urgent choice": "escolha_urgente",
}
_NOTAS = ("especificidade", "prova_visivel", "viabilidade", "vinculo_fecho")
_ALIASES_NOTA = {
    "specificity": "especificidade", "especificidade": "especificidade",
    "visible_proof": "prova_visivel", "prova_visivel": "prova_visivel",
    "viability": "viabilidade", "viabilidade": "viabilidade",
    "closing_link": "vinculo_fecho", "vinculo_fecho": "vinculo_fecho",
}
_CAMPOS_CENA = (
    ("agente", ("agent", "agente")),
    ("objetivo", ("objective", "objetivo", "goal")),
    ("informacao_conhecida", ("informacao_conhecida", "known_information",
                              "known", "public_knows")),
    ("informacao_oculta", ("informacao_oculta", "hidden_information",
                           "hidden", "withheld")),
    ("acao", ("acao", "action")),
    ("mudanca", ("mudanca", "change", "state_change")),
    ("consequencia", ("consequencia", "consequence")),
    ("ancora_fala", ("ancora_fala", "speech_anchor", "anchor", "ancora")),
)
DIAS_HISTORICO = 14
LIMIAR_COPIA = 0.6
MIN_ANCHOR_WORDS = 3

_PARADAS = frozenset(
    "a an and are as at be been but by do does did for from had has have he "
    "her his i if in into is it its me my no not of on or our she so that "
    "the their them there they this to was we were what when where which "
    "who why will with you your then than too very just only over under "
    "again still never ever one two first da de do e em o os as um uma uns "
    "umas que se ao aos pelo pela pelos pelas".split())


def _norm(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "")).casefold()
    texto = texto.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", texto).strip()


def _norm_espacos(texto) -> str:
    return re.sub(r"\s+", " ", _norm(texto)).strip()


def _campo(d: dict, nomes) -> object:
    for nome in nomes:
        if nome in d:
            return d[nome]
    baixos = {str(k).casefold(): v for k, v in d.items()}
    for nome in nomes:
        if nome.casefold() in baixos:
            return baixos[nome.casefold()]
    return None


def _texto(valor) -> str:
    return valor.strip() if isinstance(valor, str) else ""


def roteiro_e1(roteiro, ct=None) -> bool:
    """Roteiro novo EN com plano: o unico caso em que o Jev ganha a pergunta
    de reconstrucao e o vinculo ganha as regras E1. Sem plano (legado,
    modelado, PT) o comportamento e o de antes, byte a byte no vinculo."""
    if not isinstance(roteiro, dict):
        return False
    if not isinstance(roteiro.get("plano_causal"), dict):
        return False
    if eh_modelado(roteiro):
        return False
    nome = getattr(ct, "nome", None) if ct is not None else None
    return nome is None or nome == "en_folclore"


def _tipo_gancho(valor) -> str | None:
    return _ALIASES_TIPO.get(_norm_espacos(valor).replace(" ", "_")
                             if _norm_espacos(valor) else "")


def _falas(roteiro: dict) -> list[str]:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return []
    return [str(c.get("fala") or "") if isinstance(c, dict) else ""
            for c in cenas]


def _ancora_tokens(ancora: str) -> list[str]:
    return _norm_espacos(ancora).split()


def _span_ancora(ancora: str, fala: str) -> tuple[int, int] | None:
    """Span [inicio, fim) em TOKENS da ancora como frase contigua de palavras.

    Comparacao por palavra inteira: 'err' nao casa dentro de 'ferry'.
    """
    alvo = _ancora_tokens(ancora)
    if not alvo:
        return None
    tokens = _norm_espacos(fala).split()
    for inicio in range(len(tokens) - len(alvo) + 1):
        if tokens[inicio:inicio + len(alvo)] == alvo:
            return (inicio, inicio + len(alvo))
    return None


def _spans_ancora(ancora: str, fala: str) -> list[tuple[int, int]]:
    """Todas as ocorrencias ( inclusive repeticao posterior) da frase."""
    alvo = _ancora_tokens(ancora)
    if not alvo:
        return []
    tokens = _norm_espacos(fala).split()
    return [(i, i + len(alvo))
            for i in range(len(tokens) - len(alvo) + 1)
            if tokens[i:i + len(alvo)] == alvo]


def _em(ancora: str, fala: str) -> bool:
    return _span_ancora(ancora, fala) is not None


def _ancora_curta(ancora: str) -> bool:
    return len(_ancora_tokens(ancora)) < MIN_ANCHOR_WORDS


def validar_plano_causal(roteiro: dict, *, formato: dict | None = None,
                         template_video: str | None = None,
                         historico: list[dict] | None = None) -> list[str]:
    """Problemas locais do plano (lista vazia = plano valido)."""
    problemas: list[str] = []
    prefixo = "plano_causal:"
    if not isinstance(roteiro, dict):
        return [f"{prefixo} roteiro nao e objeto"]
    plano = roteiro.get("plano_causal")
    if not isinstance(plano, dict):
        return [f"{prefixo} ausente na geracao nova EN: devolva fato_central, "
                "3 ganchos, escolha, continuacao, 1 registro por cena e "
                "promessas pagas, na mesma resposta da autoria"]
    falas = _falas(roteiro)
    if not falas or not any(f.strip() for f in falas):
        return [f"{prefixo} sem falas para conferir as ancoras literais"]

    for campo in ("fato_central", "ameaca", "regra", "virada", "preco"):
        if not _texto(_campo(plano, (campo,))):
            problemas.append(f"{prefixo} campo {campo} ausente ou vazio")

    # --- tres ganchos do mesmo fato, rubricados, e a escolha rastreavel ---
    totais: dict[str, int] = {}
    textos_gancho: dict[str, str] = {}
    ganchos = plano.get("ganchos")
    if not isinstance(ganchos, list) or len(ganchos) != 3:
        problemas.append(f"{prefixo} ganchos: exatamente 3 candidatos "
                         "(consequencia, contradicao, escolha_urgente)")
        ganchos = ganchos if isinstance(ganchos, list) else []
    vistos: set[str] = set()
    for indice, gancho in enumerate(ganchos, 1):
        if not isinstance(gancho, dict):
            problemas.append(f"{prefixo} gancho {indice}: objeto esperado")
            continue
        tipo = _tipo_gancho(_campo(gancho, ("tipo", "type")))
        texto = _texto(_campo(gancho, ("texto", "text", "frase")))
        if tipo is None:
            problemas.append(f"{prefixo} gancho {indice}: tipo invalido "
                             f"{_campo(gancho, ('tipo', 'type'))!r}")
            continue
        if tipo in vistos:
            problemas.append(f"{prefixo} gancho {indice}: tipo {tipo} repetido")
        vistos.add(tipo)
        if not texto:
            problemas.append(f"{prefixo} gancho {tipo}: texto vazio")
        elif len(texto.split()) > 10:
            problemas.append(f"{prefixo} gancho {tipo}: texto com mais de "
                             f"10 palavras ({len(texto.split())}): {texto!r}")
        if _norm_espacos(texto) in vistos_textos(textos_gancho):
            problemas.append(f"{prefixo} gancho {tipo}: texto repetido")
        textos_gancho[tipo] = texto
        if not _texto(_campo(gancho, ("prova_visivel", "visible_proof",
                                      "prova"))):
            problemas.append(f"{prefixo} gancho {tipo}: prova_visivel ausente")
        notas = _campo(gancho, ("notas", "scores", "rubrica"))
        total = 0
        if not isinstance(notas, dict):
            problemas.append(f"{prefixo} gancho {tipo}: notas ausentes")
        else:
            for nota in _NOTAS:
                valor = None
                for alias, canonico in _ALIASES_NOTA.items():
                    if canonico == nota and alias in notas:
                        valor = notas[alias]
                        break
                if isinstance(valor, bool) or not isinstance(valor, int) \
                        or not 1 <= valor <= 5:
                    problemas.append(
                        f"{prefixo} gancho {tipo}: nota {nota} exige "
                        f"inteiro de 1 a 5, veio {valor!r}")
                else:
                    total += valor
        totais[tipo] = total
    if vistos != set(TIPOS_GANCHO):
        faltaram = ", ".join(sorted(set(TIPOS_GANCHO) - vistos)) or "nenhum"
        problemas.append(f"{prefixo} faltam tipos de gancho: {faltaram}")

    primeira = primeira_frase(falas[0])
    escolha = plano.get("escolha")
    if not isinstance(escolha, dict):
        problemas.append(f"{prefixo} escolha ausente: nomeie o gancho "
                         "escolhido pelos criterios da rubrica")
        escolha = {}
        tipo_escolha = None
    else:
        tipo_escolha = _tipo_gancho(_campo(escolha, ("tipo", "type")))
        texto_escolha = _texto(_campo(escolha, ("texto", "text", "frase")))
        if tipo_escolha is None:
            problemas.append(f"{prefixo} escolha: tipo invalido")
        else:
            candidato = textos_gancho.get(tipo_escolha, "")
            if _norm_espacos(texto_escolha) != _norm_espacos(candidato):
                problemas.append(
                    f"{prefixo} escolha: texto nao e o candidato "
                    f"{tipo_escolha} ({candidato!r})")
            if _norm_espacos(texto_escolha) != _norm_espacos(primeira):
                problemas.append(
                    f"{prefixo} escolha: o texto deve ser IGUAL a 1a frase "
                    f"inteira da cena 1 ({primeira!r}), nao uma parte dela; "
                    f"veio {texto_escolha!r}")
            if template_video == "roleta" and texto_escolha.rstrip().endswith("?"):
                problemas.append(f"{prefixo} roleta: o gancho abre com a "
                                 "perigo fisico, a pergunta vem depois dele")
            if totais and tipo_escolha in totais:
                melhor = max(totais.values())
                if totais[tipo_escolha] < melhor:
                    vencedores = ", ".join(
                        t for t, v in totais.items() if v == melhor)
                    problemas.append(
                        f"{prefixo} escolha: {tipo_escolha} soma "
                        f"{totais[tipo_escolha]} nas notas, abaixo do melhor "
                        f"({vencedores}={melhor}): escolha pela rubrica")
        if not _texto(_campo(escolha, ("justificativa", "justification",
                                       "motivo"))):
            problemas.append(f"{prefixo} escolha: justificativa ausente")

    # --- continuacao: prova e preco logo depois do gancho (0-10 s) ---
    continuacao = plano.get("continuacao")
    if not isinstance(continuacao, dict):
        problemas.append(f"{prefixo} continuacao ausente: prova_frase e "
                         "preco_frase literais nas cenas 1-2")
    else:
        prova = _texto(_campo(continuacao, ("prova_frase", "prova", "proof")))
        preco = _texto(_campo(continuacao, ("preco_frase", "preco", "price")))
        juntas = " ".join(falas[:2])
        spans_prova = _spans_ancora(prova, juntas) if prova else []
        spans_preco = _spans_ancora(preco, juntas) if preco else []
        limite_gancho = len(_ancora_tokens(primeira))
        limite_cena1 = len(_norm_espacos(falas[0]).split())
        inicial = limite_cena1 if template_video == "roleta" else limite_gancho
        if _ancora_curta(prova):
            problemas.append(f"{prefixo} continuacao.prova_frase com menos "
                             f"de {MIN_ANCHOR_WORDS} palavras: {prova!r}")
        elif not spans_prova:
            problemas.append(f"{prefixo} continuacao.prova_frase nao esta "
                             f"literalmente nas cenas 1-2: {prova!r}")
        if _ancora_curta(preco):
            problemas.append(f"{prefixo} continuacao.preco_frase com menos "
                             f"de {MIN_ANCHOR_WORDS} palavras: {preco!r}")
        elif not spans_preco:
            problemas.append(f"{prefixo} continuacao.preco_frase nao esta "
                             f"literalmente nas cenas 1-2: {preco!r}")
        if spans_prova and spans_preco:
            # Repeticao posterior vale: basta um par (inclusive ocorrencia
            # repetida depois do hook) em ordem, sem sobreposicao.
            par_valido = any(
                p[0] >= inicial and s[0] >= p[1]
                for p in spans_prova for s in spans_preco)
            if not par_valido:
                if all(p[0] < limite_gancho for p in spans_prova):
                    problemas.append(
                        f"{prefixo} continuacao: a prova nao pode estar "
                        "embutida no hook (1a frase); venha depois dela")
                elif all(s[0] < limite_gancho for s in spans_preco):
                    problemas.append(
                        f"{prefixo} continuacao: o preco nao pode estar "
                        "embutido no hook (1a frase); venha depois dele")
                elif template_video == "roleta" and (
                        all(p[0] < limite_cena1 for p in spans_prova)
                        or all(s[0] < limite_cena1 for s in spans_preco)):
                    problemas.append(
                        f"{prefixo} roleta: prova e preco vem depois do "
                        "giro, na cena 2")
                else:
                    problemas.append(
                        f"{prefixo} continuacao: a prova vem antes do "
                        "preco e sem sobreposicao (ordem prova -> preco, "
                        "trechos distintos)")
        elif spans_prova and all(p[0] < limite_gancho for p in spans_prova):
            problemas.append(
                f"{prefixo} continuacao: a prova nao pode estar embutida "
                "no hook (1a frase); venha depois dela")
        elif spans_preco and all(s[0] < limite_gancho for s in spans_preco):
            problemas.append(
                f"{prefixo} continuacao: o preco nao pode estar embutido "
                "no hook (1a frase); venha depois dele")

    # --- um registro por cena, com ancora literal e progressao ---
    registros = plano.get("cenas")
    if not isinstance(registros, list) or len(registros) != len(falas):
        encontrados = len(registros) if isinstance(registros, list) else 0
        problemas.append(
            f"{prefixo} cenas: 1 registro por cena falada "
            f"({len(falas)}), vieram {encontrados}")
        registros = registros if isinstance(registros, list) else []
    for indice in range(2, len(falas) + 1):
        if _norm_espacos(falas[indice - 1]) and \
                _norm_espacos(falas[indice - 1]) == _norm_espacos(falas[indice - 2]):
            problemas.append(
                f"{prefixo} cena {indice}: fala identica a cena "
                f"{indice - 1} (estagnacao, mesmo com metadados "
                "diferentes)")
    mudancas: dict[str, int] = {}
    acoes: dict[str, list[tuple[int, str, str]]] = {}
    trios: dict[tuple[str, str, str], int] = {}
    for indice, registro in enumerate(registros, 1):
        onde = f"cena {indice}"
        if not isinstance(registro, dict):
            problemas.append(f"{prefixo} {onde}: registro nao e objeto")
            continue
        valores = {}
        for canonico, aliases in _CAMPOS_CENA:
            valor = _texto(_campo(registro, aliases))
            valores[canonico] = valor
            if not valor:
                problemas.append(f"{prefixo} {onde}: campo {canonico} "
                                 "ausente ou vazio")
        ancora = valores["ancora_fala"]
        if ancora and _ancora_curta(ancora):
            problemas.append(
                f"{prefixo} {onde}: ancora_fala com menos de "
                f"{MIN_ANCHOR_WORDS} palavras: {ancora!r}")
        elif ancora and indice <= len(falas) \
                and not _em(ancora, falas[indice - 1]):
            problemas.append(
                f"{prefixo} {onde}: ancora_fala nao esta literalmente na "
                f"fala da cena {indice}: {ancora!r}")
        trio = (_norm_espacos(valores["acao"]), _norm_espacos(valores["mudanca"]),
                _norm_espacos(valores["consequencia"]))
        if all(trio) and trio in trios:
            anterior_idx = trios[trio]
            if anterior_idx == indice - 1:
                problemas.append(f"{prefixo} {onde}: registro repete a "
                                 "cena anterior (sem progressao)")
            else:
                problemas.append(
                    f"{prefixo} {onde}: registro repete a cena "
                    f"{anterior_idx} (estagnacao sem informacao nova)")
        if all(trio):
            trios[trio] = indice
        if trio[1]:
            if trio[1] in mudancas:
                problemas.append(
                    f"{prefixo} {onde}: mudanca repete a da cena "
                    f"{mudancas[trio[1]]} (repeticao sem informacao nova)")
            mudancas[trio[1]] = indice
        if trio[0]:
            # Mesma acao so vale com mudanca E consequencia novas.
            for anterior_idx, ant_mudanca, ant_conseq in acoes.get(trio[0], []):
                if trio[1] == ant_mudanca or trio[2] == ant_conseq:
                    problemas.append(
                        f"{prefixo} {onde}: acao repete a da cena "
                        f"{anterior_idx} sem nova mudanca e consequencia "
                        "(estagnacao; nova mudanca e nova consequencia "
                        "seriam progresso)")
                    break
            acoes.setdefault(trio[0], []).append((indice, trio[1], trio[2]))

    # --- promessas da abertura pagas depois, na cena declarada ---
    promessas = plano.get("promessas")
    if not isinstance(promessas, list) or not promessas:
        problemas.append(f"{prefixo} promessas: ao menos 1 promessa com "
                         "pagamento posterior declarado")
        promessas = promessas if isinstance(promessas, list) else []
    pagou_abertura = False
    for indice, promessa in enumerate(promessas, 1):
        onde = f"promessa {indice}"
        if not isinstance(promessa, dict):
            problemas.append(f"{prefixo} {onde}: objeto esperado")
            continue
        ancora = _texto(_campo(promessa, ("ancora_fala", "speech_anchor",
                                          "ancora")))
        pagamento = _campo(promessa, ("cena_pagamento", "payment_scene",
                                      "paga_em_cena"))
        ancora_pag = _texto(_campo(promessa, ("ancora_pagamento",
                                               "payment_anchor")))
        if not _texto(_campo(promessa, ("texto", "text"))):
            problemas.append(f"{prefixo} {onde}: texto vazio")
        if not ancora:
            problemas.append(f"{prefixo} {onde}: ancora_fala vazia")
            continue
        if _ancora_curta(ancora):
            problemas.append(f"{prefixo} {onde}: ancora_fala com menos de "
                             f"{MIN_ANCHOR_WORDS} palavras: {ancora!r}")
            continue
        cena_ancora = next((i for i, f in enumerate(falas, 1)
                            if _em(ancora, f)), None)
        if cena_ancora is None:
            problemas.append(f"{prefixo} {onde}: ancora_fala nao esta em "
                             f"nenhuma fala: {ancora!r}")
            continue
        if cena_ancora == 1:
            pagou_abertura = True
        if (isinstance(pagamento, bool) or not isinstance(pagamento, int)
                or not 1 <= pagamento <= len(falas)):
            problemas.append(f"{prefixo} {onde}: cena_pagamento invalida "
                             f"{pagamento!r}")
            continue
        if pagamento <= cena_ancora:
            problemas.append(f"{prefixo} {onde}: pagamento na cena "
                             f"{pagamento} nao e posterior a abertura na "
                             f"cena {cena_ancora}")
        if ancora_pag and _ancora_curta(ancora_pag):
            problemas.append(f"{prefixo} {onde}: ancora_pagamento com "
                             f"menos de {MIN_ANCHOR_WORDS} palavras: "
                             f"{ancora_pag!r}")
        elif not ancora_pag or not _em(ancora_pag, falas[pagamento - 1]):
            problemas.append(f"{prefixo} {onde}: ancora_pagamento nao esta "
                             f"literalmente na cena {pagamento}: "
                             f"{ancora_pag!r}")
    if promessas and not pagou_abertura:
        problemas.append(f"{prefixo} promessas: nenhuma promessa aberta na "
                         "cena 1 e paga depois")

    # --- fechos R1/R5 e excecoes de formato (pergunta x ordem) ---
    variantes = (formato or {}).get("variantes") or {}
    fecho = variantes.get("fecho")
    ultima = falas[-1].strip()
    if fecho == "pergunta" and not ultima.endswith("?"):
        problemas.append(f"{prefixo} fecho=pergunta: a ultima fala termina "
                         "em pergunta")
    if fecho == "ordem" or template_video == "atlas":
        # E0/atlas: ordem declarada na cena 1, repetida na PENULTIMA e a
        # consequencia na ultima — nao exigir a frase uma terceira vez.
        ordens = re.findall(r"\b[A-Z]{2,}(?: [A-Z]+)+\b", falas[0])
        penultima = falas[-2] if len(falas) >= 2 else ""
        if not ordens:
            problemas.append(f"{prefixo} fecho=ordem: a ordem em caixa alta "
                             "precisa ser declarada na cena 1")
        elif not any(_norm_espacos(o) in _norm_espacos(penultima)
                     for o in ordens):
            problemas.append(f"{prefixo} fecho=ordem: a ordem declarada na "
                             "cena 1 precisa ser repetida na penultima "
                             "cena, deixando a consequencia para a ultima")
    formato_template = (formato or {}).get("template")
    if formato_template in ("top5", "duelo") and not ultima.endswith("?"):
        problemas.append(f"{prefixo} {formato_template}: o fecho e a "
                         "pergunta final")
    if formato_template == "pesadelo" and ultima.endswith("?"):
        problemas.append(f"{prefixo} pesadelo: o fecho e frase curta, sem "
                         "pergunta")

    if historico:
        for irmao in historico:
            if _eh_copia_estrutural(roteiro, irmao):
                titulo = str(irmao.get("titulo") or irmao.get("id") or "?")
                problemas.append(
                    f"{prefixo} estrutura copia um roteiro irmao aprovado "
                    f"({titulo!r}): mesma sequencia de acoes/mecanismo com "
                    "nomes trocados; mude o mecanismo, nao os nomes")
                break
    return problemas


def vistos_textos(textos_gancho: dict[str, str]) -> set[str]:
    return {_norm_espacos(t) for t in textos_gancho.values() if t}


# --- assinatura estrutural (copia com nomes trocados) ---

def _stem(token: str) -> str:
    if len(token) > 5 and token.endswith("ing"):
        token = token[:-3]
    elif len(token) > 4 and token.endswith("ed"):
        token = token[:-2]
    elif len(token) > 4 and token.endswith("es"):
        token = token[:-2]
    elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    return token


def _nomes_proprios(textos: list[str]) -> set[str]:
    """Tokens capitalizados: nomes que a copia troca.

    Vale no meio da frase, no INICIO da cena (primeiro token do texto) e
    na primeira palavra depois de `.`/`?`/`!` (antes o regex de palavras
    perdia o 1o token e nunca via a pontuacao).
    """
    nomes: set[str] = set()
    for texto in textos:
        for achado in re.finditer(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'-]*|[.!?]",
                                  str(texto or "")):
            token = achado.group(0)
            if token in (".", "?", "!"):
                continue
            if token[:1].isupper() and not token.isupper():
                nomes.add(_norm(token))
    return nomes


def _tokens_estrutura(texto: str, nomes: set[str]) -> frozenset[str]:
    return frozenset(
        _stem(t) for t in _norm(texto).split()
        if len(t) >= 3 and t not in _PARADAS and t not in nomes)


def _textos_plano(roteiro: dict) -> list[str] | None:
    """Textos (acao+mudanca+consequencia) por cena, ou None sem plano completo."""
    falas = _falas(roteiro)
    plano = roteiro.get("plano_causal") if isinstance(roteiro, dict) else None
    registros = plano.get("cenas") if isinstance(plano, dict) else None
    if not isinstance(registros, list) or len(registros) != len(falas) \
            or not falas:
        return None
    textos: list[str] = []
    for registro in registros:
        if not isinstance(registro, dict):
            return None
        textos.append(" ".join(_texto(_campo(registro, a))
                               for a in (("acao", "action"),
                                         ("mudanca", "change"),
                                         ("consequencia", "consequence"))))
    return textos


def _todos_os_textos(roteiro: dict) -> list[str]:
    textos = list(_falas(roteiro))
    plano_textos = _textos_plano(roteiro)
    if plano_textos:
        textos += plano_textos
    return textos


def _assinatura_de_textos(textos: list[str], nomes: set[str]) \
        -> tuple[frozenset[str], ...]:
    return tuple(_tokens_estrutura(t, nomes) for t in textos)


def _assinatura_falas(roteiro: dict, nomes: set[str]) \
        -> tuple[frozenset[str], ...]:
    return _assinatura_de_textos(_falas(roteiro), nomes)


def _assinatura_plano(roteiro: dict, nomes: set[str]) \
        -> tuple[frozenset[str], ...] | None:
    textos = _textos_plano(roteiro)
    return _assinatura_de_textos(textos, nomes) if textos else None


def assinatura_estrutural(roteiro: dict) -> tuple[frozenset[str], ...]:
    """Sequencia por cena sem nomes (plano E1 quando ha, senao falas).

    Mantida para compatibilidade; a comparacao de copia usa falas x falas
    E plano x plano (ver `_eh_copia_estrutural`).
    """
    falas = _falas(roteiro)
    textos = _textos_plano(roteiro) or falas
    nomes = _nomes_proprios(_todos_os_textos(roteiro))
    return _assinatura_de_textos(textos, nomes)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 0.0
    uniao = a | b
    return len(a & b) / len(uniao) if uniao else 0.0


def _media_copia(atual, outro) -> bool:
    if atual is None or outro is None:
        return False
    alinhadas = min(len(atual), len(outro))
    if alinhadas < 3 or abs(len(atual) - len(outro)) > 2:
        return False
    media = sum(_jaccard(atual[i], outro[i]) for i in range(alinhadas)) \
        / alinhadas
    return media >= LIMIAR_COPIA


def _eh_copia_estrutural(roteiro: dict, irmao: dict) -> bool:
    """Copia com nomes trocados, comparando like-with-like.

    Falas x falas SEMPRE (pega o irmao pre-E1, que so tem falas);
    plano x plano quando ambos tem plano. Comparar plano de um com falas
    do outro deixava a copia pre-E1 passar. O limiar alto (0,6 por cena)
    evita falso positivo pelas frases obrigatorias do formato.
    """
    if not isinstance(roteiro, dict) or not isinstance(irmao, dict):
        return False
    nomes = _nomes_proprios(_todos_os_textos(roteiro)
                            + _todos_os_textos(irmao))
    if _media_copia(_assinatura_falas(roteiro, nomes),
                    _assinatura_falas(irmao, nomes)):
        return True
    return _media_copia(_assinatura_plano(roteiro, nomes),
                        _assinatura_plano(irmao, nomes))


def _slug_ep(pasta: str) -> str:
    nome = os.path.basename(os.path.normpath(pasta))
    nome = nome[1:] if nome.startswith(".") else nome
    return nome.split(".staging-", 1)[0]


def carregar_historico(out_dir: str, pasta_propria: str, *,
                       dias: int = DIAS_HISTORICO,
                       agora: float | None = None) -> list[dict]:
    """Roteiros irmaos aprovados recentes em `out_dir`, sem o proprio episodio.

    O proprio episodio e excluido pela pasta e pelo slug: a pasta promovida
    (`out/<slug>`) e o staging da regeneracao (`.<slug>.staging-...`) sao o
    mesmo episodio, nao um irmao.
    """
    propria = os.path.realpath(pasta_propria)
    slug_proprio = _slug_ep(pasta_propria)
    corte = (time.time() if agora is None else agora) - dias * 86400
    historico: list[dict] = []
    try:
        nomes = sorted(os.listdir(out_dir))
    except OSError:
        return []
    for nome in nomes:
        pasta = os.path.join(out_dir, nome)
        caminho = os.path.join(pasta, "roteiro.json")
        # Historico aprovado so de diretorio/arquivo reais: symlink (de
        # pasta ou do roteiro.json) nunca entra, mesmo apontando p/ aprovado.
        if os.path.islink(pasta) or os.path.islink(caminho):
            continue
        if os.path.realpath(pasta) == propria or _slug_ep(pasta) == slug_proprio:
            continue
        try:
            if os.path.getmtime(caminho) < corte:
                continue
            with open(caminho, encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            continue
        jev = dados.get("jev") if isinstance(dados, dict) else None
        if isinstance(dados, dict) and isinstance(jev, dict) \
                and jev.get("aprovado") is True:
            historico.append(dados)
    return historico
