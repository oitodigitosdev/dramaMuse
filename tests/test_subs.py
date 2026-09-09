from dramamuse import subs


def test_frases_e_arquivos(tmp_path):
    marcas = [{"word": f"w{i}", "start_ms": i * 400, "end_ms": (i + 1) * 400}
              for i in range(7)]
    frases = subs.agrupar_frases(marcas)
    assert len(frases) == 1  # 7 palavras cabem num evento de 2 linhas x 4
    srt = subs.escrever_srt(frases, str(tmp_path / "l.srt"))
    ass = subs.escrever_ass(frases, str(tmp_path / "l.ass"))
    txt_srt = open(srt, encoding="utf-8").read()
    txt_ass = open(ass, encoding="utf-8").read()
    assert "w0" in txt_srt and "Dialogue" in txt_ass
    assert r"\N" in txt_ass  # evento quebrado em 2 linhas
    assert "Arial,56," in txt_ass  # template TikTok inferior
    assert "PlayResX: 1080" in txt_ass and "PlayResY: 1920" in txt_ass  # escala 1:1


def test_eventos_respeitam_respiros():
    sents = [
        {"inicio": 0.0, "fim": 2.0, "palavras": [
            {"word": "a", "start_ms": 0, "end_ms": 500},
            {"word": "b", "start_ms": 500, "end_ms": 2000}]},
        {"inicio": 2.0, "fim": 4.0, "palavras": [
            {"word": "c", "start_ms": 2000, "end_ms": 4000}]},
    ]
    frases = subs.eventos_de_frases(sents)
    assert len(frases) == 2  # um evento por frase, sem misturar
    assert frases[0]["fim"] <= frases[1]["inicio"]


def test_corte_nunca_na_ultima_palavra():
    pals = [{"word": f"w{i}" + ("," if i == 9 else ""), "start_ms": i * 400,
             "end_ms": (i + 1) * 400} for i in range(10)]
    frases = subs.eventos_de_frases([{"inicio": 0.0, "fim": 4.0, "palavras": pals}])
    assert len(frases) == 2
    assert all(f["palavras"] for f in frases)


def test_evento_nunca_passa_de_duas_linhas():
    pals = [{"word": f"w{i}", "start_ms": i * 400, "end_ms": (i + 1) * 400}
            for i in range(18)]  # frase longa: o bug antigo cortava 9+9 (3 linhas)
    frases = subs.eventos_de_frases([{"inicio": 0.0, "fim": 7.2, "palavras": pals}])
    assert len(frases) >= 3
    for fr in frases:
        assert len(fr["palavras"]) <= subs.PALAVRAS_POR_FRASE
        assert len(subs.linhas(fr["palavras"])) <= subs.LINHAS_POR_EVENTO


def test_sem_sobreposicao_entre_eventos():
    sents = [
        {"inicio": 10.348, "fim": 11.763, "palavras": [
            {"word": "a", "start_ms": 10348, "end_ms": 11763}]},
        {"inicio": 11.713, "fim": 14.316, "palavras": [  # comeca antes do anterior terminar
            {"word": "b", "start_ms": 11713, "end_ms": 14316}]},
    ]
    frases = subs.eventos_de_frases(sents)
    assert all(f["fim"] > f["inicio"] for f in frases)
    for a, b in zip(frases, frases[1:]):
        assert a["fim"] <= b["inicio"]


def test_legenda_baixa_no_terco_inferior(tmp_path):
    frases = subs.agrupar_frases(
        [{"word": f"w{i}", "start_ms": i * 400, "end_ms": (i + 1) * 400}
         for i in range(4)])
    ass = subs.escrever_ass(frases, str(tmp_path / "baixo.ass"))
    assert ",60,60,160" in open(ass, encoding="utf-8").read()


def test_ass_eventos_colados_nao_sobrepoem_no_centesimo(tmp_path):
    frases = [{"inicio": 2.9, "fim": 4.515, "palavras": [
        {"word": "a", "start_ms": 2900, "end_ms": 4515}]},
        {"inicio": 4.515, "fim": 5.0, "palavras": [
            {"word": "b", "start_ms": 4515, "end_ms": 5000}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "cola.ass"))
    dl = [l for l in open(ass, encoding="utf-8") if l.startswith("Dialogue")]
    assert len(dl) == 2
    assert ",0:00:02.90,0:00:04.51," in dl[0]
    assert ",0:00:04.52,0:00:05.00," in dl[1]

