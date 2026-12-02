"""Jev julga o roteiro pronto antes de TTS, imagem, musica, render e publish.

Nao gasta Jev, MiniMax, Gemini nem TTS: consultar_jev e a sintese sao mocks.
"""
import json
from pathlib import Path

import pytest

from dramamuse import pipeline, recuperacao
from dramamuse.temas import (
    CORTE_QUALIDADE_ROTEIRO,
    CRITERIOS_QUALIDADE_ROTEIRO,
    mapear_nota_0_a_10,
    nota_julgada,
    passa_corte,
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
    assert "without reservation" in motivo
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
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        chamadas.append(ritmo)
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}
    return sintetizar


def _preparar(monkeypatch, tmp_path, notas):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    pedidos, estados, imagens, tts_calls = [], [], [], []

    def llm_falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return _roteiro_json()

    def jev_falso(estado, perguntas):
        if "humor" in perguntas:  # a trilha e escolhida (e validada) antes do TTS
            return {"humor": {"choice": "noturno_neutro"}}
        estados.append(estado)
        assert isinstance(estado, dict)
        assert "hook" in estado and "cliffhanger" in estado
        assert "noite" in estado["hook"] or any(
            "noite" in (s.get("speech") or "") for s in estado.get("scenes") or [])
        assert perguntas["qualidade"]["type"] == "score"
        assert all(
            ord(c) < 128 or c in "—–" for c in perguntas["qualidade"]["instructions"])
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


def test_passa_na_terceira_tentativa(monkeypatch, tmp_path, tentativa):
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
    assert "incoherent story" in pedidos[1][-1]["content"]
    assert "average" in pedidos[2][-1]["content"]
    assert "minimo 8" in pedidos[1][-1]["content"]
    pasta = tmp_path / "tema"
    assert "post.md" not in tentativa
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 10.0
    assert roteiro["jev"]["aprovado"] is True


def test_tres_reprovacoes_param_antes_de_tts_e_imagem(monkeypatch, tmp_path, tentativa):
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [1, 3, 6])
    with pytest.raises(RuntimeError, match=r"roteiro reprovado pelo Jev: 6\.7/10 apos 2 correcoes"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 3
    assert len(estados) == 3
    assert tts_calls == []
    assert imagens == []
    assert "post.md" not in tentativa
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["aprovado"] is False


def test_abaixo_de_8_nao_chama_tts_nem_imagem_na_primeira(monkeypatch, tmp_path):
    """A primeira nota < 8 nao pode gastar midia; so a terceira aprovada gastaria."""
    _, _, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [5, 5, 5])
    with pytest.raises(RuntimeError, match="apos 2 correcoes"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert tts_calls == []
    assert imagens == []


def test_sem_chave_nao_passa_e_nao_chama_o_jev(monkeypatch, tmp_path, tentativa):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    chamadas = []
    tts_calls, imagens = [], []
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_json())
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="TYPESAFE_API_KEY ausente"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert chamadas == []
    assert tts_calls == []
    assert imagens == []
    if tentativa:
        assert "post.md" not in tentativa
        recibo = json.loads(tentativa["roteiro.json"].decode("utf-8"))["jev"]
        assert "TYPESAFE_API_KEY ausente" in recibo["motivo"]
        assert recibo["aprovado"] is False


def test_reprovado_deixa_o_tema_na_cabeca_da_fila(monkeypatch, tmp_path):
    from dramamuse import llm, temas
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_json())
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: _resposta(1))
    fila = tmp_path / "temas.txt"
    fila.write_text("tema da fila\noutro tema\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="reprovado pelo Jev"):
        pipeline.rodar_lote(str(fila), str(tmp_path / "out"))
    assert fila.read_text(encoding="utf-8").splitlines()[0] == "tema da fila"


def _gravar_roteiro(tmp_path, jev="omitir"):
    pasta = tmp_path / "tema"
    pasta.mkdir()
    dados = json.loads(_roteiro_json())
    if jev != "omitir":
        dados["jev"] = jev
    (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")
    return pasta


def test_reaproveitar_nota_abaixo_de_8_nao_narra_nem_julga_de_novo(monkeypatch, tmp_path):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path, {"nota": 6.7, "motivo": "fraco", "tentativa": 3, "aprovado": False})
    jev_calls, tts_calls, imagens = [], [], []
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: jev_calls.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="reaproveitar nao narra"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert jev_calls == []
    assert tts_calls == []
    assert imagens == []


def test_reaproveitar_aprovado_falso_com_nota_alta_nao_segue(monkeypatch, tmp_path):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path, {"nota": 9.0, "motivo": "x", "tentativa": 1, "aprovado": False})
    tts_calls = []
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("nao deveria julgar de novo")))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="9.0/10"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert tts_calls == []


def test_reaproveitar_sem_nota_reprova_antes_de_tts(monkeypatch, tmp_path, tentativa):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path, None)
    tts_calls, imagens = [], []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (5.0, "fraco"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match=r"5\.0/10"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert tts_calls == []
    assert imagens == []
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["aprovado"] is False
    assert roteiro["jev"]["nota"] == 5.0


def test_reaproveitar_sem_nota_aprovado_so_entao_narra(monkeypatch, tmp_path, tentativa):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path)  # sem chave jev
    tts_calls, imagens = [], []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (8.5, "ok"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert tts_calls
    assert imagens
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 8.5
    assert roteiro["jev"]["aprovado"] is True


def test_reaproveitar_sem_chave_nao_passa(monkeypatch, tmp_path):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    chamadas, tts_calls, imagens = [], [], []
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="TYPESAFE_API_KEY ausente"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert chamadas == []
    assert tts_calls == []
    assert imagens == []


def test_reaproveitar_nota_8_legada_recusa_sem_novo_julgamento(monkeypatch, tmp_path):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path, {"nota": 8.0, "motivo": "ok", "tentativa": 2, "aprovado": True})
    jev_calls, tts_calls, imagens = [], [], []
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: jev_calls.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError) as exc:
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert str(exc.value) == _ERRO_RECIBO
    assert jev_calls == []
    assert tts_calls == []
    assert imagens == []


def test_terceira_aprovacao_julga_reescrita_de_duracao_antes_da_nova_tts(monkeypatch, tmp_path):
    """Passar so na 3a nao esgota a duracao. A reescrita e julgada e, se falha, nao narra."""
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    ordem = []
    notas = [0, 4, 9, 3]

    def llm_falso(base, model, chave, mensagens, **k):
        ordem.append("llm")
        return _roteiro_json(17)  # 102 palavras: ritmo nao cabe em 38-42s

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 3
    assert ordem.count("jev") == 3
    assert imagens == []
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    assert tts_pos and tts_pos[0] > jev_pos[2]


