from dramamuse import tts


def test_distribuir_cobre_intervalo_inteiro():
    marcas = tts.distribuir_palavras("o quarto sete", 1000, 4000)
    assert [m["word"] for m in marcas] == ["o", "quarto", "sete"]
    assert marcas[0]["start_ms"] == 1000
    assert marcas[-1]["end_ms"] == 4000
    for a, b in zip(marcas, marcas[1:]):
        assert a["end_ms"] == b["start_ms"]
