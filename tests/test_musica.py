from dramamuse import musica


def test_sem_pasta_sem_trilha(tmp_path):
    assert musica.escolher(str(tmp_path / "inexistente"), "slug") is None


def test_rotacao_deterministica(tmp_path):
    for nome in ("b.mp3", "a-dark-ambient.mp3"):
        (tmp_path / nome).write_bytes(b"x")
    t1 = musica.escolher(str(tmp_path), "ep1")
    assert t1 == musica.escolher(str(tmp_path), "ep1")  # mesmo episodio, mesma faixa
    assert t1.endswith("a-dark-ambient.mp3")  # prefere tema dark


def test_credito_sidecar(tmp_path):
    (tmp_path / "x.mp3").write_bytes(b"x")
    assert musica.credito(str(tmp_path / "x.mp3")) is None
    (tmp_path / "x.credito.txt").write_text("Track — Autor, CC-BY", encoding="utf-8")
    assert "CC-BY" in musica.credito(str(tmp_path / "x.mp3"))
    assert musica.credito(None) is None


def test_rotacao_usa_todas_as_faixas_de_terror(tmp_path):
    from collections import Counter
    for nome in ("dark-ambient-x.mp3", "ghostpocalypse-y.mp3", "bump-in-the-night.mp3"):
        open(tmp_path / nome, "wb").close()
    vistos = Counter(musica.escolher(str(tmp_path), f"slug-{i}") for i in range(30))
    assert len(vistos) == 3, vistos  # nenhuma faixa monopoliza os episodios
