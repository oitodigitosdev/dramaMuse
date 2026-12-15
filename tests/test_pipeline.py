import pytest
"""Pipeline ponta a ponta em dry-run, com video curto para o teste ser rapido."""
import os

from pytest import mark

from dramamuse import pipeline


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_pipeline_dryrun(tmp_path, monkeypatch):
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    temas = tmp_path / "temas.txt"
    temas.write_text("o quarto 7 estava ocupado\n", encoding="utf-8")
    out = tmp_path / "out"
    res = pipeline.rodar_lote(str(temas), str(out), dry_run=True)
    assert len(res) == 1
    mp4 = res[0]["mp4"]
    assert os.path.exists(mp4) and os.path.getsize(mp4) > 10_000
    assert os.path.exists(os.path.join(res[0]["pasta"], "legendas.srt"))
    assert os.path.exists(os.path.join(res[0]["pasta"], "roteiro.json"))
    from dramamuse.verificar import verificar
    rel = verificar(res[0]["pasta"])
    assert rel["ok"] is False
    assert rel["perfil"] == "pt_40s"
    assert pipeline.ler_manifesto(res[0]["pasta"])["perfil"] == "pt_40s"
    assert "imagens: cena-01 placeholder, cena-02 placeholder, cena-03 placeholder, " \
           "cena-04 placeholder, cena-05 placeholder, cena-06 placeholder " \
           "(esperado todas minimax)" in rel["motivos"]


def test_render_com_capa_funde_na_passada_final_quando_funcao_aceita(monkeypatch, tmp_path):
    from dramamuse import capa, pipeline

    chamadas = []

    def montar_falso(imagens, audio, ass, saida, durs, bgm=None, capa_frame0=None):
        chamadas.append({"args": (imagens, audio, ass, saida), "capa_frame0": capa_frame0})
        return saida

    capa_jpg = str(tmp_path / "capa.jpg")
    saida = str(tmp_path / "short.mp4")
    mp = pipeline._render_com_capa_frame0(
        montar_falso, ("i", "a", "l", saida), {"durs": [1.0]},
        pasta=str(tmp_path), roteiro={"titulo": "t"}, prep=None, capa_jpg=capa_jpg)

    assert mp == saida
    assert chamadas == [{"args": ("i", "a", "l", saida), "capa_frame0": capa_jpg}]


def test_render_com_capa_cai_no_queimar_sem_kwarg(monkeypatch, tmp_path):
    from dramamuse import pipeline

    queimas = []
    monkeypatch.setattr(pipeline, "_queimar_capa_no_frame0",
                        lambda pasta, roteiro, mp, prep=None: queimas.append(mp))
    saida = str(tmp_path / "short.mp4")

    def montar_antigo(imagens, audio, ass, saida, durs, bgm=None):
        return saida

    mp = pipeline._render_com_capa_frame0(
        montar_antigo, ("i", "a", "l", saida), {"durs": [1.0]},
        pasta=str(tmp_path), roteiro={"titulo": "t"}, prep=None,
        capa_jpg=str(tmp_path / "capa.jpg"))
    assert mp == saida and queimas == [saida]


def test_render_com_capa_cai_no_queimar_se_queimar_foi_monkeypatched(monkeypatch, tmp_path):
    from dramamuse import capa, pipeline

    chamadas = []
    monkeypatch.setattr(pipeline, "_capa_do_frame0",
                        lambda pasta, roteiro, prep=None: str(tmp_path / "capa.jpg"))
    monkeypatch.setattr(
        capa, "queimar_no_frame0",
        lambda vin, cjpg, vout: (chamadas.append((vin, cjpg, vout)),
                                 open(vout, "wb").write(b"x"), vout)[-1])
    saida = tmp_path / "short.mp4"
    saida.write_bytes(b"x")

    recebidos = []

    def montar_novo(imagens, audio, ass, saida, durs, bgm=None, capa_frame0=None):
        recebidos.append(capa_frame0)
        return saida

    mp = pipeline._render_com_capa_frame0(
        montar_novo, ("i", "a", "l", str(saida)), {"durs": [1.0]},
        pasta=str(tmp_path), roteiro={"titulo": "t"}, prep=None,
        capa_jpg=str(tmp_path / "capa.jpg"))
    assert mp == str(saida)
    assert recebidos == [None]  # chamou sem capa_frame0 (fallback)
    assert len(chamadas) == 1 and chamadas[0][0] == str(saida)


