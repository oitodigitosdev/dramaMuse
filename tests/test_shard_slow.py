"""Seletor da CI: divisão determinística dos testes lentos e durações medidas."""
import importlib.util
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _carregar(nome: str, caminho: Path):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ss = _carregar("shard_slow", RAIZ / "scripts" / "shard_slow.py")
ad = _carregar("atualizar_duracoes_slow", RAIZ / "scripts" / "atualizar_duracoes_slow.py")


def test_parse_shard_valido():
    assert ss.parse_shard("1/4") == (1, 4)
    assert ss.parse_shard(" 3/4 ") == (3, 4)


@pytest.mark.parametrize("valor", ["1", "0/4", "5/4", "a/b", "1/0", "1/4/2", ""])
def test_parse_shard_invalido(valor):
    with pytest.raises(ValueError):
        ss.parse_shard(valor)


def test_distribuir_uniao_exata_sem_repeticao_e_balanceada():
    nodeids = [f"tests/test_x.py::test_{i}" for i in range(12)]
    duracoes = {
        nodeids[0]: 60, nodeids[1]: 45, nodeids[2]: 40, nodeids[3]: 25,
        nodeids[4]: 20, nodeids[5]: 20, nodeids[6]: 15, nodeids[7]: 10,
        nodeids[8]: 10, nodeids[9]: 5, nodeids[10]: 5, nodeids[11]: 1,
    }
    partes = ss.distribuir(nodeids, 4, duracoes)
    assert len(partes) == 4
    todos = [nid for parte in partes for nid in parte]
    assert sorted(todos) == sorted(nodeids)
    assert len(todos) == len(set(todos))
    cargas = [sum(duracoes[nid] for nid in parte) for parte in partes]
    assert max(cargas) - min(cargas) <= max(duracoes.values())


def test_distribuir_e_deterministica_e_independe_da_ordem_de_entrada():
    nodeids = ["b::test", "a::test", "c::test", "d::test", "e::test"]
    duracoes = {"a::test": 9, "b::test": 5, "c::test": 4, "d::test": 2, "e::test": 1}
    assert ss.distribuir(nodeids, 3, duracoes) == ss.distribuir(list(reversed(nodeids)), 3, duracoes)


def test_nodeid_ausente_pesa_a_mediana_e_arquivo_ausente_pesa_um(tmp_path):
    nodeids = ["a::x", "b::x", "c::x"]
    assert ss.distribuir(nodeids, 2, {"a::x": 10, "b::x": 10}) == ss.distribuir(
        nodeids, 2, {"a::x": 10, "b::x": 10, "c::x": 10})
    assert ss.carregar_duracoes(tmp_path / "nao-existe.json") == {}
    assert ss.distribuir(nodeids, 3, {}) == [["a::x"], ["b::x"], ["c::x"]]


def test_selecionar_por_parte_cobre_tudo_sem_repetir():
    nodeids = [f"n::{i}" for i in range(17)]
    duracoes = {nid: (i % 5) + 1 for i, nid in enumerate(nodeids)}
    vistas = set()
    for parte in range(1, 6):
        escolhidos = ss.selecionar(nodeids, parte, 5, duracoes)
        assert not (vistas & escolhidos)
        vistas |= escolhidos
    assert vistas == set(nodeids)
    with pytest.raises(ValueError):
        ss.selecionar(nodeids, 6, 5, duracoes)


def test_conftest_deseleciona_as_partes_com_union_exata(monkeypatch, tmp_path):
    from types import SimpleNamespace

    conftest = _carregar("conftest_shard", RAIZ / "tests" / "conftest.py")

    class Hook:
        def __init__(self):
            self.tirados = []

        def pytest_deselected(self, items):
            self.tirados.extend(items)

    class Config:
        def __init__(self, valor):
            self.valor = valor
            self.hook = Hook()

        def getoption(self, nome):
            return self.valor if nome == "--shard" else None

    items = [SimpleNamespace(nodeid=f"tests/test_x.py::test_{i}") for i in range(10)]
    mantidos_total = []
    for parte in ("1/4", "2/4", "3/4", "4/4"):
        config = Config(parte)
        lista = list(items)
        conftest.pytest_collection_modifyitems(config, lista)
        mantidos_total.extend(item.nodeid for item in lista)
        assert not [i for i in lista if i in config.hook.tirados]
    assert sorted(mantidos_total) == sorted(i.nodeid for i in items)
    assert len(mantidos_total) == len(set(mantidos_total))


