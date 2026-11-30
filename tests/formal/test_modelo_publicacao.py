"""Testes formais do journal de publicacao e mutacoes obrigatorias."""
from __future__ import annotations

import contextlib
import inspect
import textwrap

import pytest

from dramamuse import auto_agendar, journal_publicacao, publicar
from dramamuse.journal_publicacao import Journal
from tests.formal.modelo_publicacao import (
    verificar_modelo_concorrencia,
    verificar_modelo_journal,
)


def _formatar_violacao(v) -> str:
    nl = chr(10)
    linhas = [f"{v.invariante}: {v.descricao}"]
    linhas.extend(f"  {i}. {p}" for i, p in enumerate(v.contraexemplo, 1))
    return nl.join(linhas)


def test_tabela_transicoes_e_states_derivado(tmp_path):
    estados_da_tabela = {
        estado for (estado, _) in journal_publicacao.TRANSICOES
    } | set(journal_publicacao.TRANSICOES.values())
    assert journal_publicacao.STATES == estados_da_tabela
    assert journal_publicacao.STATES == {
        "preparado",
        "tentando",
        "confirmado",
        "incerto",
        "retirado",
    }
    assert {est for (est, ev) in journal_publicacao.TRANSICOES if ev == "rebind"} == {"preparado"}

    j = Journal(str(tmp_path))
    intencao = {
        "organization": "org1",
        "bundle_id": "b1",
        "short_sha256": "a" * 64,
        "perfil": "en_folclore",
        "receipt_sha256": "b" * 64,
        "destinations": {"youtube": "yt1"},
        "schedule": "2099-01-01T21:00:00-03:00",
        "draft": False,
        "templates": {"youtube": {"channelId": "yt1", "text": "x"}},
    }
    intencao_rebind = {**intencao, "receipt_sha256": "c" * 64}
    j.prepare(intencao)

    with pytest.raises(RuntimeError, match="preparado --confirmed--> confirmado") as exc:
        j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})
    assert "journal_publicacao.TRANSICOES" in str(exc.value)

    j.attempting("youtube", {"channelId": "yt1", "text": "x"}, action="create")
    with pytest.raises(RuntimeError, match=r"tentando --rebind--> preparado") as exc_rebind_t:
        j.rebind(intencao_rebind, "rebind em tentando")
    assert "journal_publicacao.TRANSICOES" in str(exc_rebind_t.value)
    j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})

    with pytest.raises(RuntimeError, match=r"confirmado --rebind--> preparado") as exc_rebind_c:
        j.rebind(intencao_rebind, "rebind em confirmado")
    assert "journal_publicacao.TRANSICOES" in str(exc_rebind_c.value)

    with pytest.raises(RuntimeError, match="confirmado --refused--> preparado") as exc2:
        j.refused("youtube", "recusa tardia")
    assert "journal_publicacao.TRANSICOES" in str(exc2.value)

    j.attempting("youtube", {"id": "p1", "dueAt": "2099-01-01T21:00:00-03:00"}, action="edit", post_id="p1")
    with pytest.raises(RuntimeError, match=r"tentando --refused_edit--> preparado"):
        j.refused("youtube", "recusa durante edit")
    with pytest.raises(RuntimeError, match=r"tentando --delete_refused_nao_delete--> confirmado"):
        j.delete_refused("youtube", "delete_refused durante edit")
    j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})

    # Retomada de edit a partir de incerto: edit permitido sem liberar create nem refused_edit
    j.attempting("youtube", {"id": "p1", "dueAt": "2099-01-01T21:00:00-03:00"}, action="edit", post_id="p1")
    j.uncertain("youtube", "processo interrompido durante mutacao", post_id="p1")
    with pytest.raises(RuntimeError, match=r"incerto --rebind--> preparado") as exc_rebind_i:
        j.rebind(intencao_rebind, "rebind em incerto")
    assert "journal_publicacao.TRANSICOES" in str(exc_rebind_i.value)
    with pytest.raises(RuntimeError, match=r"incerto --create--> tentando"):
        j.attempting("youtube", {"channelId": "yt1", "text": "x"}, action="create")
    j.attempting("youtube", {"id": "p1", "dueAt": "2099-01-01T21:00:00-03:00"}, action="edit", post_id="p1")
    with pytest.raises(RuntimeError, match=r"tentando --refused_edit--> preparado"):
        j.refused("youtube", "recusa durante retomada do edit")
    j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})

    # Inicio de delete e recusa explicita restaura confirmado
    j.attempting("youtube", {"id": "p1"}, action="delete", post_id="p1")
    with pytest.raises(RuntimeError, match=r"tentando --refused_delete--> preparado"):
        j.refused("youtube", "refused durante delete")
    j.delete_refused("youtube", "recusa temporaria do delete")
    assert j.operation["destinos"]["youtube"]["estado"]["tipo"] == "confirmado"

    # Retomada de delete a partir de incerto: recusa restaura incerto, depois retired conclui
    j.attempting("youtube", {"id": "p1"}, action="delete", post_id="p1")
    j.uncertain("youtube", "deletePost sem conclusao", post_id="p1")
    j.attempting("youtube", {"id": "p1"}, action="delete", post_id="p1")
    j.delete_refused("youtube", "recusa na retomada")
    assert j.operation["destinos"]["youtube"]["estado"]["tipo"] == "incerto"
    j.attempting("youtube", {"id": "p1"}, action="delete", post_id="p1")
    j.retired("youtube", "p1", "retirado no teste")
    with pytest.raises(RuntimeError, match=r"retirado --rebind--> preparado") as exc_rebind_r:
        j.rebind(intencao_rebind, "rebind em retirado")
    assert "journal_publicacao.TRANSICOES" in str(exc_rebind_r.value)
    with pytest.raises(RuntimeError, match="retirado --confirmed--> confirmado") as exc3:
        j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})
    assert "journal_publicacao.TRANSICOES" in str(exc3.value)

    # Confirmacao de ausencia na retomada (incerto --retired--> retirado)
    j2 = Journal(str(tmp_path / "ep2"))
    (tmp_path / "ep2").mkdir()
    j2.prepare(intencao)
    j2.attempting("youtube", {"channelId": "yt1", "text": "x"}, action="create")
    j2.confirmed("youtube", {"id": "p2", "canal": "yt1", "estado_editorial": "agendado"})
    j2.attempting("youtube", {"id": "p2"}, action="delete", post_id="p2")
    j2.uncertain("youtube", "deletePost sem conclusao", post_id="p2")
    j2.retired("youtube", "p2", "post ja ausente")
    assert j2.operation["destinos"]["youtube"]["estado"]["tipo"] == "retirado"


