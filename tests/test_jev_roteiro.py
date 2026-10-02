"""Jev julga o roteiro pronto antes de TTS, imagem, musica, render e publish.

Nao gasta Jev, MiniMax, Gemini nem TTS: consultar_jev e a sintese sao mocks.
"""
import json

import pytest

from dramamuse import pipeline
from dramamuse.temas import (
    CORTE_QUALIDADE_ROTEIRO,
    CRITERIOS_QUALIDADE_ROTEIRO,
    mapear_nota_0_a_10,
)


def _legenda():
    return {str(i): CRITERIOS_QUALIDADE_ROTEIRO[i] for i in range(10)}


def _resposta(score):
    return {"qualidade": {"type": "score", "score": score, "legend": _legenda()}}


def test_mapeia_score_do_jev_para_0_a_10():
    assert CORTE_QUALIDADE_ROTEIRO == 8.0
    assert len(CRITERIOS_QUALIDADE_ROTEIRO) == 10
    nota, motivo = mapear_nota_0_a_10(_resposta(9))
    assert nota == 10.0
    assert "sem ressalva" in motivo
    nota, _ = mapear_nota_0_a_10(_resposta(0))
    assert nota == 0.0
    # 7.2 / 9 * 10 = 8.0: corte exato passa; 7.1 fica abaixo
    assert mapear_nota_0_a_10(_resposta(7.2))[0] == 8.0
    assert mapear_nota_0_a_10(_resposta(7.1))[0] < 8
    assert mapear_nota_0_a_10({"qualidade": {"type": "noul", "noul": 0.8}})[0] == 8.0
    assert mapear_nota_0_a_10(8.5)[0] == 8.5
    assert mapear_nota_0_a_10({"qualidade": {"type": "score", "score": "8"}})[0] == pytest.approx(8.89, abs=0.01)
    assert mapear_nota_0_a_10({"qualidade": {}}) == (0.0, "resposta do Jev sem nota numerica")


def _roteiro_json(palavras_por_cena=22):
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": " ".join(["noite"] * palavras_por_cena),
                  "prompt_imagem": "a 40-year-old man"}] * 6,
    })


def _tts_falso(chamadas):
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        chamadas.append(ritmo)
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}
    return sintetizar


def _preparar(monkeypatch, tmp_path, notas):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    pedidos, estados, imagens, tts_calls = [], [], [], []

    def llm_falso(base, model, chave, mensagens):
        pedidos.append(mensagens)
        return _roteiro_json()

    def jev_falso(estado, perguntas):
        estados.append(estado)
        assert isinstance(estado, str) and "noite" in estado
        assert perguntas["qualidade"]["type"] == "score"
        return _resposta(notas[len(estados) - 1])

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a) or (_ for _ in ()).throw(
        RuntimeError("chegou na imagem")))
    return pedidos, estados, imagens, tts_calls


def test_nota_8_segue_para_tts_e_imagem(monkeypatch, tmp_path):
    from dramamuse import minimax
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [7.2])

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 1
    assert len(estados) == 1
    assert mapear_nota_0_a_10(_resposta(7.2))[0] >= 8
    assert tts_calls
    assert imagens


def test_passa_na_primeira_tentativa(monkeypatch, tmp_path):
    from dramamuse import minimax
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [9])

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 1
    assert len(estados) == 1
    assert tts_calls
    assert imagens


def test_passa_na_terceira_tentativa(monkeypatch, tmp_path):
    from dramamuse import minimax
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [0, 4, 9])

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 3
    assert [round(mapear_nota_0_a_10(_resposta(s))[0], 2) for s in (0, 4, 9)][2] == 10.0
    assert tts_calls and imagens
    assert "impublicavel" in pedidos[1][-1]["content"]
    assert "mediano" in pedidos[2][-1]["content"]
    assert "minimo 8" in pedidos[1][-1]["content"]
    pasta = tmp_path / "tema"
    post = (pasta / "post.md").read_text(encoding="utf-8")
    assert "Jev:" in post
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["nota"] == 10.0
    assert roteiro["jev"]["aprovado"] is True


def test_tres_reprovacoes_param_antes_de_tts_e_imagem(monkeypatch, tmp_path):
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [1, 3, 6])
    with pytest.raises(RuntimeError, match=r"roteiro reprovado pelo Jev: 6\.7/10 apos 3 tentativas"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 3
    assert len(estados) == 3
    assert tts_calls == []
    assert imagens == []
    post = (tmp_path / "tema" / "post.md").read_text(encoding="utf-8")
    assert "6.7/10" in post
    assert "reprovado" in post
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["aprovado"] is False


def test_abaixo_de_8_nao_chama_tts_nem_imagem_na_primeira(monkeypatch, tmp_path):
    """A primeira nota < 8 nao pode gastar midia; so a terceira aprovada gastaria."""
    _, _, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [5, 5, 5])
    with pytest.raises(RuntimeError, match="apos 3 tentativas"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert tts_calls == []
    assert imagens == []


def test_sem_chave_nao_passa_e_nao_chama_o_jev(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    chamadas = []
    tts_calls, imagens = [], []
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a: _roteiro_json())
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="TYPESAFE_API_KEY ausente"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert chamadas == []
    assert tts_calls == []
    assert imagens == []
    post = (tmp_path / "tema" / "post.md").read_text(encoding="utf-8")
    assert "TYPESAFE_API_KEY ausente" in post
    assert "reprovado" in post


def test_reprovado_deixa_o_tema_na_cabeca_da_fila(monkeypatch, tmp_path):
    from dramamuse import llm, temas
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a: _roteiro_json())
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: _resposta(1))
    fila = tmp_path / "temas.txt"
    fila.write_text("tema da fila\noutro tema\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="reprovado pelo Jev"):
        pipeline.rodar_lote(str(fila), str(tmp_path / "out"))
    assert fila.read_text(encoding="utf-8").splitlines()[0] == "tema da fila"


def test_fila_de_temas_sem_chave_continua_heuristica(monkeypatch):
    """O filtro da fila nao muda: sem chave ainda cai na heuristica local."""
    from dramamuse.temas import avaliar
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    nota, motivos = avaliar("tema qualquer de teste", [])
    assert nota == 0.75
    assert motivos == []
