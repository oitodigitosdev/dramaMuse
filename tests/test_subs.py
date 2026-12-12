import os
import re
import subprocess

from dramamuse import subs


def test_legenda_da_fonte_display_do_pacote_chega_ao_libass(tmp_path):
    """A fonte nao depende do sistema: Style usa Bold=0 e o libass seleciona Montserrat."""
    assert subs.FONTE_LEGENDA[0] == "Montserrat ExtraBold"
    assert os.path.isfile(subs.FONTE_LEGENDA_ARQUIVO)
    assert os.path.dirname(subs.FONTE_LEGENDA_ARQUIVO) == subs.FONTES
    assert f"fontsdir={subs._valor_filtro_ffmpeg(subs.FONTES)}" in subs.filtro_ass("/tmp/legendas.ass")

    frases = subs.agrupar_frases(_marcas("The door opened"))
    conteudo = subs.formatar_ass(frases)
    linhas_ass = conteudo.splitlines()
    idx_styles = linhas_ass.index("[V4+ Styles]")
    campos = [c.strip() for c in linhas_ass[idx_styles + 1].split(":", 1)[1].split(",")]
    valores = [v.strip() for v in linhas_ass[idx_styles + 2].split(":", 1)[1].split(",")]
    estilo = dict(zip(campos, valores, strict=True))
    assert estilo["Name"] == "TikTok"
    assert estilo["Fontname"] == "Montserrat ExtraBold"
    assert estilo["Bold"] == "0"

    ass = tmp_path / "legendas.ass"
    ass.write_text(conteudo, encoding="utf-8")
    res = subprocess.run(
        ["ffmpeg", "-y", "-v", "verbose", "-f", "lavfi", "-i", "color=c=black:s=320x320:d=0.2",
         "-vf", subs.filtro_ass(str(ass)), "-f", "null", "-"],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    assert any("fontselect:" in l and "Montserrat-ExtraBold" in l for l in res.stderr.splitlines()), res.stderr


def test_filtro_ass_escapa_caracteres_especiais_no_ffmpeg(tmp_path):
    """Caminho com aspa simples, dois-pontos, virgula, espaco, colchetes e ponto-e-virgula renderiza."""
    pasta = tmp_path / "a'b:c,d e[f];g"
    pasta.mkdir()
    ass = pasta / "leg'enda:1,2 [x];y.ass"
    frases = subs.agrupar_frases(_marcas("Hello there"))
    subs.escrever_ass(frases, str(ass))

    filtro = subs.filtro_ass(str(ass))
    for args in (
        ["-vf", filtro],
        ["-filter_complex", f"[0:v]{filtro}[v]", "-map", "[v]"],
    ):
        res = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x160:d=0.1",
             *args, "-f", "null", "-"],
            capture_output=True, text=True,
        )
        assert res.returncode == 0, res.stderr


def test_cinco_palavras_ficam_em_um_evento_de_duas_linhas():
    """Com PALAVRAS_POR_LINHA=3, 5 palavras cabem em 3+2 sem penalidade de orfa."""
    assert subs._penalidade_tamanho(5) == 1.0
    assert subs._penalidade_tamanho(1) > 1.0
    eventos = subs.agrupar_frases(_marcas("one two three four five"))
    assert len(eventos) == 1
    assert [[p["word"] for p in linha] for linha in eventos[0]["linhas"]] == [
        ["one", "two", "three"],
        ["four", "five"],
    ]
    # 7 palavras nao deixam orfa de 1 palavra (6+1 perde para 5+2)
    eventos_7 = subs.agrupar_frases(_marcas("a b c d e f g"))
    assert all(len(e["palavras"]) >= 2 for e in eventos_7)


def test_frases_e_arquivos(tmp_path):
    marcas = [{"word": f"w{i}", "start_ms": i * 400, "end_ms": (i + 1) * 400}
              for i in range(6)]
    frases = subs.agrupar_frases(marcas)
    assert len(frases) == 1  # 6 palavras cabem num evento de 2 linhas x 3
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
    from dramamuse import verificar

    assert verificar.FAIXA_LEGENDA == (0.64, 0.97)
    altura = 1920
    # 2 linhas de fonte 84 acima da base: o texto tem de caber na faixa medida,
    # tanto no MARGIN_V novo quanto no 160 dos episodios antigos.
    for margin_v in (subs.MARGIN_V, 160):
        topo = (altura - margin_v - 2 * 84) / altura
        base = (altura - margin_v) / altura
        assert verificar.FAIXA_LEGENDA[0] <= topo < base <= verificar.FAIXA_LEGENDA[1]