def test_modelo_1_journal_1_destino(tmp_path):
    res = verificar_modelo_journal(servicos=("youtube",), max_profundidade=6, base_dir=tmp_path)
    assert res.estados_explorados >= 8
    assert res.ok, chr(10).join(_formatar_violacao(v) for v in res.violacoes.values())


def test_modelo_1_journal_2_destinos(tmp_path):
    res = verificar_modelo_journal(
        servicos=("youtube", "instagram"), max_profundidade=6, base_dir=tmp_path
    )
    assert res.estados_explorados >= 20
    assert res.ok, chr(10).join(_formatar_violacao(v) for v in res.violacoes.values())


def test_modelo_2_agendadores_concorrentes_com_trava():
    res = verificar_modelo_concorrencia()
    assert res.trava_ativa is True, res.motivo_trava
    assert res.estados_explorados >= 10
    assert res.ok, _formatar_violacao(res.violacao)


# --- Parte 3: testes de mutacao provando que o modelo pega regressao real ----


def test_mutacao_refused_para_incerto_falha_i4(tmp_path, monkeypatch):
    def _refused_antigo(self, service, reason):
        self.uncertain(service, f"Buffer recusou: {reason}")

    monkeypatch.setattr(Journal, "refused", _refused_antigo)
    res = verificar_modelo_journal(servicos=("youtube",), max_profundidade=4, base_dir=tmp_path)
    assert "I4" in res.violacoes, f"esperava violacao I4, obtive {list(res.violacoes)}"
    ce = _formatar_violacao(res.violacoes["I4"])
    assert "MutationError/recusado" in ce
    assert res.violacoes["I4"].contraexemplo


def test_mutacao_agendador_sem_trava_falha_modelo_2(monkeypatch):
    monkeypatch.setattr(auto_agendar, "_trava_agenda", lambda out: contextlib.nullcontext())
    res = verificar_modelo_concorrencia()
    assert res.trava_ativa is False
    assert res.violacao is not None
    assert res.violacao.invariante == "M2_COLISAO_SLOT"
    ce = _formatar_violacao(res.violacao)
    assert "horarios_ocupados" in ce and "proximo_horario" in ce and "Journal.prepare" in ce


