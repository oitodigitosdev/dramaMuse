"""T3 Ficha: 3-4 fundos ilustrados por cena, direção LLM, cache e aparição tardia."""
import copy
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_ficha.py"
ROTEIRO = RAIZ / "piloto" / "ficha_exemplo.json"


def _modulo():
    spec = importlib.util.spec_from_file_location("piloto_ficha_planos", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ficha = _modulo()


def _roteiro_fundos() -> dict:
    roteiro = ficha.carregar_roteiro(ROTEIRO)
    roteiro["fundos"] = [
        "dark river bank with reeds at night",
        "muddy waterhole under dead gum trees",
        "campfire clearing beside the tent",
        "black water closing over the bank",
    ]
    for fala, indice in zip(roteiro["falas"], (0, 1, 2, 3, 3), strict=True):
        fala["fundo"] = indice
    return roteiro


def test_roteiro_novo_exige_3_a_4_fundos_distintos_e_indice_por_fala():
    roteiro = _roteiro_fundos()
    ficha.validar_roteiro(roteiro)

    for fundos in (["a", "b"], ["a", "b", "c", "d", "e"],
                   ["a", "b", "a"], ["a", "", "c"]):
        copia = copy.deepcopy(roteiro)
        copia["fundos"] = fundos
        copia["falas"][3]["fundo"] = 0
        with pytest.raises(ficha.ErroRoteiro, match="fundos"):
            ficha.validar_roteiro(copia)

    copia = copy.deepcopy(roteiro)
    copia["falas"][2]["fundo"] = 9
    with pytest.raises(ficha.ErroRoteiro, match="fundo"):
        ficha.validar_roteiro(copia)

    copia = copy.deepcopy(roteiro)
    copia["falas"][0]["fundo"] = 1
    copia["falas"][1]["fundo"] = 1
    with pytest.raises(ficha.ErroRoteiro, match="cada fundo"):
        ficha.validar_roteiro(copia)


def test_roteiro_antigo_com_um_fundo_continua_valido():
    roteiro = ficha.carregar_roteiro(ROTEIRO)
    ficha.validar_roteiro(roteiro)
    assert ficha._fundos_e_mapa(roteiro) == ([roteiro["fundo_sujeito"]], [0] * 5)


def test_previa_da_direcao_gera_3_a_4_fundos_distintos_por_fala(tmp_path):
    from dramamuse.templates import direcao

    roteiro = _roteiro_para_direcao()
    plano = direcao.montar("ficha", roteiro, tmp_path, True)
    assert 3 <= len(plano["fundos"]) <= 4
    assert len(set(plano["fundos"])) == len(plano["fundos"])
    assert len(plano["falas"]) == 5
    indices = [fala["fundo"] for fala in plano["falas"]]
    assert set(indices) == set(range(len(plano["fundos"])))
    ficha.validar_roteiro(plano)


REGRA_FALA = "Wake your brother with a hand on his shoulder."
PERGUNTA_FALA = "Which one do you let go?"


def _arte_com_fundos(**alteracoes):
    arte = {
        "criatura": {
            "nome": "The Bunyip", "origem": "Murray River", "ameaca": 4,
            "linhas": ["a", "b", "c"], "sujeito_imagem": "swamp creature",
        },
        "regra": REGRA_FALA,
        "pergunta": PERGUNTA_FALA,
        "fundos": [
            "dark river bank with reeds",
            "muddy waterhole under dead trees",
            "campfire clearing beside the tent",
        ],
        "fundo_por_fala": [0, 1, 1, 2, 2],
    }
    arte.update(alteracoes)
    return arte


def _roteiro_para_direcao() -> dict:
    import re

    falas = [f["fala"] for f in ficha.carregar_roteiro(ROTEIRO)["falas"]]
    ficha_frases = re.split(r"(?<=[.!?])\s+", falas[1])
    regra_frases = re.split(r"(?<=[.!?])\s+", falas[3])
    return {
        "titulo": "The Bunyip of the Murray River",
        "cenas": [
            {"fala": falas[0]},
            {"fala": " ".join(ficha_frases[:2])},
            {"fala": " ".join(ficha_frases[2:])},
            {"fala": falas[2]},
            {"fala": regra_frases[0]},
            {"fala": " ".join(regra_frases[1:])},
            {"fala": falas[4]},
        ],
    }


def test_direcao_llm_pede_fundos_especificos_e_valida_mapeamento(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from dramamuse.templates import direcao, ilustrado

    mensagens = []

    def completar(msgs, *a, **k):
        mensagens.extend(msgs)
        return json.dumps(_arte_com_fundos())

    monkeypatch.setattr(direcao.llm, "completar", completar)
    monkeypatch.setitem(ilustrado.PILOTOS, "ficha",
                        SimpleNamespace(validar_roteiro=ficha.validar_roteiro))

    plano = direcao.montar("ficha", _roteiro_para_direcao(), tmp_path, False)

    sistema = mensagens[0]["content"]
    for termo in ("fundos", "fundo_por_fala", "3 or 4", "empty backgrounds"):
        assert termo in sistema
    assert plano["fundos"] == _arte_com_fundos()["fundos"]
    assert plano["fundo_sujeito"] == plano["fundos"][0]
    assert [c["fundo"] for c in plano["falas"]] == [0, 1, 1, 2, 2]
    assert plano["falas"][0]["tipo"] == "abertura"
    salvo = json.loads((tmp_path / "direcao.json").read_text(encoding="utf-8"))
    assert salvo["arte"]["fundos"]

    # Cache: segunda chamada não consulta o LLM.
    chamadas = Mock(side_effect=AssertionError("não deveria chamar o LLM"))
    monkeypatch.setattr(direcao.llm, "completar", chamadas)
    assert direcao.montar("ficha", _roteiro_para_direcao(), tmp_path, False)["fundos"] == plano["fundos"]


def test_direcao_aceita_cache_antigo_sem_fundos(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from dramamuse import recuperacao
    from dramamuse.templates import direcao, ilustrado

    roteiro = _roteiro_para_direcao()
    arte = {
        "criatura": {
            "nome": "The Bunyip", "origem": "Murray River", "ameaca": 4,
            "linhas": ["a", "b", "c"], "sujeito_imagem": "swamp creature",
        },
        "regra": REGRA_FALA,
        "pergunta": PERGUNTA_FALA,
        "fundo_sujeito": "dark river",
    }
    tipos, falas = direcao._partes("ficha", roteiro["cenas"])
    dados = {"titulo": roteiro["titulo"], "falas": falas, "tipos": tipos,
             "template": "ficha", "dry_run": False}
    chave = recuperacao.impressao(dados)
    (tmp_path / "direcao.json").write_text(
        json.dumps({"chave": chave, "arte": arte}), encoding="utf-8")
    monkeypatch.setattr(direcao.llm, "completar",
                        Mock(side_effect=AssertionError("cache deveria bastar")))
    monkeypatch.setitem(ilustrado.PILOTOS, "ficha",
                        SimpleNamespace(validar_roteiro=ficha.validar_roteiro))

    plano = direcao.montar("ficha", roteiro, tmp_path, False)
    assert plano["fundo_sujeito"] == "dark river"
    assert "fundos" not in plano
    ficha.validar_roteiro(plano)


def test_direcao_recusa_fundos_repetidos_ou_mapa_incompleto(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from dramamuse.templates import direcao, ilustrado

    monkeypatch.setitem(ilustrado.PILOTOS, "ficha",
                        SimpleNamespace(validar_roteiro=ficha.validar_roteiro))
    for alteracao in (
        {"fundos": ["a", "b", "a"]},
        {"fundo_por_fala": [0, 0, 0, 0, 0]},
        {"fundo_por_fala": [0, 1, 2, 2]},
    ):
        arte = _arte_com_fundos(**alteracao)
        monkeypatch.setattr(direcao.llm, "completar",
                            Mock(return_value=json.dumps(arte)))
        with pytest.raises(ValueError, match="ficha"):
            direcao.montar("ficha", _roteiro_para_direcao(), tmp_path / str(abs(hash(str(alteracao)))), False)


def test_preparar_imagens_gera_fundos_distintos_com_cache_e_custo(tmp_path, monkeypatch):
    def gerar(sujeito, tipo, destino, _raws, **_kwargs):
        destino.write_text(ficha.prompt_do_asset(sujeito, tipo), encoding="utf-8")

    provedor = Mock(side_effect=gerar)
    monkeypatch.setattr(ficha, "_gerar_imagem_real", provedor)
    roteiro = _roteiro_fundos()
    custo = {"real_usd": 0.0, "estimado_usd": 0.0, "imagens": {}}

    assert ficha.preparar_imagens(roteiro, tmp_path, False, custo=custo) == {"geradas": 5}
    for i, sujeito in enumerate(roteiro["fundos"], start=1):
        caminho = tmp_path / "img" / f"fundo-{i:02d}.png"
        assert caminho.is_file()
        assert sujeito in caminho.read_text(encoding="utf-8")
    assert len({(tmp_path / "img" / f"fundo-{i:02d}.png").read_text()
                for i in range(1, 5)}) == 4
    assert all(chamada.kwargs.get("custo") is custo for chamada in provedor.call_args_list)
    assert provedor.call_count == 5

    assert ficha.preparar_imagens(roteiro, tmp_path, False, custo=custo) == {"geradas": 0}
    variante = copy.deepcopy(roteiro)
    variante["fundos"][2] = "snowy pine clearing"
    assert ficha.preparar_imagens(variante, tmp_path, False) == {"geradas": 1}
    assert "snowy pine clearing" in (tmp_path / "img/fundo-03.png").read_text(encoding="utf-8")
    assert provedor.call_count == 6


def test_dry_run_placeholders_de_fundos_sao_distintos(tmp_path):
    roteiro = _roteiro_fundos()
    assert ficha.preparar_imagens(roteiro, tmp_path, True) == {"geradas": 5}
    imagens = [(tmp_path / "img" / f"fundo-{i:02d}.png").read_bytes()
               for i in range(1, 5)]
    assert len(set(imagens)) == 4
    from PIL import Image

    for i in range(1, 5):
        with Image.open(tmp_path / "img" / f"fundo-{i:02d}.png") as imagem:
            assert imagem.mode == "RGB"


def test_props_dirigem_fundo_por_cena_e_validam_uso_de_todos(tmp_path):
    roteiro = _roteiro_fundos()
    narracao = {
        "duracao_s": 60.0,
        "palavras": [],
        "cenas": [
            {"inicio_s": 0, "fim_s": 10, "tipo": "abertura"},
            {"inicio_s": 10, "fim_s": 25, "tipo": "ficha"},
            {"inicio_s": 25, "fim_s": 40, "tipo": "sinais"},
            {"inicio_s": 40, "fim_s": 52, "tipo": "regra"},
            {"inicio_s": 52, "fim_s": 60, "tipo": "pergunta"},
        ],
    }
    props = ficha.montar_props(roteiro, narracao)
    ficha.validar_props(props)
    assert props["imagens"]["fundos"] == [
        f"ficha/img/fundo-{i:02d}.png" for i in range(1, 5)]
    assert props["imagens"]["fundo"] == "ficha/img/fundo-01.png"
    assert [c["fundo"] for c in props["cenas"]] == [
        "ficha/img/fundo-01.png", "ficha/img/fundo-02.png",
        "ficha/img/fundo-03.png", "ficha/img/fundo-04.png",
        "ficha/img/fundo-04.png",
    ]

    quebrado = copy.deepcopy(props)
    quebrado["cenas"][0]["fundo"] = "ficha/img/sumiu.png"
    with pytest.raises(ficha.ErroRoteiro, match="fora de"):
        ficha.validar_props(quebrado)

    sem_uso = copy.deepcopy(props)
    sem_uso["cenas"][2]["fundo"] = "ficha/img/fundo-02.png"
    with pytest.raises(ficha.ErroRoteiro, match="cada fundo"):
        ficha.validar_props(sem_uso)

    # Props antigas (sem fundos por cena) continuam válidas.
    antigas = {
        "titulo": "x", "regra": "x", "pergunta": "x",
        "narracao_mp3": "ficha/voz-ficha.mp3", "palavras": [],
        "imagens": {"criatura": "a.png", "fundo": "b.png"},
        "cenas": [{"inicio_s": 0, "fim_s": 2, "tipo": "abertura"}],
    }
    ficha.validar_props(antigas)


def test_executar_dry_run_gera_props_com_fundos_e_kit_copia_tudo(tmp_path):
    roteiro = _roteiro_fundos()
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    saida = tmp_path / "saida"
    resultado = ficha.executar(caminho, saida, dry_run=True, so_props=True)
    props = resultado["props_dados"]
    assert len(props["imagens"]["fundos"]) == 4
    assert len({c["fundo"] for c in props["cenas"]}) == 4
    for caminho_fundo in props["imagens"]["fundos"]:
        assert (saida / "img" / Path(caminho_fundo).name).is_file()

    # Kit falso com node_modules mínimo; montar_kit copia todos os fundos.
    origem = tmp_path / "kit_origem"
    (origem / "src" / "templates" / "ficha").mkdir(parents=True)
    (origem / "src" / "templates" / "ficha" / "index.ts").write_text("// kit")
    (origem / "node_modules").mkdir()
    kit = ficha.montar_kit(saida, origem)
    for i in range(1, 5):
        assert (kit / "public" / "ficha" / "img" / f"fundo-{i:02d}.png").is_file()


def test_metricas_contam_fundos_no_ilustrado():
    from dramamuse.templates import ilustrado

    props = {"cenas": [], "palavras": [],
             "imagens": {"criatura": "a", "fundo": "b",
                         "fundos": ["b", "c", "d"]}}
    metricas = ilustrado._metricas({"duracao_s": 60.0}, props, {"geradas": 4})
    assert metricas["fundos"] == 3
    assert metricas["imagens_geradas"] == 4
