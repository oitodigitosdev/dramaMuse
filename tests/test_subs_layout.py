import re
import pytest
from dramamuse import subs


def marks(text):
    return [{"word": word, "start_ms": i * 300, "end_ms": (i + 1) * 300}
            for i, word in enumerate(text.split())]


def test_real_long_caption_has_measured_lines_and_keeps_marks(tmp_path):
    words = marks("Whoever keeps the recording keeps her promise.")
    events = subs.agrupar_frases(words)
    assert [p for event in events for p in event["palavras"]] == words
    assert [[p["word"] for p in line] for event in events for line in event["linhas"]] == [
        ["Whoever", "keeps", "the"], ["recording", "keeps"], ["her", "promise."]]
    subs.escrever_srt(events, str(tmp_path / "subtitle.srt"))
    subs.escrever_ass(events, str(tmp_path / "subtitle.ass"))
    text = (tmp_path / "subtitle.ass").read_text()
    assert "TikTok,DejaVu Sans,84," in text
    assert "WrapStyle: 2" in text


def test_unrenderable_token_is_rejected_before_subtitles_are_written(tmp_path):
    with pytest.raises(ValueError, match="largura"):
        subs.escrever_srt([{"inicio": 0, "fim": 1, "palavras": marks("W" * 80)}], str(tmp_path / "bad.srt"))
    assert not (tmp_path / "bad.srt").exists()
