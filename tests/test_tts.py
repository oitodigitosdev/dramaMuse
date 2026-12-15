"""TTS: distribuicao de palavras, corte de bordas e alinhamento acustico.

Os audios dos testes sao sinteticos, gerados com ffmpeg; nenhuma chamada de
rede acontece aqui.
"""
import subprocess

from dramamuse import tts, verificar


def _tom(destino, partes, formato="mp3"):
    """Monta um audio com partes ('silencio'|'tom', segundos) e devolve o caminho."""
    entradas, rotulos = [], []
    for i, (tipo, dur) in enumerate(partes):
        fonte = ("anullsrc=r=24000:cl=mono" if tipo == "silencio"
                 else "sine=f=330:r=24000")
        entradas += ["-f", "lavfi", "-i", f"{fonte}:d={dur}"]
        rotulos.append(f"[{i}:a]")
    codec = (["-c:a", "libmp3lame", "-q:a", "2"] if formato == "mp3"
             else ["-c:a", "pcm_s16le"])
    subprocess.run(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex",
                    "".join(rotulos) + f"concat=n={len(partes)}:v=0:a=1[out]",
                    "-map", "[out]", *codec, "-f", formato, str(destino)], check=True)
    return str(destino)


def test_distribuir_cobre_intervalo_inteiro():
    marcas = tts.distribuir_palavras("o quarto sete", 1000, 4000)
    assert [m["word"] for m in marcas] == ["o", "quarto", "sete"]
    assert marcas[0]["start_ms"] == 1000
    assert marcas[-1]["end_ms"] == 4000
    for a, b in zip(marcas, marcas[1:], strict=False):
        assert a["end_ms"] == b["start_ms"]


def test_estilo_edge_muda_a_cadencia_por_estilo():
    assert tts._ESTILO_EDGE == {"suspense": "+2%", "neutro": "+8%",
                                "urgente": "+18%", "sussurro": "-2%",
                                "measured suspense": "-22%"}
    assert tts._ritmo_de_estilo("measured suspense") == -22
    assert tts._ritmo_de_estilo("suspense") == 2
    assert tts._ritmo_de_estilo("neutro") == 8
    assert tts._ritmo_de_estilo("urgente") == 18
    assert tts._ritmo_de_estilo("sussurro") == -2
    assert tts._ritmo_de_estilo("desconhecido") == tts.RITMO_PCT


def test_cortar_silencio_bordas_corta_as_duas_pontas(tmp_path):
    mp3 = _tom(tmp_path / "bordas.mp3",
               [("silencio", 0.8), ("tom", 1.0), ("silencio", 0.7)])
    antes = tts.duracao_audio(mp3)

    corte_ini, corte_fim = tts.cortar_silencio_bordas(mp3)

    assert 0.60 <= corte_ini <= 0.82  # 0.8 s menos a margem de 60 ms
    assert 0.50 <= corte_fim <= 0.72  # 0.7 s menos a margem de 60 ms
    depois = tts.duracao_audio(mp3)
    assert abs(depois - (antes - corte_ini - corte_fim)) < 0.12
    # a margem de 60 ms continua na frente (consoante nao e cortada)
    inicio = verificar._inicio_da_fala(mp3)
    assert inicio is not None and 0.02 <= inicio <= 0.12


def test_cortar_silencio_bordas_nao_encurta_demais(tmp_path):
    mp3 = _tom(tmp_path / "curto.mp3",
               [("silencio", 0.5), ("tom", 0.1), ("silencio", 0.5)])
    antes = tts.duracao_audio(mp3)

    assert tts.cortar_silencio_bordas(mp3) == (0.0, 0.0)
    assert abs(tts.duracao_audio(mp3) - antes) < 0.01


def test_sintetizar_um_corta_as_bordas_e_ajusta_marcas(tmp_path, monkeypatch):
    async def falar(texto, voz, destino, ritmo=tts.RITMO_PCT, boundary=None):
        _tom(destino, [("silencio", 0.4), ("tom", 0.9)], formato="mp3")
        palavras = texto.split()
        marcas = [{"word": p, "start_ms": 400 + i * 180,
                   "end_ms": 400 + (i + 1) * 180}
                  for i, p in enumerate(palavras)]
        return marcas, [], True

    monkeypatch.setattr(tts, "_falar", falar)
    destino = str(tmp_path / "fala-03.mp3")

    sentencas, _dur = tts._sintetizar_um("um dois tres", destino, tts.voz_padrao(), False)
    marcas = [p for s in sentencas for p in s["palavras"]]

    assert [m["word"] for m in marcas] == ["um", "dois", "tres"]
    assert marcas[0]["start_ms"] <= 120  # recuou o silencio inicial
    dur_ms = int(tts.duracao_audio(destino) * 1000)
    assert all(0 <= m["start_ms"] < m["end_ms"] <= dur_ms for m in marcas)
    for a, b in zip(marcas, marcas[1:], strict=False):
        assert a["end_ms"] <= b["start_ms"]
    inicio = verificar._inicio_da_fala(destino)
    assert inicio is not None and inicio <= 0.12


