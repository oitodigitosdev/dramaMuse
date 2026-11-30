"""Modelo do turno diário: BFS no pytest sobre `dramamuse.turno.decidir` real.

O estado abstrato do episódio é (journal, short.mp4, recibo, verificar_passa).
Cada estado é materializado numa pasta REAL (`out/<ident>/`) e `turno.decidir`
lê o disco de verdade, como o shell faz em produção. A única peça simulada é
`artifacts.verified`, que vira leitura do marcador `recibo.json`: o recibo real
custa `verifier_policy()` + bundle a cada estado, e o caminho com o recibo real
é coberto por `tests/test_wrapper_2030.py` (que roda o shell de verdade).

O passo `turno` aplica a semântica do executor (`scripts/dramamuse-job-en.sh`)
pela tabela `executar`, e todo turno pode vir logo depois de outro (o BFS
enfileira o estado seguinte sem evento no meio: é o que torna alcançável o
`JA_GERADO`, gerado e verificado mas ainda não agendado). Os eventos do
ambiente (`EVENTOS`) cobrem queda, deploy que vence o recibo, Buffer
publicando/retirando/ficando incerto, host que falha depois do `prepare` e o
`auto_agendar` saindo com rc≠0 depois do `--verificar` aprovado.
"""
from __future__ import annotations

import inspect
import itertools
import json
import shutil
import subprocess
import textwrap
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from dramamuse import artifacts, journal_publicacao, publicar, turno
from dramamuse.journal_publicacao import RESUMOS
from test_wrapper_2030 import id_do_dia

ROOT = Path(__file__).resolve().parents[2]
IDENT = "avulso-2026-11-24-noite"
MAX_EVENTOS = 3  # eventos por caminho; medido: 2 já satura o espaço (44 estados)
MAX_ESTADOS = 80
MAX_EXPANSOES = 100
MIN_ESTADOS = 40  # canário: com 1 evento são 38 estados, o BFS antigo via 36

EVENTOS = {
    "queda_na_geracao": "geração grava short.mp4 e morre antes do --verificar",
    "deploy_vence_recibo": "deploy muda a política; verificacao.json deixa de valer",
    "verificar_muda": "--verificar passa/reprova por conteúdo do episódio",
    "agenda_falha": "auto_agendar sai com rc≠0 depois do --verificar aprovado: "
                    "recibo válido e journal ausente",
    "buffer_publica": "Buffer publica: agendado -> no_ar",
    "retirar": "dramamuse --retirar: agendado -> retirado",
    "buffer_incerto": "Buffer responde incerto/queda: -> incerto",
    "host_falha_depois_do_prepare": "auto_agendar prepara e o host falha: journal preparado",
}


# -- estado abstrato e materialização no disco -------------------------------
@dataclass(frozen=True)
class Estado:
    journal: str | None = None
    short_mp4: bool = False
    recibo_valido: bool = False
    verificar_passa: bool = False


def estados_iniciais() -> list[Estado]:
    """Os `journal=None` possíveis (sem `recibo` sem `short.mp4`) + um por `Resumo`.

    `recibo` sem `short.mp4` não existe no fluxo real: o recibo vale pelo sha256 do
    `short.mp4` no inventário (`artifacts._conferir_vinculo`), então um recibo
    válido sempre aponta para um vídeo no disco. Os dois estados ficam de fora.
    `verificar_passa` sem `short.mp4` é a qualidade que a geração vai produzir.
    """
    sem_journal = [Estado(short_mp4=short, recibo_valido=recibo, verificar_passa=passa)
                   for short, recibo, passa in itertools.product((True, False), repeat=3)
                   if short or not recibo]
    return sem_journal + [Estado(journal=resumo) for resumo in sorted(RESUMOS)]


def _post(editorial: str) -> dict:
    return {"id": "p-yt", "canal": "yt1", "dueAt": "2099-01-01T21:00:00-03:00",
            "estado_editorial": editorial}


