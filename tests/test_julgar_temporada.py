"""CLI de julgamento da temporada: recusa E11-E15, fabrica o E16 e regera so quem falha.

Tudo offline: `juizes_llm.julgar_episodio`, `reescrever_guiado` e `julgar_arco`
sao mockados; nenhum teste abre socket, chama provider ou publica. A pasta da
temporada e sempre um tmp_path: nada e escrito nela.
"""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

from dramamuse import juizes_llm

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "julgar_temporada.py"


def carregar_script():
    spec = importlib.util.spec_from_file_location("julgar_temporada", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def cli():
    return carregar_script()


def notas_ok():
    return [
        {"nome": "gancho_3s", "ok": True, "nota": 8, "motivo": "cold open",
         "evidencia": "The vine waits.", "detalhe": "nota 8"},
        {"nome": "reviravolta", "ok": True, "nota": 8, "motivo": "no fim",
         "evidencia": "The truck was gone.", "detalhe": "nota 8"},
        {"nome": "loop_aberto", "ok": True, "nota": 8, "motivo": "um fio",
         "evidencia": "The footprints still face the vine.", "detalhe": "nota 8"},
        {"nome": "autenticidade_youtube", "ok": True, "nota": 8,
         "motivo": "esqueleto proprio", "evidencia": "Rule one.", "detalhe": "nota 8"},
    ]


def juiz_ok(roteiro, anterior="", seguinte=None, anteriores=None, **kwargs):
    return {"ok": True, "notas": notas_ok(), "problemas": []}


ARCO_RECEBIDO: list[int] = []


def arco_ok(lote, canon="", **kwargs):
    ARCO_RECEBIDO.append(len(lote))
    return {"ok": True, "notas": [{"nome": "coerencia_arco", "ok": True,
                                   "nota": 8, "motivo": "um fio avanca",
                                   "evidencia": "the vine", "detalhe": "nota 8"}],
            "problemas": []}


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    """Nenhum teste desta CLI pode chegar no provider de verdade."""
    ARCO_RECEBIDO.clear()
    monkeypatch.setattr(juizes_llm, "julgar_arco", arco_ok)


def test_recusa_intervalo_que_inclui_11_a_15(tmp_path, cli, capsys):
    saida = tmp_path / "notas.md"
    codigo = cli.main([
        "--de", "10", "--ate", "16",
        "--saida", str(saida), "--pasta", str(tmp_path / "temporada"),
    ])
    assert codigo == 2
    assert "E11-E15 congelados; nao julgo nem regenero" in capsys.readouterr().err
    assert not saida.exists()


def test_e16_sem_arquivo_usa_a_fabrica_e_nao_escreve_na_pasta(
        tmp_path, cli, monkeypatch):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    antes = {p.name: p.read_bytes() for p in pasta.iterdir()}

    def proibido(*args, **kwargs):
        raise AssertionError("quem passa nao pode ser regerado")

    monkeypatch.setattr(juizes_llm, "julgar_episodio", juiz_ok)
    monkeypatch.setattr(juizes_llm, "reescrever_guiado", proibido)
    saida = tmp_path / "notas.md"
    codigo = cli.main([
        "--de", "16", "--ate", "16",
        "--saida", str(saida), "--pasta", str(pasta),
        "--roteiros-saida", str(tmp_path / "regerados"),
    ])
    assert codigo == 0
    texto = saida.read_text(encoding="utf-8")
    assert "| E16 | fabrica | PASS | 8 | 8 | 8 | 8 | PASS | 0 | PASS |" in texto
    assert "s01e15.md nao abriu" in texto
    assert {p.name: p.read_bytes() for p in pasta.iterdir()} == antes
    assert not (tmp_path / "regerados").exists()


def test_quem_passa_nao_e_regerado_e_quem_falha_regera_no_maximo_2(
        tmp_path, cli, monkeypatch):
    julgamentos = {16: 0, 17: 0}
    regeracoes = {16: 0, 17: 0}

    def julgar(roteiro, anterior="", seguinte=None, anteriores=None, **kwargs):
        n = int(roteiro["episodio"])
        julgamentos[n] += 1
        if n == 16:
            return {"ok": False, "notas": notas_ok()[:1],
                    "problemas": ["gancho_3s: nota 4 (minimo 7)"]}
        return juiz_ok(roteiro, anterior, seguinte, anteriores)

    def reescrever(roteiro, problemas, **kwargs):
        n = int(roteiro["episodio"])
        regeracoes[n] += 1
        assert problemas, "a reescrita precisa do motivo"
        return copy.deepcopy(roteiro)

    monkeypatch.setattr(juizes_llm, "julgar_episodio", julgar)
    monkeypatch.setattr(juizes_llm, "reescrever_guiado", reescrever)
    saida = tmp_path / "notas.md"
    codigo = cli.main([
        "--de", "16", "--ate", "17",
        "--saida", str(saida), "--pasta", str(tmp_path / "temporada"),
        "--roteiros-saida", str(tmp_path / "regerados"),
        "--max-regeracoes", "2",
    ])
    assert codigo == 0
    assert julgamentos == {16: 3, 17: 1}
    assert regeracoes == {16: 2, 17: 0}
    # o arco LLM julga o lote inteiro (2), nao so quem passou (1)
    assert ARCO_RECEBIDO == [2]
    texto = saida.read_text(encoding="utf-8")
    assert "| E16 | fabrica | PASS | 8 | — | — | — | PASS | 2 | FAIL |" in texto
    assert "| E17 | fabrica | PASS | 8 | 8 | 8 | 8 | PASS | 0 | PASS |" in texto
    gravado = json.loads((tmp_path / "regerados" / "s01e16.json").read_text(
        encoding="utf-8"))
    assert gravado["episodio"] == 16


def test_gancho_do_e15_vem_da_narracao_do_arquivo_no_ar(tmp_path, cli, monkeypatch):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e15.md").write_text(
        "# S01E15\n\n### Narração EN contínua (para TTS / app)\n\n"
        "```\nI dug the same man three graves. "
        "That was the first tape with no sender. "
        "Under the gravedigger's voice, something was whistling.\n```\n",
        encoding="utf-8")
    monkeypatch.setattr(juizes_llm, "julgar_episodio", juiz_ok)
    monkeypatch.setattr(juizes_llm, "reescrever_guiado",
                        lambda *a, **k: pytest.fail("nao pode regerar"))
    saida = tmp_path / "notas.md"
    codigo = cli.main([
        "--de", "16", "--ate", "16",
        "--saida", str(saida), "--pasta", str(pasta),
        "--roteiros-saida", str(tmp_path / "regerados"),
    ])
    assert codigo == 0
    texto = saida.read_text(encoding="utf-8")
    assert ("That was the first tape with no sender. Under the gravedigger's "
            "voice, something was whistling.") in texto
    assert str(pasta / "s01e15.md") in texto
    assert "narracao final do arquivo" in texto