def test_conftest_shard_particiona_as_regressoes_rapidas_sem_repetir():
    """O mesmo --shard vale para o conjunto rápido (`-m "not slow"`)."""
    from types import SimpleNamespace

    conftest = _carregar("conftest_shard_rapido", RAIZ / "tests" / "conftest.py")
    rapidos = [
        f"tests/test_rapido_{arquivo}.py::test_{teste}"
        for arquivo in range(9)
        for teste in range(7)
    ]

    class Hook:
        def __init__(self):
            self.tirados = []

        def pytest_deselected(self, items):
            self.tirados.extend(items)

    class Config:
        def __init__(self, valor):
            self.valor = valor
            self.hook = Hook()

        def getoption(self, nome):
            return self.valor if nome == "--shard" else None

    vistos = []
    for parte in range(1, 5):
        config = Config(f"{parte}/4")
        items = [SimpleNamespace(nodeid=nodeid) for nodeid in rapidos]
        conftest.pytest_collection_modifyitems(config, items)
        escolhidos = [item.nodeid for item in items]
        assert escolhidos, f"parte {parte}/4 vazia"
        assert not set(escolhidos) & {item.nodeid for item in config.hook.tirados}
        vistos.extend(escolhidos)
    assert sorted(vistos) == sorted(rapidos)
    assert len(vistos) == len(set(vistos))


def test_conftest_le_a_variavel_de_ambiente(monkeypatch):
    from types import SimpleNamespace

    conftest = _carregar("conftest_shard_env", RAIZ / "tests" / "conftest.py")
    monkeypatch.setenv("DRAMAMUSE_SHARD", "2/2")

    class Hook:
        tirados: list = []

        def pytest_deselected(self, items):
            self.tirados.extend(items)

    class Config:
        def __init__(self):
            self.hook = Hook()

        def getoption(self, nome):
            return None

    items = [SimpleNamespace(nodeid=f"tests/test_y.py::test_{i}") for i in range(6)]
    config = Config()
    conftest.pytest_collection_modifyitems(config, items)
    assert 0 < len(items) < 6
    assert len(items) + len(config.hook.tirados) == 6


def test_conftest_shard_invalido_e_erro_de_uso(monkeypatch):
    from types import SimpleNamespace

    conftest = _carregar("conftest_shard_erro", RAIZ / "tests" / "conftest.py")

    class Config:
        hook = SimpleNamespace(pytest_deselected=lambda **_kwargs: None)

        def getoption(self, nome):
            return "0/4" if nome == "--shard" else None

    with pytest.raises(pytest.UsageError):
        conftest.pytest_collection_modifyitems(
            Config(), [SimpleNamespace(nodeid="tests/test_x.py::test_1")])


def test_atualizar_duracoes_le_junit_e_soma_repetidos(tmp_path):
    junit = tmp_path / "junit.xml"
    junit.write_text(
        "<testsuites><testsuite>"
        '<testcase file="tests/test_verificar.py" name="test_a" time="31.4"/>'
        '<testcase file="tests/test_verificar.py" name="test_a" time="30.6"/>'
        '<testcase classname="tests.test_capa" name="test_b" time="12.2"/>'
        '<testcase file="tests/test_capa.py" name="test_sem_tempo" time="0"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    destino = tmp_path / "duracoes.json"
    assert ad.main([str(junit), "--destino", str(destino)]) == 0
    dados = json.loads(destino.read_text(encoding="utf-8"))
    assert dados["tests/test_verificar.py::test_a"] == pytest.approx(62.0)
    assert dados["tests/test_capa.py::test_b"] == pytest.approx(12.2)
    assert "tests/test_capa.py::test_sem_tempo" not in dados


def test_atualizar_duracoes_medido_vence_e_nao_medido_recebe_a_mediana(tmp_path):
    junit = tmp_path / "junit.xml"
    junit.write_text(
        "<testsuites><testsuite>"
        '<testcase file="tests/test_a.py" name="test_medido_lento" time="100"/>'
        '<testcase file="tests/test_a.py" name="test_medido_rapido" time="40"/>'
        '<testcase file="tests/test_a.py" name="test_novo" time="60"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    existentes = {
        # Medidos: o json antigo é ignorado.
        "tests/test_a.py::test_medido_lento": 20,
        "tests/test_a.py::test_medido_rapido": 20,
        # Não medido nesta execução: recebe a mediana dos medidos (60).
        "tests/test_verificar.py::test_nao_medido": 25,
    }
    resultado = ad.atualizar([junit], tmp_path / "nao-escreve.json", existentes=existentes)
    assert resultado["tests/test_a.py::test_medido_lento"] == pytest.approx(100.0)
    assert resultado["tests/test_a.py::test_medido_rapido"] == pytest.approx(40.0)
    assert resultado["tests/test_a.py::test_novo"] == pytest.approx(60.0)
    assert resultado["tests/test_verificar.py::test_nao_medido"] == pytest.approx(60.0)