def _journal_dados(resumo: str) -> dict:
    """`publicacao.json` schema 2 mínimo (mesma forma de `_journal_publicado`)."""
    destinos = {"youtube": "yt1", "instagram": "ig1"} if resumo == "parcial" else {"youtube": "yt1"}
    intencao = {"legacy": False, "draft": False, "schedule": "2099-01-01T21:00:00-03:00",
                "destinations": destinos,
                "templates": {servico: {"text": "post"} for servico in destinos}}

    def estado(servico: str) -> dict:
        match resumo:
            case "preparado":
                return {"tipo": "preparado"}
            case "retirado":
                return {"tipo": "retirado", "post_id": "p-" + servico,
                        "retirado_em": "2099-01-01T20:00:00+00:00", "motivo": "teste"}
            case "incerto":
                return {"tipo": "incerto", "motivo": "teste", "post_id": "p-" + servico}
            case "parcial":
                return {"tipo": "confirmado",
                        "post": _post("agendado" if servico == "youtube" else "no_ar")}
            case _:
                return {"tipo": "confirmado", "post": _post(resumo)}

    return {"schema_version": 2, "revisao": 0, "short_sha256": "0" * 64,
            "operacoes": [{"id": "op-1", "intencao": intencao,
                           "intencao_sha256": artifacts.digest(intencao),
                           "destinos": {servico: {"canal": canal,
                                                  "estado": estado(servico),
                                                  "tentativas": []}
                                        for servico, canal in destinos.items()}}]}


@pytest.fixture(autouse=True)
def recibo_por_marcador(monkeypatch):
    """`artifacts.verified` lê o marcador `recibo.json` (ver docstring do módulo)."""
    def verified(pasta):
        marcador = Path(pasta) / "recibo.json"
        if marcador.exists():
            return marcador, json.loads(marcador.read_text(encoding="utf-8"))
        raise RuntimeError(f"{pasta}: explicit verification required (marcador)")

    monkeypatch.setattr(artifacts, "verified", verified)


def materializar(pasta: Path, estado: Estado) -> None:
    shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True)
    if estado.journal is not None:
        journal = journal_publicacao.Journal(pasta)
        journal.data = _journal_dados(estado.journal)
        journal.save()  # o `resumo` gravado é o que o `_summary` real calcula
    if estado.short_mp4:
        (pasta / "short.mp4").write_bytes(b"video")
    if estado.recibo_valido:
        (pasta / "recibo.json").write_text(json.dumps({"valido": True}), encoding="utf-8")


def decidir(pasta: Path, estado: Estado) -> turno.Decisao:
    materializar(pasta, estado)
    return turno.decidir(pasta)


# -- executor (a tabela que o shell executa) ---------------------------------
@dataclass(frozen=True)
class Efeito:
    gerou: bool = False
    verificou: bool = False
    agendou: bool = False
    rc: int = 0


def executar(decisao: turno.Decisao, estado: Estado) -> tuple[Estado, Efeito]:
    """Semântica de `scripts/dramamuse-job-en.sh` para cada `turno.Acao`."""
    match decisao.acao:
        case turno.Acao.GERAR:
            return _gerar(estado, verificou=True)
        case turno.Acao.REVERIFICAR:
            if estado.verificar_passa:
                return (replace(estado, recibo_valido=True, journal="agendado"),
                        Efeito(verificou=True, agendou=True))
            return _gerar(estado, verificou=True)
        case turno.Acao.AGENDAR:
            return replace(estado, journal="agendado"), Efeito(agendou=True)
        case turno.Acao.NADA:
            return estado, Efeito()
        case turno.Acao.FALHA:
            return estado, Efeito(rc=1)
        case _:
            raise AssertionError(f"ação sem executor: {decisao.acao}")


def _gerar(estado: Estado, *, verificou: bool) -> tuple[Estado, Efeito]:
    """`--modelar` e, quando o shell chega lá, o `--verificar` que vem depois.

    `journal="agendado"` é o caminho de sucesso do `agendar` que o shell roda no
    fim do turno; o `agendar` que falha é o evento `agenda_falha`.
    """
    if estado.verificar_passa:
        return (replace(estado, short_mp4=True, recibo_valido=True, journal="agendado"),
                Efeito(gerou=True, verificou=verificou, agendou=True))
    return (replace(estado, short_mp4=True, recibo_valido=False),
            Efeito(gerou=True, verificou=verificou, rc=1))


