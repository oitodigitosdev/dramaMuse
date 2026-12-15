"""Registro de templates (dossie/animado) e a escolha por episodio (offline)."""
import json
import os
import time

import pytest

from dramamuse import pipeline
from dramamuse.roteiros import registro as roteiros_registro
from dramamuse.templates import registro


def _limpar_env(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TEMPLATE", raising=False)
    monkeypatch.delenv("DRAMAMUSE_TEMPLATES_ROTACAO", raising=False)
    monkeypatch.delenv(registro.ENV_PILOTO, raising=False)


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


@pytest.fixture
def com_piloto_ficticio(monkeypatch):
    """Registro real + um piloto fictício para exercitar a regra de piloto.

    `animado` virou "ativo" (entra na rotação); a regra de piloto continua
    coberta por este template que não existe na produção.
    """
    monkeypatch.setattr(registro, "REGISTRO", registro.REGISTRO + (
        registro.Template("amostra", "T9 Amostra", "piloto"),
    ))


def test_registro_ordem_e_ativos():
    assert [t.id for t in registro.REGISTRO] == [
        "dossie", "animado", "ficha", "atlas", "roleta"]
    assert registro.ativos() == ["dossie", "animado", "ficha", "atlas", "roleta"]
    assert registro.obter("animado").status == "ativo"
    assert registro.obter("ficha").status == "ativo"
    assert registro.obter("atlas").status == "ativo"
    assert registro.obter("roleta").status == "ativo"


def test_t3_t4_t5_tem_roteiro_ativo_compativel():
    """Os formatos novos so entram na rotacao com um roteiro ativo compativel."""
    ativos = set(roteiros_registro.ativos())
    for video in ("ficha", "atlas", "roleta"):
        assert ativos & set(roteiros_registro.compativeis(video)), video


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


def test_template_fixo_piloto_erro(tmp_path, monkeypatch, com_piloto_ficticio):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "amostra")
    pasta = tmp_path / "out" / "ep"
    with pytest.raises(ValueError, match="não está ativo"):
        registro.escolher(str(tmp_path / "out"), str(pasta))
    assert not (pasta / "template.json").exists()


def test_template_fixo_piloto_aceito_com_flag(
        tmp_path, monkeypatch, com_piloto_ficticio):
    """`DRAMAMUSE_TEMPLATES_PILOTO=1` libera amostras de um piloto no pipeline.

    O template continua "piloto": nao entra em `ativos()` nem na rotacao.
    """
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "amostra")
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    pasta = tmp_path / "out" / "ep"
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "amostra"
    assert _gravado(pasta) == {"template": "amostra", "origem": "fixo"}
    assert registro.ativos() == ["dossie", "animado", "ficha", "atlas", "roleta"]
    assert registro.obter("amostra").status == "piloto"


def test_flag_piloto_nao_ativa_na_rotacao(
        tmp_path, monkeypatch, com_piloto_ficticio):
    _limpar_env(monkeypatch)
    monkeypatch.setenv(registro.ENV_PILOTO, "1")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,amostra")
    pasta = tmp_path / "out" / "ep"
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "rotacao_unica"}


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


def test_rotacao_real_escolhe_o_de_menos_escolhas_nos_dois_sentidos(
        tmp_path, monkeypatch):
    """`animado` ativo na rotação real: vence quem tem menos escolhas recentes."""
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    assert registro.ativos() == ["dossie", "animado", "ficha", "atlas", "roleta"]

    out_dir = tmp_path / "out"
    _episodio(out_dir, "avulso-2026-12-01-manha", template="dossie")
    _episodio(out_dir, "avulso-2026-12-02-manha", template="dossie")
    pasta = out_dir / "avulso-2026-12-03-manha"
    assert registro.escolher(str(out_dir), str(pasta)) == "animado"
    assert _gravado(pasta) == {"template": "animado", "origem": "rotacao"}

    out_dir_inverso = tmp_path / "out-inverso"
    _episodio(out_dir_inverso, "avulso-2026-12-01-manha", template="animado")
    _episodio(out_dir_inverso, "avulso-2026-12-02-manha", template="animado")
    pasta = out_dir_inverso / "avulso-2026-12-03-manha"
    assert registro.escolher(str(out_dir_inverso), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "rotacao"}


def test_animado_tem_roteiro_ativo_compativel():
    """O T2 só entra na rotação se houver roteiro ativo compatível."""
    ativos = set(roteiros_registro.ativos())
    compativeis = set(roteiros_registro.compativeis("animado"))
    assert ativos & compativeis


@pytest.mark.parametrize("origem", ["padrao", "fixo", "rotacao_unica"])
def test_so_escolhas_do_experimento_contam_na_rotacao(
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


def test_rotacao_ignora_nao_ativos_e_cai_em_dossie(
        tmp_path, monkeypatch, capsys, com_piloto_ficticio):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "amostra")
    pasta = tmp_path / "out" / "ep"
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "dossie"
    assert _gravado(pasta)["origem"] == "padrao"
    assert "não está ativo" in capsys.readouterr().out


