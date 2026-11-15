"""Juizes da fabrica de roteiro: medem o episodio, sem LLM e sem rede.

O roteiro e o PASSO 1 da fabrica: ele e escrito e aprovado por estes juizes
deterministicos ANTES de qualquer render. Cada juiz devolve

    {"ok": bool, "notas": [{"nome", "ok", "detalhe"}], "problemas": [str]}

`notas` diz o que foi medido (o valor, nao opiniao); `problemas` sao frases
curtas que o escritor local (`fabrica._corrigir`) tenta corrigir na reescrita.

Checagens do episodio (`julgar_episodio`):
- gancho 3s: `abertura.checar_abertura` com `exigir_gancho_tela=True`;
- reviravolta: campo string com >=3 palavras, >=2 tokens distintivos na ULTIMA
  cena e nenhum na primeira;
- open loop: `gancho_proximo` >=4 palavras coberto pela ultima frase da ultima
  fala; com anterior (e os campos do seriado) roda `seriado.checar_coesao`;
- metricas virais: 6-8 cenas, 106-157 palavras faladas (faixa que o contrato
  `en_folclore` aceita em 61-95 s a 1,66-1,73 palavras/s), `loop_fim_inicio`
  na 1a e na ultima frase (com ` / `, cada lado na sua ponta, em qualquer
  ordem), frases-robô proibidas;
- anti-slop (OIT-75): clichê de IA (`validacao.FRASES_PROIBIDAS_SLOP`) no
  título, no gancho, no título do post ou em qualquer fala reprova o episódio;
- rehook de meio e loop invisível (OIT-75): quando o roteiro declara `rehook`
  (e sempre em `avaliar_estrutura`), a cena 3 ou 4 precisa derrubar a primeira
  suposição, e a última fala não pode assinar embaixo nem soltar o replay;
- sensacao humana: desvio padrao do tamanho das frases >= 1,5 palavra;
- narrativa: >= 4 frases (slideshow sem narracao reprova).

O arco (`julgar_arco`) compara o lote com o plano `docs/canal-en/S01.json`
(criatura, estrutura, local por episodio; janelas de repeticao sobre a sequencia
inteira; nada de temporada resolvida no meio; fecho do E30). `julgar_ligacao`
mede se o episodio seguinte retoma o gancho do anterior.

Nada aqui abre socket, chama modelo ou olha o relogio.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import unicodedata

from .abertura import checar_abertura
from .contrato import CONTRATO_V24, EN_FOLCLORE
from .seriado import (
    _primeira_fala,
    _tokens_distintivos,
    _ultima_fala,
    _ultima_frase,
    checar_coesao,
)
from .validacao import (
    FRASES_PROIBIDAS_SLOP,
    achar_frases_slop,
    validar_loop_invisivel,
    validar_rehook_meio,
)

# Uma fonte so: cenas e tamanho do episodio vem do contrato do perfil EN.
# O limite local de 106-157 (contrato v2.3, 75 s) reprovava todo roteiro
# aprovado de 237-259 palavras antes de qualquer TTS.
MIN_CENAS, MAX_CENAS = EN_FOLCLORE.cenas
PALAVRAS_MIN, PALAVRAS_MAX = EN_FOLCLORE.palavras
MIN_FRASES = 4
DESVIO_MINIMO = 1.5
MIN_PALAVRAS_REVIRAOLTA = 3
MIN_TOKENS_REVIRAOLTA = 2
MIN_PALAVRAS_GANCHO = 4
FRACAO_COBERTURA = 0.6
MIN_TOKENS_COBERTURA = 2

# Frases de robo: o texto tem de ser prosa contada, nao chamada de video.
# Palavras de funcao: sozinhas nao formam loop fim->inicio. O loop tem de ser
# objeto/ameaca concreto (substantivo) que aparece na 1a e na ultima frase.
PALAVRAS_DE_FUNCAO_LOOP = frozenset({
    "still", "never", "always", "already", "again", "just", "only", "then",
    "there", "here", "very", "even", "also", "back", "keeps", "keep",
    "stays", "stay",
})

FRASES_ROBO = (
    "in this video",
    "let me tell you",
    "as an ai",
    "welcome back",
    "don't forget to",
    "smash the like",
    "true story",
    "this really happened",
)
# Temporada nao se resolve no meio: o E30 e o unico com fecho.
FECHO_ANTECIPADO = (
    "season is over",
    "the curse ended",
    "it was all a dream",
)

_PALAVRA = re.compile(r"[a-z0-9']+")


class RecusaRede(RuntimeError):
    """O revisor de rede nao roda: a fabrica de roteiro em rede nao esta liberada."""


# --- juizes de lote: desfecho e esqueleto ------------------------------------
#
# A regra do YouTube (channel monetization policies, "inauthentic content") cita
# como violacao "characters put in the same situation over and over again with
# the same outcome" e "templated storylines". Estes dois juizes medem isso no
# lote, sem LLM:
#
# - `desfecho_repetido`: no maximo 2 episodios do lote podem ter reviravolta da
#   familia "identidade roubada" (era meu / my own / my handwriting / ...). O
#   E30 pode usar a voz do narrador porque o plano exige isso no finale; nenhum
#   outro episodio pode usar `my voice`/`own voice`.
# - `esqueleto_repetido`: a mesma frase (4+ palavras) depois de removidos
#   criatura, local curto e objeto/chave do episodio nao pode aparecer em 3+
#   episodios. Pega o molde "The {chave} waited.".

FAMILIA_DESFECHO = re.compile(
    r"was mine|my own|my handwriting|my heel|my coat|my badge|my hands|spelled my",
    re.IGNORECASE)
VOZ_DO_NARRADOR = re.compile(r"\b(my voice|own voice)\b", re.IGNORECASE)
MAX_DESFECHO_IDENTIDADE = 2
ID_FINALE = "s01e30"
MIN_PALAVRAS_ESQUELETO = 4
REPETICOES_ESQUELETO = 3


def _id(roteiro: dict) -> str:
    return str((roteiro or {}).get("id") or (roteiro or {}).get("episodio") or "?")


def _ultima_cena(roteiro: dict) -> str:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return ""
    for cena in reversed(cenas):
        if isinstance(cena, dict) and str(cena.get("fala") or "").strip():
            return str(cena["fala"]).strip()
    return ""


def desfecho_repetido(lote: list[dict]) -> dict:
    """Reviravolta de identidade roubada em no maximo 2 episodios; voz so no E30."""
    episodios = [r for r in (lote or []) if isinstance(r, dict)]
    familia: list[str] = []
    for roteiro in episodios:
        texto = " ".join([str(roteiro.get("reviravolta") or ""), _ultima_cena(roteiro)])
        if FAMILIA_DESFECHO.search(texto):
            familia.append(_id(roteiro))
    voz: list[str] = []
    for roteiro in episodios:
        if _id(roteiro) == ID_FINALE:
            continue
        texto = " ".join([str(roteiro.get("reviravolta") or ""),
                          _narracao(roteiro)])
        if VOZ_DO_NARRADOR.search(texto):
            voz.append(_id(roteiro))
    problemas: list[str] = []
    if len(familia) > MAX_DESFECHO_IDENTIDADE:
        problemas.append(
            f"desfecho_repetido: {len(familia)} episodios com reviravolta de "
            f"identidade roubada ({', '.join(familia)}; maximo "
            f"{MAX_DESFECHO_IDENTIDADE})")
    if voz:
        problemas.append(
            "desfecho_repetido: voz do narrador fora do E30 "
            f"({', '.join(voz)}); o fecho e do finale, nao um twist reciclado")
    detalhe = (f"{len(familia)} episodio(s) na familia de identidade, "
               f"voz do narrador so no {ID_FINALE}"
               if not problemas else "; ".join(problemas))
    return {"ok": not problemas,
            "notas": [{"nome": "desfecho_repetido", "ok": not problemas,
                       "detalhe": detalhe}],
            "problemas": problemas}


def _palavras_do_episodio(roteiro: dict) -> set[str]:
    """Tokens a remover antes de comparar frases: criatura, local curto, objeto/chave."""
    remover: set[str] = set()
    criatura = _normalizar(str(roteiro.get("criatura") or ""))
    remover.update(w for w in re.split(r"[^a-z0-9]+", criatura) if w)
    local = _local_curto(roteiro.get("local"))
    remover.update(w for w in re.split(r"[^a-z0-9]+", local) if w)
    for campo in ("objeto", "chave"):
        for palavra in re.split(r"[^a-z0-9]+", _normalizar(str(roteiro.get(campo) or ""))):
            if palavra:
                remover.add(palavra)
    return remover


def esqueleto_repetido(lote: list[dict]) -> dict:
    """Mesma frase normalizada (4+ palavras) em 3+ episodios do lote reprova."""
    episodios = [r for r in (lote or []) if isinstance(r, dict)]
    ocorrencias: dict[tuple[str, ...], set[str]] = {}
    for roteiro in episodios:
        remover = _palavras_do_episodio(roteiro)
        for frase in _sentencas(_narracao(roteiro)):
            normalizada = tuple(p for p in _palavras(frase) if p not in remover)
            if len(normalizada) < MIN_PALAVRAS_ESQUELETO:
                continue
            ocorrencias.setdefault(normalizada, set()).add(_id(roteiro))
    repetidas = sorted((k, v) for k, v in ocorrencias.items()
                       if len(v) >= REPETICOES_ESQUELETO)
    problemas = [
        f"esqueleto_repetido: a frase {' '.join(frase)!r} aparece em "
        f"{sorted(ids)}"
        for frase, ids in repetidas
    ]
    detalhe = (f"{len(episodios)} episodios, nenhuma frase de molde em "
               f"{REPETICOES_ESQUELETO}+ episodios"
               if not problemas else "; ".join(problemas))
    return {"ok": not problemas,
            "notas": [{"nome": "esqueleto_repetido", "ok": not problemas,
                       "detalhe": detalhe}],
            "problemas": problemas}


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _normalizar(texto: object) -> str:
    return re.sub(r"\s+", " ", _sem_acento(str(texto or "")).casefold()).strip()


def _sentencas(texto: str) -> list[str]:
    """Frases do texto, na ordem: quebra em . ? ! (em dash nao fecha frase)."""
    return [t.strip() for t in re.split(r"[.!?]+", str(texto or "")) if t.strip()]


def _palavras(texto: str) -> list[str]:
    return _PALAVRA.findall(_sem_acento(str(texto or "")).casefold())


def _falas(roteiro: dict) -> list[str]:
    cenas = roteiro.get("cenas") if isinstance(roteiro, dict) else None
    if not isinstance(cenas, list):
        return []
    return [str(c.get("fala") or "").strip() for c in cenas if isinstance(c, dict)]


def _narracao(roteiro: dict) -> str:
    return " ".join(f for f in _falas(roteiro) if f)


def _numeros(roteiro: dict) -> int | None:
    """Numero do episodio: campo `episodio` ou id `s01e17`."""
    valor = roteiro.get("episodio") if isinstance(roteiro, dict) else None
    if isinstance(valor, int):
        return valor
    m = re.search(r"s(\d{1,2})\s*e(\d{1,3})", str((roteiro or {}).get("id") or ""), re.I)
    return int(m.group(2)) if m else None


def _anotar(notas: list[dict], nome: str, ok: bool, detalhe: str,
            problemas: list[str] | None = None, falhas: list[str] | None = None) -> None:
    """Uma nota por checagem; `falhas` viram problemas com o nome da checagem."""
    notas.append({"nome": nome, "ok": bool(ok), "detalhe": detalhe})
    if problemas is not None and falhas:
        problemas.extend(falhas)


def _proibidos_en(narracao: str) -> list[str]:
    """Mesmos PROIBIDOS EN do pipeline (`llm.PROIBIDOS_EN`), medidos no texto falado.

    O roteiro dos gates nao passa pelo LLM, entao o portao editorial do repo
    (metalinguagem, alegacao de fato real, menor de idade, gore, ano explicito)
    precisa ser aplicado aqui tambem.
    """
    from .llm import PROIBIDOS_EN

    falhas = []
    for regra, (_onde, padrao) in PROIBIDOS_EN.items():
        achado = re.search(padrao, narracao, re.IGNORECASE)
        if achado:
            falhas.append(f"proibido EN ({regra}): {achado.group(0)!r}")
    return falhas


def _tokens_do_loop(loop: str) -> set[str]:
    """Tokens distintivos do loop, sem palavras de funcao (still/never/keeps/...)."""
    return {t for t in _tokens_distintivos(str(loop or ""))
            if t not in PALAVRAS_DE_FUNCAO_LOOP}


def _lados_do_loop(loop: str) -> tuple[set[str], set[str]]:
    """Os dois lados de `a / b`; sem separador, o mesmo conjunto duas vezes.

    Um lado sem token de conteudo (so palavra de funcao) nao separa nada:
    volta a exigir o conjunto inteiro nas duas pontas.
    """
    texto = str(loop or "")
    if " / " in texto:
        esquerda, direita = texto.split(" / ", 1)
        ini, fim = _tokens_do_loop(esquerda), _tokens_do_loop(direita)
        if ini and fim:
            return ini, fim
    tokens = _tokens_do_loop(texto)
    return tokens, tokens


def _encaixe_do_loop(loop: str, no_inicio: set[str],
                     no_fim: set[str]) -> tuple[set[str], set[str]]:
    """Lados que cada ponta tem de cobrir, na ordem que fecha melhor.

    `a / b` nao diz qual lado abre a historia: o escritor tanto escreve
    `abertura / fechamento` quanto `fechamento / abertura`. A uniao nao
    cabe na 1a frase de 10 palavras, e a reescrita empurra a abertura
    para o fim. Entao tenta as duas ordens e fica com a que deixa menos
    tokens faltando; empate mantem a ordem escrita. Sem ` / `, o mesmo
    conjunto vale nas duas pontas.
    """
    a, b = _lados_do_loop(loop)
    if a is b or a == b:
        return a, b
    return min(((a, b), (b, a)),
               key=lambda par: len(par[0] - no_inicio) + len(par[1] - no_fim))


def julgar_episodio(roteiro: dict, anterior: str = "",
                    ficha: dict | None = None, ct=None) -> dict:
    """Mede um episodio contra as checagens obrigatorias da fabrica.

    `anterior` e o texto falado do episodio passado (a cauda manda): com ele e
    com os campos `abre_do_anterior`/`fio_que_avanca` presentes, roda tambem
    `seriado.checar_coesao`. Sem anterior, exige so o gancho proprio.
    `ficha` (entrada do plano) e opcional: quando vem, confere criatura,
    estrutura e local declarados.
    `ct` e o contrato do juiz. O padrao e o historico v2.4, o tamanho da
    temporada ja escrita. O capitulo diario nao passa por este juiz; ele usa
    `contrato.EN_FOLCLORE`. O corpus v2.3 passa `CONTRATO_DO_CORPUS`.
    """
    ct = ct or CONTRATO_V24
    dados = roteiro if isinstance(roteiro, dict) else {}
    cenas = [c for c in (dados.get("cenas") or []) if isinstance(c, dict)]
    falas = _falas(dados)
    narracao = _narracao(dados)
    notas: list[dict] = []
    problemas: list[str] = []

    # 1) gancho dos 3 s (mesma regra do pipeline, com o texto de tela exigido)
    achados = checar_abertura(dados, exigir_gancho_tela=True)
    _anotar(notas, "gancho_3s", not achados,
            "ok: 1a frase das 2 primeiras cenas <=10 palavras, sem cenario, "
            "gancho_tela <=6 palavras" if not achados else "; ".join(achados),
            problemas, achados)

    # 2) reviravolta no fim, nunca no comeco
    valor = dados.get("reviravolta")
    reviravolta = valor.strip() if isinstance(valor, str) else ""
    primeira_cena = falas[0] if falas else ""
    ultima_cena = falas[-1] if falas else ""
    tokens_rev = _tokens_distintivos(reviravolta)
    na_ultima = tokens_rev & _tokens_distintivos(ultima_cena)
    na_primeira = tokens_rev & _tokens_distintivos(primeira_cena)
    falhas: list[str] = []
    if not reviravolta:
        falhas.append("reviravolta ausente ou vazia")
    else:
        if len(reviravolta.split()) < MIN_PALAVRAS_REVIRAOLTA:
            falhas.append(
                f"reviravolta com {len(reviravolta.split())} palavras "
                f"(minimo {MIN_PALAVRAS_REVIRAOLTA})")
        if len(na_ultima) < MIN_TOKENS_REVIRAOLTA:
            falhas.append(
                f"reviravolta sem {MIN_TOKENS_REVIRAOLTA} tokens distintivos na "
                f"ultima cena ({len(na_ultima)})")
        if na_primeira:
            falhas.append(
                "reviravolta entrega cedo: tokens na primeira cena "
                f"({', '.join(sorted(na_primeira))})")
    _anotar(notas, "reviravolta", not falhas,
            "ok" if not falhas else "; ".join(falhas), problemas, falhas)

    # 3) open loop: gancho proprio + (se houver) coesao com o anterior
    gancho = dados.get("gancho_proximo")
    gancho = gancho.strip() if isinstance(gancho, str) else ""
    tokens_gancho = _tokens_distintivos(gancho)
    ultima_fala = _ultima_fala(dados)
    ultima_frase = _ultima_frase(ultima_fala)
    cobertura = tokens_gancho & _tokens_distintivos(ultima_frase)
    exigidos = (max(MIN_TOKENS_COBERTURA,
                    math.ceil(FRACAO_COBERTURA * len(tokens_gancho)))
                if tokens_gancho else MIN_TOKENS_COBERTURA)
    falhas = []
    if not gancho:
        falhas.append("gancho_proximo ausente ou vazio")
    else:
        if len(gancho.split()) < MIN_PALAVRAS_GANCHO:
            falhas.append(
                f"gancho_proximo com {len(gancho.split())} palavras "
                f"(minimo {MIN_PALAVRAS_GANCHO})")
        if not tokens_gancho:
            falhas.append("gancho_proximo sem tokens distintivos: nao da para medir o loop")
        elif len(cobertura) < exigidos:
            falhas.append(
                "ultima frase nao fecha com gancho_proximo "
                f"({len(cobertura)} de {len(tokens_gancho)} tokens, minimo {exigidos})")
    detalhe = "ok" if not falhas else "; ".join(falhas)
    if anterior and isinstance(dados.get("abre_do_anterior"), str) and \
            isinstance(dados.get("fio_que_avanca"), str):
        coesao = checar_coesao(dados, anterior)
        if coesao:
            falhas.extend(f"coesao: {p}" for p in coesao)
        detalhe = ("ok: abre no gancho do anterior" if not coesao else
                   f"gancho proprio ok; coesao: {'; '.join(coesao)}")
    elif not anterior:
        detalhe = f"{detalhe} (sem anterior: so o gancho proprio)"
    _anotar(notas, "open_loop", not falhas, detalhe, problemas, falhas)

    # 4) metricas virais mensuraveis (nada de % de retencao inventada)
    palavras = len(narracao.split())
    primeira_frase = _sentencas(falas[0])[0] if falas and _sentencas(falas[0]) else ""
    ultima_frase = _sentencas(falas[-1])[-1] if falas and _sentencas(falas[-1]) else ""
    tokens_inicio = _tokens_distintivos(primeira_frase)
    tokens_fim = _tokens_distintivos(ultima_frase)
    exigidos_inicio, exigidos_fim = _encaixe_do_loop(
        str(dados.get("loop_fim_inicio") or ""), tokens_inicio, tokens_fim)
    tokens_loop = exigidos_inicio | exigidos_fim
    no_inicio = exigidos_inicio & tokens_inicio
    no_fim = exigidos_fim & tokens_fim
    robo = [f for f in FRASES_ROBO if f in _normalizar(narracao)]
    falhas = []
    cenas_lo, cenas_hi = ct.cenas
    palavras_lo, palavras_hi = ct.palavras
    if not cenas_lo <= len(cenas) <= cenas_hi:
        falhas.append(f"cenas: {len(cenas)} (esperado {cenas_lo} a {cenas_hi})")
    if not palavras_lo <= palavras <= palavras_hi:
        falhas.append(
            f"palavras faladas: {palavras} (esperado {palavras_lo} a {palavras_hi})")
    if not tokens_loop:
        falhas.append(
            "loop_fim_inicio só com palavra de função: precisa de um substantivo "
            "concreto (objeto/ameaca) na 1a e na ultima frase")
    elif no_inicio != exigidos_inicio or no_fim != exigidos_fim:
        faltando_inicio = sorted(exigidos_inicio - no_inicio)
        faltando_fim = sorted(exigidos_fim - no_fim)
        falhas.append(
            "loop_fim_inicio nao fecha o replay "
            f"(falta na 1a frase: {faltando_inicio or 'nada'}; "
            f"falta na ultima frase: {faltando_fim or 'nada'})")
    if robo:
        falhas.append(f"frase de robo proibida: {', '.join(robo)}")
    detalhe = (f"{len(cenas)} cenas, {palavras} palavras, loop "
               f"{'ok' if tokens_loop and no_inicio == exigidos_inicio and no_fim == exigidos_fim else 'falhou'}")
    _anotar(notas, "metricas_virais", not falhas,
            detalhe if not falhas else f"{detalhe}; {'; '.join(falhas)}",
            problemas, falhas)

    # 5) sensacao humana: frases de tamanhos diferentes
    sentencas = _sentencas(narracao)
    tamanhos = [len(s.split()) for s in sentencas]
    desvio = statistics.pstdev(tamanhos) if len(tamanhos) > 1 else 0.0
    falhas = []
    if not sentencas:
        falhas.append("episodio sem frase falada")
    elif desvio < DESVIO_MINIMO:
        falhas.append(
            f"frase_uniforme: desvio {desvio:.2f} palavras por frase "
            f"(minimo {DESVIO_MINIMO}); o roteiro soa metronomo")
    _anotar(notas, "sensacao_humana", not falhas,
            f"desvio {desvio:.2f} em {len(tamanhos)} frases", problemas, falhas)

    # 6) slideshow sem narrativa
    falhas = []
    if len(sentencas) < MIN_FRASES:
        falhas.append(
            f"narrativa: {len(sentencas)} frases (minimo {MIN_FRASES}); "
            "sem narracao o video vira slideshow")
    _anotar(notas, "narrativa", not falhas,
            f"{len(sentencas)} frases", problemas, falhas)

    # 6b) os mesmos PROIBIDOS EN do pipeline (o roteiro dos gates nao passa pelo LLM)
    falhas = _proibidos_en(narracao)
    _anotar(notas, "proibidos_en", not falhas,
            "ok: sem metalinguagem, fato real, menor ou ano explicito"
            if not falhas else "; ".join(falhas), problemas, falhas)

    # 6c) anti-slop (OIT-75): cliche de IA medido, nunca julgado por opiniao
    slop = achar_frases_slop(dados)
    falhas = [f"cliche de IA proibido: {frase!r}" for frase in slop]
    _anotar(notas, "anti_slop", not falhas,
            f"ok: nenhuma das {len(FRASES_PROIBIDAS_SLOP)} frases de "
            "FRASES_PROIBIDAS_SLOP no titulo, no gancho ou nas falas"
            if not falhas else "; ".join(falhas),
            problemas, falhas)

    # 6d) loop invisivel: a ultima fala fecha o replay e nao assina embaixo
    ok_loop, detalhe_loop = validar_loop_invisivel(dados)
    _anotar(notas, "loop_invisivel", ok_loop, detalhe_loop, problemas,
            [] if ok_loop else [detalhe_loop])

    # 6e) rehook de meio: exigido de quem declara o campo (a fabrica autorada
    # sempre declara). Roteiro legado sem o campo nao e reprovado por ausencia;
    # `avaliar_estrutura` e o portao que exige sempre.
    if "rehook" in dados:
        ok_rehook, detalhe_rehook = validar_rehook_meio(dados)
        _anotar(notas, "rehook_meio", ok_rehook, detalhe_rehook, problemas,
                [] if ok_rehook else [detalhe_rehook])

    # 7) ficha do plano (opcional, quando vem)
    if ficha:
        falhas = []
        for campo in ("criatura", "estrutura"):
            esperado = str(ficha.get(campo) or "").strip()
            obtido = str(dados.get(campo) or "").strip()
            if esperado and _normalizar(esperado) != _normalizar(obtido):
                falhas.append(f"{campo}: {obtido or 'ausente'} (plano: {esperado})")
        local_plano = _local_curto(ficha.get("local"))
        if local_plano and local_plano not in _normalizar(dados.get("local")):
            falhas.append(
                f"local: {dados.get('local') or 'ausente'} (plano: {local_plano})")
        _anotar(notas, "ficha_do_plano", not falhas,
                "ok" if not falhas else "; ".join(falhas), problemas, falhas)

    return {"ok": not problemas, "notas": notas, "problemas": problemas}


def avaliar_estrutura(roteiro: dict, perfil=None) -> dict:
    """Portão de estrutura completo (OIT-75): juiz do episódio + os campos novos.

    `julgar_episodio` já mede gancho, reviravolta, open loop, métricas, prosa e
    anti-slop. Aqui o rehook de meio e o loop invisível são exigidos SEMPRE (não
    só de quem declara o campo), inclusive de roteiro legado sem `rehook`:
    nesse caso a cena 3 ou 4 precisa carregar um marcador de virada.

    `perfil` é só rótulo (o nome do contrato ativo), para o relatório dizer sob
    qual perfil o roteiro foi medido; nenhuma regra muda com ele.
    """
    rel = julgar_episodio(roteiro if isinstance(roteiro, dict) else {},
                          ct=perfil if perfil is not None else None)
    notas = rel["notas"]
    problemas = rel["problemas"]
    nomes = {n["nome"] for n in notas}
    for nome, validar in (("rehook_meio", validar_rehook_meio),
                          ("loop_invisivel", validar_loop_invisivel)):
        if nome in nomes:
            continue
        ok, detalhe = validar(roteiro if isinstance(roteiro, dict) else {})
        _anotar(notas, nome, ok, detalhe, problemas,
                [] if ok else [detalhe])
    rel["ok"] = not problemas
    if perfil is not None:
        rel["perfil"] = getattr(perfil, "nome", str(perfil))
    return rel


def julgar_ligacao(anterior: dict | None, seguinte: dict) -> dict:
    """O episodio n+1 retoma o open loop de n na primeira fala (nao o resolve).

    Tokens distintivos de `gancho_proximo` de n precisam aparecer em
    `abre_do_anterior` de n+1 e na primeira fala de n+1, cada cobertura com
    >= max(2, ceil(0.6 * |tokens|)).
    """
    notas: list[dict] = []
    problemas: list[str] = []
    if not isinstance(anterior, dict):
        _anotar(notas, "ligacao", True, "primeiro do lote: sem anterior no lote")
        return {"ok": True, "notas": notas, "problemas": problemas}
    gancho = anterior.get("gancho_proximo")
    tokens = _tokens_distintivos(gancho if isinstance(gancho, str) else "")
    abre = seguinte.get("abre_do_anterior")
    abre = abre.strip() if isinstance(abre, str) else ""
    primeira = _primeira_fala(seguinte)
    if not tokens:
        problemas.append("anterior sem gancho_proximo com tokens distintivos")
        _anotar(notas, "ligacao", False, problemas[-1], problemas, [])
        return {"ok": False, "notas": notas, "problemas": problemas}
    exigidos = max(MIN_TOKENS_COBERTURA, math.ceil(FRACAO_COBERTURA * len(tokens)))
    no_abre = tokens & _tokens_distintivos(abre)
    na_fala = tokens & _tokens_distintivos(primeira)
    falhas = []
    if len(no_abre) < exigidos:
        falhas.append(
            f"abre_do_anterior ignora o gancho anterior ({len(no_abre)} de "
            f'{len(tokens)} tokens, minimo {exigidos}); gancho="{gancho}"')
    if len(na_fala) < exigidos:
        falhas.append(
            f"primeira fala nao retoma o gancho anterior ({len(na_fala)} de "
            f'{len(tokens)} tokens, minimo {exigidos}); gancho="{gancho}"')
    _anotar(notas, "ligacao", not falhas,
            "ok: retoma o gancho do anterior" if not falhas else "; ".join(falhas),
            problemas, falhas)
    return {"ok": not problemas, "notas": notas, "problemas": problemas}


def _local_curto(valor) -> str:
    """Parte do local antes da primeira virgula (cidade/regiao curta), normalizada."""
    return _normalizar(str(valor or "").split(",")[0])


def carregar_plano(caminho=None) -> dict:
    """Plano da temporada (S01.json): `temporada.caminho_plano()` manda no padrao."""
    from . import temporada
    destino = caminho or temporada.caminho_plano()
    with open(destino, encoding="utf-8") as f:
        dado = json.load(f)
    if not isinstance(dado, dict) or not isinstance(dado.get("episodios"), list):
        raise ValueError(f"plano da temporada ilegivel: {destino}")
    return dado


def _indice_plano(plano: dict) -> dict[int, dict]:
    return {int(e["n"]): e for e in plano.get("episodios") or []
            if isinstance(e, dict) and isinstance(e.get("n"), int)}


def _fecho_do_e30(fala: str) -> list[str]:
    """Tokens de fecho do plano na ultima fala: a propria voz + luz no capim."""
    texto = _normalizar(fala)
    palavras = set(_palavras(texto))
    falhas = []
    if "my voice" not in texto and "own voice" not in texto:
        falhas.append("E30 sem a propria voz do narrador na ultima fala")
    if not (("light" in palavras and "grass" in palavras) or "pampa" in texto):
        falhas.append("E30 sem luz no capim (light+grass ou pampa) na ultima fala")
    return falhas


def julgar_arco(lote: list[dict], plano: dict | None = None) -> dict:
    """Coerencia do arco contra o plano da temporada (S01.json), sem LLM.

    Por episodio do lote: criatura, estrutura e local da ficha daquele `n`.
    Janelas de repeticao sobre a sequencia INTEIRA do plano (E1-E30), usando o
    lote onde ele existe e o plano no resto: criatura nos ultimos 2, estrutura
    nos ultimos 3, local curto nos ultimos 5. Nada de temporada resolvida no
    lote, e o E30 (se estiver no lote) fecha com a propria voz + luz no capim.
    """
    plano = plano or carregar_plano()
    indice = _indice_plano(plano)
    episodios = [r for r in (lote or []) if isinstance(r, dict)]
    gerados: dict[int, dict] = {}
    for roteiro in episodios:
        n = _numeros(roteiro)
        if n is not None:
            gerados[n] = roteiro
    notas: list[dict] = []
    problemas: list[str] = []

    falhas = []
    for n, roteiro in sorted(gerados.items()):
        ficha = indice.get(n)
        if ficha is None:
            falhas.append(f"E{n}: fora do plano da temporada")
            continue
        if _normalizar(roteiro.get("criatura")) != _normalizar(ficha.get("criatura")):
            falhas.append(
                f"E{n}: criatura {roteiro.get('criatura') or 'ausente'} "
                f"(plano: {ficha.get('criatura')})")
        if _normalizar(roteiro.get("estrutura")) != _normalizar(ficha.get("estrutura")):
            falhas.append(
                f"E{n}: estrutura {roteiro.get('estrutura') or 'ausente'} "
                f"(plano: {ficha.get('estrutura')})")
        local_plano = _local_curto(ficha.get("local"))
        if local_plano and local_plano not in _normalizar(roteiro.get("local")):
            falhas.append(
                f"E{n}: local {roteiro.get('local') or 'ausente'} "
                f"(plano: {ficha.get('local')})")
    _anotar(notas, "ficha_por_episodio", not falhas,
            f"{len(gerados)} episodios do lote conferidos contra o plano"
            if not falhas else "; ".join(falhas), problemas, falhas)

    # sequencia inteira do plano, com o lote por cima
    def valor(n: int, campo: str) -> str:
        if n in gerados:
            if campo == "local":
                return _local_curto(gerados[n].get("local"))
            return _normalizar(gerados[n].get(campo))
        ficha = indice.get(n) or {}
        if campo == "local":
            return _local_curto(ficha.get("local"))
        return _normalizar(ficha.get(campo))

    regras = (("criatura", 2), ("estrutura", 3), ("local", 5))
    falhas = []
    for campo, janela in regras:
        for n in sorted(indice):
            atual = valor(n, campo)
            if not atual:
                continue
            anteriores = [valor(m, campo) for m in range(n - janela, n) if m in indice]
            if atual in anteriores:
                # so reprova quando o lote participa: o plano e a referencia
                if n in gerados or any(m in gerados for m in range(n - janela, n)):
                    falhas.append(
                        f"E{n} repete {campo} '{atual}' nos ultimos {janela}")
    _anotar(notas, "janelas_de_repeticao", not falhas,
            "criatura/2, estrutura/3, local/5 sobre E1-E30"
            if not falhas else "; ".join(falhas), problemas, falhas)

    falhas = []
    for n, roteiro in sorted(gerados.items()):
        texto = _normalizar(_narracao(roteiro))
        for frase in FECHO_ANTECIPADO:
            if frase in texto:
                falhas.append(f"E{n} declara a temporada resolvida: {frase!r}")
    _anotar(notas, "temporada_em_aberto", not falhas,
            "nenhum episodio do lote resolve a temporada"
            if not falhas else "; ".join(falhas), problemas, falhas)

    if 30 in gerados:
        falhas = _fecho_do_e30(_ultima_fala(gerados[30]))
        _anotar(notas, "fecho_e30", not falhas,
                "voz do narrador + luz no capim na ultima fala"
                if not falhas else "; ".join(falhas), problemas, falhas)
    else:
        _anotar(notas, "fecho_e30", True, "E30 fora do lote; fecho nao exigido")

    return {"ok": not problemas, "notas": notas, "problemas": problemas}


class RevisorLocal:
    """Revisor deterministico do arco: so reempacota `julgar_arco`, sem rede."""

    nome = "local"

    def revisar(self, lote: list[dict], plano: dict | None = None) -> dict:
        arco = julgar_arco(lote, plano)
        if arco["ok"]:
            resumo = (f"arco ok para {len(lote)} episodios: criatura, estrutura e "
                      "local do plano, sem temporada resolvida no meio")
        else:
            resumo = "arco reprovado: " + "; ".join(arco["problemas"])
        return {"ok": arco["ok"], "resumo": resumo, "revisor": self.nome,
                "notas": arco["notas"], "problemas": arco["problemas"]}


class RevisorLLM:
    """Revisor de rede (nao liberado). Em dry-run levanta SEM abrir socket."""

    nome = "llm"

    def __init__(self, dry_run: bool = True) -> None:
        self.dry_run = dry_run

    def revisar(self, lote: list[dict], plano: dict | None = None) -> dict:
        if self.dry_run:
            raise RecusaRede(
                "revisor LLM nao roda em dry-run: a fabrica de roteiro em rede "
                "nao esta liberada")
        raise RecusaRede(
            "revisor LLM nao liberado: use RevisorLocal e diga 'revisor: local'")
