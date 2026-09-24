import os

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


def _faixa(tmp, nome, humor=None):
    p = tmp / nome
    p.write_bytes(b"x")
    if humor:
        (tmp / f"{p.stem}.humor.txt").write_text(humor + "\n", encoding="utf-8")
    return str(p)


def test_humor_da_faixa_le_sidecar(tmp_path):
    assert musica.humor_da_faixa(_faixa(tmp_path, "a.mp3", "caso_estranho")) == "caso_estranho"
    assert musica.humor_da_faixa(_faixa(tmp_path, "b.mp3")) is None
    assert musica.humor_da_faixa(_faixa(tmp_path, "c.mp3", "rotulo_invalido")) is None


def test_escolher_prefere_faixa_do_humor_do_roteiro(tmp_path):
    _faixa(tmp_path, "espectral.mp3", "relato_sobrenatural")
    _faixa(tmp_path, "intriga.mp3", "caso_estranho")
    alvo = musica.escolher(str(tmp_path), "qualquer-slug", humor="caso_estranho")
    assert alvo.endswith("intriga.mp3")


def test_escolher_cai_para_neutra_sem_casamento_de_humor(tmp_path):
    _faixa(tmp_path, "espectral.mp3", "relato_sobrenatural")
    _faixa(tmp_path, "neutra.mp3")
    alvo = musica.escolher(str(tmp_path), "slug", humor="terror_psicologico")
    assert alvo.endswith("neutra.mp3")


def test_classificar_humor_sem_chave_e_neutro(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert musica.classificar_humor("qualquer narracao de terror") == "noturno_neutro"
    assert musica.classificar_humor("   ") == "noturno_neutro"


def test_filtro_audio_tem_ducking_fades_e_loop():
    from dramamuse.render import filtro_audio

    grafico = filtro_audio(33.1)
    assert "sidechaincompress=threshold=0.02:ratio=6:attack=300:release=1500" in grafico
    assert "afade=t=in:d=1" in grafico
    assert "afade=t=out:st=31.600:d=1.5" in grafico
    assert "aloop=loop=-1" in grafico
    assert "amix=inputs=2:duration=first:normalize=0" in grafico


def test_mapear_palavras_por_feel():
    assert musica._mapear_palavras("Ghostly haunting, horror atmosphere") == "relato_sobrenatural"
    assert musica._mapear_palavras("mysterious dream, strange intrigue") == "caso_estranho"
    assert musica._mapear_palavras("tense, unnerving, ominous suspense") == "terror_psicologico"
    assert musica._mapear_palavras("bright party music") == "noturno_neutro"


def test_garantir_baixa_o_que_falta_sem_repetir(tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    pecas = [
        {"title": "Unseen Dark Hall", "filename": "Unseen Dark Hall.mp3",
         "feel": "Dark, Ominous", "description": "tense and unnerving suspense"},
        {"title": "Ghost Waltz", "filename": "Ghost Waltz.mp3",
         "feel": "Eerie, Ghostly", "description": "haunting horror atmosphere"},
        {"title": "Sunny Beach", "filename": "Sunny Beach.mp3",
         "feel": "Bright, Happy", "description": "fun in the sun"},
    ]
    monkeypatch.setattr(musica, "_catalogo", lambda pasta: pecas)
    baixadas = []

    def _fake_baixar(peca, pasta):
        baixadas.append(peca["title"])
        alvo = os.path.join(str(pasta), musica._arquivo_de(peca))
        open(alvo, "wb").close()
        return alvo

    monkeypatch.setattr(musica, "_baixar_faixa", _fake_baixar)
    n = musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=2)
    assert n == 2
    assert "Sunny Beach" not in baixadas  # faixa clara nao entra no canal de terror
    assert musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=2) == 0


def test_garantir_nao_rebaixa_o_que_ja_esta_na_biblioteca(tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    pecas = [{"title": "Ghost Waltz", "filename": "Ghost Waltz.mp3",
              "feel": "Eerie, Ghostly", "description": "haunting horror atmosphere"}]
    monkeypatch.setattr(musica, "_catalogo", lambda pasta: pecas)
    _faixa(tmp_path, "ghost-waltz.mp3", "relato_sobrenatural")
    chamadas = []
    monkeypatch.setattr(musica, "_baixar_faixa",
                        lambda peca, pasta: chamadas.append(peca["title"]) or str(pasta))
    assert musica.garantir(str(tmp_path), "relato_sobrenatural", minimo=2) == 0
    assert chamadas == []  # ja existente: zero downloads
