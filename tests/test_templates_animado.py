"""Adaptador do T2 animado: mínimo do EN, retry e props sem render.

Tudo offline: o dry-run monta o mínimo por código e o piloto usa placeholders.
Nenhuma chamada de LLM real, nenhum render de vídeo, nenhum Node.
"""
import json
from pathlib import Path

import pytest

from dramamuse import llm
from dramamuse import recuperacao
from dramamuse.templates import animado

RAIZ = Path(__file__).resolve().parents[1]


def _roteiro() -> dict:
    return {
        "titulo": "The Night Bus",
        "cenas": [
            {"fala": "I took the night shift on the river road."},
            {"fala": "Then a woman in a white dress waved for me to stop."},
            {"fala": "I did not stop, and I never drove that route again."},
        ],
    }


def _minimo_para_llm() -> dict:
    """Mínimo do dry-run sem os campos que o adaptador readiciona."""
    minimo = animado.montar_minimo(_roteiro(), dry_run=True)
    for chave in ("template", "perfil", "formato"):
        minimo.pop(chave)
    return minimo


def _falas(dados: dict) -> str:
    return " ".join(c["fala"] for c in dados["cenas"])


def test_dry_run_monta_minimo_valido_e_preserva_as_falas():
    roteiro = _roteiro()
    minimo = animado.montar_minimo(roteiro, dry_run=True)

    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert minimo["formato"] == "minimo"
    assert minimo["perfil"] == "en_folclore"
    assert Path(minimo["template"]).is_absolute()
    assert Path(minimo["template"]).name == "template_animado.json"
    assert minimo["titulo"] == "The Night Bus"

    # uma cena por fala, palavras intactas
    assert [c["fala"] for c in minimo["cenas"]] == [
        c["fala"] for c in roteiro["cenas"]]
    assert _falas(minimo) == _falas(roteiro)
    assert minimo["cenas"][0]["momento"] == "gancho"
    assert minimo["cenas"][-1]["momento"] == "fim"

    papeis = [a["papel"] for a in minimo["assets"]]
    assert "monstro" in papeis
    assert any(a["tipo"] == "fundo" for a in minimo["assets"])


def test_dry_run_com_uma_cena_so_nao_quebra():
    roteiro = {"titulo": "One", "cenas": [{"fala": "Just one line here."}]}
    minimo = animado.montar_minimo(roteiro, dry_run=True)
    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert len(minimo["cenas"]) == 1
    assert minimo["cenas"][0]["momento"] == "gancho"


def test_parse_tolerante_a_cercas(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    respostas = ["```json\n" + json.dumps(valido) + "\n```"]
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return respostas[len(chamadas) - 1]

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(roteiro, dry_run=False)

    assert len(chamadas) == 1
    papeis = [m["role"] for m in chamadas[0]]
    assert papeis[:2] == ["system", "user"]
    assert "SOLVED EXAMPLE" in chamadas[0][1]["content"]
    # as constantes do piloto entram no prompt
    assert "gancho" in chamadas[0][1]["content"]
    assert str(animado.MAX_IMAGENS) in chamadas[0][1]["content"]

    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert minimo["template"] == str(
        (RAIZ / "piloto" / "template_animado.json").resolve())
    assert minimo["formato"] == "minimo"
    assert minimo["perfil"] == "en_folclore"
    assert _falas(minimo) == _falas(roteiro)


def test_reprovacao_ganha_uma_correcao(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    invalido = json.loads(json.dumps(valido))
    # fundo inexistente: _validar_roteiro_minimo reprova
    invalido["cenas"][0]["fundo"] = "bg_que_nao_existe"
    respostas = [json.dumps(invalido), json.dumps(valido)]
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return respostas[len(chamadas) - 1]

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(roteiro, dry_run=False)

    assert len(chamadas) == 2
    # a segunda chamada leva o assistant anterior e o erro devolvido
    assert chamadas[1][2]["role"] == "assistant"
    assert "bg_que_nao_existe" in chamadas[1][3]["content"]
    assert _falas(minimo) == _falas(roteiro)


def test_reprovacao_dupla_levanta_permanente(monkeypatch):
    valido = _minimo_para_llm()
    invalido = json.loads(json.dumps(valido))
    invalido["cenas"][0]["fundo"] = "bg_que_nao_existe"
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(invalido)

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente):
        animado.montar_minimo(_roteiro(), dry_run=False)
    # duas tentativas, nunca uma terceira
    assert len(chamadas) == 2


def test_falas_divergentes_levantam_permanente(monkeypatch):
    roteiro = _roteiro()
    divergente = _minimo_para_llm()
    divergente["cenas"][1]["fala"] = "Something entirely different."
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(divergente)

    monkeypatch.setattr(llm, "completar", completar)
    with pytest.raises(recuperacao.Permanente):
        animado.montar_minimo(roteiro, dry_run=False)
    assert len(chamadas) == 2


def test_montar_minimo_reusa_roteiro_minimo_salvo_quando_falas_batem(tmp_path, monkeypatch):
    roteiro = _roteiro()
    salvo = animado.montar_minimo(roteiro, dry_run=True)
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(salvo), encoding="utf-8")

    def proibido(mensagens):
        raise AssertionError("LLM não deveria ser chamado na retomada")

    monkeypatch.setattr(llm, "completar", proibido)
    reusado = animado.montar_minimo(roteiro, dry_run=False, pasta=str(tmp_path))

    assert _falas(reusado) == _falas(roteiro)
    assert reusado["cenas"] == salvo["cenas"]


