"""Recuperação por etapa pelo pipeline público, sem rede."""
import json
import os

import pytest

from dramamuse import llm, minimax, pipeline, recuperacao, render, tts


def _roteiro():
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": " ".join(["noite"] * 22),
                   "prompt_imagem": "a 40-year-old man"}] * 6,
    })


def _tts_ok():
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        durs = [6.8] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(b"RIFF")
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}
    return sintetizar


def _png(prompt, destino, dry_run=False, **kwargs):
    with open(destino, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
    return "minimax"


def _mp4(imagens, audio, ass, destino, durs=None, bgm=None):
    with open(destino, "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42")
    return destino


@pytest.fixture
def geracao(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("META_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro())
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_ok())
    monkeypatch.setattr(minimax, "gerar_imagem", _png)
    monkeypatch.setattr(render, "montar", _mp4)
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: None)
    monkeypatch.setattr("dramamuse.musica.garantir", lambda *a, **k: None)
    monkeypatch.setattr("dramamuse.musica.classificar_humor", lambda *a, **k: "noturno_neutro")
    def _srt(frases, dest):
        with open(dest, "w", encoding="utf-8") as f:
            f.write("1\n")
        return dest

    def _ass(frases, dest, gancho=None):
        with open(dest, "w", encoding="utf-8") as f:
            f.write("Dialogue:")
        return dest

    monkeypatch.setattr("dramamuse.subs.escrever_srt", _srt)
    monkeypatch.setattr("dramamuse.subs.escrever_ass", _ass)
    return tmp_path


def test_imagem_falha_uma_vez_e_so_repete_a_etapa(geracao, monkeypatch):
    chamadas = {"img": 0, "tts": 0}

    def tts_conta(*a, **k):
        chamadas["tts"] += 1
        return _tts_ok()(*a, **k)

    def img(prompt, destino, dry_run=False):
        chamadas["img"] += 1
        if chamadas["img"] == 1:
            raise RuntimeError("minimax 502")
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", img)
    with pytest.raises(RuntimeError, match="minimax 502"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    tts_antes = chamadas["tts"]
    assert tts_antes >= 1
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert os.path.isfile(res["mp4"])
    estado = json.loads(open(os.path.join(res["pasta"], "recuperacao.json"), encoding="utf-8").read())
    assert estado["policy"] == recuperacao.POLICY
    assert "imagens" in estado["concluidas"]
    assert estado["esgotada"] is None
    assert chamadas["tts"] == tts_antes
    assert chamadas["img"] > 6  # primeira cena falhou; a retomada recomeça a etapa
    assert not os.path.isfile(os.path.join(res["pasta"], "publicacao.json"))


def test_esgotamento_deixa_estado_explicito_sem_publicar(geracao, monkeypatch):
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("minimax 502")))
    with pytest.raises(RuntimeError, match="minimax 502"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    with pytest.raises(recuperacao.Esgotada, match="recuperacao esgotada na etapa imagens"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = geracao / "o-quarto-7-estava-ocupado"
    estado = json.loads((pasta / "recuperacao.json").read_text(encoding="utf-8"))
    assert estado["esgotada"] == "imagens"
    assert estado["tentativas"]["imagens"] >= estado["teto"]["imagens"]
    assert not (pasta / "publicacao.json").exists()
    assert not (pasta / "short.mp4").exists()


def test_restart_nao_repete_tts(geracao, monkeypatch):
    tts_n = {"n": 0}

    def tts_conta(*a, **k):
        tts_n["n"] += 1
        return _tts_ok()(*a, **k)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    res1 = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = res1["pasta"]
    primeira = tts_n["n"]
    assert primeira >= 1
    estado = recuperacao.carregar(pasta)
    tts_saida = estado.get("saidas", {}).get("tts")
    for nome in ("short.mp4", "legendas.srt", "legendas.ass", "verificacao.json"):
        p = os.path.join(pasta, nome)
        if os.path.isfile(p):
            os.unlink(p)
    for png in os.listdir(pasta):
        if png.startswith("cena-") and png.endswith(".png"):
            os.unlink(os.path.join(pasta, png))
    estado["concluidas"] = ["tts"]
    estado["saidas"] = {"tts": tts_saida}
    estado["esgotada"] = None
    recuperacao.salvar(pasta, estado)
    res2 = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert tts_n["n"] == primeira
    assert os.path.isfile(res2["mp4"])
    final = recuperacao.carregar(res2["pasta"])
    assert "tts" in final["concluidas"]
    assert "render" in final["concluidas"]


def test_reescrita_de_duracao_retoma_take_aceito(geracao, monkeypatch):
    """Take rejeitado não fecha TTS; resume usa o take de 38–42s e não sintetiza de novo."""
    pps = 3.25
    tts_n = {"n": 0}
    pedidos = []

    def roteiro(n):
        return json.dumps({
            "titulo": "t",
            "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": " ".join(["noite"] * n),
                       "prompt_imagem": "a 40-year-old man"}] * 6,
        })

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        tts_n["n"] += 1
        durs = [len(f.split()) / pps * 1.10 / (1 + ritmo / 100) for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(bytes([tts_n["n"]]))
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}

    def llm_falso(*a, **k):
        pedidos.append(a)
        return roteiro(18 if len(pedidos) == 1 else 22)

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt("crash apos tts")))
    with pytest.raises(KeyboardInterrupt):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = geracao / "o-quarto-7-estava-ocupado"
    estado = recuperacao.carregar(str(pasta))
    assert "tts" in estado["concluidas"]
    saida = estado["saidas"]["tts"]
    assert 38 <= sum(saida["durs"]) <= 42
    tts_antes = tts_n["n"]
    assert tts_antes >= 3
    assert (pasta / "narracao.mp3").read_bytes() == bytes([tts_antes])
    monkeypatch.setattr(minimax, "gerar_imagem", _png)
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert tts_n["n"] == tts_antes
    manifesto = json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))
    assert 38 <= manifesto["duracao_narracao_s"] <= 42
    assert os.path.isfile(res["mp4"])
    assert not os.path.isfile(os.path.join(res["pasta"], "publicacao.json"))


def test_falha_nao_sobrescreve_canonico_sem_sidecar(geracao, monkeypatch):
    pasta = geracao / "o-quarto-7-estava-ocupado"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"antigo")
    (pasta / "roteiro.json").write_text('{"titulo": "ANTIGO"}', encoding="utf-8")
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("parei no TTS")))
    with pytest.raises(RuntimeError, match="parei no TTS"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao), dry_run=True)
    assert json.loads((pasta / "roteiro.json").read_text(encoding="utf-8")) == {"titulo": "ANTIGO"}
    assert (pasta / "short.mp4").read_bytes() == b"antigo"
    assert not (pasta / "recuperacao.json").exists()


def test_falha_de_imagem_invalida_render(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"mp4")
    (pasta / "verificacao.json").write_text("{}", encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    recuperacao.marcar_ok(str(pasta), "render", {"mp4": "short.mp4"})
    recuperacao.registrar_falha(str(pasta), "imagens", RuntimeError("boom"))
    assert not (pasta / "short.mp4").exists()
    assert not (pasta / "verificacao.json").exists()
    estado = recuperacao.carregar(str(pasta))
    assert "render" not in estado["concluidas"]