# -- eventos do ambiente -----------------------------------------------------
def eventos_disponiveis(estado: Estado) -> list[str]:
    nomes: list[str] = []
    if not estado.short_mp4:
        nomes.append("queda_na_geracao")
    if estado.recibo_valido:
        nomes.append("deploy_vence_recibo")
    nomes.append("verificar_muda")
    if estado.recibo_valido and estado.journal is not None:
        # o agendar do turno que gerou falhou: o journal ficou como estava (ausente)
        nomes.append("agenda_falha")
    if estado.journal == "agendado":
        nomes.extend(("buffer_publica", "retirar", "buffer_incerto"))
    if estado.journal == "no_ar":
        nomes.append("buffer_incerto")
    if estado.journal is None and estado.short_mp4:
        nomes.append("host_falha_depois_do_prepare")
    return nomes


def aplicar_evento(evento: str, estado: Estado) -> Estado:
    match evento:
        case "queda_na_geracao":
            return replace(estado, short_mp4=True, recibo_valido=False)
        case "deploy_vence_recibo":
            return replace(estado, recibo_valido=False)
        case "verificar_muda":
            return replace(estado, verificar_passa=not estado.verificar_passa)
        case "agenda_falha":
            return replace(estado, journal=None)
        case "buffer_publica":
            return replace(estado, journal="no_ar")
        case "retirar":
            return replace(estado, journal="retirado")
        case "buffer_incerto":
            return replace(estado, journal="incerto")
        case "host_falha_depois_do_prepare":
            return replace(estado, journal="preparado")
        case _:
            raise AssertionError(f"evento desconhecido: {evento}")


# -- invariantes -------------------------------------------------------------
class Violacao(AssertionError):
    def __init__(self, invariante: str, detalhe: str, estado: Estado,
                 decisao: turno.Decisao, trilha: tuple[str, ...]):
        self.invariante = invariante
        self.detalhe = detalhe
        trace = "\n".join(f"  {indice}. {passo}"
                          for indice, passo in enumerate(trilha, 1))
        self.contraexemplo = (
            f"{invariante}: {detalhe}\n"
            f"estado: journal={estado.journal!r} short.mp4={estado.short_mp4} "
            f"recibo={estado.recibo_valido} verificar_passa={estado.verificar_passa}\n"
            f"decisao: {decisao.acao.value} ({decisao.motivo})\n"
            f"passos:\n{trace}")
        super().__init__(self.contraexemplo)


def _violar(invariante: str, detalhe: str, estado: Estado, decisao: turno.Decisao,
            trilha: tuple[str, ...]) -> None:
    raise Violacao(invariante, detalhe, estado, decisao, trilha)


def checar_t1(estado: Estado, decisao: turno.Decisao, efeito: Efeito,
              trilha: tuple[str, ...]) -> None:
    """T1 — Não paga duas vezes: `GERAR` só quando não há journal e não há `short.mp4`
    que passa no `--verificar`; geração executada nesses estados é o mesmo erro."""
    if decisao.acao is turno.Acao.GERAR and (estado.journal is not None or estado.short_mp4):
        _violar("T1", "GERAR com journal conhecido ou com short.mp4 no disco; "
                      "o episódio seria gerado de novo", estado, decisao, trilha)
    if efeito.gerou and estado.journal is not None:
        _violar("T1", f"gerou com journal {estado.journal} conhecido; "
                      "o episódio seria gerado de novo", estado, decisao, trilha)
    if efeito.gerou and estado.short_mp4 and estado.verificar_passa:
        _violar("T1", "gerou com short.mp4 que passa no --verificar no disco; "
                      "o episódio seria gerado de novo", estado, decisao, trilha)


def checar_t2(estado: Estado, decisao: turno.Decisao, efeito: Efeito,
              trilha: tuple[str, ...]) -> None:
    """T2 — Não agenda sem prova: `AGENDAR` só com recibo válido, ou journal
    `preparado`, ou logo após `--verificar` aprovado no mesmo turno."""
    provado = (estado.recibo_valido or estado.journal == "preparado"
               or (efeito.verificou and estado.verificar_passa))
    if decisao.acao is turno.Acao.AGENDAR and not provado:
        _violar("T2", "AGENDAR sem recibo válido, sem journal preparado e sem "
                      "--verificar aprovado no mesmo turno", estado, decisao, trilha)
    if efeito.agendou and not provado:
        _violar("T2", "agendou sem recibo válido, sem journal preparado e sem "
                      "--verificar aprovado no mesmo turno", estado, decisao, trilha)


