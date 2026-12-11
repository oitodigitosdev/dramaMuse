"""Registro de templates (dossie/animado) e a escolha por episodio (offline)."""
import json
import os
import time

import pytest

from dramamuse.templates import registro


def _limpar_env(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)


def _episodio(out_dir, nome, *, template="dossie", origem="rotacao", dias_atras=0.0):
    """Pasta irma com `template.json` (a rotacao so conta `origem == "rotacao"`)."""
    pasta = out_dir / nome
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "template.json"
    caminho.write_text(json.dumps({"template": template, "origem": origem}),
                       encoding="utf-8")
    if dias_atras:
        antigo = time.time() - dias_atras * 86400
        os.utime(caminho, (antigo, antigo))
    return pasta


def _gravado(pasta):
    return json.loads((pasta / "template.json").read_text(encoding="utf-8"))


@pytest.fixture
def dois_ativos(monkeypatch):
    monkeypatch.setattr(registro, "REGISTRO", (
        registro.Template("dossie", "T1 Dossiê", "ativo"),
        registro.Template("animado", "T2 Animado", "ativo"),
    ))


def test_registro_ordem_e_ativos():
    assert [t.id for t in registro.REGISTRO] == ["dossie", "animado"]
    assert registro.ativos() == ["dossie"]
    assert registro.obter("animado").status == "piloto"


def test_padrao_e_dossie(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "padrao"}


def test_template_fixo_valido(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "dossie")
    pasta = tmp_path / "out" / "ep"
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "fixo"}


def test_template_fixo_piloto_erro(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    pasta = tmp_path / "out" / "ep"
    with pytest.raises(ValueError, match="não está ativo"):
        registro.escolher(str(tmp_path / "out"), str(pasta))
    assert not (pasta / "template.json").exists()


def test_template_desconhecido_erro(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "inexistente")
    with pytest.raises(ValueError, match="desconhecido"):
        registro.escolher(str(tmp_path / "out"), str(tmp_path / "out" / "ep"))
    with pytest.raises(ValueError, match="desconhecido"):
        registro.obter("inexistente")


def test_rotacao_escolhe_o_de_menos_escolhas_da_rotacao(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    _episodio(out_dir, "ep-1", template="dossie")
    _episodio(out_dir, "ep-2", template="dossie")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie, animado")
    pasta = out_dir / "ep-3"
    assert registro.escolher(str(out_dir), str(pasta)) == "animado"
    assert _gravado(pasta) == {"template": "animado", "origem": "rotacao"}


@pytest.mark.parametrize("origem", ["padrao", "fixo"])
def test_origem_padrao_ou_fixo_nao_conta_na_rotacao(
        tmp_path, monkeypatch, dois_ativos, origem):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    # Se estes dois contassem, dossie (2) perderia para animado (0).
    _episodio(out_dir, "ep-1", template="dossie", origem=origem)
    _episodio(out_dir, "ep-2", template="dossie", origem=origem)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    pasta = out_dir / "ep-3"
    # Empatados em 0, decide a ordem da variavel.
    assert registro.escolher(str(out_dir), str(pasta)) == "dossie"


def test_rotacao_empate_usa_a_ordem_da_variavel(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "animado,dossie")
    assert registro.escolher(str(tmp_path / "out"), str(tmp_path / "out" / "ep")) == "animado"


def test_rotacao_ignora_nao_ativos_e_cai_em_dossie(tmp_path, monkeypatch, capsys):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "animado")
    pasta = tmp_path / "out" / "ep"
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "dossie"
    assert _gravado(pasta)["origem"] == "rotacao"
    assert "não está ativo" in capsys.readouterr().out


def test_retomada_respeita_template_json(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")  # invalido, mas a retomada vem antes
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    (pasta / "template.json").write_text(
        json.dumps({"template": "animado", "origem": "fixo"}), encoding="utf-8")
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "animado"
    # Nao reescreve o registro da retomada.
    assert _gravado(pasta) == {"template": "animado", "origem": "fixo"}


def test_escolha_da_rotacao_fora_da_janela_nao_conta(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    _episodio(out_dir, "ep-recente", template="dossie")
    # Se o antigo contasse, dossie (2) perderia para animado (0).
    _episodio(out_dir, "ep-antigo", template="dossie", dias_atras=15)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    pasta = out_dir / "ep-novo"
    assert registro.escolher(str(out_dir), str(pasta)) == "animado"


def test_rotacao_alterna_a_b_a_b_em_pastas_novas(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    escolhas = [registro.escolher(str(out_dir), str(out_dir / f"ep-{i}"))
                for i in range(1, 5)]
    assert escolhas == ["dossie", "animado", "dossie", "animado"]
    for i in range(1, 5):
        assert _gravado(out_dir / f"ep-{i}") == {"template": escolhas[i - 1],
                                                 "origem": "rotacao"}