def test_detectar_ilhas_fala_acha_a_pausa_do_meio(tmp_path):
    wav = _tom(tmp_path / "ilhas.wav",
               [("tom", 0.5), ("silencio", 0.6), ("tom", 0.5)], formato="wav")
    dur_ms = int(tts.duracao_audio(wav) * 1000)

    ilhas = tts.detectar_ilhas_fala(wav, 0, dur_ms)

    assert len(ilhas) >= 2
    assert ilhas[0][0] <= 100
    assert ilhas[-1][1] >= dur_ms - 150
    assert ilhas[1][0] - ilhas[0][1] >= 350  # a pausa de 0,6 s fica de fora


def test_distribuir_palavras_acustico_pula_o_silencio_entre_ilhas():
    fala = "primeira parte aqui. segunda parte final"
    ilhas = [(0, 1000), (2000, 3000)]

    marcas = tts.distribuir_palavras_acustico(fala, 0, 3000, ilhas=ilhas)

    assert [m["word"] for m in marcas] == fala.split()
    assert marcas[0]["start_ms"] == 0
    assert marcas[-1]["end_ms"] == 3000
    assert any(b["start_ms"] - a["end_ms"] >= 900 for a, b in zip(marcas, marcas[1:], strict=False))
    assert not any(m["start_ms"] < 1500 < m["end_ms"] for m in marcas)
    # o ponto final vira a fronteira do primeiro grupo
    assert "aqui." in [m["word"] for m in marcas if m["end_ms"] <= 1000]


def test_distribuir_palavras_acustico_sem_ilhas_e_igual_ao_uniforme():
    fala = "uma frase sem pausa"
    assert (tts.distribuir_palavras_acustico(fala, 0, 1000)
            == tts.distribuir_palavras(fala, 0, 1000))


def test_sintetizar_gemini_alinha_pelas_ilhas_medidas(tmp_path, monkeypatch):
    def sintetizar(fala, destino, estilo=None, voz=None):
        _tom(destino, [("tom", 0.5), ("silencio", 0.6), ("tom", 0.5)],
             formato="wav")

    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)

    _audio, _frases, sentencas, durs, _cortadas = tts._sintetizar_gemini(
        ["um dois tres quatro cinco seis"], str(tmp_path), None)
    marcas = [p for s in sentencas for p in s["palavras"]]

    assert len(marcas) == 6
    # a pausa de 0,6 s foi comprimida para 0,25 s antes de distribuir as palavras
    assert any(b["start_ms"] - a["end_ms"] >= 200 for a, b in zip(marcas, marcas[1:], strict=False))
    assert abs(durs[0] - 1.25) < 0.05


def test_cortar_silencio_inicial_nao_substitui_por_wav_de_zero_amostras(tmp_path):
    # -55 dB fica abaixo de SILENCIO_INICIAL_DB (-50 dB): silenceremove gera WAV de 0 amostras (78 bytes)
    wav = tmp_path / "fala-01.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=f=440:r=24000:d=0.5", "-af", "volume=-55dB",
         "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )
    antes = tts.duracao_audio(str(wav))

    assert tts.cortar_silencio_inicial(str(wav)) is False
    assert abs(tts.duracao_audio(str(wav)) - antes) < 0.01


def test_sintetizar_gemini_nao_grava_recibo_para_cena_1_com_zero_amostras(tmp_path, monkeypatch):
    import pytest
    from dramamuse import recuperacao

    vazio = tmp_path / "zero.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "sine=f=440:r=24000:d=0.2", "-t", "0",
         "-c:a", "pcm_s16le", str(vazio)],
        check=True,
    )
    assert vazio.stat().st_size > 0  # cabecalho WAV presente, 0 amostras

    pasta = tmp_path / "ep"
    pasta.mkdir()
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")

    def preparar_vazio(cena, destino, voz=None, primeira=True, *, contabilidade=None):
        with open(destino, "wb") as f:
            f.write(vazio.read_bytes())
        return cena.fala

    monkeypatch.setattr(tts, "_gemini_preparar_audio", preparar_vazio)

    with pytest.raises((RuntimeError, ValueError)):
        tts._sintetizar_gemini(["one two"], str(pasta), None)

    estado = recuperacao.carregar(str(pasta))
    assert not estado.get("falas_parciais")