def checar_t3(estado: Estado, decisao: turno.Decisao, efeito: Efeito,
              trilha: tuple[str, ...]) -> None:
    """T3 — Publicação conhecida não vira falha: `agendado`, `no_ar` e `retirado`
    decidem `NADA` (rc 0), sem gerar nem agendar."""
    if estado.journal not in {"agendado", "no_ar", "retirado"}:
        return
    if decisao.acao is not turno.Acao.NADA:
        _violar("T3", f"journal {estado.journal} decidiu {decisao.acao.value} "
                      "em vez de NADA", estado, decisao, trilha)
    if efeito.gerou or efeito.verificou or efeito.agendou or efeito.rc != 0:
        _violar("T3", f"journal {estado.journal} executou gerou={efeito.gerou} "
                      f"verificou={efeito.verificou} agendou={efeito.agendou} "
                      f"rc={efeito.rc}", estado, decisao, trilha)


def checar_t4(estado: Estado, decisao: turno.Decisao, efeito: Efeito,
              trilha: tuple[str, ...]) -> None:
    """T4 — Não trava: de `preparado`, ou de recibo válido sem journal, o próximo
    turno agenda."""
    if estado.journal == "preparado" or (estado.journal is None and estado.recibo_valido):
        if decisao.acao is not turno.Acao.AGENDAR:
            _violar("T4", f"journal {estado.journal!r} com recibo={estado.recibo_valido} "
                          "não é agendado no próximo turno (decidiu "
                          f"{decisao.acao.value})", estado, decisao, trilha)


def checar_t5(estado: Estado, decisao: turno.Decisao, efeito: Efeito,
              trilha: tuple[str, ...]) -> None:
    """T5 — Histórico ambíguo nunca regera: `incerto`, `parcial`, `rascunho` e
    `aceito` decidem `FALHA`, nunca `GERAR`."""
    if estado.journal not in {"incerto", "parcial", "rascunho", "aceito"}:
        return
    if decisao.acao is not turno.Acao.FALHA:
        _violar("T5", f"journal {estado.journal} decidiu {decisao.acao.value} "
                      "em vez de FALHA", estado, decisao, trilha)
    if efeito.gerou:
        _violar("T5", f"journal {estado.journal} pagou geração", estado, decisao, trilha)


CHECAGENS = (checar_t1, checar_t2, checar_t3, checar_t4, checar_t5)


# -- BFS ---------------------------------------------------------------------
@dataclass(frozen=True)
class Relatorio:
    """O que o BFS viu: os testes e as mutações leem daqui."""
    estados: set[Estado]
    alcancados: set[Estado]  # visitados depois de algum turno (não só iniciais)
    visitas: tuple[tuple[Estado, turno.Decisao, Efeito], ...]
    eventos: set[str]
    expansoes: int
    profundidade: int