def test_render_com_capa_cai_no_queimar_com_wraps(monkeypatch, tmp_path):
    import functools
    from dramamuse import capa, pipeline

    chamadas = []
    original = capa.queimar_no_frame0

    @functools.wraps(original)
    def queimar_envelopado(vin, cjpg, vout):
        chamadas.append((vin, cjpg, vout))
        with open(vout, "wb") as f:
            f.write(b"x")
        return vout

    # functools.wraps preserva __module__ e __name__; so a identidade difere
    assert queimar_envelopado.__module__ == original.__module__
    assert queimar_envelopado.__name__ == original.__name__
    monkeypatch.setattr(capa, "queimar_no_frame0", queimar_envelopado)
    monkeypatch.setattr(pipeline, "_capa_do_frame0",
                        lambda pasta, roteiro, prep=None: str(tmp_path / "capa.jpg"))
    assert pipeline._capa_queimar_original() is False
    saida = tmp_path / "short.mp4"
    saida.write_bytes(b"x")
    recebidos = []

    def montar_novo(imagens, audio, ass, saida, durs, bgm=None, capa_frame0=None):
        recebidos.append(capa_frame0)
        return saida

    mp = pipeline._render_com_capa_frame0(
        montar_novo, ("i", "a", "l", str(saida)), {"durs": [1.0]},
        pasta=str(tmp_path), roteiro={"titulo": "t"}, prep=None,
        capa_jpg=str(tmp_path / "capa.jpg"))
    assert mp == str(saida)
    assert recebidos == [None]
    assert len(chamadas) == 1 and chamadas[0][0] == str(saida)


def test_reaproveitar_roteiro_legado(tmp_path):
    from dramamuse.pipeline import _normalizar_roteiro
    fala = " ".join(["palavra"] * 18)
    legado = {"titulo": "O poco", "narracao": "x",
              "cenas": [{"prompt_imagem": "p", "legenda": "Ninguem acreditou " + fala}]
              + [{"prompt_imagem": "p2", "texto": fala}] * 5}
    r = _normalizar_roteiro(legado, "tema")
    assert r["cenas"][0]["fala"] == "Ninguem acreditou " + fala
    assert r["cenas"][1]["fala"] == fala
    assert r["metadados"]["titulo_post"] == "O poco"


def test_reaproveitar_recusa_roteiro_fora_do_contrato():
    import pytest
    from dramamuse.pipeline import _normalizar_roteiro
    curto = {"titulo": "O poco", "cenas": [{"prompt_imagem": "p", "fala": "Ninguem acreditou"}]}
    with pytest.raises(ValueError) as e:
        _normalizar_roteiro(curto, "tema")
    assert str(e.value) == ("roteiro fora do contrato: cenas: 1 (esperado 5 a 7); "
                            "palavras: 2 (esperado 90 a 140)")


PALAVRAS_POR_SEGUNDO = 3.25  # no ritmo base (+10%) do edge-tts


def _tts_falso(chamadas, pps=PALAVRAS_POR_SEGUNDO):
    """Duracao proporcional as palavras e a 1/velocidade, como o edge-tts."""
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        chamadas.append(ritmo)
        durs = [len(f.split()) / pps * 1.10 / (1 + ritmo / 100) for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 0}
    return sintetizar


def test_rate_ajustado_leva_narracao_de_36s_para_o_contrato(monkeypatch, tmp_path):
    from dramamuse import pipeline, tts
    chamadas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(chamadas))
    falas = [" ".join(["noite"] * 19)] * 6 + [" ".join(["noite"] * 3)]  # 117 palavras = 36,0s

    n = pipeline.narrar(falas, str(tmp_path))

    assert chamadas == [10, 0]
    assert round(n["duracao_base"], 1) == 36.0
    assert round(sum(n["durs"]), 1) == 39.6
    assert {s["ritmo"] for s in n["sentencas"]} == {0}


def _roteiro_json(palavras_por_cena):
    import json
    return json.dumps({"titulo": "t", "metadados": {"titulo_post": "O porteiro abriu a caixa"},
                       "cenas": [{"fala": " ".join(["noite"] * palavras_por_cena),
                                  "prompt_imagem": "a 40-year-old man"}] * 6})