def test_destaque_carmim_do_kit_passa_no_verificador_de_legenda():
    """Rodada 6: o carmim #B32626 do destaque do kit e reconhecido como legenda."""
    from PIL import Image, ImageDraw

    from dramamuse import verificar

    quadro = Image.new("RGB", (1080, 1920), (10, 10, 10))
    desenho = ImageDraw.Draw(quadro)
    desenho.rectangle((300, 1500, 700, 1650), fill=(179, 38, 38))
    assert verificar._checar_legenda_visivel(quadro)
    # Fundo escuro sem destaque nao pode passar.
    assert not verificar._checar_legenda_visivel(
        Image.new("RGB", (1080, 1920), (10, 10, 10)),
    )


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


def _pops(texto):
    return [l for l in texto.splitlines() if l.startswith("Dialogue: 1,")]


def test_ass_acende_a_palavra_inteira_sem_kf_e_marca_uma_enfase(tmp_path):
    frases = subs.agrupar_frases(_marcas("Never open that door"))
    subs.escrever_ass(frases, str(tmp_path / "enfase.ass"))
    texto = open(tmp_path / "enfase.ass", encoding="utf-8").read()
    linha = _dialogos(texto)[0]
    # `\k` acende a palavra de uma vez; `\kf` pintava da esquerda para a direita.
    assert r"\k" in linha and r"\kf" not in texto
    assert r"\fscx" not in linha and r"\fscy" not in linha  # escala moveria as vizinhas
    assert linha.count("\\1c&H003333FF&") == 1  # so uma enfase por evento
    assert "\\1c&H003333FF&}Never" in linha  # "door" tambem e impacto, mas nao ganha
    assert "\\1c&H0000FFFF&}open" in linha  # volta ao amarelo do karaoke
    # O pop da palavra falada fica na camada de cima, so com ela visivel.
    pops = _pops(texto)
    assert len(pops) == 4
    assert r"\alpha&HFF&" in pops[0] and r"\bord12" in pops[0]
    assert "\\1c&H003333FF&" in pops[0] and "Never" in pops[0]
    # "door" tambem e palavra de enfase, mas so a primeira do cue fica carmim.
    assert "\\1c&H0000FFFF&" in pops[3] and "\\1c&H003333FF&" not in pops[3]
    from dramamuse.verificar import _checar_ass

    (tmp_path / "legendas.ass").write_text(texto, encoding="utf-8")
    assert _checar_ass(str(tmp_path)).ok


def test_pop_nao_invade_silencio_apos_palavra_curta(tmp_path):
    """Palavra de 40 ms seguida de 300 ms de pausa: o pop acaba em 0,04 s."""
    frases = [{"inicio": 0.0, "fim": 0.64, "palavras": [
        {"word": "Run", "start_ms": 0, "end_ms": 40},
        {"word": "now", "start_ms": 340, "end_ms": 640}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "curta.ass"))
    with open(ass, encoding="utf-8") as f:
        pops = _pops(f.read())
    assert len(pops) == 2
    assert pops[0].startswith("Dialogue: 1,0:00:00.00,0:00:00.04,TikTok,")
    assert pops[1].startswith("Dialogue: 1,0:00:00.34,0:00:00.44,TikTok,")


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
    dl = [l for l in open(ass, encoding="utf-8") if l.startswith("Dialogue: 0,")]
    assert len(dl) == 2
    assert ",0:00:02.90,0:00:04.51," in dl[0]
    assert ",0:00:04.52,0:00:05.00," in dl[1]



def _silabas_karaoke(linha: str) -> list[tuple[str, int, int, str]]:
    """Palavras com o instante em que a cor troca, em ms no grid do ASS.

    Uma sílaba sem letra (a pausa) avança o relógio e não entra na lista.
    """
    campos = linha.split(",", 4)
    h, m, s = campos[1].split(":")
    relogio = round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)
    corpo = campos[4][5:] if campos[4].startswith(r"{\q2}") else campos[4]
    saida = []
    for tags, texto in re.findall(r"\{([^{}]*)\}([^{}]*)", corpo):
        marca = re.search(r"\\k(\d+)", tags)
        if not marca:
            continue
        duracao = int(marca.group(1))
        palavra = texto.replace(r"\N", " ").strip()
        if palavra:
            saida.append((palavra, relogio, duracao, tags))
        relogio += duracao * 10
    return saida


def _centesimo_ms(ms: int) -> int:
    return (ms + 5) // 10 * 10


