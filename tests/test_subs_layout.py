import itertools

import pytest
from dramamuse import subs


def marks(text):
    return [{"word": word, "start_ms": i * 300, "end_ms": (i + 1) * 300}
            for i, word in enumerate(text.split())]


def test_real_long_caption_has_measured_lines_and_keeps_marks(tmp_path):
    words = marks("Whoever keeps the recording keeps her promise.")
    events = subs.agrupar_frases(words)
    assert [p for event in events for p in event["palavras"]] == words
    assert all(actual is original for actual, original in zip(
        [p for event in events for p in event["palavras"]], words))
    assert [[p["word"] for p in line] for event in events for line in event["linhas"]] == [
        ["Whoever", "keeps", "the"], ["recording", "keeps"], ["her", "promise."]]
    subs.escrever_srt(events, str(tmp_path / "subtitle.srt"))
    subs.escrever_ass(events, str(tmp_path / "subtitle.ass"))
    text = (tmp_path / "subtitle.ass").read_text()
    assert "TikTok,Montserrat ExtraBold,84," in text
    assert r"TikTok,{\q2}" in text
    from dramamuse.verificar import _checar_ass
    (tmp_path / "legendas.ass").write_text(text)
    assert _checar_ass(str(tmp_path)).ok
    (tmp_path / "legendas.ass").write_text(text.replace(r"{\q2}", r"{\q2}{\an5}", 1))
    recusa = _checar_ass(str(tmp_path))
    assert recusa.ok is False and "override" in recusa.valor


def test_unrenderable_token_is_rejected_before_subtitles_are_written(tmp_path, monkeypatch):
    monkeypatch.setattr(subs, "LARGURA_TEXTO", 10)
    with pytest.raises(ValueError, match="largura"):
        subs.escrever_srt([{"inicio": 0, "fim": 1, "palavras": marks("W")}], str(tmp_path / "bad.srt"))
    assert not (tmp_path / "bad.srt").exists()


@pytest.mark.parametrize("text, expected", [
    ("one", [["one"]]),
    ("one two three four five", [["one", "two", "three"], ["four", "five"]]),
    ("a b c d e f g h i", [["a", "b", "c"], ["d", "e", "f"], ["g", "h", "i"]]),
])
def test_short_and_long_events_share_srt_ass_lines(tmp_path, text, expected):
    words = marks(text)
    events = subs.eventos_de_frases([{"palavras": words}])
    assert [[p["word"] for p in line] for e in events for line in e["linhas"]] == expected
    assert [p for e in events for p in e["palavras"]] == words
    subs.escrever_srt(events, str(tmp_path / "l.srt"))
    subs.escrever_ass(events, str(tmp_path / "l.ass"))
    srt_lines = [line for block in (tmp_path / "l.srt").read_text().strip().split("\n\n")
                 for line in block.splitlines()[2:]]
    import re
    ass_lines = [re.sub(r"\{[^}]*\}", "", line).strip()
                 for event in (tmp_path / "l.ass").read_text().splitlines() if event.startswith("Dialogue: 0,")
                 for line in event.split(",", 4)[4].split(r"\N")]
    assert srt_lines == ass_lines == [" ".join(line) for line in expected]


def test_split_rejects_unrepresentable_ass_interval():
    words = [{"word": word, "start_ms": 0, "end_ms": 1}
             for word in "extraordinary recording whispered extraordinary recording whispered".split()]
    assert len(words) <= subs.PALAVRAS_POR_FRASE
    # 6 palavras entram num unico bloco do _fatiar, mas estouram 2 linhas por
    # largura e o corte no _planejar exige intervalo representavel em centesimos.
    with pytest.raises(ValueError, match="intervalo representavel"):
        subs.agrupar_frases(words)


def test_long_phrase_keeps_all_words_with_nonoverlapping_ass_times(tmp_path):
    words = marks(" ".join(["recording"] * 41))
    events = subs.eventos_de_frases([{"palavras": words}])
    assert [p["word"] for event in events for p in event["palavras"]] == ["recording"] * 41
    assert all(1 <= len(event["linhas"]) <= 2 for event in events)
    assert all(_largura_real(" ".join(p["word"] for p in line)) <= 952
               for event in events for line in event["linhas"])
    subs.escrever_ass(events, str(tmp_path / "l.ass"))
    def centiseconds(text):
        hours, minutes, seconds = text.split(":")
        return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 100)
    intervals = [(centiseconds(line.split(",")[1]), centiseconds(line.split(",")[2]))
                 for line in (tmp_path / "l.ass").read_text().splitlines()
                 if line.startswith("Dialogue: 0,")]
    assert all(start < end for start, end in intervals)
    assert all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:]))


