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
    assert "TikTok,DejaVu Sans Mono,84," in text
    assert r"TikTok,{\q2}" in text
    from dramamuse.verificar import _checar_ass
    (tmp_path / "legendas.ass").write_text(text)
    assert _checar_ass(str(tmp_path)).ok
    (tmp_path / "legendas.ass").write_text(text.replace(r"{\q2}", r"{\q2}{\an5}", 1))
    recusa = _checar_ass(str(tmp_path))
    assert recusa.ok is False and "override" in recusa.valor


def test_unrenderable_token_is_rejected_before_subtitles_are_written(tmp_path):
    with pytest.raises(ValueError, match="largura"):
        subs.escrever_srt([{"inicio": 0, "fim": 1, "palavras": marks("W" * 80)}], str(tmp_path / "bad.srt"))
    assert not (tmp_path / "bad.srt").exists()


@pytest.mark.parametrize("text, expected", [
    ("one", [["one"]]),
    ("one two three four five", [["one", "two", "three"], ["four", "five"]]),
    ("a b c d e f g h i", [["a", "b", "c", "d"], ["e", "f", "g"], ["h", "i"]]),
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
             for word in "Whoever keeps the recording keeps her promise.".split()]
    with pytest.raises(ValueError, match="intervalo representavel"):
        subs.agrupar_frases(words)


def test_long_phrase_keeps_all_words_with_nonoverlapping_ass_times(tmp_path):
    words = marks(" ".join(["recording"] * 41))
    events = subs.eventos_de_frases([{"palavras": words}])
    assert [p["word"] for event in events for p in event["palavras"]] == ["recording"] * 41
    assert all(1 <= len(event["linhas"]) <= 2 for event in events)
    from PIL import ImageFont
    font = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 84)
    assert all(font.getlength(" ".join(p["word"] for p in line)) <= 952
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