def test_reescrita_de_duracao_aprovada_narra_e_rejeita_sem_imagem(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [0, 4, 9, 9]
    ordem = []

    def llm_falso(base, model, chave, mensagens, **k):
        ordem.append("llm")
        return _roteiro_json(17)

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 3
    assert ordem.count("jev") == 3
    assert imagens == []
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    assert tts_pos and all(t > jev_pos[2] for t in tts_pos)


def test_nota_7_96_exibida_como_8_passa_e_7_94_nao():
    """O log em 1 casa e o corte. 7.96 vira 8.0; 7.94 vira 7.9."""
    nota, motivo = mapear_nota_0_a_10(_resposta(7.16))
    assert nota == pytest.approx(7.96, abs=0.01)
    assert nota_julgada(nota) == 8.0
    assert f"{nota:.1f}" == "8.0"
    assert passa_corte(nota)
    assert "very good" in motivo
    abaixo, _ = mapear_nota_0_a_10(_resposta(7.15))
    assert abaixo == pytest.approx(7.94, abs=0.01)
    assert nota_julgada(abaixo) == 7.9
    assert not passa_corte(abaixo)
    assert nota_julgada(mapear_nota_0_a_10(_resposta(7.56))[0]) == 8.4
    assert passa_corte(mapear_nota_0_a_10(_resposta(7.2))[0])


def test_sem_duplo_arredondamento_qualidade_e_gancho_iguais(monkeypatch):
    """Score 7.151 (real 7.9456) reprova igual em qualidade e gancho; 7.16 (7.96) passa."""
    from dramamuse import temas

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    roteiro = {"cenas": [{"fala": "A shadow moved behind the door."}]}

    monkeypatch.setattr(temas, "consultar_jev", lambda *a: {
        "qualidade": {"type": "score", "score": 7.151},
        "gancho": {"type": "score", "score": 9},
    })
    nota_q, _ = temas.julgar_roteiro(roteiro)
    assert nota_julgada(nota_q) == 7.9
    assert not passa_corte(nota_q)

    monkeypatch.setattr(temas, "consultar_jev", lambda *a: {
        "qualidade": {"type": "score", "score": 9},
        "gancho": {"type": "score", "score": 7.151},
    })
    nota_g, _ = temas.julgar_roteiro(roteiro)
    assert nota_julgada(nota_g) == 7.9
    assert not passa_corte(nota_g)
    assert nota_q == nota_g

    monkeypatch.setattr(temas, "consultar_jev", lambda *a: {
        "qualidade": {"type": "score", "score": 7.16},
        "gancho": {"type": "score", "score": 7.16},
    })
    nota_ok, _ = temas.julgar_roteiro(roteiro)
    assert nota_julgada(nota_ok) == 8.0
    assert passa_corte(nota_ok)


def test_8_4_que_cabe_nao_e_substituido(monkeypatch, tmp_path, tentativa):
    """Nota exibida 8.4 passa na 1a e o roteiro fica, se a duracao ja cabe."""
    from dramamuse import minimax
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [7.56])

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 1
    assert len(estados) == 1
    assert tts_calls
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 8.4
    assert roteiro["jev"]["aprovado"] is True
    assert roteiro["jev"]["tentativa"] == 1


def test_segunda_nota_exibida_8_nao_para_no_teto_de_3(monkeypatch, tmp_path, tentativa):
    """7.9 na 1a retenta; 7.96 na 2a (log 8.0) passa. Nao reprova apos 2 de 3."""
    from dramamuse import minimax
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [7.15, 7.16])

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert len(pedidos) == 2
    assert len(estados) == 2
    assert tts_calls
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 8.0
    assert roteiro["jev"]["aprovado"] is True
    assert roteiro["jev"]["tentativa"] == 2


def test_reescrita_de_duracao_com_7_96_continua(monkeypatch, tmp_path, tentativa):
    """Caso de 2026-10-02: 8.4 passa, a reescrita projeta 7.96 e o log diz 8.0.

    8.0 tem de seguir para a nova narracao. Nao e reprovado apos 2 tentativas.
    """
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [7.56, 7.16]
    ordem = []

    def llm_falso(base, model, chave, mensagens, **k):
        ordem.append("llm")
        return _roteiro_json(17)  # 102 palavras: fora de 38-42s, pede reescrita

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 1
    assert ordem.count("jev") == 1
    assert imagens == []
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    assert tts_pos and tts_pos[0] > jev_pos[0]
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 8.4
    assert roteiro["jev"]["aprovado"] is True


def test_reescrita_reprovada_nao_apaga_o_roteiro_aprovado(monkeypatch, tmp_path, tentativa):
    """Voz fora da faixa para sem imagem e sem apagar o roteiro que o Jev aprovou."""
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [7.56, 1]
    ordem = []

    def llm_falso(base, model, chave, mensagens, **k):
        ordem.append("llm")
        return _roteiro_json(17)  # 102 palavras: contrato de texto ok, duracao fora

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso([]))
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("nao deveria chegar na imagem")))
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 1
    assert ordem.count("jev") == 1
    roteiro = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert roteiro["jev"]["nota"] == 8.4
    assert roteiro["jev"]["aprovado"] is True
    assert len(roteiro["narracao"].split()) == 102


def test_montar_estado_roteiro_estruturado_en():
    from dramamuse.temas import montar_estado_roteiro
    roteiro = {
        "titulo": "The porter",
        "estrutura": "found_diary",
        "continuidade": "same building",
        "cenas": [
            {"fala": "hook line about the sealed box"},
            {"fala": "tension rises in the hallway"},
            {"fala": "twist when the box breathes"},
            {"fala": "payoff without gore"},
            {"fala": "cliffhanger question for next night"},
        ],
    }
    estado = montar_estado_roteiro(roteiro)
    assert estado["hook"].startswith("hook line")
    assert estado["cliffhanger"].startswith("cliffhanger")
    assert estado["continuity"] == "same building"
    assert estado["structure"] == "found_diary"
    assert len(estado["scenes"]) == 5
    assert estado["channel"] == "dark horror short"


def test_julgar_roteiro_dry_run_nao_chama_rede(monkeypatch):
    from dramamuse import temas
    chamadas = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a) or {})
    nota, motivo = temas.julgar_roteiro({"cenas": [{"fala": "x"}]}, dry_run=True)
    assert nota == 9.0
    assert "dry-run" in motivo
    assert chamadas == []
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", "1")
    with pytest.raises(RuntimeError) as exc:
        temas.julgar_roteiro({"cenas": [{"fala": "x"}]})
    assert str(exc.value) == (
        "DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada")
    assert chamadas == []


def test_perguntas_qualidade_sao_batch_em_ingles():
    from dramamuse import temas
    from dramamuse.temas import _perguntas_qualidade_roteiro, CRITERIOS_QUALIDADE_ROTEIRO
    qs = _perguntas_qualidade_roteiro()
    assert set(qs) == {"qualidade", "gancho", *temas.BEATS_ROTEIRO}
    assert qs["qualidade"]["criteria"] == CRITERIOS_QUALIDADE_ROTEIRO
    assert "Rate this ready horror" in qs["qualidade"]["instructions"]
    # criteria stay concrete English (no Portuguese markers from the old list)
    joined = " ".join(CRITERIOS_QUALIDADE_ROTEIRO)
    assert "impublicavel" not in joined
    assert "without reservation" in joined


_FLAGS_TRUE = ['1', 'true', 'yes', 'on', ' TRUE ', ' Yes ', '\tON\n']
_FLAGS_FALSE = [None, '', '0', 'false', 'no', 'off', ' FALSE ', '\tOff\n', '  ']
_FLAGS_INVALID = ['treu', '2', 'arbitrario', ' TRUEE ']
_CONFLITO_OFFLINE = 'DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada'
_INVALIDO_OFFLINE = 'DRAMAMUSE_EN_DRY invalido; execucao recusada'


@pytest.fixture
def offline_sem_rede(monkeypatch):
    import socket
    import requests

    def proibido(*args, **kwargs):
        raise AssertionError('rede real proibida neste teste')

    monkeypatch.setattr(socket.socket, 'connect', proibido)
    monkeypatch.setattr(socket, 'create_connection', proibido)
    monkeypatch.setattr(requests.sessions.Session, 'request', proibido)
    monkeypatch.delenv('TYPESAFE_API_KEY', raising=False)