def explorar(raiz: Path) -> Relatorio:
    pasta = raiz / "out" / IDENT
    vistos: set[Estado] = set()
    fila: deque[tuple[Estado, tuple[str, ...], int]] = deque()
    for estado in estados_iniciais():
        vistos.add(estado)
        fila.append((estado, (), 0))
    processados: set[Estado] = set()
    alcancados: set[Estado] = set()
    eventos_vistos: set[str] = set()
    visitas: list[tuple[Estado, turno.Decisao, Efeito]] = []
    nivel: dict[Estado, int] = {}
    expansoes = 0
    while fila:
        estado, trilha, n_eventos = fila.popleft()
        if estado in processados:
            continue
        processados.add(estado)
        nivel[estado] = n_eventos
        expansoes += 1
        if expansoes > MAX_EXPANSOES:
            raise AssertionError(f"BFS passou de MAX_EXPANSOES={MAX_EXPANSOES}; "
                                 "ajuste os bounds")
        decisao = decidir(pasta, estado)
        depois, efeito = executar(decisao, estado)
        passos = trilha + (f"turno -> {decisao.acao.value} ({decisao.motivo})",)
        visitas.append((estado, decisao, efeito))
        for checar in CHECAGENS:
            checar(estado, decisao, efeito, passos)
        # 0-1 BFS: o turno seguinte sem evento no meio custa 0 evento e vai para a
        # frente; cada evento custa 1. `MAX_EVENTOS` conta só eventos, não passos.
        filhos = [(depois, passos, n_eventos)]
        if n_eventos < MAX_EVENTOS:
            for evento in eventos_disponiveis(depois):
                eventos_vistos.add(evento)
                filhos.append((aplicar_evento(evento, depois), passos + (evento,),
                               n_eventos + 1))
        for filho, passos_filho, nivel_filho in filhos:
            alcancados.add(filho)
            if filho in vistos:
                continue
            vistos.add(filho)
            if len(vistos) > MAX_ESTADOS:
                raise AssertionError(f"BFS passou de MAX_ESTADOS={MAX_ESTADOS}; "
                                     "ajuste os bounds")
            if nivel_filho > n_eventos:
                fila.append((filho, passos_filho, nivel_filho))
            else:
                fila.appendleft((filho, passos_filho, nivel_filho))
    return Relatorio(frozenset(vistos), frozenset(alcancados), tuple(visitas),
                     frozenset(eventos_vistos), expansoes, max(nivel.values()))


def test_modelo_turno_explora_o_bfs_sem_violar_t1_a_t5(tmp_path):
    relatorio = explorar(tmp_path)
    assert len(relatorio.estados) >= MIN_ESTADOS, len(relatorio.estados)
    faltando = set(EVENTOS) - relatorio.eventos
    assert not faltando, f"evento sem sequência explorada: {sorted(faltando)}"
    assert relatorio.profundidade < MAX_EVENTOS, (
        f"o BFS parou no teto de eventos (profundidade {relatorio.profundidade}); "
        "aumente MAX_EVENTOS")
    print(f"\nBFS do turno: {len(relatorio.estados)} estados, {relatorio.expansoes} "
          f"expansões, profundidade {relatorio.profundidade} eventos")


def test_o_bfs_visita_ja_gerado_reverificar_reprovado_e_gerar_aprovado(tmp_path):
    """Canário da revisão do #239: os três casos que o BFS antigo nunca alcançava."""
    relatorio = explorar(tmp_path)
    visitas = relatorio.visitas
    # alcancados: o JA_GERADO tem que vir de um turno + `agenda_falha`, não só da
    # lista inicial (senão o evento não estaria provado).
    assert any(estado.journal is None and decisao.acao is turno.Acao.AGENDAR
               and estado in relatorio.alcancados for estado, decisao, _ in visitas), (
                   "JA_GERADO (AGENDAR com journal None) não foi alcançado")
    assert any(decisao.acao is turno.Acao.REVERIFICAR and efeito.gerou
               and not estado.verificar_passa for estado, decisao, efeito in visitas), (
                   "REVERIFICAR reprovado caindo no gerar não foi visitado")
    assert any(decisao.acao is turno.Acao.GERAR and efeito.gerou and efeito.verificou
               and efeito.agendou for _, decisao, efeito in visitas), (
                   "GERAR aprovado não foi visitado")


def test_resumos_sao_exatamente_os_que_o_summary_produz():
    """`RESUMOS` não tem fantasma (`publicado`) nem valor sem journal plausível."""
    for resumo in RESUMOS:
        dados = _journal_dados(resumo)
        assert journal_publicacao._summary(dados["operacoes"][0]) == resumo, resumo


def test_summary_nunca_produz_valor_fora_de_resumos():
    editoriais = {"draft": "rascunho", "scheduled": "agendado", "sent": "no_ar", "?": "aceito"}
    estados = [{"tipo": tipo} for tipo in sorted(journal_publicacao.STATES) if tipo != "confirmado"]
    estados += [{"tipo": "confirmado", "post": publicar._post_result(
        {"id": "p", "status": status}, "c")} for status in editoriais]
    for n in (1, 2, 3):
        for combinacao in itertools.product(estados, repeat=n):
            op = {"destinos": {f"d{i}": {"estado": e} for i, e in enumerate(combinacao)}}
            assert journal_publicacao._summary(op) in RESUMOS, combinacao