def test_narracao_de_33s_volta_ao_llm_e_a_reescrita_cabe(monkeypatch, tmp_path):
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso([]))
    pedidos = []

    def llm_falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return _roteiro_json(18 if len(pedidos) == 1 else 22)  # 108 palavras = 33,2s
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    rendered_scripts = []
    def refuse_image(prompt, destino, **kwargs):
        from pathlib import Path
        import json
        rendered_scripts.append(json.loads((Path(destino).parent / "roteiro.json").read_text()))
        raise RuntimeError("parou nas imagens")
    monkeypatch.setattr(minimax, "gerar_imagem", refuse_image)

    import pytest
    with pytest.raises(RuntimeError, match="parou nas imagens"):
        pipeline.rodar_tema("tema", str(tmp_path))

    assert len(pedidos) == 2
    assert pedidos[1][-1] == {"role": "user", "content": (
        "A narracao de 108 palavras durou 33,2s; precisa de 38-42s. Reescreva mantendo a "
        "historia com ~130 palavras (cerca de 22 por cena), seguindo todas as regras, "
        "e responda so o JSON completo.")}
    assert len(rendered_scripts[0]["narracao"].split()) == 132
    pasta = tmp_path / "tema"
    if pasta.exists():
        import json as _json
        assert not (pasta / "publicacao.json").exists()
        rec = _json.loads((pasta / "recuperacao.json").read_text(encoding="utf-8"))
        assert rec["esgotada"] is None
        assert rec["tentativas"]["imagens"] == 1
        assert "tts" in rec["concluidas"]
        assert 38 <= sum(rec["saidas"]["tts"]["durs"]) <= 42


def test_duracao_fora_na_reescrita_falha_antes_do_minimax(monkeypatch, tmp_path):
    """Duracao nao consome as 3 tentativas de qualidade: 1 roteiro aprovado + 1
    reescrita julgada. Se ainda nao cabe, rejeita sem imagem (e sem publicar)."""
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    julgamentos = []
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: julgamentos.append(a[0] if a else None) or (9.0, "ok"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso([]))
    pedidos = []
    monkeypatch.setattr(llm, "_chamar_llm",
                        lambda *a, **k: pedidos.append(a) or _roteiro_json(17))  # 102 palavras
    imagens = []
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: imagens.append(a))

    import pytest
    with pytest.raises(RuntimeError, match=r"episodio rejeitado: narracao de 34\.5s fora de 38-42s"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert imagens == []
    assert len(pedidos) == 2  # qualidade + 1 reescrita de duracao, nao 3
    assert len(julgamentos) == 2  # a reescrita tambem passou pelo corte


def test_roteiro_de_98_palavras_que_cabe_com_rate_passa_sem_reescrita(monkeypatch, tmp_path):
    import json
    from dramamuse import llm, minimax, pipeline, tts
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    chamadas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(chamadas, pps=2.6))  # 37,7s
    pedidos = []
    roteiro = json.dumps({"titulo": "t", "metadados": {"titulo_post": "O motorista olhou o banco"},
                          "cenas": [{"fala": " ".join(["noite"] * 14),
                                     "prompt_imagem": "a 40-year-old man"}] * 7})
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: pedidos.append(a) or roteiro)
    monkeypatch.setattr(minimax, "gerar_imagem", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("parou nas imagens")))

    import pytest
    with pytest.raises(RuntimeError, match="parou nas imagens"):
        pipeline.rodar_tema("tema", str(tmp_path))

    assert len(pedidos) == 1
    assert chamadas == [10, 4]


import pytest

@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request):
    from dramamuse import musica
    for nome in ("META_API_KEY", "COMMANDCODE_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")
    if not request.node.name.startswith("test_offline_"):
        monkeypatch.setattr(musica, "classificar_humor", lambda *a, **k: "noturno_neutro")


