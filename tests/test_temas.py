import os
import sys

import pytest


# --- CLI: geracao diaria e formas legadas -----------------------------------

ABASTECER_REMOVIDO = (
    "forma legada removida: --abastecer-temas nao existe mais; a fila temas.txt "
    "acabou e o app so gera o proximo capitulo (en_folclore, um video por dia)."
)
FILA_REMOVIDA = (
    "forma legada removida: a fila temas.txt acabou e o app so gera o proximo "
    "capitulo (en_folclore, um video por dia)."
)


def test_cli_geracao_sem_perfil_usa_en_folclore(monkeypatch):
    from dramamuse import cli
    # o CLI escreve no ambiente do processo: restaura no fim para nao vazar ao proximo teste
    anterior = os.environ.pop("DRAMAMUSE_PERFIL", None)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    chamadas = []
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: chamadas.append(
                            (a, k, os.environ.get("DRAMAMUSE_ALERTA"))) or [])
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--out", "out", "--dry-run"])
    try:
        cli.main()
        assert os.environ["DRAMAMUSE_PERFIL"] == "en_folclore"
        assert "DRAMAMUSE_ALERTA" not in os.environ  # nao vaza para o proximo teste
    finally:
        if anterior is None:
            os.environ.pop("DRAMAMUSE_PERFIL", None)
        else:
            os.environ["DRAMAMUSE_PERFIL"] = anterior
    assert len(chamadas) == 1 and chamadas[0][1]["dry_run"] is True
    assert chamadas[0][2] == "out"


def test_cli_geracao_com_pt_40s_e_forma_legada(monkeypatch):
    from dramamuse import cli
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "rodar_lote",
                        lambda *a, **k: pytest.fail("forma legada nao pode gerar"))
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--out", "out"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert "forma legada removida" in str(erro.value)
    assert "--tema" in str(erro.value)


def test_cli_abastecer_temas_sai_antes_de_chamar_a_api(monkeypatch):
    from dramamuse import cli
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--abastecer-temas", "5"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert "forma legada removida" in str(erro.value)
    assert "avulso independente" in str(erro.value)


def test_cli_publicar_e_verificar_nao_mudam_o_perfil(monkeypatch):
    from dramamuse import cli, verificar
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ALERTA", raising=False)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(cli, "_publicar_ja_verificado", lambda args: None)
    monkeypatch.setattr(verificar, "verificar",
                        lambda pasta: {"ok": True, "checagens": [], "prova": ""})

    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--publicar", "--episodio", "x"])
    cli.main()
    assert "DRAMAMUSE_PERFIL" not in os.environ

    monkeypatch.setattr(sys, "argv", ["dramamuse", "--verificar", "x"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 0
    assert "DRAMAMUSE_PERFIL" not in os.environ


def test_perguntas_qualidade_roteiro_mantem_apenas_qualidade_e_gancho():
    from dramamuse import temas

    perguntas = temas._perguntas_qualidade_roteiro()
    assert set(perguntas) == {"qualidade", "gancho"}
    for beat in temas.BEATS_ROTEIRO:
        assert beat not in perguntas


def test_montar_estado_roteiro_enxuto_sem_duplicar_roteiro_nem_design(monkeypatch):
    import copy
    from dramamuse import temas
    from dramamuse.contrato import perfil_ativo

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    roteiro = {
        "avulso": True, "titulo": "The Bell", "criatura": "spirit", "estrutura": "encounter",
        "gancho_tela": {"texto": "NEVER RING", "imagem_frame0": "pale hand on rusted bell"},
        "cenas": [
            {"fala": "He rang the bell.", "estilo_voz": "tense",
             "imagens": [{"ancora": 0.0, "descricao": "pale hand on rusted bell"}, {"ancora": 0.5, "descricao": "dark dock"}]},
            {"fala": "Something answered.", "estilo_voz": "ominous",
             "imagens": [{"ancora": 0.0, "descricao": "wet fingers"}, {"ancora": 0.5, "descricao": "lantern over water"}]},
        ],
    }
    ct = perfil_ativo()
    estado = temas.montar_estado_roteiro(roteiro, regras=ct.regras, design=temas.design_do_roteiro(roteiro, ct))
    assert "roteiro" not in estado and "design" not in estado
    assert (estado["modo"], estado["title"], estado["creature"], estado["structure"]) == ("avulso", "The Bell", "spirit", "encounter")
    assert estado["regras"] is not None and estado["hook_pieces"]["screen_text"] == "NEVER RING"
    assert estado["scenes"] == [{"index": 1, "speech": "He rang the bell.", "estilo_voz": "tense"}, {"index": 2, "speech": "Something answered.", "estilo_voz": "ominous"}]
    v1, mutado = temas.vinculo_jev(roteiro), copy.deepcopy(roteiro)
    mutado["cenas"][1]["imagens"][1]["descricao"] = "cracked oar"
    v2 = temas.vinculo_jev(mutado)
    assert v1["estado_sha256"] == v2["estado_sha256"] and v1["regras_sha256"] != v2["regras_sha256"] and v1["roteiro_sha256"] != v2["roteiro_sha256"]


def _roteiro_simples():
    return {
        "avulso": True, "titulo": "The Bell", "criatura": "spirit", "estrutura": "encounter",
        "gancho_tela": {"texto": "NEVER RING", "imagem_frame0": "pale hand on rusted bell"},
        "cenas": [
            {"fala": "He rang the bell.", "estilo_voz": "tense",
             "imagens": [{"ancora": 0.0, "descricao": "pale hand on rusted bell"}]},
            {"fala": "Something answered.", "estilo_voz": "ominous",
             "imagens": [{"ancora": 0.0, "descricao": "wet fingers"}]},
        ],
    }


def _recibo_aprovado(roteiro):
    from dramamuse import temas
    return {"aprovado": True, "nota": 9.0, "corte": temas.CORTE_QUALIDADE_ROTEIRO,
            "vinculo": temas.vinculo_jev(roteiro)}


def test_recibo_ignora_roteiro_template_nos_dois_sentidos():
    """`roteiro_template` e metadado de experimento: nao invalida o recibo Jev.

    Episodio antigo retomado ganha a chave; entrada tem que continuar vigente.
    E um recibo emitido ja com a chave vale para o mesmo roteiro sem ela.
    """
    import copy
    from dramamuse import temas

    base = _roteiro_simples()
    meta = {"template": "modelado", "versao": "v1", "variantes": []}

    # recibo de roteiro sem a chave continua valido depois de adiciona-la
    recibo = _recibo_aprovado(base)
    com_chave = copy.deepcopy(base)
    com_chave["roteiro_template"] = meta
    assert temas.recibo_jev_valido(recibo, base) is True
    assert temas.recibo_jev_valido(recibo, com_chave) is True

    # recibo emitido com a chave vale para o roteiro sem ela
    recibo_com_chave = _recibo_aprovado(com_chave)
    assert temas.recibo_jev_valido(recibo_com_chave, com_chave) is True
    assert temas.recibo_jev_valido(recibo_com_chave, base) is True

    # os dois recibos assinam o mesmo conteudo
    assert recibo["vinculo"]["roteiro_sha256"] == recibo_com_chave["vinculo"]["roteiro_sha256"]

    # e o conteudo continua vinculado: mudar o roteiro de fato invalida
    alterado = copy.deepcopy(com_chave)
    alterado["titulo"] = "The Other Bell"
    assert temas.recibo_jev_valido(recibo_com_chave, alterado) is False