def _flag_offline(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv('DRAMAMUSE_EN_DRY', raising=False)
    else:
        monkeypatch.setenv('DRAMAMUSE_EN_DRY', flag)


@pytest.mark.parametrize('flag', _FLAGS_TRUE + _FLAGS_INVALID)
@pytest.mark.parametrize('entrada', ['judge', 'humor', 'tema_pt', 'tema_en',
                                    'cache_pt', 'cache_en', 'lote_pt', 'lote_en'])
def test_offline_recusa_antes_de_efeitos(monkeypatch, tmp_path, offline_sem_rede,
                                        flag, entrada):
    from dramamuse import llm, minimax, musica, render, temas, tts
    _flag_offline(monkeypatch, flag)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore' if entrada.endswith('_en') else 'pt_40s')
    monkeypatch.setenv('DRAMAMUSE_TEMPORADA', str(tmp_path / 'temporada-inexistente'))
    chamadas = []

    def upstream(*args, **kwargs):
        chamadas.append('upstream')
        raise RuntimeError('upstream indevido')

    for modulo, nome in [(llm, '_chamar_llm'), (temas, 'consultar_jev'),
                         (tts, 'sintetizar_cenas'), (minimax, 'gerar_imagem'),
                         (render, 'montar'), (render, 'montar_tomadas')]:
        monkeypatch.setattr(modulo, nome, upstream)
    out = tmp_path / 'out'
    if entrada.startswith('cache'):
        out.mkdir()
        _gravar_roteiro(out, {'nota': 9.0, 'aprovado': True})
    fila = tmp_path / 'temas.txt'
    fila.write_text('tema\n', encoding='utf-8')
    antes = {str(p.relative_to(tmp_path)): p.read_bytes()
             for p in tmp_path.rglob('*') if p.is_file()}
    if entrada == 'judge':
        executar = lambda: temas.julgar_roteiro({'cenas': [{'fala': 'x'}]})
    elif entrada == 'humor':
        executar = lambda: musica.classificar_humor('x')
    elif entrada.startswith('lote'):
        executar = lambda: pipeline.rodar_lote(str(fila), str(out))
    else:
        executar = lambda: pipeline.rodar_tema('tema', str(out),
                                               reaproveitar=entrada.startswith('cache'))
    with pytest.raises(RuntimeError) as exc:
        executar()
    assert str(exc.value) == (_INVALIDO_OFFLINE if flag in _FLAGS_INVALID else _CONFLITO_OFFLINE)
    assert chamadas == []
    assert {str(p.relative_to(tmp_path)): p.read_bytes()
            for p in tmp_path.rglob('*') if p.is_file()} == antes
    assert out.exists() is entrada.startswith('cache')


@pytest.mark.parametrize('flag', _FLAGS_INVALID)
@pytest.mark.parametrize('entrada', ['judge', 'humor', 'tema', 'lote'])
def test_offline_invalido_recusa_mesmo_dry_run(monkeypatch, tmp_path, offline_sem_rede,
                                             flag, entrada):
    from dramamuse import musica, temas
    _flag_offline(monkeypatch, flag)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('DRAMAMUSE_TEMPORADA', str(tmp_path / 'nao-existe'))
    with pytest.raises(RuntimeError) as exc:
        if entrada == 'judge':
            temas.julgar_roteiro('x', dry_run=True)
        elif entrada == 'humor':
            musica.classificar_humor('x', dry_run=True)
        elif entrada == 'tema':
            pipeline.rodar_tema('tema', str(tmp_path / 'out'), dry_run=True)
        else:
            pipeline.rodar_lote(str(tmp_path / 'fila-inexistente'),
                               str(tmp_path / 'out'), dry_run=True)
    assert str(exc.value) == _INVALIDO_OFFLINE
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('flag', _FLAGS_FALSE)
def test_offline_falsy_preserva_judge_real(monkeypatch, offline_sem_rede, flag):
    from dramamuse import temas
    _flag_offline(monkeypatch, flag)
    with pytest.raises(RuntimeError) as exc:
        temas.julgar_roteiro({'cenas': [{'fala': 'x'}]})
    assert str(exc.value) == (
        'TYPESAFE_API_KEY ausente: roteiro sem julgamento do Jev, episodio parado')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    estados = []

    def consultar(estado, perguntas):
        estados.append(estado)
        return _resposta(7.2)

    monkeypatch.setattr(temas, 'consultar_jev', consultar)
    assert temas.julgar_roteiro({'cenas': [{'fala': 'x'}]}) == (
        8.0, 'very good: almost ready, payoff needs one tighten')
    assert len(estados) == 1
    assert estados[0]['hook'] == 'x'
    assert estados[0]['scenes'][0]['speech'] == 'x'
    assert temas.jev_offline() is False


@pytest.mark.parametrize('flag', _FLAGS_FALSE + _FLAGS_TRUE)
def test_offline_simulacao_so_com_bool_explicito(monkeypatch, offline_sem_rede, flag):
    from dramamuse import musica, temas
    _flag_offline(monkeypatch, flag)
    consultas = []
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *a, **k: consultas.append(a))
    assert temas.julgar_roteiro('x', dry_run=True) == (9.0, 'dry-run: Jev skipped')
    assert musica.classificar_humor('x', dry_run=True) == 'noturno_neutro'
    assert temas.jev_offline(True) is True
    assert consultas == []


@pytest.mark.parametrize('flag,dry_run', [(f, False) for f in _FLAGS_FALSE] +
                         [(f, True) for f in _FLAGS_FALSE + _FLAGS_TRUE])
@pytest.mark.parametrize('entrada', ['tema', 'lote'])
def test_offline_pipeline_valido_chega_depois_do_judge(monkeypatch, tmp_path,
                                                      offline_sem_rede, flag, dry_run, entrada, tentativa):
    from dramamuse import tts
    _flag_offline(monkeypatch, flag)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [7.2])

    def sintetizar(*args, **kwargs):
        tts_calls.append('sentinela')
        raise RuntimeError('sentinela depois do judge')

    monkeypatch.setattr(tts, 'sintetizar_cenas', sintetizar)
    if entrada == 'tema':
        with pytest.raises(recuperacao.Esgotada) as exc:
            pipeline.rodar_tema('tema', str(tmp_path / 'out'), dry_run=dry_run)
        assert 'recuperacao esgotada na etapa tts' in str(exc.value)
        assert 'sentinela depois do judge' in str(exc.value)
    else:
        fila = tmp_path / 'fila.txt'
        fila.write_text('tema\n', encoding='utf-8')
        with pytest.raises(SystemExit) as exc:
            pipeline.rodar_lote(str(fila), str(tmp_path / 'out'), dry_run=dry_run)
        assert str(exc.value).startswith('Falhas:\ntema: recuperacao esgotada na etapa tts')
        assert 'sentinela depois do judge' in str(exc.value)
    dados = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert dados['jev']['nota'] == (9.0 if dry_run else 8.0)
    assert dados['jev']['motivo'] == ('dry-run: Jev skipped' if dry_run else
                                      'very good: almost ready, payoff needs one tighten')
    assert len(estados) == (0 if dry_run else 1)
    assert len(pedidos) == (0 if dry_run else 1)
    assert tts_calls == ['sentinela'] * recuperacao.TETO['tts']
    assert imagens == []


_ERRO_RECIBO = 'recibo Jev ausente, invalido ou obsoleto: --reaproveitar nao narra nem publica'
_TTS_RECIBO = 'sentinela TTS depois de recibo Jev valido'


def _roteiro_recibo():
    dados = {'titulo': 'Portão à noite',
             'metadados': {'titulo_post': 'Portão à noite', 'descricao': 'Tema sintético',
                          'hashtags': ['#terror'], 'comentario_fixado': 'Quem voltou?'},
             'cenas': [{'fala': ' '.join([f'noite{i}'] * 22),
                        'prompt_imagem': f'dark gate {i}'} for i in range(6)]}
    dados['narracao'] = ' '.join(c['fala'] for c in dados['cenas'])
    return dados


def _vinculo_independente(dados, dry_run=False):
    from dramamuse import temas
    return temas.vinculo_jev(dados, dry_run)


def _vinculo_mapeamento_v1(monkeypatch, dados):
    """Vinculo como a release anterior gravava: mapeamento v1 e sem a chave no topo."""
    from dramamuse import temas
    atual = temas.MAPEAMENTO_NOTA_JEV
    monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', 'mapear_nota_0_a_10-v1')
    try:
        vinculo = temas.vinculo_jev(dados, False)
    finally:
        monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', atual)
    vinculo.pop('mapeamento')
    return vinculo


def _cache_recibo(tmp_path, dados):
    pasta = tmp_path / 'tema'
    pasta.mkdir()
    (pasta / 'roteiro.json').write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    (pasta / 'fala-01.mp3').write_bytes(b'preexistente sintetico')
    (pasta / 'cena-01.png').write_bytes(b'imagem sintetica preexistente')
    fila = tmp_path / 'resume-20261007-jev-receipt-test-fila.txt'
    fila.write_text('tema\n', encoding='utf-8')
    return fila


def _entrada_recibo(entrada, tmp_path, fila, dry_run=False):
    if entrada == 'tema':
        return pipeline.rodar_tema('tema', str(tmp_path), reaproveitar=True, dry_run=dry_run)
    return pipeline.rodar_lote(str(fila), str(tmp_path), reaproveitar=True, dry_run=dry_run)


