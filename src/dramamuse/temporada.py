"""Temporada no segundo cerebro: a unica fonte do proximo episodio EN.

A pasta (padrao no clone da VPS) diz o que esta feito, em andamento ou proximo.
Sem ela, ou sem um unico arquivo `proximo` cujo anterior nao seja lacuna, o app
nao inventa episodio e nao gera. O `contexto` da geracao le a biblia da temporada
(`README.md` da pasta), a ficha do episodio no plano (`docs/canal-en/S01.json`,
`sNNeNN.md`), o resumo compacto de tudo que ja saiu ou esta agendado, as
regras de gancho (`abertura.REGRAS_GANCHO` + pedido do campo `gancho_tela`,
bloco "HOOK RULES"), as regras do seriado (`seriado.REGRAS_SERIADO` + os tres
campos de continuidade: `abre_do_anterior`, `fio_que_avanca`, `gancho_proximo`),
a paleta visual fixa da temporada (bloco "SEASON VISUAL PALETTE", antes do
canon) e o canone da temporada (`canon.md`, personagens, arcos e gancho final). A
fila `temas.txt` nao escolhe episodio.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .abertura import REGRAS_GANCHO
from .congelados import ULTIMO, eh_congelado
from .seriado import REGRAS_SERIADO

CAMINHO_PADRAO = (
    "/root/hermes-work/segundo-cerebro/projetos/canais/arquivo-sombrio/s01"
)

# Plano da temporada no repo do app, resolvido a partir do pacote;
# DRAMAMUSE_PLANO_TEMPORADA aponta outro arquivo (testes, fixtures).
PLANO_PADRAO = Path(__file__).resolve().parents[2] / "docs" / "canal-en" / "S01.json"
# Teto do resumo de um episodio no bloco AIRED SO FAR e do trecho de roteiro nele.
TETO_RESUMO_EPISODIO = 1500
TETO_SCRIPT_RESUMO = 1100

# Paleta visual fixa da temporada (OIT-80): a mesma nos 30 episodios. O
# `README.md`/`canon.md` da pasta pode declarar outra na linha `Paleta fixa:` /
# `Visual palette:`; sem a linha, esta e a verdade.
PALETA_TEMPORADA_PADRAO = (
    "sodium-vapor amber (#D9822B), damp asphalt slate (#1A2228), "
    "cassette-LED crimson (#B8292F), 35mm grain, heavy chiaroscuro"
)
_PALETA_LINHA = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?\*{0,2}(?:paleta[ \t]+fixa|visual[ \t]+palette)"
    r"\*{0,2}[ \t]*:[ \t]*\*{0,2}[ \t]*(.+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

FEITO = "feito"
EM_ANDAMENTO = "em_andamento"
PROXIMO = "proximo"
NAO_PRODUZIDO = "nao_produzido"
NO_AR = "no_ar"
AGENDADO = "agendado"

_ARQ = re.compile(r"^s(\d+)e(\d+)\.md$", re.IGNORECASE)
_STATUS = re.compile(r"^Status:[ \t]*(.*)$", re.MULTILINE)


class Recusa(RuntimeError):
    """A temporada nao autoriza gerar. Nao e falha de rede nem de roteiro."""


def pasta_temporada() -> str:
    return os.environ.get("DRAMAMUSE_TEMPORADA", CAMINHO_PADRAO)


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


_DECLARACOES = {
    "proximo": PROXIMO,
    "feito": FEITO,
    "concluido": FEITO,
    "em andamento": EM_ANDAMENTO,
    "na fila": EM_ANDAMENTO,
    "avaliacao": EM_ANDAMENTO,
    "em avaliacao": EM_ANDAMENTO,
    "aguardando aprovacao": EM_ANDAMENTO,
    "publicado": EM_ANDAMENTO,
    "nao-produzido": NAO_PRODUZIDO,
    "nao produzido": NAO_PRODUZIDO,
}
_ANOTACOES = {
    "rascunho", "sem roteiro", "sem artefato", "nao publicado",
    "nao esta no ar", "nao gerar de novo",
    "roteiro en+espelho pt **aprovado**",
}
_NO_AR_AFIRMATIVO = re.compile(
    r"^(?:no ar|(?:ja )?esta no ar|ja no ar|continua no ar|segue no ar)"
    r"(?:\s*(?:[.,;]|$)| desde\b)"
)


# Agendado no Buffer (pode ir do Jarvis dado, post criado): terminal como no ar,
# com detalhes livres depois do delimitador ou de para/no/na/em/desde.
_AGENDADO_AFIRMATIVO = re.compile(
    r"^(?:agendado|ja agendado|esta agendado|ja esta agendado)"
    r"(?:\s*(?:[.,;]|$)| (?:para|no|na|em|desde)\b)"
)


def _episodio_agendado(s: str) -> bool:
    return _AGENDADO_AFIRMATIVO.match(s) is not None


def _episodio_no_ar(s: str) -> bool:
    """Declaracao terminal no inicio; nao procura afirmacao dentro de negacao."""
    return _NO_AR_AFIRMATIVO.match(s) is not None


def classificar_status(status: str) -> str:
    """Estados afirmativos completos, separados por ponto, virgula ou ponto-e-virgula.

    O primeiro token declara o estado; os demais sao estados ou anotacoes
    conhecidas. Texto fora da gramatica recusa, nao e interpretado como prosa.
    Espera e nao-produzido vetam proximo. No ar afirmativo e terminal, com
    detalhes livres de publicacao depois do delimitador (ou de `desde`).
    Agendado afirmativo no inicio tambem e terminal (ja tem post no Buffer):
    nao gera, nao publica de novo e conta como anterior feito.
    """
    s = "".join(
        c for c in unicodedata.normalize("NFD", status)
        if not unicodedata.combining(c)
    ).lower().strip()
    if _episodio_no_ar(s):
        return NO_AR
    if _episodio_agendado(s):
        return AGENDADO
    tokens = [t.strip() for t in re.split(r"[.,;]", s) if t.strip()]
    classes: set[str] = set()
    if tokens and tokens[0] in _DECLARACOES:
        for token in tokens:
            if _episodio_no_ar(token):
                classes.add(NO_AR)
            elif token in _DECLARACOES:
                classes.add(_DECLARACOES[token])
            elif (classes == {NAO_PRODUZIDO}
                  and token == "aguardando julgamento e aprovacao de marcos"):
                continue
            elif token not in _ANOTACOES and not re.fullmatch(r"rev\d+", token):
                break
        else:
            if PROXIMO in classes and "nao gerar de novo" in tokens:
                raise Recusa(f"status ilegivel ({status!r}): proximo com nao gerar de novo")
            if NO_AR in classes:
                return NO_AR
            if FEITO in classes and classes.intersection({PROXIMO, NAO_PRODUZIDO}):
                raise Recusa(f"status ilegivel ({status!r}): declaracoes conflitantes")
            for classe in (EM_ANDAMENTO, NAO_PRODUZIDO, FEITO, PROXIMO):
                if classe in classes:
                    return classe
    raise Recusa(
        f"status ilegivel ({status!r}): sem classe clara o app nao inventa episodio"
    )


@dataclass(frozen=True)
class Episodio:
    temporada: int
    numero: int
    id: str
    status_linha: str
    classe: str
    texto: str
    caminho: str


def ler_temporada(pasta: str | None = None) -> list[Episodio]:
    pasta = pasta or pasta_temporada()
    if not os.path.isdir(pasta):
        raise Recusa(
            f"pasta da temporada ausente ({pasta}). "
            "Sem o segundo cerebro o app nao inventa episodio."
        )
    achados: list[Episodio] = []
    for nome in sorted(os.listdir(pasta)):
        m = _ARQ.match(nome)
        if not m:
            continue
        caminho = os.path.join(pasta, nome)
        texto = open(caminho, encoding="utf-8").read()
        linhas_status = _STATUS.findall(texto)
        if len(linhas_status) != 1:
            raise Recusa(
                f"{nome} precisa de uma unica linha Status: "
                "o app nao inventa o estado do episodio"
            )
        status = linhas_status[0].strip()
        temp, num = int(m.group(1)), int(m.group(2))
        achados.append(Episodio(
            temporada=temp, numero=num, id=f"s{temp:02d}e{num:02d}",
            status_linha=status, classe=classificar_status(status),
            texto=texto, caminho=caminho,
        ))
    if not achados:
        raise Recusa(
            f"nenhum sNNeNN.md em {pasta}: o app nao inventa episodio"
        )
    nums = [e.numero for e in achados]
    if len(nums) != len(set(nums)):
        raise Recusa(f"numero de episodio repetido em {pasta}")
    return sorted(achados, key=lambda e: e.numero)


def escolher(episodios: list[Episodio]) -> Episodio:
    """Unico geravel: status proximo e anterior feito ou em andamento.

    Anterior nao-produzido e lacuna: nao gera e nao pula para um numero maior.
    Se dois arquivos disserem proximo, recusa antes de filtrar anteriores.
    Em andamento (avaliacao, na fila) nunca e gerado de novo. `no ar` e `agendado`
    tambem nao: ja foram publicados/agendados. Como anterior, contam como feito.
    """
    proximos = [e for e in episodios if e.classe == PROXIMO]
    if len(proximos) > 1:
        raise Recusa("mais de um arquivo com status proximo; nao escolho entre eles")
    por = {e.numero: e for e in episodios}
    candidatos: list[Episodio] = []
    bloqueados: list[str] = []
    for e in episodios:
        if e.classe != PROXIMO:
            continue
        prev = por.get(e.numero - 1)
        if prev is None or prev.classe == NAO_PRODUZIDO:
            quem = "nao existe" if prev is None else f"{prev.id} esta nao-produzido"
            bloqueados.append(f"{e.id} (anterior {quem})")
            continue
        if prev.classe not in (FEITO, EM_ANDAMENTO, NO_AR, AGENDADO):
            bloqueados.append(
                f"{e.id} (anterior {prev.id} esta {prev.classe}, ainda nao feito)"
            )
            continue
        candidatos.append(e)
    if not candidatos:
        detalhe = "; ".join(bloqueados) or "nenhum arquivo com status proximo"
        raise Recusa(
            "nenhum episodio geravel. So gero status proximo cujo anterior nao e "
            f"lacuna nao-produzido. Recuso pular: {detalhe}"
        )
    return candidatos[0]


def pode_gerar(episodio: Episodio) -> None:
    """Ultimo portao antes de qualquer geracao. Nunca o S01E11 e nunca lacuna."""
    if episodio.classe == NO_AR:
        raise Recusa(
            f"{episodio.id} ja esta no ar; nao gero e nao publico"
        )
    if episodio.classe == AGENDADO:
        raise Recusa(
            f"{episodio.id} ja esta agendado no Buffer; nao gero e nao publico de novo"
        )
    if episodio.id == "s01e11" or episodio.classe == EM_ANDAMENTO:
        raise Recusa(
            f"{episodio.id} esta em andamento; nao gero de novo e nao publico outra copia"
        )
    # E12-E15 ja caem nos portoes de classe na temporada real; E16 pode aparecer
    # como `proximo` e precisa do conjunto congelado explicito.
    if episodio.numero == ULTIMO and eh_congelado(episodio):
        raise Recusa(
            f"{episodio.id} esta congelado (E11-E16 no ar); nao gero de novo e "
            "nao publico outra copia"
        )
    if episodio.classe == NAO_PRODUZIDO:
        raise Recusa(f"{episodio.id} e nao-produzido; nao gero lacuna")
    if episodio.classe != PROXIMO:
        raise Recusa(f"{episodio.id} nao e proximo ({episodio.classe})")


def _anterior(episodios: list[Episodio], episodio: Episodio) -> Episodio:
    for e in episodios:
        if e.numero == episodio.numero - 1:
            return e
    raise Recusa(f"{episodio.id} sem episodio anterior")


def marcar_status(texto: str, status: str, nome: str = "episodio") -> str:
    """Troca a unica linha `Status:` do arquivo; todo o resto fica byte-identico.

    O `status` e declaracao, nao prosa: precisa passar em `classificar_status` e
    nao pode conter newline (senao o arquivo ganharia uma segunda declaracao).
    """
    if not status.strip() or "\n" in status or "\r" in status:
        raise Recusa(f"{nome}: status invalido para gravar ({status!r})")
    classificar_status(status)  # levanta se o texto nao declara estado
    linhas = texto.splitlines()
    indices = [i for i, linha in enumerate(linhas) if _STATUS.match(linha)]
    if len(indices) != 1:
        raise Recusa(
            f"{nome}: precisa de uma unica linha Status: para marcar {status!r} "
            "(o app nao escolhe qual vale)"
        )
    linhas[indices[0]] = f"Status: {status.strip()}"
    novo = "\n".join(linhas)
    return novo + "\n" if texto.endswith("\n") else novo


def marcar_proximo(texto: str, nome: str = "episodio") -> str:
    """Marca `Status: proximo` (o unico estado que o job gera sozinho)."""
    return marcar_status(texto, PROXIMO, nome)


def caminho_plano() -> Path:
    """Arquivo do plano da temporada; o env DRAMAMUSE_PLANO_TEMPORADA manda."""
    return Path(os.environ.get("DRAMAMUSE_PLANO_TEMPORADA") or PLANO_PADRAO)


def _titulo_do_arquivo(texto: str) -> str | None:
    """Titulo do episodio no H1 do proprio arquivo (`# S01E13 — Titulo / PT`)."""
    for linha in texto.splitlines():
        m = re.match(r"^#\s+(.+?)\s*$", linha)
        if not m:
            continue
        titulo = m.group(1)
        sem_id = re.match(r"^s\d+e\d+\s*[—–-]\s*(.+)$", titulo, re.IGNORECASE)
        if sem_id:
            titulo = sem_id.group(1)
        elif re.fullmatch(r"s\d+e\d+", titulo, re.IGNORECASE):
            return None
        return titulo.split(" / ")[0].strip() or None
    return None


def _ficha_no_texto(texto: str) -> dict[str, str]:
    """Criatura e local do episodio, so quando o proprio arquivo declara: `creature`/
    `location` do JSON em `## Estado estruturado EN` ou as linhas `Criatura: ...` /
    `Local: ...` (no inicio da linha ou depois de fim de frase, para nao pegar prosa
    como "nem qual criatura: ..."). Sem declaracao o campo fica ausente (o resumo
    nao inventa)."""
    import json

    ficha: dict[str, str] = {}
    for _, titulo, corpo in _secoes(texto):
        if not titulo.startswith("estado estruturado en"):
            continue
        bloco = _primeira_cerca(corpo, "json")
        if bloco:
            try:
                dado = json.loads(bloco)
            except ValueError:
                dado = None
            if isinstance(dado, dict):
                for campo, rotulo in (("creature", "criatura"), ("location", "local")):
                    valor = dado.get(campo)
                    if isinstance(valor, str) and valor.strip():
                        ficha[rotulo] = _junta(valor)
        break
    padroes = (
        ("criatura",
         r"(?:^|(?<=\. ))(?:[-*]\s*)?criatura(?:\s+no\s+arquivo)?\s*:\s*([^.\n]{2,80})"),
        ("local",
         r"(?:^|(?<=\. ))(?:[-*]\s*)?local\s*:\s*([^.\n]{2,140})"),
    )
    for campo, padrao in padroes:
        if campo in ficha:
            continue
        m = re.search(padrao, texto, re.IGNORECASE | re.MULTILINE)
        if m:
            ficha[campo] = _junta(m.group(1))
    return ficha


def _trecho_aprovado(aprovado: RoteiroAprovado, teto: int = TETO_SCRIPT_RESUMO) -> str:
    texto = _junta(" ".join(aprovado.falas))
    if len(texto) <= teto:
        return texto
    corte = 300
    return f"{texto[: teto - corte]} [...] {texto[-corte:]}"


def _resumo_episodio(episodio: Episodio, teto: int = TETO_RESUMO_EPISODIO) -> str:
    """Resumo do episodio para o AIRED SO FAR: id, classe, titulo, criatura/local
    declarados e o roteiro aprovado (inicio e fim), com teto de tamanho."""
    linha = f"- {episodio.id} ({episodio.classe})"
    titulo = _titulo_do_arquivo(episodio.texto)
    if titulo:
        linha += f": {titulo}"
    ficha = _ficha_no_texto(episodio.texto)
    if ficha.get("criatura"):
        linha += f" — creature: {ficha['criatura']}"
    if ficha.get("local"):
        linha += f"; place: {ficha['local']}"
    try:
        aprovado = roteiro_aprovado(episodio.texto, episodio.id)
    except Recusa as exc:
        linha += f"\n  approved script unavailable: {exc}"
    else:
        if aprovado is not None:
            linha += ("\n  approved script (hook and ending): "
                      + _trecho_aprovado(aprovado))
    if len(linha) > teto:
        linha = linha[: teto - 1] + "…"
    return linha


def extrair_paleta(biblia: str, canon: str = "") -> str:
    """Paleta declarada na biblia ou no canon; sem linha, a paleta padrao.

    A linha e `Paleta fixa: ...` (PT) ou `Visual palette: ...` (EN), com ou sem
    marcador de lista e negrito. A biblia manda (e o documento que o gerador le
    primeiro); o canon e o fallback. Devolve sempre texto nao vazio.
    """
    for texto in (biblia, canon):
        m = _PALETA_LINHA.search(str(texto or ""))
        if not m:
            continue
        valor = m.group(1).strip().strip("`").strip().rstrip("*").strip()
        if valor:
            return valor
    return PALETA_TEMPORADA_PADRAO


def _biblia(episodio: Episodio) -> str:
    caminho = os.path.join(os.path.dirname(episodio.caminho), "README.md")
    try:
        texto = open(caminho, encoding="utf-8").read().strip()
    except OSError:
        return f"SEASON BIBLE: unavailable ({caminho} not readable).\n"
    return f"SEASON BIBLE ({caminho}):\n{texto}\n"


def _canon(episodio: Episodio) -> str:
    """Canone da temporada (`canon.md`): personagens, arcos, estado e gancho final.

    Le ao lado do arquivo do episodio, como a biblia. Sem o arquivo, o bloco diz
    `unavailable` e o roteiro nao inventa continuidade.
    """
    caminho = os.path.join(os.path.dirname(episodio.caminho), "canon.md")
    try:
        texto = open(caminho, encoding="utf-8").read().strip()
    except OSError:
        return f"CHARACTERS AND ARCS (canon.md): unavailable ({caminho} not readable).\n"
    return f"CHARACTERS AND ARCS (canon.md):\n{texto}\n"


def _paleta(episodio: Episodio) -> str:
    """Bloco SEASON VISUAL PALETTE: linha declarada na pasta, ou a padrao."""
    pasta = os.path.dirname(episodio.caminho)

    def _ler(nome: str) -> str:
        try:
            return open(os.path.join(pasta, nome), encoding="utf-8").read()
        except OSError:
            return ""

    paleta = extrair_paleta(_ler("README.md"), _ler("canon.md"))
    return ("SEASON VISUAL PALETTE (fixed for the whole season; use these exact "
            f"colours in every image prompt):\n{paleta}\n")


def _plano_do_episodio(episodio: Episodio) -> str:
    import json

    caminho = caminho_plano()
    try:
        dado = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"EPISODE PLAN: unavailable ({caminho}: {type(exc).__name__})\n"
    itens = dado.get("episodios") if isinstance(dado, dict) else None
    alvo = None
    if isinstance(itens, list):
        alvo = next((i for i in itens
                     if isinstance(i, dict)
                     and (i.get("n") == episodio.numero
                          or str(i.get("id", "")).lower() == episodio.id)), None)
    if alvo is None:
        return f"EPISODE PLAN: unavailable ({caminho}: no entry for {episodio.id})\n"
    return (f"EPISODE PLAN ({caminho}, episode {episodio.numero}; plan, not proof "
            "it was produced):\n"
            + json.dumps(alvo, ensure_ascii=False, indent=2) + "\n")


def _no_ar_ate_agora(episodios: list[Episodio]) -> str:
    """Tudo que saiu ou esta agendado, compacto; em andamento so como nao repetir."""
    blocos = []
    for e in episodios:
        if e.classe in (NO_AR, AGENDADO, FEITO):
            blocos.append(_resumo_episodio(e))
        elif e.classe == EM_ANDAMENTO:
            blocos.append(f"- {e.id} ({e.classe}): do not repeat; "
                          "do not publish another copy.")
    if not blocos:
        return "AIRED SO FAR: none.\n"
    return ("AIRED SO FAR (already aired or scheduled; do not repeat, do not "
            "republish, and keep each ending intact):\n"
            + "\n".join(blocos) + "\n")


def contexto(episodios: list[Episodio], episodio: Episodio) -> str:
    anterior = _anterior(episodios, episodio)
    mapa = ", ".join(f"{e.id}={e.classe}" for e in episodios)
    return (
        f"Write only {episodio.id}. Status: proximo. "
        "Do not write a second episode in this run.\n"
        f"Status map: {mapa}\n"
        f"HOOK RULES (first 5 seconds):\n{REGRAS_GANCHO}\n"
        "Return the top-level JSON field "
        '"gancho_tela": "<on-screen hook text, max 6 words, uppercase>".\n'
        f"SERIAL RULES (next chapter of the series):\n{REGRAS_SERIADO}\n"
        "Return the top-level JSON fields "
        '"abre_do_anterior": "<callback after the opening sentence continuing the previous '
        "chapter's last spoken hook>\", "
        '"fio_que_avanca": "<the one open thread advanced in this chapter>", '
        '"gancho_proximo": "<the last spoken line: the hook the next chapter '
        'must open>".\n'
        f"{_biblia(episodio)}"
        f"{_plano_do_episodio(episodio)}"
        f"{_no_ar_ate_agora(episodios)}"
        f"{anterior.id} is {anterior.classe}: continuity facts, not a new script. "
        "Do not republish it and do not open its ending.\n"
        "CONTINUITY FACTS (previous episode file):\n"
        f"{anterior.texto.strip()}\n\n"
        "DRAFT OUTLINE (this episode file, not a finished script):\n"
        f"{episodio.texto.strip()}\n"
        f"{_paleta(episodio)}"
        f"{_canon(episodio)}"
    )


_GANCHO_FINAL = re.compile(
    r"^\s*(?:[-*]\s*)?(?:>\s*)?Gancho final([^:\n]*):\s*(.*)$", re.IGNORECASE)
_PALAVRA = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9']+")
_EPISODIO_NO_ROTULO = re.compile(r"[eE]0*(\d+)\b")


def _seis_palavras(texto: str) -> str | None:
    palavras = _PALAVRA.findall(texto)[:6]
    return " ".join(palavras).upper() or None


def gancho_final(texto: str, anterior: int | None = None) -> str | None:
    """Gancho final declarado no texto (`Gancho final...:` + valor ou citacao).

    Usa ate 6 palavras em maiusculas. Com `anterior`, prefere a linha daquele
    episodio (`Gancho final do E15 ...`). Sem linha, devolve None: nao inventa.
    """
    linhas = texto.splitlines()
    achados: list[tuple[str, str]] = []
    for i, linha in enumerate(linhas):
        m = _GANCHO_FINAL.match(linha)
        if not m:
            continue
        valor = m.group(2).strip()
        if not valor:
            for seguinte in linhas[i + 1:]:
                seguinte = seguinte.strip()
                if not seguinte:
                    continue
                if seguinte.startswith(">"):
                    valor = seguinte.lstrip(">").strip()
                break
        if valor:
            achados.append((m.group(1), valor))
    if not achados:
        return None
    if anterior is not None:
        for rotulo, valor in achados:
            m = _EPISODIO_NO_ROTULO.search(rotulo)
            if m and int(m.group(1)) == anterior:
                return _seis_palavras(valor)
    if len(achados) == 1:
        return _seis_palavras(achados[0][1])
    return None


def gancho_do_anterior(prep) -> str | None:
    """Gancho final do episodio anterior: canon.md primeiro, depois o arquivo dele."""
    pasta = os.path.dirname(prep.episodio.caminho)
    for nome in ("canon.md", os.path.basename(prep.anterior.caminho)):
        caminho = os.path.join(pasta, nome)
        try:
            texto = open(caminho, encoding="utf-8").read()
        except OSError:
            continue
        gancho = gancho_final(texto, prep.anterior.numero)
        if gancho:
            return gancho
    return None


def aplicar_continuidade(roteiro: dict, prep, *, gancho: bool = True) -> dict:
    """Marca a fonte do roteiro e, se faltar, poe o gancho final do anterior.

    Campos de topo, so quando ainda nao existem: nao sobrescreve o que o roteiro
    aprovado ou o LLM ja definiu. Sem linha `Gancho final`, nada e inventado.
    """
    roteiro.setdefault("fonte_continuidade", "temporada")
    if gancho and "gancho_tela" not in roteiro:
        valor = gancho_do_anterior(prep)
        if valor:
            roteiro["gancho_tela"] = valor
    return roteiro


def gravar_continuidade(pasta: str, contexto: str) -> str:
    """Grava `continuidade.txt` com o texto de contexto que foi para o pedido."""
    destino = os.path.join(pasta, "continuidade.txt")
    with open(destino, "w", encoding="utf-8") as f:
        f.write(contexto)
    return destino


def gravar_recibo(pasta: str, recibo: dict) -> str:
    """Grava `temporada.json` na pasta do episodio (dono unico)."""
    destino = os.path.join(pasta, "temporada.json")
    with open(destino, "w", encoding="utf-8") as f:
        json.dump(recibo, f, ensure_ascii=False, indent=2)
    return destino


@dataclass(frozen=True)
class RoteiroAprovado:
    """Narracao EN que o Jarvis aprovou no arquivo do episodio. O job usa como esta."""
    falas: tuple[str, ...]
    narracao: str
    titulo_post: str | None
    fontes: tuple[str, ...]
    # Opcionais, so na `### Cena 1` do roteiro aprovado (fora da tabela EN | PT):
    #   Texto na tela: `NEVER TAKE ...`      -> evento "Gancho" no topo desde 0 s
    #   Imagem do frame 0: `cinematic ...`   -> prompt da 1a imagem da cena 1 (frame 0)
    # Sem as linhas: None e o comportamento antigo (episodios velhos nao mudam).
    texto_tela: str | None = None
    imagem_frame0: str | None = None

    @property
    def palavras(self) -> int:
        return len(self.narracao.split())


_PROPOSTA = ("enxuta", "proposta", "aguardando", "rascunho")


def _secoes(texto: str) -> list[tuple[int, str, str]]:
    """(nivel, titulo sem acento, corpo) de cada cabecalho markdown fora de cerca."""
    secoes: list[tuple[int, str, list[str]]] = []
    cerca = False
    for linha in texto.splitlines():
        if linha.lstrip().startswith("```"):
            cerca = not cerca
        m = None if cerca else re.match(r"^(#{1,6})\s+(.*)$", linha)
        if m:
            secoes.append((len(m.group(1)), _sem_acento(m.group(2)).strip(), []))
        elif secoes:
            secoes[-1][2].append(linha)
    return [(n, t, "\n".join(c)) for n, t, c in secoes]


def _primeira_cerca(corpo: str, lingua: str = "") -> str | None:
    m = re.search(r"^```" + lingua + r"[^\n]*\n(.*?)^```", corpo, re.M | re.S)
    return m.group(1).strip() if m else None


def _linhas_en(corpo: str) -> str:
    """Texto EN da cena: a cerca `en` do formato dos gates ou a coluna da tabela.

    O arquivo do segundo cerebro grava o roteiro aprovado como cerca
    ```` ```en ```` dentro de `## Roteiro dos gates`; o molde antigo usava a
    primeira coluna (EN) da tabela | EN | PT |. As duas formas contam.
    """
    cerca = _primeira_cerca(corpo, "en")
    if cerca:
        return _junta(cerca)
    falas = []
    for linha in corpo.splitlines():
        linha = linha.strip()
        if not linha.startswith("|"):
            continue
        celulas = [c.strip() for c in linha.strip("|").split("|")]
        if not celulas or not celulas[0]:
            continue
        if re.fullmatch(r":?-{3,}:?", celulas[0]) or celulas[0].lower() == "en":
            continue
        falas.append(celulas[0])
    return " ".join(falas)


def _junta(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def _campo_crase(corpo: str, rotulo: str) -> str | None:
    """Valor entre crases da linha `Rotulo: `valor`` (com ou sem marcador de lista)."""
    m = re.search(r"^\s*(?:[-*]\s*)?" + rotulo + r"\s*:\s*`([^`]+)`", corpo, re.M | re.I)
    return _junta(m.group(1)) if m and m.group(1).strip() else None


def roteiro_aprovado(texto: str, nome: str = "episodio") -> RoteiroAprovado | None:
    """Le o roteiro EN aprovado do arquivo do episodio, se houver.

    Fontes: `### Cena N` dentro de `## Roteiro EN ...` (tabela `| EN | PT |` ou cerca
    ```` ```en ````), o mesmo dentro de `## Roteiro dos gates` (a forma que a fabrica
    e os juizes cegos gravam no segundo cerebro), o bloco de `Narracao EN continua`
    e o `narration` do JSON em `## Estado estruturado EN`.
    Secao com enxuta/proposta/aguardando/rascunho no titulo nao conta: proposta nao
    e roteiro aprovado. Sem nenhuma fonte devolve None (o LLM escreve, como antes).
    Fontes que nao batem, ou narracao sem cenas, e Recusa: o app nao escolhe.
    Na `### Cena 1`, fora da tabela, as linhas opcionais `Texto na tela: `...`` e
    `Imagem do frame 0: `...`` viram `texto_tela` e `imagem_frame0`.
    """
    import json

    secoes = _secoes(texto)
    pai = ""
    cenas: list[tuple[int, str]] = []
    continua = None
    json_narr = None
    texto_tela = imagem_frame0 = None
    for nivel, titulo, corpo in secoes:
        if nivel <= 2:
            pai = titulo
        proposta = any(p in titulo for p in _PROPOSTA) or (
            nivel > 2 and any(p in pai for p in _PROPOSTA))
        if proposta:
            continue
        m = re.match(r"cena\s+(\d+)\b", titulo)
        # `## Roteiro dos gates` e a forma que o segundo cerebro grava depois dos
        # juizes cegos (media >= 8,5) e da fabrica; ela tambem e roteiro aprovado.
        aprovado_por_titulo = pai.startswith("roteiro en") or "roteiro dos gates" in pai
        if nivel > 2 and m and aprovado_por_titulo:
            fala = _junta(_linhas_en(corpo))
            if fala:
                cenas.append((int(m.group(1)), fala))
            if int(m.group(1)) == 1 and texto_tela is None and imagem_frame0 is None:
                texto_tela = _campo_crase(corpo, "Texto na tela")
                imagem_frame0 = _campo_crase(corpo, "Imagem do frame 0")
            continue
        if continua is None and titulo.startswith("narracao en continua"):
            continua = _primeira_cerca(corpo)
            continue
        if json_narr is None and titulo.startswith("estado estruturado en"):
            bloco = _primeira_cerca(corpo, "json")
            if bloco:
                try:
                    dado = json.loads(bloco)
                except json.JSONDecodeError as e:
                    raise Recusa(f"{nome}: JSON do estado EN ilegivel ({e}); nao escolho roteiro") from e
                if isinstance(dado, dict) and str(dado.get("narration") or "").strip():
                    json_narr = str(dado["narration"])
    if not cenas and continua is None and json_narr is None:
        return None
    if not cenas:
        raise Recusa(
            f"{nome}: tem narracao EN aprovada mas nao tem as cenas (### Cena N com a "
            "tabela EN | PT). Nao divido nem reescrevo o roteiro aprovado sozinho.")
    numeros = [n for n, _ in cenas]
    if numeros != list(range(1, len(cenas) + 1)):
        raise Recusa(f"{nome}: cenas do roteiro aprovado fora de ordem ou faltando ({numeros})")
    falas = tuple(f for _, f in cenas)
    narracao = _junta(" ".join(falas))
    fontes = ["cenas"]
    for rotulo, outra in (("narracao continua", continua), ("narration do JSON", json_narr)):
        if outra is None:
            continue
        if _junta(outra) != narracao:
            raise Recusa(
                f"{nome}: {rotulo} nao bate com as cenas do roteiro aprovado. "
                "Nao escolho qual vale: alinhe o arquivo do episodio.")
        fontes.append(rotulo)
    m = re.search(r"T[ií]tulo do post[^`\n]*`([^`]+)`", texto)
    return RoteiroAprovado(falas=falas, narracao=narracao,
                           titulo_post=m.group(1).strip() if m else None,
                           fontes=tuple(fontes), texto_tela=texto_tela,
                           imagem_frame0=imagem_frame0)


def checar_aprovado_cabe(aprovado: RoteiroAprovado, ct, nome: str = "episodio") -> None:
    """Falha cedo (antes de LLM, Jev, TTS e imagem) se o aprovado nao cabe no perfil.

    Sem taxa medida, a duracao nao e estimada. Palavras e cenas fora da regra
    vigente recusam o literal; ninguem reescreve a narracao aprovada.
    """
    erros = []
    lo, hi = ct.cenas
    if not lo <= len(aprovado.falas) <= hi:
        erros.append(f"cenas: {len(aprovado.falas)} (esperado {lo} a {hi})")
    plo, phi = ct.palavras
    if ct.nome != "en_folclore" and not plo <= aprovado.palavras <= phi:
        erros.append(f"palavras: {aprovado.palavras} (esperado {plo} a {phi})")
    chec = ct.checar_duracao_estimada(aprovado.palavras)
    if chec is not None and not chec.ok:
        erros.append(chec.motivo)
    if erros:
        raise Recusa(
            f"{nome}: roteiro aprovado nao cabe no perfil {ct.nome}: {'; '.join(erros)}. "
            "Paro antes de LLM, Jev, TTS e imagem. Nao reescrevo o roteiro aprovado: "
            "precisa de uma versao aprovada que caiba.")


@dataclass(frozen=True)
class Preparo:
    pasta: str
    episodios: tuple[Episodio, ...]
    episodio: Episodio
    anterior: Episodio
    contexto: str
    tema: str
    aprovado: RoteiroAprovado | None = None

    def recibo(self) -> dict:
        return {
            "pasta": self.pasta,
            "id": self.episodio.id,
            "classe": self.episodio.classe,
            "anterior": self.anterior.id,
            "anterior_classe": self.anterior.classe,
            "publicado": False,
            "mapa": [{"id": e.id, "classe": e.classe} for e in self.episodios],
            "roteiro_aprovado": None if self.aprovado is None else {
                "palavras": self.aprovado.palavras,
                "cenas": len(self.aprovado.falas),
                "fontes": list(self.aprovado.fontes),
            },
        }


def preparar_geracao(pasta: str | None = None) -> Preparo:
    pasta = pasta or pasta_temporada()
    episodios = ler_temporada(pasta)
    episodio = escolher(episodios)
    pode_gerar(episodio)
    anterior = _anterior(episodios, episodio)
    tema = f"{episodio.id} season outline"
    aprovado = roteiro_aprovado(episodio.texto, episodio.id)
    if aprovado is not None:
        from .contrato import perfil_ativo
        checar_aprovado_cabe(aprovado, perfil_ativo(), episodio.id)
    return Preparo(
        pasta=pasta, episodios=tuple(episodios), episodio=episodio,
        anterior=anterior, contexto=contexto(episodios, episodio), tema=tema,
        aprovado=aprovado,
    )


def relatorio(pasta: str | None = None) -> dict:
    """Leitura para o check: o que cada arquivo e, e se da para gerar um so."""
    pasta = pasta or pasta_temporada()
    try:
        episodios = ler_temporada(pasta)
    except Recusa as e:
        return {
            "ok": False, "pasta": pasta, "pode_gerar": False, "id": None,
            "classe": None, "publicou": False, "gerou": False, "terminou": False,
            "erro": str(e), "mapa": [],
        }
    mapa = [{"id": e.id, "classe": e.classe} for e in episodios]
    try:
        episodio = escolher(episodios)
        pode_gerar(episodio)
    except Recusa as e:
        return {
            "ok": False, "pasta": pasta, "pode_gerar": False, "id": None,
            "classe": None, "publicou": False, "gerou": False, "terminou": False,
            "erro": str(e), "mapa": mapa,
        }
    return {
        "ok": True, "pasta": pasta, "pode_gerar": True, "id": episodio.id,
        "classe": episodio.classe, "publicou": False, "gerou": False,
        "terminou": False, "erro": None, "mapa": mapa,
        "anterior": _anterior(episodios, episodio).id,
    }


def avaliar_saida(out_dir: str, esperado_id: str) -> dict:
    """Depois da geracao: terminou, foi o proximo certo, e nao publicou."""
    import json
    recibo_path = os.path.join(out_dir, "temporada.json")
    if not os.path.isdir(out_dir) or not os.path.exists(recibo_path):
        return {
            "terminou": False, "id": None, "id_certo": False, "publicou": False,
            "erro": f"geracao nao terminou: sem temporada.json em {out_dir}",
        }
    try:
        with open(recibo_path, encoding="utf-8") as f:
            recibo = json.load(f)
        if not isinstance(recibo, dict):
            raise ValueError("invalid season receipt")
    except (OSError, ValueError):
        return {"terminou": False, "id": None, "id_certo": False, "publicou": False,
                "erro": "temporada.json ilegivel"}
    gerado = recibo.get("id")
    publicou = bool(recibo.get("publicado"))
    certo = gerado == esperado_id
    erro = None
    if not certo:
        erro = f"episodio gerado {gerado} nao e o proximo {esperado_id}"
    elif publicou:
        erro = f"{gerado} foi marcado como publicado; este job nao publica"
    elif not os.path.exists(os.path.join(out_dir, "roteiro.json")):
        erro = f"{gerado} sem roteiro.json: geracao nao terminou"
    if erro is None:
        from . import artifacts
        try:
            with artifacts.slot(out_dir):
                artifacts.verified(out_dir)
            if os.path.exists(os.path.join(out_dir, "publicacao.json")) or os.path.exists(os.path.join(out_dir, "publicacao-tentativa.json")):
                publicou = True
                erro = f"{gerado} tem tentativa ou historico de publicacao; este job nao publica"
        except (OSError, RuntimeError, ValueError) as exc:
            erro = f"{gerado}: artefatos sem verificacao atual: {exc}"
    return {
        "terminou": erro is None, "id": gerado, "id_certo": certo,
        "publicou": publicou, "erro": erro,
    }


def linha_diario(rel: dict) -> str:
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%H:%M BRT")
    except Exception:
        agora = "BRT"
    ep = rel.get("id") or "nenhum"
    erro = rel.get("erro") or "sem erro"
    publicou = "sim" if rel.get("publicou") else "nao"
    return (
        f"- {agora} · [dramamuse] · check S01: leu {rel.get('pasta')}; "
        f"episodio {ep} ({rel.get('classe')}); "
        f"pode_gerar={rel.get('pode_gerar')}; terminou={rel.get('terminou')}; "
        f"publicou={publicou}; erro: {erro}.\n"
    )


def anexar_diario(caminho: str, rel: dict) -> None:
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    with open(caminho, "a", encoding="utf-8") as f:
        f.write(linha_diario(rel))
