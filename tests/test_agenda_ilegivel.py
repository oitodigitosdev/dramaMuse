"""Agenda ilegivel: erro de acesso no stat e horario explicito invalido recusam.

`horarios_ocupados` so pode tratar como agenda vazia o que de fato nao existe
(pasta `out` ausente, nome solto que nem e pasta). Qualquer outro erro de acesso
e qualquer horario explicitamente declarado que nao seja ISO 8601 com fuso —
numero legado (epoch) ou string vazia — recusa, citando a pasta do journal.
Rascunho/retirada sem horario (`None`) continua sem ocupar.
"""
import json
import os
from pathlib import Path

import pytest

from dramamuse import auto_agendar

HOJE = "2026-10-24T21:00:00-03:00"


def _journal(pasta: Path, dado: dict) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "publicacao.json").write_text(json.dumps(dado), encoding="utf-8")


def test_erro_de_acesso_no_stat_bloqueia_citando_a_pasta(tmp_path, monkeypatch):
    """`isfile` escondia PermissionError; o stat nao pode virar agenda vazia."""
    _journal(tmp_path / "s01e21-gerado", {"operacoes": [{"intencao": {"schedule": HOJE}}]})
    real_stat = os.stat

    def stat_sem_permissao(caminho, *args, **kwargs):
        if str(caminho).endswith("publicacao.json"):
            raise PermissionError("sem permissao")
        return real_stat(caminho, *args, **kwargs)

    monkeypatch.setattr(auto_agendar.os, "stat", stat_sem_permissao)
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(tmp_path))


def test_journal_que_e_link_quebrado_bloqueia_citando_a_pasta(tmp_path):
    """`stat` segue o link e dava FileNotFoundError; isso liberava a reserva."""
    pasta = tmp_path / "s01e21-gerado"
    pasta.mkdir()
    os.symlink(tmp_path / "nao-existe.json", pasta / "publicacao.json")
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(tmp_path))


def test_journal_em_link_valido_ainda_ocupa(tmp_path):
    """So o link quebrado bloqueia; link que resolve continua lendo o journal."""
    real = tmp_path / "journal-real.json"
    real.write_text(json.dumps({"operacoes": [{"intencao": {"schedule": HOJE}}]}),
                    encoding="utf-8")
    pasta = tmp_path / "s01e21-gerado"
    pasta.mkdir()
    os.symlink(real, pasta / "publicacao.json")
    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {
        auto_agendar._horario_de(HOJE): ["s01e21-gerado"]}


def test_pasta_nova_e_arquivo_solto_continuam_livres(tmp_path):
    (tmp_path / "s01e22-gerado").mkdir()
    (tmp_path / "solto.txt").write_text("nao e pasta", encoding="utf-8")
    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}


def test_recusar_bloqueia_link_quebrado_do_journal(tmp_path):
    """Historico tambem conta link quebrado: recusa sem gravar recusado_marcos.json."""
    out = tmp_path / "out"
    pasta = out / "s01e21-gerado"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21"}),
                                          encoding="utf-8")
    os.symlink(tmp_path / "sumiu.json", pasta / "publicacao.json")
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.recusar(pasta, motivo="teste", out=str(out))
    assert not (pasta / "recusado_marcos.json").exists()
    assert not (out / "liberacoes.json").exists()


def test_nome_solto_que_nao_e_pasta_e_ignorado(tmp_path):
    """NotADirectoryError e ausencia de journal, nao erro de leitura."""
    (tmp_path / "solto.txt").write_text("nao e pasta", encoding="utf-8")
    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}


def test_pasta_chamada_publicacao_json_nao_e_journal(tmp_path):
    """Um journal que existe mas nao pode ser lido bloqueia a agenda."""
    (tmp_path / "s01e21-gerado" / "publicacao.json").mkdir(parents=True)
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(tmp_path))


@pytest.mark.parametrize("valor", [
    1730000000,            # epoch legado (Buffer antigo)
    0,
    "",
    "   ",
    ["2026-10-24T21:00:00-03:00"],  # tipo errado, explicito
])
def test_horario_explicito_invalido_no_legado_bloqueia(tmp_path, valor):
    pasta = tmp_path / "s01e21-gerado"
    _journal(pasta, {"posts": {"youtube": {"id": "p1", "dueAt": valor}}})
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(tmp_path))