def _esperar_recibo(entrada, executar, literal):
    with pytest.raises(RuntimeError if entrada == 'tema' else SystemExit) as exc:
        executar()
    mensagem = str(exc.value)
    if literal == _TTS_RECIBO:
        prefixo = '' if entrada == 'tema' else 'Falhas:\ntema: '
        assert mensagem.startswith(prefixo + 'recuperacao esgotada na etapa tts')
        assert literal in mensagem
        return
    assert mensagem == (literal if entrada == 'tema' else 'Falhas:\ntema: ' + literal)


def _upstreams_recibo(monkeypatch):
    from dramamuse import llm, minimax, musica, publicar, render, temas, tts
    calls = []

    def proibido(*args, **kwargs):
        calls.append('upstream')
        raise AssertionError('upstream proibido pelo recibo')

    def tts_falso(*args, **kwargs):
        calls.append('tts')
        raise RuntimeError(_TTS_RECIBO)

    for modulo, nome in [(llm, '_chamar_llm'), (temas, 'consultar_jev'),
                         (minimax, 'gerar_imagem'), (render, 'montar'),
                         (render, 'montar_tomadas'), (musica, 'garantir'),
                         (publicar, 'subir_video'), (publicar, 'criar_post'),
                         (publicar, 'publicar_episodio')]:
        monkeypatch.setattr(modulo, nome, proibido)
    monkeypatch.setattr(tts, 'sintetizar_cenas', tts_falso)
    return calls


@pytest.mark.parametrize('entrada', ['tema', 'lote'])
@pytest.mark.parametrize('caso', ['fala', 'legacy', 'dry-real', 'ordem', 'narracao',
                                 'extra-cena', 'metadados', 'imagem', 'raw-nao-canonico',
                                 'schema', 'hash', 'tipo', 'extra-vinculo', 'parcial',
                                 'nota-bool', 'nota-string', 'nota-nan', 'nota-inf',
                                 'nota-fora', 'aprovado-ausente', 'aprovado-numero',
                                 'corte-bool', 'corte-diferente', 'corte-nan', 'corte-inf',
                                 'origem', 'jev-string', 'nota-none-vinculada',
                                 'vinculo-string', 'corte-ausente'])
def test_recibo_cache_invalido_recusa_literal_sem_efeitos(monkeypatch, tmp_path,
                                                         offline_sem_rede, entrada, caso):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    dados = _roteiro_recibo()
    dados['jev'] = {'nota': 9.0, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
                    'aprovado': True, 'vinculo': _vinculo_independente(dados)}
    if caso == 'fala':
        dados['cenas'][0]['fala'] = dados['cenas'][0]['fala'].replace('noite0', 'outro')
    elif caso == 'legacy':
        dados['jev'].pop('vinculo')
    elif caso == 'dry-real':
        dados['jev']['vinculo']['origem'] = 'dry-run'
        dados['jev']['motivo'] = 'motivo nao identifica origem'
    elif caso == 'ordem':
        dados['cenas'].reverse()
    elif caso in {'narracao', 'raw-nao-canonico'}:
        dados['narracao'] = 'outro texto apenas no RAW'
        if caso == 'raw-nao-canonico':
            dados['jev']['vinculo'] = _vinculo_independente(dados)
    elif caso == 'extra-cena':
        dados['cenas'][0]['extra'] = 'campo que o normalizador descarta'
    elif caso == 'metadados':
        dados['metadados']['descricao'] = 'descricao alterada'
    elif caso == 'imagem':
        dados['cenas'][0]['prompt_imagem'] = 'changed image'
    elif caso == 'schema':
        dados['jev']['vinculo']['schema'] = 'dramamuse.jev.v0'
    elif caso == 'hash':
        dados['jev']['vinculo']['estado_sha256'] = '0' * 64
    elif caso == 'tipo':
        dados['jev']['vinculo']['modelo'] = 123
    elif caso == 'extra-vinculo':
        dados['jev']['vinculo']['extra'] = 'x'
    elif caso == 'parcial':
        dados['jev']['vinculo'].pop('regras_sha256')
    elif caso.startswith('nota-'):
        dados['jev']['nota'] = {'nota-bool': True, 'nota-string': '9.0',
                               'nota-nan': float('nan'), 'nota-inf': float('inf'),
                               'nota-fora': 11.0, 'nota-none-vinculada': None}[caso]
    elif caso == 'aprovado-ausente':
        dados['jev'].pop('aprovado')
    elif caso == 'aprovado-numero':
        dados['jev']['aprovado'] = 1
    elif caso == 'corte-bool':
        dados['jev']['corte'] = True
    elif caso == 'corte-diferente':
        dados['jev']['corte'] = 7.0
    elif caso in {'corte-nan', 'corte-inf'}:
        dados['jev']['corte'] = float('nan' if caso == 'corte-nan' else 'inf')
    elif caso == 'corte-ausente':
        dados['jev'].pop('corte')
    elif caso == 'vinculo-string':
        dados['jev']['vinculo'] = 'malformado'
    elif caso == 'origem':
        dados['jev']['vinculo']['origem'] = 'fake'
    elif caso == 'jev-string':
        dados['jev'] = 'registro malformado'
    fila = _cache_recibo(tmp_path, dados)
    calls = _upstreams_recibo(monkeypatch)
    from dramamuse import artifacts
    with artifacts.slot(tmp_path / 'tema'):
        pass
    antes = {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    _esperar_recibo(entrada, lambda: _entrada_recibo(entrada, tmp_path, fila), _ERRO_RECIBO)
    assert calls == []
    assert {str(p): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == antes


@pytest.mark.parametrize('entrada', ['tema', 'lote'])
@pytest.mark.parametrize('nota,dry_run', [(9.0, False), (8.0, False), (9.0, True)])
def test_recibo_cache_canonico_valido_chega_tts_sem_rejudge(monkeypatch, tmp_path,
                                                          offline_sem_rede, entrada, nota, dry_run):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    dados = _roteiro_recibo()
    dados['jev'] = {'nota': nota, 'motivo': 'dry-run no motivo nao muda origem',
                    'tentativa': 1, 'corte': 8.0, 'aprovado': True,
                    'vinculo': _vinculo_independente(dados, dry_run)}
    fila = _cache_recibo(tmp_path, dados)
    calls = _upstreams_recibo(monkeypatch)
    antes = (tmp_path / 'tema' / 'roteiro.json').read_bytes()
    _esperar_recibo(entrada, lambda: _entrada_recibo(entrada, tmp_path, fila, dry_run), _TTS_RECIBO)
    assert calls == ['tts'] * recuperacao.TETO['tts']
    assert (tmp_path / 'tema' / 'roteiro.json').read_bytes() == antes


def test_recibo_vinculado_ao_raw_inteiro_autoriza_reuso(monkeypatch, tmp_path, offline_sem_rede):
    """O normalizador preserva os campos da cena: o RAW efetivo e o mesmo salvo,
    entao recibo vinculado ao roteiro como o app grava (com extras) autoriza."""
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    dados = _roteiro_recibo()
    dados['cenas'][0]['extra'] = 'campo descartavel vinculado no RAW'
    dados['jev'] = {'nota': 9.0, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
                    'aprovado': True, 'vinculo': _vinculo_independente(dados)}
    fila = _cache_recibo(tmp_path, dados)
    calls = _upstreams_recibo(monkeypatch)
    _esperar_recibo('tema', lambda: _entrada_recibo('tema', tmp_path, fila), _TTS_RECIBO)
    assert calls == ['tts'] * recuperacao.TETO['tts']


def test_recibo_v1_limitrofe_nao_e_vigente_e_exige_novo_jev(monkeypatch, tmp_path):
    """Transicao do mapeamento: 7.151/9 gravava 8.0 na regra antiga e da 7.9 agora.

    O recibo v1 nao pode ser vigente (o verificar reprova), nem autorizar a
    retomada: o roteiro e rejulgado e a midia paga fica como esta."""
    from dramamuse import temas, verificar
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    monkeypatch.delenv('DRAMAMUSE_EN_DRY', raising=False)
    assert temas.MAPEAMENTO_NOTA_JEV == 'mapear_nota_0_a_10-v2'
    # regra antiga: round(2) antes da casa do log exibia 8.0 e aprovava
    assert nota_julgada(round(7.151 / 9 * 10, 2)) == 8.0
    roteiro = {'cenas': [{'fala': 'A shadow moved behind the door.'}]}
    roteiro['jev'] = {'nota': 8.0, 'motivo': 'very good', 'tentativa': 1,
                      'corte': 8.0, 'aprovado': True,
                      'vinculo': _vinculo_mapeamento_v1(monkeypatch, roteiro)}
    # o recibo e exatamente o que o mapeamento v1 assinava: a regra antiga aceitava
    atual = temas.MAPEAMENTO_NOTA_JEV
    monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', 'mapear_nota_0_a_10-v1')
    try:
        assinado_v1 = temas.vinculo_jev(roteiro, False)
    finally:
        monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', atual)
    assinado_v1.pop('mapeamento')
    assert roteiro['jev']['vinculo'] == assinado_v1
    monkeypatch.setattr(temas, 'consultar_jev', lambda *a: {
        'qualidade': {'type': 'score', 'score': 7.151},
        'gancho': {'type': 'score', 'score': 9},
    })
    # o mesmo insumo bruto, julgado pela regra nova, fica abaixo do corte
    nota_nova, _ = temas.julgar_roteiro(roteiro)
    assert nota_julgada(nota_nova) == 7.9
    assert not passa_corte(nota_nova)
    # recibo v1 deixa de ser vigente: verificar nao aprova e diz por que
    assert temas.recibo_jev_valido(roteiro['jev'], roteiro) is False
    assert temas.recibo_jev_obsoleto(roteiro['jev'], roteiro, False) is True
    checagem = verificar._checar_recibo_jev(str(tmp_path), roteiro, EN_FOLCLORE)
    assert checagem is not None and not checagem.ok
    assert 'mapeamento antigo' in checagem.valor
    # retomada: julga de novo em vez de aceitar o 8.0 antigo
    pasta = tmp_path / 'avulso-2026-11-30-noite'
    pasta.mkdir()
    pipeline.gravar_roteiro(str(pasta), roteiro)
    (pasta / 'fala-01.wav').write_bytes(b'voz ja paga')
    (pasta / 'imagem-01.png').write_bytes(b'imagem ja paga')
    with pytest.raises(RuntimeError, match=r'reprovado pelo Jev: 7\.9/10'):
        pipeline._exigir_jev_para_reaproveitar(str(pasta), roteiro)
    novo = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))['jev']
    assert novo['nota'] == 7.9 and novo['aprovado'] is False
    assert novo['vinculo']['mapeamento'] == temas.MAPEAMENTO_NOTA_JEV
    # so o veredito foi refeito: a midia ja paga continua no lugar
    assert (pasta / 'fala-01.wav').read_bytes() == b'voz ja paga'
    assert (pasta / 'imagem-01.png').read_bytes() == b'imagem ja paga'