def test_retomada_respeita_template_json(tmp_path, monkeypatch):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "inexistente")  # a retomada vem antes
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    (pasta / "template.json").write_text(
        json.dumps({"template": "animado", "origem": "fixo"}), encoding="utf-8")
    assert registro.escolher(str(tmp_path / "out"), str(pasta)) == "animado"
    # Nao reescreve o registro da retomada.
    assert _gravado(pasta) == {"template": "animado", "origem": "fixo"}


def test_candidato_unico_nao_desbalanceia_o_experimento(
        tmp_path, monkeypatch, com_piloto_ficticio):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    # `amostra` e piloto: so `dossie` e candidato mesmo repetido na variavel.
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,amostra,dossie")
    pasta = out_dir / "avulso-2026-12-01-manha"
    assert registro.escolher(str(out_dir), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "rotacao_unica"}

    monkeypatch.setattr(registro, "REGISTRO", (
        registro.obter("dossie"), registro.Template("animado", "T2 Animado", "ativo"),
    ))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado,dossie")
    pasta = out_dir / "avulso-2026-12-02-manha"
    assert registro.escolher(str(out_dir), str(pasta)) == "dossie"
    assert _gravado(pasta) == {"template": "dossie", "origem": "rotacao"}


@pytest.mark.parametrize(("dias_atras", "esperado"), [(13, "animado"), (15, "dossie")])
def test_escolha_da_rotacao_fora_da_janela_nao_conta(
        tmp_path, monkeypatch, dois_ativos, dias_atras, esperado):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    _episodio(out_dir, "ep-antigo", template="dossie", dias_atras=dias_atras)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    pasta = out_dir / "ep-novo"
    assert registro.escolher(str(out_dir), str(pasta)) == esperado


def test_rotacao_cruza_templates_e_turnos_em_tres_dias(tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    escolhas = {"manha": [], "noite": []}
    for dia in range(1, 4):
        for turno in escolhas:
            slug = f"avulso-2026-12-{dia:02d}-{turno}"
            staging = out_dir / f".{slug}.staging-teste"
            escolha = registro.escolher(str(out_dir), str(staging))
            staging.rename(out_dir / slug)
            assert _gravado(out_dir / slug) == {"template": escolha, "origem": "rotacao"}
            escolhas[turno].append(escolha)
    assert escolhas == {
        "manha": ["dossie", "animado", "dossie"],
        "noite": ["animado", "dossie", "animado"],
    }


def test_promocao_nao_conta_a_escolha_anterior_duas_vezes(
        tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    for dia in range(1, 7):
        template = "dossie" if dia <= 3 else "animado"
        _episodio(tmp_path, f"avulso-2026-12-{dia:02d}-manha", template=template)
    slug = "avulso-2026-12-01-manha"
    staging = _episodio(tmp_path, f".{slug}.staging-promocao")
    anterior = pipeline._promover(str(staging), str(tmp_path / slug), "verificado")
    assert os.path.isdir(anterior)
    _episodio(tmp_path, f".{slug}.staging-orfao")

    proximo = tmp_path / "avulso-2026-12-07-manha"
    assert registro.escolher(str(tmp_path), str(proximo)) == "dossie"


def test_rotacao_rele_json_reescrito_no_mesmo_processo(
        tmp_path, monkeypatch, dois_ativos):
    """O cache de leitura não pode servir a escolha antiga após a reescrita."""
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    out_dir = tmp_path / "out"
    antigo = _episodio(out_dir, "ep-1", template="dossie")
    novo = out_dir / "ep-2"
    assert registro.escolher(str(out_dir), str(novo), persistir=False) == "animado"

    (antigo / "template.json").write_text(
        json.dumps({"template": "animado", "origem": "rotacao"}), encoding="utf-8")
    assert registro.escolher(str(out_dir), str(novo), persistir=False) == "dossie"


def test_rotacao_reavalia_janela_quando_o_mtime_muda(
        tmp_path, monkeypatch, dois_ativos):
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    out_dir = tmp_path / "out"
    antigo = _episodio(out_dir, "ep-1", template="dossie")
    novo = out_dir / "ep-2"
    assert registro.escolher(str(out_dir), str(novo), persistir=False) == "animado"

    velho = time.time() - 30 * 86400
    os.utime(antigo / "template.json", (velho, velho))
    assert registro.escolher(str(out_dir), str(novo), persistir=False) == "dossie"


def test_rotacao_ignora_pasta_de_nome_nao_canonico(
        tmp_path, monkeypatch, dois_ativos):
    """Só conta o que `slugify` devolveria igual: maiúscula/underscore ficam fora."""
    _limpar_env(monkeypatch)
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_ROTACAO", "dossie,animado")
    out_dir = tmp_path / "out"
    _episodio(out_dir, "EP-1", template="dossie")
    _episodio(out_dir, "ep_2", template="dossie")
    novo = out_dir / "ep-3"
    assert registro.escolher(str(out_dir), str(novo), persistir=False) == "dossie"