def test_etapa_tts_reescrita_entrega_o_roteiro_novo_ao_chamador(monkeypatch, tmp_path):
    """A reescrita de duracao troca roteiro/estilos: a etapa devolve esse estado e
    `gravar`/trilha recebem o roteiro novo, nao o de antes da reescrita."""
    from dramamuse import llm, pipeline, recuperacao
    from dramamuse.contrato import CONTRATO

    def roteiro_de(cenas: int, palavras: int) -> dict:
        return {"titulo": "t", "narracao": " ".join(["noite"] * (cenas * palavras)),
                "cenas": [{"fala": " ".join(["noite"] * palavras)} for _ in range(cenas)]}

    novo = roteiro_de(7, 22)
    duracoes = iter(([33.2], [40.0]))
    eventos = []

    def narrar_falso(falas, pasta, voz=None, dry_run=False, ct=None, estilos=None):
        eventos.append("narrar")
        return {"audio": os.path.join(pasta, "narracao.mp3"), "marcas": [],
                "sentencas": [], "durs": next(duracoes), "ritmo": 10,
                "duracao_base": 33.2}

    monkeypatch.setattr(pipeline, "narrar", narrar_falso)
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: novo)

    saida, roteiro, estilos = pipeline._etapa_tts(
        str(tmp_path), "tema", roteiro_de(6, 18), None, ct=CONTRATO, voz=None,
        dry_run=False, roteiro_novo=True, do_cerebro=None, continuidade=None,
        gravar=lambda dados: eventos.append(("gravar", dados)),
        antes_da_reescrita=lambda dados: None,
        escolher_trilha=lambda dados: eventos.append(("trilha", dados)),
        atualizar_insumos=lambda roteiro, estilos: None)

    assert [e[0] if isinstance(e, tuple) else e for e in eventos] == \
        ["narrar", "gravar", "trilha", "narrar"]
    assert eventos[1][1] is novo and eventos[2][1] is novo
    assert saida["audio"] == "narracao.mp3"  # no seam vai so o nome do arquivo
    assert saida["durs"] == [40.0]
    assert roteiro is novo and estilos is None
    assert recuperacao.carregar(str(tmp_path))["reescrita_duracao"] is True


@mark.parametrize("perfil, campo, valor", [
    ("pt_40s", "humor_bgm", " suspense "),
    ("en_folclore", "humor", " suspense "),
    ("pt_40s", "humor", ""),
])
def test_imagens_paralelas_preservam_ordem_e_humor(monkeypatch, tmp_path, perfil, campo, valor):
    import threading
    from pathlib import Path
    import pytest
    from dramamuse import custo, llm, minimax, musica, recuperacao
    from dramamuse.contrato import PERFIS

    ct = PERFIS[perfil]
    monkeypatch.setenv("DRAMAMUSE_PERFIL", perfil)
    roteiro = llm._modelo_local_en("tema") if ct.tomadas else llm._modelo_local("tema")
    roteiro[campo] = valor
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: roteiro)
    humores = []
    monkeypatch.setattr(musica, "classificar_humor",
                        lambda *a, **k: humores.append(k) or "terror_psicologico")
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
    if not valor:
        def classificar_antigo(texto, dry_run=False):
            humores.append({"dry_run": dry_run})
            return "noturno_neutro"
        monkeypatch.setattr(musica, "classificar_humor", classificar_antigo)
    barreira = threading.Barrier(4, timeout=2)
    saidas = []

    def gerar(prompt, destino, dry_run=False):
        assert custo.ativo()
        if int(Path(destino).stem.split("-")[-1]) <= 4:
            barreira.wait()
        return Path(destino).name

    class FimDasImagens(Exception):
        pass

    def executar(pasta, etapa, funcao):
        if etapa == "tts":
            return {"audio": "narracao.mp3", "durs": [7.0] * 6}
        resultado = funcao()
        saidas.append(resultado)
        raise FimDasImagens

    monkeypatch.setattr(minimax, "gerar_imagem", gerar)
    monkeypatch.setattr(recuperacao, "executar", executar)
    with custo.execucao(tmp_path / "orcamento"), pytest.raises(FimDasImagens):
        pipeline._gerar_episodio(str(tmp_path), "tema", dry_run=True, ct=ct)
    prefixo = "imagem" if ct.tomadas else "cena"
    quantidade = sum(len(c["imagens"]) for c in roteiro["cenas"]) if ct.tomadas else len(roteiro["cenas"])
    nomes = [f"{prefixo}-{i:02d}.png" for i in range(1, quantidade + 1)]
    assert saidas == [{"imagens": nomes, "origens": nomes}]
    esperado = {"dry_run": True, "humor_roteiro": "suspense"} if valor else {"dry_run": True}
    assert humores == [esperado]
