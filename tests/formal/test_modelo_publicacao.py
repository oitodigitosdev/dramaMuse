"""Testes formais do journal de publicacao e mutacoes obrigatorias."""
from __future__ import annotations

import contextlib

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
    j.prepare(intencao)

    with pytest.raises(RuntimeError, match="preparado --confirmed--> confirmado") as exc:
        j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})
    assert "journal_publicacao.TRANSICOES" in str(exc.value)

    j.attempting("youtube", {"channelId": "yt1", "text": "x"}, action="create")
    j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})

    with pytest.raises(RuntimeError, match="confirmado --refused--> preparado") as exc2:
        j.refused("youtube", "recusa tardia")
    assert "journal_publicacao.TRANSICOES" in str(exc2.value)

    j.attempting("youtube", {"id": "p1", "dueAt": "2099-01-01T21:00:00-03:00"}, action="edit", post_id="p1")
    with pytest.raises(RuntimeError, match=r"tentando --refused_edit--> preparado"):
        j.refused("youtube", "recusa durante edit")
    j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})

    j.retired("youtube", "p1", "retirado no teste")
    with pytest.raises(RuntimeError, match="retirado --confirmed--> confirmado") as exc3:
        j.confirmed("youtube", {"id": "p1", "canal": "yt1", "estado_editorial": "agendado"})
    assert "journal_publicacao.TRANSICOES" in str(exc3.value)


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


def test_trava_conhecida_do_edit_antes_do_remoto_aparece_quando_nao_excluida(tmp_path):
    res = verificar_modelo_journal(
        servicos=("youtube",),
        max_profundidade=3,
        base_dir=tmp_path,
        excluir_trava_edit=False,
    )
    violacao = res.violacoes.get("I4")
    assert violacao is not None, f"esperava I4, obtive {list(res.violacoes)}"
    assert "crash_antes_edit" in _formatar_violacao(violacao)