@pytest.mark.parametrize("writer", [subs.escrever_srt, subs.escrever_ass])
@pytest.mark.parametrize("case", ["different", "three_lines", "wide", "wrong_marks", "empty_line", "five_words"])
def test_writers_reject_invalid_stored_lines_before_opening(tmp_path, writer, case):
    words = marks("actual")
    lines = [marks("different")]
    if case == "three_lines":
        words = marks("a b c")
        lines = [[word] for word in words]
    elif case == "wide":
        words = marks("W" * 80)
        lines = [words]
    elif case == "wrong_marks":
        lines = [[dict(words[0], end_ms=301)]]
    elif case == "empty_line":
        lines = [[], words]
    elif case == "five_words":
        words = marks("a b c d e")
        lines = [words]
    destination = tmp_path / "subtitle"
    with pytest.raises(ValueError, match="linhas"):
        writer([{"inicio": 0, "fim": 1, "palavras": words, "linhas": lines}], str(destination))
    assert not destination.exists()


def _largura_real(texto: str) -> float:
    from PIL import ImageFont

    fonte = ImageFont.truetype(subs.FONTE_LEGENDA[1], subs.FONTE_LEGENDA[2])
    esquerda, _, direita, _ = fonte.getbbox(texto)
    return max(direita, fonte.getlength(texto)) - min(0, esquerda)


def test_palavra_hifenizada_maior_que_a_largura_quebra_nos_hifens_com_tempo_proporcional(tmp_path):
    palavras = [
        {"word": "the", "start_ms": 6845, "end_ms": 7068},
        {"word": "thirty-two-year-old-nurse", "start_ms": 7068, "end_ms": 8485},
        {"word": "ward", "start_ms": 8485, "end_ms": 8859},
    ]
    assert _largura_real("thirty-two-year-old-nurse") > subs.LARGURA_TEXTO
    sentencas = [{"inicio": 6.845, "fim": 8.859, "palavras": palavras}]

    eventos = subs.eventos_de_frases(sentencas)
    subs.validar_sentencas(sentencas)

    tokens = [p for evento in eventos for p in evento["palavras"]]
    assert [p["word"] for p in tokens] == ["the", "thirty-two-year-old-", "nurse", "ward"]
    p1, p2 = tokens[1], tokens[2]
    assert p1["start_ms"] == 7068
    assert p1["end_ms"] == p2["start_ms"]
    assert p2["end_ms"] == 8485
    dur_total = 8485 - 7068
    esperado_p1 = round(dur_total * len("thirty-two-year-old-") / len("thirty-two-year-old-nurse"))
    assert abs((p1["end_ms"] - p1["start_ms"]) - esperado_p1) <= 1

    for evento in eventos:
        assert 1 <= len(evento["linhas"]) <= subs.LINHAS_POR_EVENTO
        for linha in evento["linhas"]:
            assert _largura_real(" ".join(p["word"] for p in linha)) <= subs.LARGURA_TEXTO

    ass = subs.escrever_ass(eventos, str(tmp_path / "legendas.ass"))
    texto_ass = open(ass, encoding="utf-8").read()
    assert r"\k" in texto_ass and r"\kf" not in texto_ass
    from dramamuse.verificar import _checar_ass

    assert _checar_ass(str(tmp_path)).ok


def test_palavra_sem_hifen_maior_que_a_largura_quebra_por_caracteres(tmp_path):
    token = "supercalifragilisticexpialidocious"
    assert _largura_real(token) > subs.LARGURA_TEXTO
    palavras = [{"word": token, "start_ms": 1000, "end_ms": 2700}]
    sentencas = [{"inicio": 1.0, "fim": 2.7, "palavras": palavras}]

    eventos = subs.eventos_de_frases(sentencas)
    subs.validar_sentencas(sentencas)

    pedacos = [p for evento in eventos for p in evento["palavras"]]
    assert len(pedacos) >= 2
    assert "".join(p["word"] for p in pedacos) == token
    assert pedacos[0]["start_ms"] == 1000
    assert pedacos[-1]["end_ms"] == 2700
    for anterior, proximo in itertools.pairwise(pedacos):
        assert anterior["end_ms"] == proximo["start_ms"]
        assert anterior["end_ms"] > anterior["start_ms"]

    for evento in eventos:
        assert 1 <= len(evento["linhas"]) <= subs.LINHAS_POR_EVENTO
        for linha in evento["linhas"]:
            assert _largura_real(" ".join(p["word"] for p in linha)) <= subs.LARGURA_TEXTO

    ass = subs.escrever_ass(eventos, str(tmp_path / "legendas.ass"))
    texto_ass = open(ass, encoding="utf-8").read()
    assert r"\k" in texto_ass and r"\kf" not in texto_ass
    from dramamuse.verificar import _checar_ass

    assert _checar_ass(str(tmp_path)).ok