def test_recibo_v2_valido_continua_vigente_sem_rejulgar(monkeypatch, tmp_path):
    """O recibo da regra nova segue aceito: verificar aprova e a retomada nao chama o Jev."""
    from dramamuse import temas, verificar
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    roteiro = {'cenas': [{'fala': 'A shadow moved behind the door.'}]}
    roteiro['jev'] = {'nota': 8.0, 'motivo': 'very good', 'tentativa': 1,
                      'corte': 8.0, 'aprovado': True,
                      'vinculo': temas.vinculo_jev(roteiro, False)}
    assert roteiro['jev']['vinculo']['mapeamento'] == 'mapear_nota_0_a_10-v2'
    assert temas.recibo_jev_valido(roteiro['jev'], roteiro, False) is True
    assert temas.recibo_jev_obsoleto(roteiro['jev'], roteiro, False) is False
    checagem = verificar._checar_recibo_jev(str(tmp_path), roteiro, EN_FOLCLORE)
    assert checagem is not None and checagem.ok
    assert checagem.valor == 'recibo vigente'
    monkeypatch.setattr(temas, 'consultar_jev',
                        lambda *a: pytest.fail('recibo v2 nao e rejulgado'))
    pipeline._exigir_jev_para_reaproveitar(str(tmp_path), roteiro)


def test_retomada_com_recibo_v1_rejulga_antes_do_tts_sem_refazer_midia(
        monkeypatch, tmp_path, offline_sem_rede):
    """Episodio ja pago com recibo v1: o veredito e refeito e o fluxo continua
    ate o TTS, sem chamar LLM nem imagem (a midia paga nao e refeita)."""
    from dramamuse import llm, minimax, musica, publicar, render, temas, tts

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    dados = _roteiro_recibo()
    dados['jev'] = {'nota': 8.0, 'motivo': 'regra antiga', 'tentativa': 1,
                    'corte': 8.0, 'aprovado': True,
                    'vinculo': _vinculo_mapeamento_v1(monkeypatch, dados)}
    fila = _cache_recibo(tmp_path, dados)
    chamadas = []

    def jev_novo(estado, perguntas):
        chamadas.append('jev')
        return _resposta(9)

    def proibido(*args, **kwargs):
        raise AssertionError('upstream proibido na retomada')
    for modulo, nome in [(llm, '_chamar_llm'), (minimax, 'gerar_imagem'),
                         (render, 'montar'), (render, 'montar_tomadas'),
                         (musica, 'garantir'), (publicar, 'subir_video'),
                         (publicar, 'criar_post'), (publicar, 'publicar_episodio')]:
        monkeypatch.setattr(modulo, nome, proibido)
    monkeypatch.setattr(temas, 'consultar_jev', jev_novo)
    monkeypatch.setattr(tts, 'sintetizar_cenas',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError(_TTS_RECIBO)))
    from dramamuse import artifacts
    with artifacts.slot(tmp_path / 'tema'):
        pass
    _esperar_recibo('tema', lambda: _entrada_recibo('tema', tmp_path, fila), _TTS_RECIBO)
    # um julgamento novo, e nenhum upstream de midia: o episodio ja pago segue
    assert chamadas == ['jev']
    assert (tmp_path / 'tema' / 'fala-01.mp3').read_bytes() == b'preexistente sintetico'
    assert (tmp_path / 'tema' / 'cena-01.png').read_bytes() == b'imagem sintetica preexistente'


@pytest.mark.parametrize('caso', [
    'vinculo_vazio',
    'mapeamento_desconhecido',
    'v1_hash_divergente',
    'v1_origem_dry_run',
    'v1_reprovado',
])
def test_recibo_invalido_nao_e_tratado_como_obsoleto_e_nao_chama_jev(
        monkeypatch, tmp_path, caso):
    """Recibo sem forma/vinculo v1 valido e recusado sem chamar o Jev."""
    from dramamuse import temas, verificar
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture')
    roteiro = {'cenas': [{'fala': 'A shadow moved behind the door.'}]}
    vinculo_v1 = _vinculo_mapeamento_v1(monkeypatch, roteiro)
    if caso == 'vinculo_vazio':
        jev = {'nota': 8.5, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
               'aprovado': True, 'vinculo': {}}
    elif caso == 'mapeamento_desconhecido':
        jev = {'nota': 8.5, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
               'aprovado': True,
               'vinculo': {**vinculo_v1, 'mapeamento': 'mapear_nota_0_a_10-v99'}}
    elif caso == 'v1_hash_divergente':
        outro = {'cenas': [{'fala': 'Different story entirely.'}]}
        jev = {'nota': 8.5, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
               'aprovado': True,
               'vinculo': _vinculo_mapeamento_v1(monkeypatch, outro)}
    elif caso == 'v1_origem_dry_run':
        atual = temas.MAPEAMENTO_NOTA_JEV
        monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', 'mapear_nota_0_a_10-v1')
        try:
            v_dry = temas.vinculo_jev(roteiro, True)
        finally:
            monkeypatch.setattr(temas, 'MAPEAMENTO_NOTA_JEV', atual)
        v_dry.pop('mapeamento', None)
        jev = {'nota': 8.5, 'motivo': 'ok', 'tentativa': 1, 'corte': 8.0,
               'aprovado': True, 'vinculo': v_dry}
    else:
        jev = {'nota': 7.5, 'motivo': 'fraco', 'tentativa': 1, 'corte': 8.0,
               'aprovado': False, 'vinculo': vinculo_v1}

    roteiro['jev'] = jev
    assert temas.recibo_jev_valido(jev, roteiro, False) is False
    assert temas.recibo_jev_obsoleto(jev, roteiro, False) is False
    checagem = verificar._checar_recibo_jev(str(tmp_path), roteiro, EN_FOLCLORE)
    assert checagem is not None and not checagem.ok
    assert 'mapeamento antigo' not in checagem.valor

    monkeypatch.setattr(temas, 'consultar_jev',
                        lambda *a: pytest.fail('recibo invalido nao pode chamar o Jev'))
    if caso == 'v1_reprovado':
        with pytest.raises(RuntimeError, match='reprovado pelo Jev'):
            pipeline._exigir_jev_para_reaproveitar(str(tmp_path), roteiro)
        with pytest.raises(RuntimeError, match='reprovado pelo Jev'):
            pipeline._exigir_recibo_vigente(str(tmp_path), roteiro, False)
    else:
        with pytest.raises(RuntimeError, match='recibo Jev ausente, invalido ou obsoleto'):
            pipeline._exigir_jev_para_reaproveitar(str(tmp_path), roteiro)
        with pytest.raises(RuntimeError, match='recibo Jev ausente, invalido ou obsoleto'):
            pipeline._exigir_recibo_vigente(str(tmp_path), roteiro, False)