def test_karaoke_acende_no_centesimo_da_palavra_e_nao_na_soma_da_fala(tmp_path):
    """E21: 'blood.' acende 836 ms depois porque o \\k cobre so a fala e a pausa e silaba sem letra.

    O inicio de cada palavra fica no centesimo mais proximo. A duracao do \\k
    da palavra continua sendo a fala, para a cor nao atravessar a pausa.
    """
    frases = [{"inicio": 57.716, "fim": 59.345, "palavras": [
        {"word": "the", "start_ms": 57716, "end_ms": 58153},
        {"word": "blood.", "start_ms": 58986, "end_ms": 59345}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "pausa.ass"))
    texto = open(ass, encoding="utf-8").read()
    linha = _dialogos(texto)[0]
    the, blood = _silabas_karaoke(linha)
    assert the[0] == "the"
    assert the[1] == 57720  # 57716 ja e o centesimo 57.72, igual ao cue arredondado
    assert the[2] == (58153 - 57716) // 10
    assert blood[0] == "blood."
    assert blood[1] == _centesimo_ms(58986)
    assert blood[2] == (59345 - 58986) // 10
    assert r"\1c&H003333FF&" in blood[3]
    assert linha.count(r"\1c&H003333FF&") == 1
    # O pop de "blood." cai no mesmo centesimo em que o \k acende a palavra.
    assert any(l.startswith("Dialogue: 1,0:00:58.99,0:00:59.09,") and "blood." in l
               for l in _pops(texto))


def test_karaoke_espera_palavra_que_comeca_depois_do_cue(tmp_path):
    """O cue pode abrir antes da primeira palavra. A cor nao pode acender antes."""
    frases = [{"inicio": 1.0, "fim": 2.2, "palavras": [
        {"word": "Wait", "start_ms": 1250, "end_ms": 1550},
        {"word": "there", "start_ms": 1800, "end_ms": 2100}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "depois.ass"))
    texto = open(ass, encoding="utf-8").read()
    linha = _dialogos(texto)[0]
    wait, there = _silabas_karaoke(linha)
    assert ",0:00:01.00," in linha
    assert wait[1] == _centesimo_ms(1250)
    assert wait[2] == (1550 - 1250) // 10
    assert there[1] == _centesimo_ms(1800)
    assert there[2] == (2100 - 1800) // 10
    assert [l for l in _pops(texto) if "Wait" in l][0].startswith("Dialogue: 1,0:00:01.25,")


def test_karaoke_encurta_a_fala_que_invadiria_a_palavra_seguinte(tmp_path):
    frases = [{"inicio": 0.0, "fim": 1.0, "palavras": [
        {"word": "over", "start_ms": 0, "end_ms": 500},
        {"word": "lap", "start_ms": 200, "end_ms": 400}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "invadiu.ass"))
    linha = _dialogos(open(ass, encoding="utf-8").read())[0]
    over, lap = _silabas_karaoke(linha)
    assert over[1] == 0
    assert over[2] == 20
    assert lap[1] == 200
    assert lap[2] == (400 - 200) // 10


def test_karaoke_pausa_antes_da_segunda_linha():
    evento = {
        "inicio": 0.0,
        "fim": 2.0,
        "linhas": [
            [{"word": "sat", "start_ms": 0, "end_ms": 300}],
            [{"word": "still", "start_ms": 900, "end_ms": 1200}],
        ],
    }
    linha = subs._ass_evento(evento)
    assert r"\N" in linha
    sat, still = _silabas_karaoke(linha)
    assert sat[1] == 0 and sat[2] == 30
    assert still[1] == 900 and still[2] == 30
    # a pausa entre as linhas continua sendo silaba sem letra ({\k60} antes de still)
    assert r"{\k60}" in linha


def test_karaoke_sem_pausa_mantem_uma_silaba_por_palavra(tmp_path):
    frases = [{"inicio": 0.0, "fim": 0.6, "palavras": [
        {"word": "open", "start_ms": 0, "end_ms": 300},
        {"word": "that", "start_ms": 300, "end_ms": 600}]}]
    ass = subs.escrever_ass(frases, str(tmp_path / "junto.ass"))
    linha = _dialogos(open(ass, encoding="utf-8").read())[0]
    aberto, fechado = _silabas_karaoke(linha)
    assert aberto[1] == 0 and aberto[2] == 30
    assert fechado[1] == 300 and fechado[2] == 30
    assert linha.count(r"\k") == 2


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
    dl = [linha for linha in open(ass, encoding="utf-8") if linha.startswith("Dialogue: 0,")]
    assert ",0:01:42.76,0:01:42.96," in dl[0]  # 0,20 s, dentro do vao ate 1:43,17
    assert ",0:01:43.17,0:01:44.65," in dl[1]
    assert "00:01:42,760 --> 00:01:42,960" in open(srt, encoding="utf-8").read()
