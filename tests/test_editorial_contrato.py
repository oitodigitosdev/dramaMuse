"""Contrato editorial sintético pelo pipeline público, sem rede nem mídia."""
import copy
import json
import socket
from pathlib import Path

import pytest
import requests

from dramamuse import llm, minimax, musica, pipeline, render, temas

FIXTURES = Path(__file__).parent / "fixtures" / "editorial"
CORPUS = json.loads((FIXTURES / "corpus.v1.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def proibido(*args, **kwargs):
        pytest.fail("efeito externo proibido no contrato editorial")

    monkeypatch.setattr(socket.socket, "connect", proibido)
    monkeypatch.setattr(socket.socket, "connect_ex", proibido)
    monkeypatch.setattr(socket, "create_connection", proibido)
    monkeypatch.setattr(requests.sessions.Session, "request", proibido)
    monkeypatch.setattr(llm, "_chamar_llm", proibido)
    monkeypatch.setattr(minimax, "gerar_imagem", proibido)
    # A escolha da trilha e leitura local (sem rede) e roda antes do TTS; sem
    # faixa, o caso segue ate a fronteira que ele testa. Baixar biblioteca nao.
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)
    monkeypatch.setattr(musica, "garantir", proibido)
    monkeypatch.setattr(render, "montar", proibido)
    monkeypatch.setattr(render, "montar_tomadas", proibido)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", "0")
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_BASE", "https://editorial.invalid/v1")
    monkeypatch.setenv("TYPESAFE_MODELO", "jev-fixture")


def roteiro():
    return json.loads((FIXTURES / CORPUS["roteiro"]).read_text(encoding="utf-8"))


@pytest.mark.parametrize("caso", CORPUS["casos"], ids=lambda caso: caso["id"])
def test_corpus_pelo_pipeline_publico(caso, monkeypatch, tmp_path, tentativa):
    dados = roteiro()
    geracoes, julgamentos, tts = [], [], []

    def gerar(*args, **kwargs):
        geracoes.append(args)
        return json.dumps(dados, ensure_ascii=False)

    class Resposta:
        def raise_for_status(self):
            pass

        def json(self):
            if "resposta_arquivo" in caso:
                return json.loads((FIXTURES / caso["resposta_arquivo"]).read_text(encoding="utf-8"))
            respostas = copy.deepcopy(caso["respostas"][len(julgamentos) - 1])
            if isinstance(respostas, dict):
                respostas["gancho"] = {"type": "score", "score": 9}
            return {"answers": respostas}

    def consultar(url, **kwargs):
        julgamentos.append(kwargs["json"])
        assert url == "https://editorial.invalid/v1/systemone"
        assert kwargs["json"]["state"]["hook"] == dados["cenas"][0]["fala"]
        assert set(kwargs["json"]["questions"]) == {"qualidade", "gancho", *temas.BEATS_ROTEIRO}
        return Resposta()

    def narrar(*args, **kwargs):
        tts.append(args)
        raise RuntimeError("fronteira TTS offline")

    monkeypatch.setattr(llm, "_chamar_llm", gerar)
    monkeypatch.setattr(requests, "post", consultar)
    monkeypatch.setattr(pipeline, "narrar", narrar)
    pasta = tmp_path / "tema"
    if caso["modo"] == "recibo":
        monkeypatch.delenv("TYPESAFE_API_KEY")
        if caso["recibo"] is not None:
            dados["narracao"] = " ".join(c["fala"] for c in dados["cenas"])
            dados["jev"] = copy.deepcopy(caso["recibo"])
            if "vincular" in caso:
                dados["jev"]["vinculo"] = temas.vinculo_jev(dados, caso["vincular"] == "dry-run")
        pasta.mkdir()
        (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")

    with pytest.raises(RuntimeError, match=caso["erro"]):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=caso["modo"] == "recibo")

    assert bool(tts) is caso["atinge_tts"]
    assert len(julgamentos) == caso["julgamentos"]
    assert len(geracoes) == (caso["julgamentos"] if caso["modo"] == "geracao" else 0)
    if "roteiro.json" in tentativa:
        salvo = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    else:
        salvo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    if caso["modo"] == "geracao":
        assert salvo["jev"]["aprovado"] is caso["atinge_tts"]
        assert salvo["jev"]["tentativa"] == caso["julgamentos"]
        assert salvo["jev"]["corte"] == 8
        assert salvo["jev"]["nota"] == caso.get("nota")
        post = tentativa["post.md"].decode("utf-8")
        assert f"Status: {'aprovado' if caso['atinge_tts'] else 'reprovado'}" in post
        if caso["id"] == "conflito-publish-rewrite":
            assert "publish_ready=0.99, needs_rewrite=0.99" in post
    assert not (pasta / "short.mp4").exists()
    assert not (pasta / "manifesto.json").exists()


@pytest.mark.parametrize("campo", ["nota", "corte", "aprovado", "vinculo", "regras_v1"])
def test_recibo_com_campo_ausente_nao_autoriza(campo, monkeypatch, tmp_path):
    dados = roteiro()
    dados["jev"] = {"nota": 9.0, "corte": 8, "aprovado": True,
                    "vinculo": temas.vinculo_jev(dados)}
    if campo == "regras_v1":
        dados["jev"]["vinculo"]["regras_sha256"] = "02b3f4acc727c786f493e7c0e16410a46f77e09a69e8c86d922484426e733aa8"
    else:
        del dados["jev"][campo]
    assert temas.recibo_jev_valido(dados["jev"], dados) is False
    pasta = tmp_path / "tema"
    pasta.mkdir()
    (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")
    monkeypatch.setattr(pipeline, "narrar", lambda *a, **k: pytest.fail("recibo incompleto atingiu TTS"))
    with pytest.raises(RuntimeError, match="recibo Jev ausente, invalido ou obsoleto"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)


def test_simulacao_explicita_nao_vale_como_recibo_real(monkeypatch):
    dados = roteiro()
    nota, motivo = temas.julgar_roteiro(dados, dry_run=True)
    assert (nota, motivo) == (9.0, "dry-run: Jev skipped")
    dados["jev"] = {"nota": nota, "corte": 8, "aprovado": True,
                    "vinculo": temas.vinculo_jev(dados, dry_run=True)}
    assert temas.recibo_jev_valido(dados["jev"], dados, dry_run=True) is True
    assert temas.recibo_jev_valido(dados["jev"], dados, dry_run=False) is False
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", "1")
    with pytest.raises(RuntimeError, match="execucao real recusada"):
        temas.julgar_roteiro(dados)


@pytest.mark.parametrize("nota, esperado", [(7.94, False), (7.96, True), (8.0, True)])
def test_corte_atual_na_casa_do_log(nota, esperado):
    assert temas.CORTE_QUALIDADE_ROTEIRO == 8.0
    assert temas.passa_corte(nota) is esperado
