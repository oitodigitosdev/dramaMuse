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
    assert "silenceremove=start_periods=1:start_duration=0.2:start_threshold=-35dB:" in grafico
    assert "stop_periods=-1:stop_duration=0.25:stop_threshold=-35dB" in grafico
    assert grafico.index("silenceremove=") < grafico.index("aloop=")
    assert "afade=t=in:d=0.15," in grafico  # trilha entra no frame 0 com o gancho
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


def test_garantir_noturno_neutro_baixa_faixas_do_proprio_humor(tmp_path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    pecas = [
        {"title": "Somber Night Drift", "filename": "Somber Night Drift.mp3",
         "feel": "Somber, Ambient, Calm", "description": "slow night drone"},
        {"title": "Quiet Night Air", "filename": "Quiet Night Air.mp3",
         "feel": "Melancholic, Slow", "description": "ambient night atmosphere"},
        {"title": "Sunny Beach", "filename": "Sunny Beach.mp3",
         "feel": "Bright, Happy", "description": "fun in the sun"},
    ]
    monkeypatch.setattr(musica, "_catalogo", lambda pasta: pecas)
    baixadas = []

    def _fake_baixar(peca, pasta):
        baixadas.append(peca["title"])
        alvo = os.path.join(str(pasta), musica._arquivo_de(peca))
        open(alvo, "wb").close()
        (tmp_path / f"{os.path.splitext(os.path.basename(alvo))[0]}.humor.txt").write_text(
            "noturno_neutro\n", encoding="utf-8"
        )
        return alvo

    monkeypatch.setattr(musica, "_baixar_faixa", _fake_baixar)
    n = musica.garantir(str(tmp_path), "noturno_neutro", minimo=2)
    assert n == 2
    assert set(baixadas) == {"Somber Night Drift", "Quiet Night Air"}
    assert "Sunny Beach" not in baixadas


def test_filtro_audio_tira_descanso_mudo_da_trilha(tmp_path):
    """Buraco abaixo de -45 dB na faixa nao pode furar a pausa da voz.

    Reproduz o caso ghostpocalypse: a narracao cala e, no mesmo instante, a
    trilha tambem. Sem o silenceremove o mix fica mudo; com ele a pausa respira.
    """
    import re
    import subprocess

    from dramamuse.render import filtro_audio

    voz = tmp_path / "voz.wav"
    trilha = tmp_path / "trilha.wav"
    saida = tmp_path / "mix.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=6",
                    "-af", "volume=enable='between(t,2.5,3.6)':volume=0", str(voz)],
                   check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=110:d=8",
                    "-af", "volume=enable='between(t,2.2,4.0)':volume=0", str(trilha)],
                   check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=16x16:d=6",
                    "-i", str(voz), "-i", str(trilha),
                    "-filter_complex", filtro_audio(6.0),
                    "-map", "[a]", "-t", "6", str(saida)], check=True)
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(saida),
                        "-af", "silencedetect=n=-45dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True, check=True)
    inicios = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    miolo = [t for t in inicios if 0.5 <= t <= 4.0]
    assert miolo == []


def test_classificar_humor_dry_run_nao_chama_jev(monkeypatch):
    from dramamuse import musica, temas
    chamadas = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    monkeypatch.setattr(temas, "consultar_jev", lambda *a, **k: chamadas.append(a) or {})
    assert musica.classificar_humor("haunted hallway narration", dry_run=True) == "noturno_neutro"
    assert chamadas == []
    assert "haunting" in musica.CRITERIOS_HUMOR["relato_sobrenatural"]
    assert "assombracao" not in musica.CRITERIOS_HUMOR["relato_sobrenatural"]


def test_offline_humor_do_roteiro_dispensa_jev(monkeypatch):
    def recusar(*args, **kwargs):
        raise AssertionError("nao deve consultar Jev")

    monkeypatch.setattr(musica, "_rotulo_jev", recusar)
    for rotulo in musica.HUMORES:
        assert musica.classificar_humor("texto", humor_roteiro=f" {rotulo.upper()} ") == rotulo
    assert musica.classificar_humor("texto", humor_roteiro="ominous suspense") == "terror_psicologico"


def test_offline_humor_desconhecido_usa_jev(monkeypatch):
    chamadas = []
    monkeypatch.setattr(musica, "_rotulo_jev", lambda *a, **k: chamadas.append(a) or "caso_estranho")
    assert musica.classificar_humor("texto", humor_roteiro="indefinido") == "caso_estranho"
    assert len(chamadas) == 1