def test_palavra_longa_com_pontuacao_final_nao_isola_virgula_nem_falha_ass(tmp_path):
    from dramamuse import alinhamento
    from dramamuse.verificar import _checar_ass

    token = "a" * 18 + ","
    assert _largura_real(token[:-1]) <= subs.LARGURA_TEXTO < _largura_real(token)
    assert subs._partes_caracteres(token, subs._fonte())[-1] == ","
    palavras = [
        {"word": "a", "start_ms": 0, "end_ms": 150},
        {"word": token, "start_ms": 155, "end_ms": 405},
    ]
    sentencas = [{"palavras": palavras}]

    eventos = subs.eventos_de_frases(sentencas)
    subs.validar_sentencas(sentencas)

    tokens = [p for evento in eventos for p in evento["palavras"]]
    assert tokens[0]["word"] == "a"
    pedacos = tokens[1:]
    assert len(pedacos) == 2
    assert "".join(p["word"] for p in pedacos) == token
    assert all(p["word"] != "," for p in pedacos)
    assert pedacos[0]["start_ms"] == 155
    assert pedacos[0]["end_ms"] == pedacos[1]["start_ms"]
    assert pedacos[1]["end_ms"] == 405
    assert all(p["end_ms"] - p["start_ms"] >= alinhamento.DURACAO_MINIMA_PALAVRA_MS for p in pedacos)
    for evento in eventos:
        for linha in evento["linhas"]:
            assert _largura_real(" ".join(p["word"] for p in linha)) <= subs.LARGURA_TEXTO

    subs.escrever_ass(eventos, str(tmp_path / "legendas.ass"))
    assert _checar_ass(str(tmp_path)).ok


def test_palavra_longa_curta_mantem_intervalos_ass_representaveis(tmp_path):
    from dramamuse.verificar import _checar_ass

    token = "thirty-two-year-old-nurse"
    assert _largura_real(token) > subs.LARGURA_TEXTO
    palavras = [
        {"word": "a" * 18, "start_ms": 0, "end_ms": 500},
        {"word": token, "start_ms": 1005, "end_ms": 1045},
    ]
    sentencas = [{"palavras": palavras}]

    eventos = subs.eventos_de_frases(sentencas)
    subs.validar_sentencas(sentencas)

    tokens = [p for evento in eventos for p in evento["palavras"]]
    pedacos = tokens[1:]
    assert len(pedacos) >= 2
    assert "".join(p["word"] for p in pedacos) == token
    assert pedacos[0]["start_ms"] == 1005
    assert pedacos[-1]["end_ms"] == 1045
    for anterior, proximo in itertools.pairwise(pedacos):
        assert anterior["end_ms"] == proximo["start_ms"]
        assert anterior["end_ms"] > anterior["start_ms"]
    for evento in eventos:
        for linha in evento["linhas"]:
            assert _largura_real(" ".join(p["word"] for p in linha)) <= subs.LARGURA_TEXTO

    subs.escrever_ass(eventos, str(tmp_path / "legendas.ass"))
    assert _checar_ass(str(tmp_path)).ok


def test_quebrar_texto_nao_separa_marca_combinante_da_letra_base():
    import unicodedata

    fonte = subs._fonte()
    texto = "W" * 17 + "e\u0312" + "x" * 5
    pedacos = subs._quebrar_texto(texto, fonte)

    assert "".join(pedacos) == texto
    assert any("e\u0312" in pedaco for pedaco in pedacos)
    assert all(unicodedata.combining(pedaco[0]) == 0 for pedaco in pedacos)
    assert all(_largura_real(pedaco) <= subs.LARGURA_TEXTO for pedaco in pedacos)


def test_partes_hifen_mantem_marca_combinante_junto_do_hifen():
    import unicodedata

    texto = "a" * 17 + "-\u0301" + "b" * 5
    partes = subs._partes_hifen(texto)

    assert "".join(partes) == texto
    assert partes == ["a" * 17 + "-\u0301", "b" * 5]
    assert all(unicodedata.combining(parte[0]) == 0 for parte in partes)