# -- mutações (formas anteriores: cada bug real) -----------------------------
def _mutante(modulo, nome: str, trocas: list[tuple[str, str]]):
    """Reexecuta a função REAL com um trecho trocado; se o trecho sumir, falha."""
    fonte = textwrap.dedent(inspect.getsource(getattr(modulo, nome)))
    for antigo, novo in trocas:
        assert fonte.count(antigo) == 1, (
            f"forma de {modulo.__name__}.{nome} mudou; sincronize a mutação: {antigo!r}")
        fonte = fonte.replace(antigo, novo)
    namespace = dict(modulo.__dict__)
    exec(compile(fonte, f"<{nome}-mutante>", "exec"), namespace)
    return namespace[nome]


def _capturar(raiz: Path) -> Violacao:
    try:
        explorar(raiz)
    except Violacao as violacao:
        return violacao
    raise AssertionError("mutação não foi pega pelo modelo")


def test_mutacao_85685c4_no_ar_vira_falha(tmp_path, monkeypatch):
    monkeypatch.setattr(turno, "por_resumo", _mutante(turno, "por_resumo", [(
        '        case "no_ar":\n'
        '            return Decisao(Acao.NADA, "JA_AGENDADO: nada a fazer")',
        '        case "no_ar":\n'
        '            return Decisao(Acao.FALHA, "FALHA: histórico de publicação; não regero")',
    )]))
    violacao = _capturar(tmp_path)
    assert violacao.invariante == "T3"
    assert "no_ar" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_4c897b1_preparado_vira_falha(tmp_path, monkeypatch):
    monkeypatch.setattr(turno, "por_resumo", _mutante(turno, "por_resumo", [(
        '        case "preparado":\n'
        '            return Decisao(Acao.AGENDAR, "PREPARADO: retoma o journal preparado")',
        '        case "preparado":\n'
        '            return Decisao(Acao.FALHA, "FALHA: histórico de publicação; não regero")',
    )]))
    violacao = _capturar(tmp_path)
    assert violacao.invariante == "T4"
    assert "preparado" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_8e51c3a_retirado_vira_falha(tmp_path, monkeypatch):
    monkeypatch.setattr(turno, "por_resumo", _mutante(turno, "por_resumo", [(
        '        case "retirado":\n'
        '            return Decisao(Acao.NADA, "JA_RETIRADO: nada a fazer")',
        '        case "retirado":\n'
        '            return Decisao(Acao.FALHA, "FALHA: histórico de publicação; não regero")',
    )]))
    violacao = _capturar(tmp_path)
    assert violacao.invariante == "T3"
    assert "retirado" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_eab4f72_sem_reverificar_regera(tmp_path, monkeypatch):
    monkeypatch.setattr(turno, "decidir", _mutante(turno, "decidir", [(
        '    if (pasta / "short.mp4").is_file():\n'
        '        return Decisao(Acao.REVERIFICAR, "REVERIFICAR: short.mp4 sem recibo vigente")\n',
        "",
    )]))
    violacao = _capturar(tmp_path)
    assert violacao.invariante == "T1"
    assert "short.mp4" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_ja_gerado_sem_agendar(tmp_path, monkeypatch):
    """Tirar o ramo `JA_GERADO` faz o turno reverificar (e poder regerar) o vídeo
    já verificado em vez de agendar: o BFS só pega isso porque visita o estado
    gerado, verificado e sem journal."""
    monkeypatch.setattr(turno, "decidir", _mutante(turno, "decidir", [(
        '    if pronto:\n'
        '        return Decisao(Acao.AGENDAR, "JA_GERADO: nada a gerar")\n',
        "",
    )]))
    violacao = _capturar(tmp_path)
    assert violacao.invariante == "T4"
    assert "recibo=True" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


