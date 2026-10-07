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
        assert isinstance(estado, dict)
        assert "hook" in estado and "cliffhanger" in estado
        assert "noite" in estado["hook"] or any(
            "noite" in (s.get("speech") or "") for s in estado.get("scenes") or [])
        assert perguntas["qualidade"]["type"] == "score"
        assert perguntas["publish_ready"]["type"] == "noul"
        assert perguntas["needs_rewrite"]["type"] == "noul"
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
    assert "unpublishable" in pedidos[1][-1]["content"]
    assert "average" in pedidos[2][-1]["content"]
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


def test_reaproveitar_sem_nota_reprova_antes_de_tts(monkeypatch, tmp_path):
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
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["aprovado"] is False
    assert roteiro["jev"]["nota"] == 5.0


def test_reaproveitar_sem_nota_aprovado_so_entao_narra(monkeypatch, tmp_path):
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
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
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


def test_reaproveitar_nota_8_segue_sem_novo_julgamento(monkeypatch, tmp_path):
    from dramamuse import minimax, temas, tts
    _gravar_roteiro(tmp_path, {"nota": 8.0, "motivo": "ok", "tentativa": 2, "aprovado": True})
    jev_calls, tts_calls, imagens = [], [], []
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: jev_calls.append(a))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(tts_calls))

    def imagem(*args, **kwargs):
        imagens.append(args)
        raise RuntimeError("chegou na imagem")

    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    with pytest.raises(RuntimeError, match="chegou na imagem"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert jev_calls == []
    assert tts_calls
    assert imagens


def test_terceira_aprovacao_julga_reescrita_de_duracao_antes_da_nova_tts(monkeypatch, tmp_path):
    """Passar so na 3a nao esgota a duracao. A reescrita e julgada e, se falha, nao narra."""
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    ordem = []
    notas = [0, 4, 9, 3]

    def llm_falso(base, model, chave, mensagens):
        ordem.append("llm")
        return _roteiro_json(17)  # 102 palavras: ritmo nao cabe em 38-42s

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match=r"roteiro reprovado pelo Jev: 3\.3/10 apos 4 tentativas"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 4  # 3 de qualidade + 1 de duracao
    assert ordem.count("jev") == 4
    assert imagens == []
    # TTS da medicao so depois das 3 primeiras notas; a reescrita reprovada nao narra
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    assert tts_pos[0] > jev_pos[2]
    assert all(t < jev_pos[3] for t in tts_pos)


def test_reescrita_de_duracao_aprovada_narra_e_rejeita_sem_imagem(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [0, 4, 9, 9]
    ordem = []

    def llm_falso(base, model, chave, mensagens):
        ordem.append("llm")
        return _roteiro_json(17)

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="episodio rejeitado"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 4
    assert ordem.count("jev") == 4
    assert imagens == []
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    # segunda leva de TTS so depois da 4a nota (>= 8)
    assert any(t > jev_pos[3] for t in tts_pos)
    assert all(t > jev_pos[2] for t in tts_pos)


def test_nota_7_96_exibida_como_8_passa_e_7_94_nao():
    """O log em 1 casa e o corte. 7.96 vira 8.0; 7.94 vira 7.9."""
    nota, motivo = mapear_nota_0_a_10(_resposta(7.16))
    assert nota == 7.96
    assert nota_julgada(nota) == 8.0
    assert f"{nota:.1f}" == "8.0"
    assert passa_corte(nota)
    assert "very good" in motivo
    abaixo, _ = mapear_nota_0_a_10(_resposta(7.15))
    assert abaixo == 7.94
    assert nota_julgada(abaixo) == 7.9
    assert not passa_corte(abaixo)
    assert nota_julgada(mapear_nota_0_a_10(_resposta(7.56))[0]) == 8.4
    assert passa_corte(mapear_nota_0_a_10(_resposta(7.2))[0])


def test_8_4_que_cabe_nao_e_substituido(monkeypatch, tmp_path):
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
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["nota"] == 8.4
    assert roteiro["jev"]["aprovado"] is True
    assert roteiro["jev"]["tentativa"] == 1


def test_segunda_nota_exibida_8_nao_para_no_teto_de_3(monkeypatch, tmp_path):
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
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["nota"] == 8.0
    assert roteiro["jev"]["aprovado"] is True
    assert roteiro["jev"]["tentativa"] == 2


def test_reescrita_de_duracao_com_7_96_continua(monkeypatch, tmp_path):
    """Caso de 2026-10-02: 8.4 passa, a reescrita projeta 7.96 e o log diz 8.0.

    8.0 tem de seguir para a nova narracao. Nao e reprovado apos 2 tentativas.
    """
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [7.56, 7.16]
    ordem = []

    def llm_falso(base, model, chave, mensagens):
        ordem.append("llm")
        return _roteiro_json(17)  # 102 palavras: fora de 38-42s, pede reescrita

    def jev_falso(estado, perguntas):
        ordem.append("jev")
        return _resposta(notas[ordem.count("jev") - 1])

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        ordem.append("tts")
        durs = [len(f.split()) / 3.25 for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}

    imagens = []
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(temas, "consultar_jev", jev_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))
    with pytest.raises(RuntimeError, match="episodio rejeitado"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 2
    assert ordem.count("jev") == 2
    assert imagens == []
    jev_pos = [i for i, ev in enumerate(ordem) if ev == "jev"]
    tts_pos = [i for i, ev in enumerate(ordem) if ev == "tts"]
    assert tts_pos and tts_pos[0] > jev_pos[0]
    # a narracao da reescrita so roda depois da nota exibida 8.0
    assert any(t > jev_pos[1] for t in tts_pos)
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["jev"]["nota"] == 8.0
    assert roteiro["jev"]["aprovado"] is True


def test_reescrita_reprovada_nao_apaga_o_roteiro_aprovado(monkeypatch, tmp_path):
    """Duracao fora pede reescrita, mas nota exibida < 8 nao descarta o 8.4."""
    from dramamuse import llm, minimax, temas, tts
    monkeypatch.setenv("META_API_KEY", "fake")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [7.56, 1]
    ordem = []

    def llm_falso(base, model, chave, mensagens):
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
    with pytest.raises(RuntimeError, match=r"roteiro reprovado pelo Jev: 1\.1/10 apos 2 tentativas"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert ordem.count("llm") == 2
    assert ordem.count("jev") == 2
    roteiro = json.loads((tmp_path / "tema" / "roteiro.json").read_text(encoding="utf-8"))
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
    from dramamuse.temas import _perguntas_qualidade_roteiro, CRITERIOS_QUALIDADE_ROTEIRO
    qs = _perguntas_qualidade_roteiro()
    assert set(qs) == {"qualidade", "publish_ready", "needs_rewrite"}
    assert qs["qualidade"]["criteria"] == CRITERIOS_QUALIDADE_ROTEIRO
    assert "Rate this ready horror" in qs["qualidade"]["instructions"]
    assert "publish-ready" in qs["publish_ready"]["instructions"]
    assert "rewritten once" in qs["needs_rewrite"]["instructions"]
    # criteria stay concrete English (no Portuguese markers from the old list)
    joined = " ".join(CRITERIOS_QUALIDADE_ROTEIRO)
    assert "impublicavel" not in joined
    assert "without reservation" in joined


def test_avaliar_dry_run_nao_chama_jev(monkeypatch):
    from dramamuse import temas
    chamadas = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a) or {})
    nota, motivos = temas.avaliar("tema qualquer", [], dry_run=True)
    assert nota == 0.75 and motivos == [] and chamadas == []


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
@pytest.mark.parametrize('entrada', ['judge', 'avaliar', 'humor', 'tema_pt', 'tema_en',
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
    elif entrada == 'avaliar':
        executar = lambda: temas.avaliar('x', [])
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
@pytest.mark.parametrize('entrada', ['judge', 'avaliar', 'humor', 'tema', 'lote'])
def test_offline_invalido_recusa_mesmo_dry_run(monkeypatch, tmp_path, offline_sem_rede,
                                             flag, entrada):
    from dramamuse import musica, temas
    _flag_offline(monkeypatch, flag)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('DRAMAMUSE_TEMPORADA', str(tmp_path / 'nao-existe'))
    with pytest.raises(RuntimeError) as exc:
        if entrada == 'judge':
            temas.julgar_roteiro('x', dry_run=True)
        elif entrada == 'avaliar':
            temas.avaliar('x', [], dry_run=True)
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
    assert temas.avaliar('x', [], dry_run=True) == (0.75, [])
    assert musica.classificar_humor('x', dry_run=True) == 'noturno_neutro'
    assert temas.jev_offline(True) is True
    assert consultas == []


@pytest.mark.parametrize('flag,dry_run', [(f, False) for f in _FLAGS_FALSE] +
                         [(f, True) for f in _FLAGS_FALSE + _FLAGS_TRUE])
@pytest.mark.parametrize('entrada', ['tema', 'lote'])
def test_offline_pipeline_valido_chega_depois_do_judge(monkeypatch, tmp_path,
                                                      offline_sem_rede, flag, dry_run, entrada):
    from dramamuse import tts
    _flag_offline(monkeypatch, flag)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    pedidos, estados, imagens, tts_calls = _preparar(monkeypatch, tmp_path, [7.2])

    def sintetizar(*args, **kwargs):
        tts_calls.append('sentinela')
        raise RuntimeError('sentinela depois do judge')

    monkeypatch.setattr(tts, 'sintetizar_cenas', sintetizar)
    if entrada == 'tema':
        with pytest.raises(RuntimeError) as exc:
            pipeline.rodar_tema('tema', str(tmp_path / 'out'), dry_run=dry_run)
        assert str(exc.value) == 'sentinela depois do judge'
    else:
        fila = tmp_path / 'fila.txt'
        fila.write_text('tema\n', encoding='utf-8')
        with pytest.raises(SystemExit) as exc:
            pipeline.rodar_lote(str(fila), str(tmp_path / 'out'), dry_run=dry_run)
        assert str(exc.value) == 'Falhas:\ntema: sentinela depois do judge'
    dados = json.loads((tmp_path / 'out' / 'tema' / 'roteiro.json').read_text())
    assert dados['jev']['nota'] == (9.0 if dry_run else 8.0)
    assert dados['jev']['motivo'] == ('dry-run: Jev skipped' if dry_run else
                                      'very good: almost ready, payoff needs one tighten')
    assert len(estados) == (0 if dry_run else 1)
    assert len(pedidos) == (0 if dry_run else 1)
    assert tts_calls == ['sentinela']
    assert imagens == []