def _preparar_checkpoint_v1(monkeypatch, tmp_path):
    """Monta pasta de episodio com checkpoint concluido de TTS e imagens e recibo v1."""
    import copy
    from PIL import Image
    from dramamuse import capa, llm, minimax, musica, render, temas, tts

    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setenv('GEMINI_API_KEY', 'fixture-offline')
    monkeypatch.setenv('MINIMAX_API_KEY', 'fixture-offline')
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture-offline')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fixture-offline')

    faixa = tmp_path / 'trilha-ok.mp3'
    faixa.write_bytes(b'x')
    (tmp_path / 'trilha-ok.credito.txt').write_text(
        'Trilha — ' + musica.CRED_PADRAO, encoding='utf-8')
    monkeypatch.setattr(musica, 'escolher', lambda *a, **k: str(faixa))
    monkeypatch.setattr(musica, 'garantir', lambda *a, **k: None)
    monkeypatch.setattr(musica, 'classificar_humor', lambda *a, **k: 'noturno_neutro')
    monkeypatch.setattr('dramamuse.subs.escrever_srt',
                        lambda frases, dest: (open(dest, 'w').write('1\n'), dest)[1])
    monkeypatch.setattr('dramamuse.subs.escrever_ass',
                        lambda frases, dest, gancho=None: (open(dest, 'w').write('Dialogue:'), dest)[1])
    monkeypatch.setattr(capa, 'queimar_no_frame0',
                        lambda v_in, c_jpg, v_out: (open(v_out, 'wb').write(open(v_in, 'rb').read()), v_out)[1])
    monkeypatch.setattr(llm, '_chamar_llm',
                        lambda *a, **k: pytest.fail('LLM nao pode rodar na retomada'))

    roteiro = {
        'titulo': 't',
        'metadados': {'titulo_post': 'O porteiro abriu a caixa'},
        'cenas': [{'fala': ' '.join(['noite'] * 22),
                   'prompt_imagem': 'a 40-year-old man'}] * 6,
    }
    slug = 'ep01'
    out_dir = tmp_path / 'out'
    pasta = out_dir / slug
    pasta.mkdir(parents=True)

    # Normaliza exatamente como o pipeline grava e assina o recibo com v1
    roteiro_salvo = pipeline._normalizar_roteiro(copy.deepcopy(roteiro), slug)
    roteiro_salvo['jev'] = {
        'nota': 8.0, 'motivo': 'regra antiga', 'tentativa': 1,
        'corte': 8.0, 'aprovado': True,
        'vinculo': _vinculo_mapeamento_v1(monkeypatch, roteiro_salvo),
    }
    pipeline.gravar_roteiro(str(pasta), roteiro_salvo)

    # Checkpoint concluido de TTS e imagens com insumos correspondentes
    from dramamuse.contrato import perfil_ativo
    ct = perfil_ativo()
    falas, insumos = pipeline._insumos_roteiro(roteiro_salvo, None, ct=ct, voz=None, dry_run=False)
    recuperacao.salvar(str(pasta), recuperacao.novo())
    recuperacao.atualizar_insumos(str(pasta), falas, insumos)
    (pasta / 'narracao.mp3').write_bytes(b'RIFF')
    durs = [6.8] * 6
    sentencas = [{'inicio': 0.0, 'fim': d, 'palavras': [], 'ritmo': tts.RITMO_PCT} for d in durs]
    recuperacao.marcar_ok(str(pasta), 'tts', {
        'audio': 'narracao.mp3', 'marcas': [], 'sentencas': sentencas, 'durs': durs,
        'ritmo': tts.RITMO_PCT, 'meta': {'provedor_tts': 'edge', 'sinteses_tts': 1},
    })
    imagens = []
    for idx in range(1, 7):
        nome = f'cena-{idx:02d}.png'
        caminho = pasta / nome
        Image.new('RGB', (8, 8), (30, 30, 30)).save(caminho, 'PNG')
        imagens.append(nome)
    recuperacao.marcar_ok(str(pasta), 'imagens', {
        'imagens': imagens, 'meta': {'provedor_imagem': 'minimax'},
    })

    monkeypatch.setattr(tts, 'sintetizar_cenas',
                        lambda *a, **k: pytest.fail('TTS nao pode ser refeito na retomada'))
    monkeypatch.setattr(minimax, 'gerar_imagem',
                        lambda *a, **k: pytest.fail('imagem nao pode ser refeita na retomada'))
    monkeypatch.setattr(render, 'montar',
                        lambda imgs, audio, ass, dest, **k: (open(dest, 'wb').write(b'\x00\x00\x00\x18ftypmp42'), dest)[1])
    return out_dir, pasta, slug, roteiro


def test_retomada_com_checkpoint_tts_e_imagens_rejulga_v1_sem_refazer_midia(
        monkeypatch, tmp_path, offline_sem_rede):
    """Com checkpoint concluido de TTS e imagens, recibo v1 e rejulgado para v2
    e o render conclui sem chamar TTS nem geracao de imagem."""
    from dramamuse import temas

    out_dir, pasta, slug, roteiro = _preparar_checkpoint_v1(monkeypatch, tmp_path)
    chamadas = []

    def jev_novo(estado, perguntas):
        chamadas.append('jev')
        return _resposta(9)

    monkeypatch.setattr(temas, 'consultar_jev', jev_novo)
    res = pipeline.rodar_tema(slug, str(out_dir), roteiro_avulso=roteiro)

    assert chamadas == ['jev']
    assert Path(res['mp4']).is_file()
    salvo = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
    assert salvo['jev']['aprovado'] is True
    assert salvo['jev']['vinculo']['mapeamento'] == temas.MAPEAMENTO_NOTA_JEV


def test_retomada_v1_falha_transitoria_jev_preserva_recibo_e_permite_retentar(
        monkeypatch, tmp_path, offline_sem_rede):
    """Falha transitoria do Jev ao rejulgar v1 nao troca o recibo por registro
    sem nota; a segunda retomada tenta o Jev de novo e conclui sem refazer midia."""
    import copy
    from dramamuse import temas

    out_dir, pasta, slug, roteiro = _preparar_checkpoint_v1(monkeypatch, tmp_path)
    recibo_original = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))['jev']
    chamadas = []

    def jev_flaky(estado, perguntas):
        chamadas.append('jev')
        if len(chamadas) == 1:
            raise RuntimeError('timeout temporario no Jev')
        return _resposta(9)

    monkeypatch.setattr(temas, 'consultar_jev', jev_flaky)

    # 1a retomada: erro transitorio preserva o recibo v1 intacto
    with pytest.raises(RuntimeError, match='timeout temporario no Jev'):
        pipeline.rodar_tema(slug, str(out_dir), roteiro_avulso=copy.deepcopy(roteiro))
    apos_erro = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))['jev']
    assert apos_erro == recibo_original

    # 2a retomada: Jev volta a responder, atualiza para v2 e conclui sem refazer TTS/imagem
    res = pipeline.rodar_tema(slug, str(out_dir), roteiro_avulso=copy.deepcopy(roteiro))
    assert chamadas == ['jev', 'jev']
    assert Path(res['mp4']).is_file()
    final = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))['jev']
    assert final['aprovado'] is True
    assert final['vinculo']['mapeamento'] == temas.MAPEAMENTO_NOTA_JEV