# -- conformidade shell <-> modelo -------------------------------------------
def _efeito_do_shell(dados: Path, resultado: subprocess.CompletedProcess) -> Efeito:
    return Efeito(gerou=(dados / "chamada-gerar.json").exists(),
                  verificou=(dados / "chamada-cli.json").exists(),
                  agendou=(dados / "chamada-agenda.json").exists(),
                  rc=resultado.returncode)


CASOS_SHELL = {
    "gerar": (Estado(verificar_passa=True), turno.Acao.GERAR, {}),
    "reverificar": (Estado(short_mp4=True, verificar_passa=True), turno.Acao.REVERIFICAR, {}),
    "reverificar_reprovado_gera": (Estado(short_mp4=True, verificar_passa=False),
                                   turno.Acao.REVERIFICAR, {"VERIFICAR_RC": "1"}),
    "agendar_preparado": (Estado(journal="preparado", verificar_passa=True),
                          turno.Acao.AGENDAR, {}),
    "agendar_ja_gerado": (Estado(short_mp4=True, recibo_valido=True, verificar_passa=True),
                          turno.Acao.AGENDAR, {}),
    "nada": (Estado(journal="agendado"), turno.Acao.NADA, {}),
    "falha": (Estado(journal="incerto"), turno.Acao.FALHA, {}),
}


@pytest.mark.parametrize("caso", list(CASOS_SHELL))
def test_shell_executa_a_tabela_do_modelo(job_isolado, caso):
    from test_publicar import _pasta_verificada

    estado, acao, variaveis = CASOS_SHELL[caso]
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    materializar(pasta, estado)
    if estado.recibo_valido:  # o shell roda o `artifacts.verified` real
        _pasta_verificada(pasta)
        (pasta / "recibo.json").write_text(json.dumps({"valido": True}), encoding="utf-8")
    decisao = turno.decidir(pasta)
    assert decisao.acao is acao, decisao
    _, efeito_modelo = executar(decisao, estado)
    resultado = rodar(**variaveis)
    assert _efeito_do_shell(dados, resultado) == efeito_modelo, (
        resultado.stdout + resultado.stderr)


# -- prova contra o histórico ------------------------------------------------
@dataclass(frozen=True)
class BugAntigo:
    sha: str
    estado: Estado
    acao_nova: turno.Acao
    rc: int
    gerou: bool
    agendou: bool


HISTORIA = [
    BugAntigo("85685c4^", Estado(journal="no_ar"), turno.Acao.NADA,
              rc=1, gerou=False, agendou=False),
    BugAntigo("4c897b1^", Estado(journal="preparado"), turno.Acao.AGENDAR,
              rc=1, gerou=False, agendou=False),
    BugAntigo("8e51c3a^", Estado(journal="retirado"), turno.Acao.NADA,
              rc=1, gerou=False, agendou=False),
    BugAntigo("eab4f72^", Estado(short_mp4=True, verificar_passa=True), turno.Acao.REVERIFICAR,
              rc=0, gerou=True, agendou=True),
]


def _script_antigo(sha: str) -> str:
    resultado = subprocess.run(["git", "show", f"{sha}:scripts/dramamuse-job-en.sh"],
                               cwd=ROOT, capture_output=True, text=True)
    if resultado.returncode != 0:
        pytest.skip(f"git sem histórico para {sha}: {resultado.stderr.strip()}")
    return resultado.stdout


@pytest.mark.parametrize("bug", HISTORIA, ids=[bug.sha for bug in HISTORIA])
def test_script_antigo_comete_o_erro_que_o_modelo_acusa(job_isolado, bug):
    dados, _, rodar = job_isolado
    pasta = dados / "out" / id_do_dia("noite")
    materializar(pasta, bug.estado)
    decisao_nova = turno.decidir(pasta)
    antigo = rodar(script=_script_antigo(bug.sha))
    observado = _efeito_do_shell(dados, antigo)
    assert (antigo.returncode, observado.gerou, observado.agendou) == (
        bug.rc, bug.gerou, bug.agendou), antigo.stdout + antigo.stderr
    assert decisao_nova.acao is bug.acao_nova, decisao_nova
    print(f"\n{bug.sha}: shell antigo rc={antigo.returncode} gerou={observado.gerou} "
          f"agendou={observado.agendou}; turno.decidir agora = {decisao_nova.acao.value}")
