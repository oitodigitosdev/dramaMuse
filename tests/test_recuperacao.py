"""Recuperação por etapa pelo pipeline público, sem rede."""
import copy
import json
import os

import pytest

from dramamuse import capa, llm, minimax, pipeline, recuperacao, render, tts


def _queimar_falso(video_in, capa_jpg, video_out):
    """Sem ffmpeg nos testes: copia o video e devolve o caminho."""
    with open(video_out, "wb") as f:
        f.write(open(video_in, "rb").read())
    return video_out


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
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro())
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_ok())
    monkeypatch.setattr(minimax, "gerar_imagem", _png)
    monkeypatch.setattr(render, "montar", _mp4)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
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

    def img(prompt, destino, dry_run=False, **kwargs):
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


def test_retomada_de_roteiro_en_preserva_o_recibo_jev(monkeypatch, tmp_path, temporada_en):
    """Roteiro EN na forma que o app grava (imagens/estilo_voz por cena) e recibo
    Jev valido: retomar nao pode invalidar o recibo so por normalizar.

    Regressao real (2026-10-10): `_normalizar_roteiro` reconstruia cada cena como
    {"fala", "prompt_imagem"} — perdia `imagens` e `estilo_voz` — e o vinculo do
    recibo virava obsoleto; o episodio ja pago ficava preso sem retomar."""
    from dramamuse import temas

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    cenas = [
        {"fala": " ".join(["night"] * 40),
         "prompt_imagem": f"scene {i}",
         # 0,5 cabe em tomadas de 1,8-6 s. 0,9 numa cena de 13 s deixa 1,3 s
         # e o planejador recusa, em vez de ignorar o corte.
         "imagens": [{"descricao": f"scene {i} a", "ancora": 0.0},
                     {"descricao": f"scene {i} b", "ancora": 0.5}],
         "estilo_voz": "nervous"}
        for i in range(6)
    ]
    roteiro = {
        "titulo": "t",
        "narracao": " ".join(c["fala"] for c in cenas),
        "metadados": {"titulo_post": "The night bus", "descricao": "t",
                      "hashtags": ["#terror"], "comentario_fixado": "?"},
        "cenas": cenas,
    }
    roteiro["jev"] = {"nota": 9.0, "motivo": "ok", "tentativa": 1,
                      "corte": temas.CORTE_QUALIDADE_ROTEIRO, "aprovado": True,
                      "vinculo": temas.vinculo_jev(roteiro, False)}
    assert temas.recibo_jev_valido(roteiro["jev"], roteiro)

    pasta = tmp_path / "s01e12-season-outline"
    pasta.mkdir()
    (pasta / "roteiro.json").write_text(json.dumps(roteiro, ensure_ascii=False),
                                        encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    ct = pipeline.perfil_ativo()
    falas = [c["fala"] for c in cenas]
    recuperacao.atualizar_insumos(str(pasta), falas, {
        "tts": [falas, [c["estilo_voz"] for c in cenas],
                pipeline.vozes_personagem(roteiro, ct), None, ct.nome, False],
        "imagens": [[c["imagens"] for c in cenas], ct.nome, False],
        "legendas": [[], []],
    })
    recuperacao.marcar_ok(str(pasta), "tts", {"audio": "narracao.mp3",
                                              "durs": [13.0] * 6, "ritmo": 10,
                                              "provedor_tts": "gemini",
                                              "marcas": [], "sentencas": []})
    nomes = []
    for i in range(12):
        nome = f"imagem-{i + 1:02d}.png"
        (pasta / nome).write_bytes(b"\x89PNG\r\n\x1a\n")
        nomes.append(nome)
    recuperacao.marcar_ok(str(pasta), "imagens", {"imagens": nomes,
                                                  "origens": ["minimax"] * 12})
    (pasta / "narracao.mp3").write_bytes(b"RIFF")
    (pasta / "fala-01.mp3").write_bytes(b"RIFF")
    (pasta / "legendas.srt").write_text("1\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("Dialogue:", encoding="utf-8")
    recuperacao.marcar_ok(str(pasta), "legendas", {"srt": "legendas.srt",
                                                   "ass": "legendas.ass"})

    upstream = {"llm": 0, "tts": 0, "imagem": 0, "jev": 0}

    def conta(nome):
        def falha(*a, **k):
            upstream[nome] += 1
            raise AssertionError(f"{nome} nao pode rodar na retomada")
        return falha

    monkeypatch.setattr("dramamuse.llm._chamar_llm", conta("llm"))
    monkeypatch.setattr("dramamuse.tts.sintetizar_cenas", conta("tts"))
    monkeypatch.setattr("dramamuse.minimax.gerar_imagem", conta("imagem"))
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", conta("jev"))
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: None)
    monkeypatch.setattr("dramamuse.musica.garantir", lambda *a, **k: 0)

    def montar_tomadas(p, tomadas, audio, ass, saida, bgm=None):
        with open(saida, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return saida

    monkeypatch.setattr("dramamuse.render.montar_tomadas", montar_tomadas)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)

    res = pipeline.rodar_tema("s01e12 season outline", str(tmp_path))
    assert os.path.isfile(res["mp4"])
    assert upstream == {"llm": 0, "tts": 0, "imagem": 0, "jev": 0}, upstream


def _roteiro_retomada(n_cenas: int, palavras: int) -> dict:
    """Cenas na forma que o app grava no EN: fala, imagens e estilo_voz."""
    base, resto = divmod(palavras, n_cenas)
    cenas = []
    for i in range(n_cenas):
        n = base + (1 if i < resto else 0)
        cenas.append({
            "fala": " ".join(["night"] * n),
            "prompt_imagem": f"scene {i}",
            "imagens": [{"descricao": f"scene {i} a", "ancora": 0.1},
                        {"descricao": f"scene {i} b", "ancora": 0.9}],
            "estilo_voz": "nervous",
        })
    return {
        "titulo": "The night bus",
        "narracao": " ".join(c["fala"] for c in cenas),
        "metadados": {"titulo_post": "The night bus", "descricao": "t",
                      "hashtags": ["#terror"], "comentario_fixado": "?"},
        "cenas": cenas,
    }


def _recibo(roteiro: dict) -> dict:
    from dramamuse import temas

    return {"nota": 9.0, "motivo": "ok", "tentativa": 1,
            "corte": temas.CORTE_QUALIDADE_ROTEIRO, "aprovado": True,
            "vinculo": temas.vinculo_jev(roteiro, False)}


def test_retomada_en_aceita_oito_cenas_e_250_palavras(monkeypatch):
    """Regressao real: roteiro EN de 8 cenas e 250 palavras cabe no perfil
    en_folclore e a normalizacao da retomada tem de preservar imagens,
    estilo_voz e o recibo Jev."""
    from dramamuse import temas

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    roteiro = _roteiro_retomada(8, 250)
    roteiro["jev"] = _recibo(roteiro)
    assert temas.recibo_jev_valido(roteiro["jev"], roteiro)
    imagens = copy.deepcopy([c["imagens"] for c in roteiro["cenas"]])
    estilos = [c["estilo_voz"] for c in roteiro["cenas"]]

    normalizado = pipeline._normalizar_roteiro(roteiro, "s01e21")

    assert len(normalizado["cenas"]) == 8
    assert sum(len(c["fala"].split()) for c in normalizado["cenas"]) == 250
    assert [c["imagens"] for c in normalizado["cenas"]] == imagens
    assert [c["estilo_voz"] for c in normalizado["cenas"]] == estilos
    assert temas.recibo_jev_valido(normalizado["jev"], normalizado)


def test_retomada_en_recusa_roteiro_fora_do_contrato(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    fora = _roteiro_retomada(5, 100)
    with pytest.raises(ValueError) as exc:
        pipeline._normalizar_roteiro(fora, "s01e21")
    assert str(exc.value) == (
        "roteiro fora do contrato: cenas: 5 (esperado 6 a 8); "
        "palavras: 100 (esperado 230 a 260)")


def test_retomada_pt_continua_no_contrato_de_40s(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    aceito = pipeline._normalizar_roteiro(_roteiro_retomada(6, 120), "tema")
    assert len(aceito["cenas"]) == 6
    assert aceito["cenas"][0]["estilo_voz"] == "nervous"
    assert aceito["cenas"][0]["imagens"][0]["descricao"] == "scene 0 a"
    with pytest.raises(ValueError) as exc:
        pipeline._normalizar_roteiro(_roteiro_retomada(8, 250), "tema")
    assert str(exc.value) == (
        "roteiro fora do contrato: cenas: 8 (esperado 5 a 7); "
        "palavras: 250 (esperado 90 a 140)")