@pytest.mark.parametrize('contexto', ['modelo', 'base', 'perfil', 'perguntas', 'corte-regra'])
def test_recibo_contexto_atual_invalida_cache(monkeypatch, tmp_path, offline_sem_rede, contexto):
    import dataclasses
    from dramamuse import temas
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    dados = _roteiro_recibo()
    dados['jev'] = {'nota': 9.0, 'motivo': 'ok', 'corte': 8.0, 'aprovado': True,
                    'vinculo': _vinculo_independente(dados)}
    if contexto == 'modelo':
        monkeypatch.setenv('TYPESAFE_MODELO', 'fake-modelo-diferente')
    elif contexto == 'base':
        monkeypatch.setenv('TYPESAFE_BASE', 'https://fake.invalid/changed')
    elif contexto == 'perfil':
        from dramamuse.contrato import perfil_ativo
        base = perfil_ativo()
        monkeypatch.setattr(temas, 'perfil_ativo', lambda: dataclasses.replace(
            base, regras=dataclasses.replace(base.regras, palavras_alvo=131)))
    elif contexto == 'perguntas':
        original = temas._perguntas_qualidade_roteiro()
        original['qualidade']['instructions'] = 'fake changed rule'
        monkeypatch.setattr(temas, '_perguntas_qualidade_roteiro', lambda: original)
    else:
        monkeypatch.setattr(temas, 'CORTE_QUALIDADE_ROTEIRO', 8.1)
    fila = _cache_recibo(tmp_path, dados)
    calls = _upstreams_recibo(monkeypatch)
    _esperar_recibo('tema', lambda: _entrada_recibo('tema', tmp_path, fila), _ERRO_RECIBO)
    assert calls == []


def test_vinculo_jev_golden_literal_e_canonizacao(monkeypatch):
    from dramamuse import temas
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.delenv('TYPESAFE_MODELO', raising=False)
    monkeypatch.delenv('TYPESAFE_BASE', raising=False)
    dados = _roteiro_recibo()
    esperado = temas.vinculo_jev(dados)
    assert esperado["schema"] == "dramamuse.jev.v1"
    assert esperado["origem"] == "jev"
    assert esperado["modelo"] == "jev-1.13.0"
    assert temas.vinculo_jev(dados) == esperado
    dados['jev'] = {'qualquer': 'registro nao entra no hash'}
    assert temas.vinculo_jev(dados) == esperado
    assert temas.vinculo_jev(dict(reversed(list(dados.items())))) == esperado
    monkeypatch.setenv('TYPESAFE_BASE', 'https://api.typesafe.ai/v1///')
    assert temas.vinculo_jev(dados) == esperado
    dados['titulo'] = 'Porta\u0303o à noite'
    assert temas.vinculo_jev(dados)['roteiro_sha256'] != esperado['roteiro_sha256']
    dados['titulo'] = 'Portão à noite '
    assert temas.vinculo_jev(dados)['roteiro_sha256'] != esperado['roteiro_sha256']


@pytest.mark.parametrize('jev', [None, {}, {'nota': None}, {'nota': None, 'aprovado': False}])
@pytest.mark.parametrize('entrada', ['tema', 'lote'])
def test_recibo_sem_julgamento_julga_e_persiste_vinculo(monkeypatch, tmp_path,
                                                       offline_sem_rede, jev, entrada, tentativa):
    from dramamuse import temas
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    dados = _roteiro_recibo()
    dados['jev'] = jev
    fila = _cache_recibo(tmp_path, dados)
    calls = _upstreams_recibo(monkeypatch)
    estados = []

    def transporte(estado, perguntas):
        estados.append(estado)
        return _resposta(7.2)

    monkeypatch.setattr(temas, 'consultar_jev', transporte)
    _esperar_recibo(entrada, lambda: _entrada_recibo(entrada, tmp_path, fila), _TTS_RECIBO)
    persistido = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert persistido['jev']['nota'] == 8.0
    assert persistido['jev']['aprovado'] is True
    assert persistido['jev']['vinculo'] == _vinculo_independente(dados)
    _ct, _design, estado = temas._pacote_jev(dados, "")
    assert estados == [estado]
    assert calls == ['tts'] * recuperacao.TETO['tts']


@pytest.mark.parametrize('nota', [float('nan'), float('inf'), -float('inf'), -1.0, 11.0, True, '9'])
def test_registrar_jev_recusa_nota_invalida_antes_de_persistir(tmp_path, nota):
    dados = _roteiro_recibo()
    with pytest.raises(RuntimeError, match='nota Jev invalida'):
        pipeline._registrar_jev(str(tmp_path), dados, nota, 'fake', 1, True,
                               vinculo=_vinculo_independente(dados))
    assert list(tmp_path.iterdir()) == []
    assert 'jev' not in dados


@pytest.mark.parametrize('score', [float('nan'), float('inf'), -float('inf')])
def test_judge_nota_nao_finita_nao_vira_aprovacao(monkeypatch, offline_sem_rede, score):
    from dramamuse import temas
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    monkeypatch.setattr(temas, 'consultar_jev', lambda *a: _resposta(score))
    with pytest.raises(RuntimeError, match='resposta Jev invalida'):
        temas.julgar_roteiro(_roteiro_recibo())


@pytest.mark.parametrize('reescrita_aprovada', [True, False])
def test_recibo_geracao_e_reescrita_vinculam_suas_versoes(monkeypatch, tmp_path,
                                                       offline_sem_rede, reescrita_aprovada, tentativa):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    pedidos, estados, narrados = [], [], []

    def llm_falso(*args, **kwargs):
        pedidos.append(args)
        return _roteiro_json(17 if len(pedidos) == 1 else 22)

    def transporte(estado, perguntas):
        estados.append(estado)
        return _resposta(7.56 if len(estados) == 1 else (7.2 if reescrita_aprovada else 1))

    def sintetizar(falas, pasta, *args, **kwargs):
        dados = json.loads((Path(pasta) / 'roteiro.json').read_text())
        narrados.append(dados)
        durs = [5.0 if len(narrados) <= 2 else 6.8] * 6
        return 'fake.mp3', [], [], durs, {}

    monkeypatch.setattr(llm, '_chamar_llm', llm_falso)
    monkeypatch.setattr(temas, 'consultar_jev', transporte)
    monkeypatch.setattr(tts, 'sintetizar_cenas', sintetizar)
    monkeypatch.setattr(minimax, 'gerar_imagem', lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError('sentinela imagem depois das versoes julgadas')))
    with pytest.raises(RuntimeError, match=r"voz medida 30\.0s fora de 38-42s"):
        pipeline.rodar_tema('tema', str(tmp_path))
    final = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert len(estados) == 1
    assert len(narrados) == 2  # ritmo do PT, nao uma reescrita do roteiro
    assert narrados[0]["narracao"] == narrados[1]["narracao"]
    assert narrados[0]['jev']['nota'] == 8.4
    assert narrados[0]['jev']['vinculo'] == _vinculo_independente(narrados[0])
    _ct, _design, estado = temas._pacote_jev(narrados[0], "")
    assert estados[0] == estado
    assert final['jev']['aprovado'] is True
    mutado = json.loads(json.dumps(final))
    mutado['cenas'][0]['prompt_imagem'] = 'prompt trocado'
    assert temas.recibo_jev_valido(final['jev'], mutado) is False