def test_narrar_mudar_cena_2_nao_muda_insumo_da_cena_1(tmp_path, monkeypatch):
    from dramamuse import contrato, pipeline, recuperacao

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    chamadas: list[tuple[str, str | None]] = []

    def sintetizar(texto, destino, estilo=None, voz=None):
        chamadas.append((texto, estilo))
        _tom(destino, [("tom", 0.5)], formato="wav")

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    pasta = str(tmp_path / "ep")
    (tmp_path / "ep").mkdir()

    falas_v1 = ["one two three four", "five six seven eight"]
    estilos = ["suspense", "urgente"]
    pipeline.narrar(falas_v1, pasta, dry_run=False, ct=contrato.EN_FOLCLORE, estilos=estilos)
    insumo_cena_1_antes = recuperacao.carregar(pasta)["falas_parciais"]["fala-01.wav"]["insumo"]
    assert len(chamadas) == 2

    chamadas.clear()
    falas_v2 = [falas_v1[0], "five six seven eight nine ten eleven twelve thirteen fourteen"]
    pipeline.narrar(falas_v2, pasta, dry_run=False, ct=contrato.EN_FOLCLORE, estilos=estilos)

    assert [c[0] for c in chamadas] == [falas_v2[1]]
    insumo_cena_1_depois = recuperacao.carregar(pasta)["falas_parciais"]["fala-01.wav"]["insumo"]
    assert insumo_cena_1_depois == insumo_cena_1_antes


def test_narrar_fallback_edge_recebe_ritmo_de_suspense(tmp_path, monkeypatch):
    from dramamuse import contrato, pipeline

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    ritmos: list[int] = []

    def sintetizar_um(texto, destino, voz, dry_run, ritmo=tts.RITMO_PCT, boundary=None, **kwargs):
        ritmos.append(ritmo)
        _tom(destino, [("tom", 0.5)], formato="mp3")
        return ([{"inicio": 0.0, "fim": 0.5,
                  "palavras": tts.distribuir_palavras(texto, 0, 500)}], 0.5)

    monkeypatch.setattr(tts, "_sintetizar_um", sintetizar_um)
    pasta = str(tmp_path / "ep")
    (tmp_path / "ep").mkdir()

    info = pipeline.narrar(
        ["one two three", "four five six"], pasta, dry_run=False,
        ct=contrato.EN_FOLCLORE, estilos=["suspense", "urgente"],
    )

    assert info["provedor_tts"] == "edge"
    assert ritmos == [2, 18]


def test_concat_edge_mantem_as_marcas_e_sentencas_no_relogio_final():
    def sintetizar(i, fala, dest):
        return [{"inicio": 0, "fim": 2, "palavras": [
            {"word": fala, "start_ms": 0, "end_ms": 2000}]}], 2

    _, marcas, sentencas, durs = tts._coletar(
        ["One", "Two"], ".", lambda i, _: str(i), sintetizar)
    tts._sincronizar_narracao(sentencas, durs, 3.9)
    assert sum(durs) == sentencas[-1]["fim"] == 3.9
    assert marcas[0]["end_ms"] == marcas[1]["start_ms"] == 1950
    assert marcas[1]["end_ms"] == 3900


def test_atlas_mantem_a_ultima_palavra_dentro_do_mp3():
    cenas = [{"inicio_s": 0, "fim_s": 64.987}]
    palavras = [{"inicio_s": 64.521, "fim_s": 65.001}]
    tts.sincronizar_cenas(cenas, palavras, 64.705)
    assert cenas[0]["fim_s"] == palavras[0]["fim_s"] == 64.705
    assert 64 < palavras[0]["inicio_s"] < 64.521


def test_arredondamento_nao_passa_do_mp3():
    cenas = [{"inicio_s": 0, "fim_s": 2}]
    tts.sincronizar_cenas(cenas, [], 1.9006)
    assert cenas[0]["fim_s"] <= 1.9006
    palavra = {"start_ms": 0, "end_ms": 2000}
    tts._sincronizar_narracao([{"inicio": 0, "fim": 2, "palavras": [palavra]}], [2], 1.9006)
    assert palavra["end_ms"] == 1900