@pytest.mark.parametrize("operacao", [
    {"intencao": {"schedule": 1730000000}},
    {"intencao": {"schedule": ""}},
    {"intencao": {"schedule": "   "}},
    {"intencao": {"schedule": HOJE},
     "destinos": {"youtube": {"agendamento": {"dueAt": 1730000000}}}},
    {"intencao": {"schedule": HOJE},
     "destinos": {"youtube": {"estado": {
         "tipo": "agendado", "post": {"dueAt": ""}}}}},
])
def test_horario_explicito_invalido_nas_operacoes_bloqueia(tmp_path, operacao):
    pasta = tmp_path / "s01e21-gerado"
    _journal(pasta, {"operacoes": [operacao]})
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(tmp_path))


def test_rascunho_sem_horario_nao_ocupa_nem_bloqueia(tmp_path):
    """Rascunho (`schedule: None`) preserva None: nao e horario explicito."""
    _journal(tmp_path / "s01e21-gerado", {
        "operacoes": [{"intencao": {"schedule": None},
                       "destinos": {"youtube": {"estado": {"tipo": "preparado"}}}}],
        "posts": {"youtube": {}},
    })
    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}


def test_retirado_com_horario_legado_nao_ocupa_nem_bloqueia(tmp_path):
    """Retirado nao volta a ocupar; o dueAt legado dele fica de fora."""
    _journal(tmp_path / "s01e21-gerado", {
        "operacoes": [{
            "intencao": {"schedule": HOJE},
            "destinos": {"youtube": {
                "agendamento": {"dueAt": 1730000000},
                "estado": {"tipo": "retirado"}}},
        }],
        "posts": {"youtube": {"dueAt": 1730000000}},
    })
    assert auto_agendar.horarios_ocupados(str(tmp_path)) == {}


def test_horario_valido_com_fuso_ainda_ocupa(tmp_path):
    _journal(tmp_path / "s01e21-gerado", {"operacoes": [{"intencao": {"schedule": HOJE}}]})
    ocupados = auto_agendar.horarios_ocupados(str(tmp_path))
    assert ocupados == {auto_agendar._horario_de(HOJE): ["s01e21-gerado"]}


def test_pasta_de_episodio_com_link_quebrado_bloqueia(tmp_path):
    """Pasta de episodio que e link quebrado nao pode sumir da varredura."""
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(tmp_path / "sumiu", out / "s01e21-gerado")
    with pytest.raises(auto_agendar.RecusaAgenda, match="s01e21-gerado"):
        auto_agendar.horarios_ocupados(str(out))


def test_pasta_de_episodio_em_link_valido_conta_reserva(tmp_path):
    """Leitura aceita link valido: o journal dentro do link ocupa o horario."""
    real = tmp_path / "real" / "s01e21-gerado"
    _journal(real, {"operacoes": [{"intencao": {"schedule": HOJE}}]})
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(real, out / "s01e21-gerado")
    assert auto_agendar.horarios_ocupados(str(out)) == {
        auto_agendar._horario_de(HOJE): ["s01e21-gerado"]}


def test_agendar_recusa_journal_em_link_quebrado(tmp_path):
    """Historico por link quebrado nao agenda e nao grava marcador algum."""
    out = tmp_path / "out"
    pasta = out / "s01e21-gerado"
    pasta.mkdir(parents=True)
    (pasta / "temporada.json").write_text(json.dumps({"id": "s01e21"}),
                                          encoding="utf-8")
    os.symlink(tmp_path / "sumiu.json", pasta / "publicacao.json")
    with pytest.raises(auto_agendar.RecusaAgenda, match="link simbolico"):
        auto_agendar.agendar(str(pasta), out=str(out), exigir_ligado=False)
    assert not (pasta / "espera_marcos.json").exists()
    assert not (out / "liberacoes.json").exists()


def test_agendar_recusa_pasta_que_e_link_quebrado(tmp_path):
    """Pasta do episodio como link quebrado nao tem id: agendar recusa."""
    out = tmp_path / "out"
    out.mkdir()
    pasta = out / "s01e21-gerado"
    os.symlink(tmp_path / "sumiu", pasta)
    with pytest.raises(auto_agendar.RecusaAgenda, match="sem id"):
        auto_agendar.agendar(str(pasta), out=str(out), exigir_ligado=False)