@pytest.mark.parametrize('reaproveitar', [True, False])
def test_recibo_captura_contexto_antes_do_judge(monkeypatch, tmp_path, offline_sem_rede, reaproveitar, tentativa):
    from dramamuse import llm, temas, tts
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setenv('GEMINI_API_KEY', 'fake')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'fake')
    monkeypatch.setenv('TYPESAFE_MODELO', 'fake-antes-do-judge')
    if reaproveitar:
        _cache_recibo(tmp_path, _roteiro_recibo())
    monkeypatch.setattr(llm, '_chamar_llm', lambda *a, **k: json.dumps(_roteiro_recibo()))

    def transporte(estado, perguntas):
        monkeypatch.setenv('TYPESAFE_MODELO', 'fake-depois-do-judge')
        return _resposta(7.2)

    monkeypatch.setattr(temas, 'consultar_jev', transporte)
    monkeypatch.setattr(tts, 'sintetizar_cenas', lambda *a: (_ for _ in ()).throw(RuntimeError(_TTS_RECIBO)))
    with pytest.raises(recuperacao.Esgotada) as exc:
        pipeline.rodar_tema('tema', str(tmp_path), reaproveitar=reaproveitar)
    assert 'recuperacao esgotada na etapa tts' in str(exc.value)
    assert _TTS_RECIBO in str(exc.value)
    final = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert final['jev']['vinculo']['modelo'] == 'fake-antes-do-judge'
    monkeypatch.setenv('TYPESAFE_MODELO', 'fake-antes-do-judge')
    assert final['jev']['vinculo'] == _vinculo_independente(final)


def test_falha_sem_nota_nao_persiste_vinculo_autorizante(monkeypatch, tmp_path, offline_sem_rede, tentativa):
    _cache_recibo(tmp_path, _roteiro_recibo())
    caminho = tmp_path / 'tema' / 'roteiro.json'
    antes = caminho.read_bytes()
    with pytest.raises(RuntimeError, match='TYPESAFE_API_KEY ausente') as exc:
        pipeline.rodar_tema('tema', str(tmp_path), reaproveitar=True)
    assert 'TYPESAFE_API_KEY ausente' in str(exc.value)
    if tentativa:
        final = json.loads(tentativa["roteiro.json"].decode("utf-8"))
        assert final['jev']['nota'] is None
        assert final['jev']['aprovado'] is False
        assert 'vinculo' not in final['jev']
    else:
        assert caminho.read_bytes() == antes


def test_campo_vazio_conta_no_teto_de_correcoes_e_jev_reprova_na_terceira(
        monkeypatch, tmp_path, capsys):
    from dramamuse import llm, temas
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    v1_vazia = json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": "", "prompt_imagem": "a 40-year-old man"}]
        + [{"fala": " ".join(["noite"] * 22), "prompt_imagem": "a 40-year-old man"}] * 5,
    })
    respostas_llm = [v1_vazia, _roteiro_json(), _roteiro_json()]
    chamadas_llm = []
    chamadas_jev = []

    def llm_falso(*args, **kwargs):
        chamadas_llm.append(len(chamadas_llm) + 1)
        return respostas_llm[len(chamadas_llm) - 1]

    def jev_falso(estado, perguntas):
        chamadas_jev.append(estado)
        return _resposta(4)

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)

    with pytest.raises(RuntimeError, match=r"roteiro reprovado pelo Jev: .*apos 2 correcoes"):
        pipeline.rodar_tema("tema", str(tmp_path))

    saida = capsys.readouterr().out
    assert len(chamadas_llm) == 3
    assert len(chamadas_jev) == 2
    assert "LLM tentativa 3 recusada" not in saida
    assert saida.count("pedindo reescrita...") == 2


def test_campo_vazio_conta_no_teto_de_correcoes_e_regra_local_levanta_permanente(
        monkeypatch, tmp_path, capsys):
    from dramamuse import llm, temas
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    v1_vazia = json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": "", "prompt_imagem": "a 40-year-old man"}]
        + [{"fala": " ".join(["noite"] * 22), "prompt_imagem": "a 40-year-old man"}] * 5,
    })
    curto = _roteiro_json(palavras_por_cena=5)
    respostas_llm = [v1_vazia, curto, curto]
    chamadas_llm = []

    def llm_falso(*args, **kwargs):
        chamadas_llm.append(len(chamadas_llm) + 1)
        return respostas_llm[len(chamadas_llm) - 1]

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev",
                        lambda *a, **k: pytest.fail("nao deveria chegar ao Jev"))

    with pytest.raises(recuperacao.Permanente, match=r"ROTEIRO reprovado apos 2 correcoes"):
        pipeline.rodar_tema("tema", str(tmp_path))

    saida = capsys.readouterr().out
    assert len(chamadas_llm) == 3
    assert "LLM tentativa 3 recusada" not in saida
    assert saida.count("pedindo reescrita...") == 2


class _RespJev:
    def __init__(self, status_code: int, payload=None, json_erro: Exception | None = None):
        self.status_code = status_code
        self._payload = payload
        self._json_erro = json_erro

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error", response=self)

    def json(self):
        if self._json_erro is not None:
            raise self._json_erro
        return self._payload


def test_consultar_jev_401_falha_na_primeira_sem_retentar(monkeypatch, capsys):
    import requests
    from dramamuse import temas

    monkeypatch.setenv("TYPESAFE_API_KEY", "segredo-jev-401-teste")
    chamadas = []
    pausas = []
    monkeypatch.setattr(temas, "_dormir", pausas.append)
    monkeypatch.setattr(requests, "post", lambda *a, **k: chamadas.append(a) or _RespJev(401))

    with pytest.raises(RuntimeError, match="Jev falhou"):
        temas.consultar_jev({"hook": "x"}, {"qualidade": {}})

    assert len(chamadas) == 1
    assert pausas == []
    assert "repetindo..." not in capsys.readouterr().out


def test_consultar_jev_503_503_ok_aprova_com_3_chamadas(monkeypatch, capsys):
    import requests
    from dramamuse import temas

    monkeypatch.setenv("TYPESAFE_API_KEY", "segredo-jev-503-teste")
    respostas = iter([
        _RespJev(503),
        _RespJev(503),
        _RespJev(200, {"answers": _resposta(8)}),
    ])
    chamadas = []
    pausas = []
    monkeypatch.setattr(temas, "_dormir", pausas.append)
    monkeypatch.setattr(requests, "post", lambda *a, **k: chamadas.append(a) or next(respostas))

    resp = temas.consultar_jev({"hook": "x"}, {"qualidade": {}})
    assert resp == _resposta(8)
    assert len(chamadas) == 3
    assert len(pausas) == 2
    assert capsys.readouterr().out.count("repetindo...") == 2


def test_consultar_jev_tres_503_nao_imprime_repetindo_na_ultima(monkeypatch, capsys):
    import requests
    from dramamuse import temas

    monkeypatch.setenv("TYPESAFE_API_KEY", "segredo-jev-503x3-teste")
    chamadas = []
    pausas = []
    monkeypatch.setattr(temas, "_dormir", pausas.append)
    monkeypatch.setattr(requests, "post", lambda *a, **k: chamadas.append(a) or _RespJev(503))

    with pytest.raises(RuntimeError, match="Jev falhou 3x"):
        temas.consultar_jev({"hook": "x"}, {"qualidade": {}})

    assert len(chamadas) == 3
    assert len(pausas) == 2
    saida = capsys.readouterr().out
    assert saida.count("repetindo...") == 2
    assert "tentativa 3" not in saida


def test_consultar_jev_json_invalido_falha_na_primeira_e_redige_segredo(monkeypatch, capsys):
    import requests
    from dramamuse import temas

    segredo = "ts_super_secret_token_987654321"
    monkeypatch.setenv("TYPESAFE_API_KEY", segredo)
    chamadas = []
    pausas = []
    monkeypatch.setattr(temas, "_dormir", pausas.append)
    erro_json = requests.exceptions.JSONDecodeError(
        f"Invalid JSON echoing {segredo}", f"{segredo}", 0)
    monkeypatch.setattr(
        requests, "post",
        lambda *a, **k: chamadas.append(a) or _RespJev(200, json_erro=erro_json),
    )

    with pytest.raises(ValueError) as exc:
        temas.consultar_jev({"hook": "x"}, {"qualidade": {}})

    assert len(chamadas) == 1
    assert pausas == []
    assert segredo not in str(exc.value)
    assert "***" in str(exc.value)
    assert segredo not in capsys.readouterr().out
