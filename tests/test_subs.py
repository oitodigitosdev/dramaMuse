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
    texto = open(ass, encoding="utf-8").read()
    assert ",60,60,420" in texto
    assert subs.MARGIN_V == 420


def test_faixa_da_legenda_cobre_o_margin_v_novo_e_o_legado():
    from dramamuse import audiovisual, verificar

    assert verificar.FAIXA_LEGENDA == audiovisual.FAIXA_LEGENDA == (0.64, 0.97)
    altura = 1920
    # 2 linhas de fonte 84 acima da base: o texto tem de caber na faixa medida,
    # tanto no MARGIN_V novo quanto no 160 dos episodios antigos.
    for margin_v in (subs.MARGIN_V, 160):
        topo = (altura - margin_v - 2 * 84) / altura
        base = (altura - margin_v) / altura
        assert verificar.FAIXA_LEGENDA[0] <= topo < base <= verificar.FAIXA_LEGENDA[1]


def _marcas(texto):
    return [{"word": palavra, "start_ms": 300 * i, "end_ms": 300 * (i + 1)}
            for i, palavra in enumerate(texto.split())]


def test_custo_do_bloco_cobra_pontuacao_forte_interna():
    palavras = _marcas("Wait. Someone is there.")
    assert subs._custo_bloco(palavras, 0, 4) == 50.0  # "Wait." fica no meio
    assert subs._custo_bloco(palavras, 0, 1) == 0.0
    assert subs._custo_bloco(palavras, 1, 4) == 0.0


def test_quebra_na_pontuacao_forte():
    eventos = subs.agrupar_frases(_marcas("Wait. Someone is there."))
    assert [p["word"] for p in eventos[0]["palavras"]] == ["Wait."]
    assert [p["word"] for e in eventos[1:] for p in e["palavras"]] == [
        "Someone", "is", "there."]


def test_quebra_na_pausa_longa_de_220ms():
    palavras = [
        {"word": "Wait", "start_ms": 0, "end_ms": 300},
        {"word": "someone", "start_ms": 700, "end_ms": 1000},  # pausa de 400 ms
        {"word": "is", "start_ms": 1000, "end_ms": 1300},
        {"word": "there", "start_ms": 1300, "end_ms": 1600},
    ]
    assert subs._custo_bloco(palavras, 0, 4) == 50.0
    eventos = subs.agrupar_frases(palavras)
    assert [p["word"] for p in eventos[0]["palavras"]] == ["Wait"]


def test_pausa_curta_nao_quebra():
    palavras = [
        {"word": "Wait", "start_ms": 0, "end_ms": 300},
        {"word": "someone", "start_ms": 500, "end_ms": 800},  # pausa de 200 ms
        {"word": "is", "start_ms": 800, "end_ms": 1100},
        {"word": "there", "start_ms": 1100, "end_ms": 1400},
    ]
    assert subs._custo_bloco(palavras, 0, 4) == 0.0
    assert len(subs.agrupar_frases(palavras)) == 1


def test_palavra_de_enfase_e_numero_ou_tensao():
    assert subs.eh_palavra_enfase("Never")
    assert subs.eh_palavra_enfase("midnight,")
    assert subs.eh_palavra_enfase("3")
    assert subs.eh_palavra_enfase("0:47")
    assert not subs.eh_palavra_enfase("cassette")


def _dialogos(texto):
    return [l for l in texto.splitlines() if l.startswith("Dialogue: 0,")]


def test_ass_tem_pop_scale_na_primeira_palavra_e_uma_enfase(tmp_path):
    frases = subs.agrupar_frases(_marcas("Never open that door"))
    subs.escrever_ass(frases, str(tmp_path / "enfase.ass"))
    texto = open(tmp_path / "enfase.ass", encoding="utf-8").read()
    linha = _dialogos(texto)[0]
    assert subs.TAG_POP_SCALE in linha
    assert r"\fscx108\fscy108\t(0,80,\fscx100\fscy100)" in linha
    assert linha.count("\\1c&H003333FF&") == 1  # so uma enfase por evento
    assert "\\1c&H003333FF&}Never" in linha  # "door" tambem e impacto, mas nao ganha
    assert "\\1c&H0000FFFF&}open" in linha  # volta ao amarelo do karaoke
    from dramamuse.verificar import _checar_ass

    (tmp_path / "legendas.ass").write_text(texto, encoding="utf-8")
    assert _checar_ass(str(tmp_path)).ok


def test_ass_marca_numero_com_a_terceira_cor(tmp_path):
    frases = subs.agrupar_frases(_marcas("It was 3 a.m."))
    subs.escrever_ass(frases, str(tmp_path / "hora.ass"))
    linha = _dialogos(open(tmp_path / "hora.ass", encoding="utf-8").read())[0]
    assert linha.count("\\1c&H003333FF&") == 1
    assert "\\1c&H003333FF&}3" in linha
    assert "\\1c&H0000FFFF&}a.m." in linha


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



def test_cue_de_45ms_ganha_duracao_legivel_no_grid_do_ass(tmp_path):
    """E21: "Dalva" falado em 0,045 s virou 0,03 s no ASS e nenhum frame mostrou o texto."""
    frases = [
        {"inicio": 102.752, "fim": 102.797, "palavras": [
            {"word": "Dalva", "start_ms": 102752, "end_ms": 102797}]},
        {"inicio": 103.164, "fim": 104.651, "palavras": [
            {"word": "was", "start_ms": 103164, "end_ms": 103500},
            {"word": "the", "start_ms": 103500, "end_ms": 103800},
            {"word": "hand", "start_ms": 103800, "end_ms": 104200},
            {"word": "on", "start_ms": 104200, "end_ms": 104400},
            {"word": "the", "start_ms": 104400, "end_ms": 104651}]},
    ]
    ass = subs.escrever_ass(frases, str(tmp_path / "curto.ass"))
    srt = subs.escrever_srt(frases, str(tmp_path / "curto.srt"))
    dl = [linha for linha in open(ass, encoding="utf-8") if linha.startswith("Dialogue")]
    assert ",0:01:42.76,0:01:42.96," in dl[0]  # 0,20 s, dentro do vao ate 1:43,17
    assert ",0:01:43.17,0:01:44.65," in dl[1]
    assert "00:01:42,760 --> 00:01:42,960" in open(srt, encoding="utf-8").read()


def test_karaoke_nao_adia_proxima_palavra_durante_pausa(tmp_path):
    """E21 local: 22 destaques adiantados >150 ms (max 836). \\kf so com end-start
    descarta a pausa; o amarelo pula no fim da fala anterior."""
    import re

    palavras = [
        {"word": "Wait", "start_ms": 0, "end_ms": 300},
        {"word": "here", "start_ms": 800, "end_ms": 1100},
    ]
    frases = [{"inicio": 0.0, "fim": 1.1, "palavras": palavras, "linhas": [palavras]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "pausa.ass"))
    linha = [l for l in open(ass, encoding="utf-8") if l.startswith("Dialogue:")][0]
    kfs = [int(x) for x in re.findall(r"\\kf(\d+)", linha)]
    assert len(kfs) == 2
    inicio_segunda_ms = kfs[0] * 10
    assert abs(inicio_segunda_ms - 800) <= 10, (
        f"destaque de 'here' comeca em {inicio_segunda_ms} ms; audio em 800 ms"
    )