def test_montar_minimo_ignora_salvo_com_falas_de_outro_roteiro(tmp_path, monkeypatch):
    salvo = animado.montar_minimo(_roteiro(), dry_run=True)
    pasta_t2 = tmp_path / "t2"
    pasta_t2.mkdir()
    (pasta_t2 / "roteiro_minimo.json").write_text(
        json.dumps(salvo), encoding="utf-8")

    novo = _roteiro()
    novo["cenas"][0]["fala"] = "A completely different opening line."
    chamadas = []

    def completar(mensagens):
        chamadas.append(mensagens)
        return json.dumps(animado._minimo_dry_run(novo))

    monkeypatch.setattr(llm, "completar", completar)
    minimo = animado.montar_minimo(novo, dry_run=False, pasta=str(tmp_path))

    assert len(chamadas) == 1
    assert _falas(minimo) == _falas(novo)


def test_fala_longa_pode_ser_dividida_sem_mudar_palavras(monkeypatch):
    roteiro = _roteiro()
    valido = _minimo_para_llm()
    # divide a 1ª fala em duas cenas: concatenação continua igual
    palavras = roteiro["cenas"][0]["fala"].split()
    valido["cenas"][0]["fala"] = " ".join(palavras[:3])
    valido["cenas"].insert(1, {
        "id": "c01b",
        "fala": " ".join(palavras[3:]),
        "fundo": valido["cenas"][0]["fundo"],
        "presentes": [],
    })
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps(valido))

    minimo = animado.montar_minimo(roteiro, dry_run=False)
    assert _falas(minimo) == _falas(roteiro)
    assert len(minimo["cenas"]) == 4


def test_renderizar_animado_so_props_offline(tmp_path, monkeypatch):
    monkeypatch.setenv(animado.ENV_SO_PROPS, "1")
    # pastas vazias (donas do pipeline); o piloto cai nos placeholders
    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(tmp_path / "mascote"))
    monkeypatch.setenv(animado.ENV_SFX_DIR, str(tmp_path / "sfx"))

    resultado = animado.renderizar_animado(
        str(tmp_path), _roteiro(), dry_run=True)

    assert resultado["so_props"] is True
    assert resultado["renderer"] == "remotion_t2"
    assert resultado["template"] == "animado"
    assert resultado["metricas"]["cenas"] == 3
    assert resultado["metricas"]["duracao_s"] > 0

    minimo = json.loads(
        (tmp_path / "t2" / "roteiro_minimo.json").read_text(encoding="utf-8"))
    animado.PILOTO._validar_roteiro_minimo(minimo)
    assert _falas(minimo) == _falas(_roteiro())
    assert Path(minimo["template"]).is_absolute()

    assert (tmp_path / "t2" / "props_recortes.json").is_file()
    assert not (tmp_path / "short.mp4").exists()