def test_mutacao_confirmed_de_preparado_e_retirado_falha_i1_ou_i5(tmp_path, monkeypatch):
    tabela_relaxada = dict(journal_publicacao.TRANSICOES)
    tabela_relaxada[("preparado", "confirmed")] = "confirmado"
    tabela_relaxada[("retirado", "confirmed")] = "confirmado"
    monkeypatch.setattr(journal_publicacao, "TRANSICOES", tabela_relaxada)

    res = verificar_modelo_journal(servicos=("youtube",), max_profundidade=5, base_dir=tmp_path)
    violacao = res.violacoes.get("I5") or res.violacoes.get("I1")
    assert violacao is not None, (
        f"esperava violacao I1 ou I5, obtive {list(res.violacoes)}"
    )
    ce = _formatar_violacao(violacao)
    assert "Journal.confirmed" in ce
    assert "retirado" in ce or "criacoes" in ce


def test_mutacao_create_sem_observar_status_e_horario_falha_i2(tmp_path, monkeypatch):
    def _aceitar_sem_observar(post, channel, wire):
        return publicar._post_result(post, channel)

    monkeypatch.setattr(publicar, "_observed_intention", _aceitar_sem_observar)
    res = verificar_modelo_journal(
        servicos=("youtube",), max_profundidade=4, base_dir=tmp_path, parar_no_primeiro=True
    )
    assert "I2" in res.violacoes, f"esperava violacao I2, obtive {list(res.violacoes)}"
    ce = _formatar_violacao(res.violacoes["I2"])
    assert "estado_editorial='aceito'" in ce
    assert "status=error" in ce


def test_mutacao_trava_por_episodio_falha_modelo_2(monkeypatch):
    fonte = textwrap.dedent(inspect.getsource(auto_agendar.agendar))
    assert "with _trava_agenda(out):" in fonte
    mutada = fonte.replace("with _trava_agenda(out):", "with _trava_agenda(pasta):", 1)
    local_ns: dict = {}
    exec(compile(mutada, "<mutacao_trava_por_episodio>", "exec"), auto_agendar.__dict__, local_ns)
    monkeypatch.setattr(auto_agendar, "agendar", local_ns["agendar"])

    res = verificar_modelo_concorrencia()
    assert res.trava_ativa is False
    assert "mesmo horario" in res.motivo_trava
    assert res.violacao is not None
    assert res.violacao.invariante == "M2_COLISAO_SLOT"


def test_mutacao_retirar_sempre_lanca_falha_i5(tmp_path, monkeypatch):
    def _retirar_quebrado(*args, **kwargs):
        raise RuntimeError("retirar quebrado na mutacao")

    monkeypatch.setattr(publicar, "retirar_publicacao", _retirar_quebrado)
    res = verificar_modelo_journal(
        servicos=("youtube",), max_profundidade=3, base_dir=tmp_path, parar_no_primeiro=True
    )
    assert "I5" in res.violacoes, f"esperava violacao I5, obtive {list(res.violacoes)}"
    ce = _formatar_violacao(res.violacoes["I5"])
    assert "retirar quebrado na mutacao" in ce
    assert res.violacoes["I5"].contraexemplo


def test_mutacao_recusa_incerto_antes_de_editar_falha_i4(tmp_path, monkeypatch):
    fonte = textwrap.dedent(inspect.getsource(publicar._agendar_rascunho_locked))
    assert "elif _incerto_de_edicao_agendamento(dest, agendar):" in fonte
    mutada = fonte.replace(
        "elif _incerto_de_edicao_agendamento(dest, agendar):",
        "elif False:",
        1,
    )
    local_ns: dict = {}
    exec(compile(mutada, "<mutacao_recusa_incerto_edit>", "exec"), publicar.__dict__, local_ns)
    monkeypatch.setattr(publicar, "_agendar_rascunho_locked", local_ns["_agendar_rascunho_locked"])

    res = verificar_modelo_journal(
        servicos=("youtube",),
        max_profundidade=3,
        base_dir=tmp_path,
    )
    violacao = res.violacoes.get("I4")
    assert violacao is not None, f"esperava I4, obtive {list(res.violacoes)}"
    ce = _formatar_violacao(violacao)
    assert "crash_antes_edit" in ce
    assert "incerto exige reconciliacao antes de editar" in ce
