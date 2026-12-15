"""TTS: distribuicao de palavras, corte de bordas e alinhamento acustico.

Os audios dos testes sao sinteticos, gerados com ffmpeg; nenhuma chamada de
rede acontece aqui.
"""
import contextvars
import subprocess
import threading

import pytest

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
                                "urgente": "+18%", "sussurro": "-2%"}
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


def test_narrar_cena_corta_as_bordas_da_cena_3(tmp_path, monkeypatch):
    async def falar(texto, voz, destino, ritmo=tts.RITMO_PCT, boundary=None):
        _tom(destino, [("silencio", 0.4), ("tom", 0.9)], formato="mp3")
        palavras = texto.split()
        marcas = [{"word": p, "start_ms": 400 + i * 180,
                   "end_ms": 400 + (i + 1) * 180}
                  for i, p in enumerate(palavras)]
        return marcas, [], True

    monkeypatch.setattr(tts, "_falar", falar)
    destino = str(tmp_path / "fala-03.mp3")

    marcas = tts.narrar_cena(tts.Cena(id=3, fala="um dois tres"), destino)

    assert [m["word"] for m in marcas] == ["um", "dois", "tres"]
    assert marcas[0]["start_ms"] <= 120  # recuou o silencio inicial da cena 3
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


def test_gemini_cena_alinhia_pelas_ilhas_medidas(tmp_path, monkeypatch):
    def sintetizar(fala, destino, estilo=None):
        _tom(destino, [("tom", 0.5), ("silencio", 0.6), ("tom", 0.5)],
             formato="wav")

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    destino = str(tmp_path / "fala-04.wav")

    marcas = tts._gemini_cena(
        tts.Cena(id=4, fala="um dois tres quatro cinco seis"), destino)

    assert len(marcas) == 6
    assert any(b["start_ms"] - a["end_ms"] >= 400 for a, b in zip(marcas, marcas[1:], strict=False))


def test_coletar_paralelo_preserva_ordem_e_tempos(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TTS_WORKERS", raising=False)
    falas = ["um dois", "tres quatro", "cinco seis"]
    barreira = threading.Barrier(len(falas), timeout=5)
    contexto = contextvars.ContextVar("teste_tts_contexto", default=None)
    contexto.set("preservado")

    def sintetizar_um(i, fala, destino):
        assert contexto.get() == "preservado"
        barreira.wait()  # so passa se as cenas rodarem ao mesmo tempo
        dur = float(i)
        palavras = [{"word": p, "start_ms": k * 100, "end_ms": (k + 1) * 100}
                    for k, p in enumerate(fala.split())]
        return [{"inicio": 0.0, "fim": dur, "palavras": palavras,
                 "origem_tempos": "teste"}], dur

    partes, marcas, sentencas, durs = tts._coletar(
        falas, str(tmp_path),
        lambda i, _f: str(tmp_path / f"fala-{i:02d}.mp3"),
        sintetizar_um)

    assert partes == [str(tmp_path / f"fala-{i:02d}.mp3") for i in range(1, 4)]
    assert durs == [1.0, 2.0, 3.0]
    assert [s["inicio"] for s in sentencas] == [0.0, 1.0, 3.0]
    assert [s["fim"] for s in sentencas] == [1.0, 3.0, 6.0]
    assert [m["word"] for m in marcas] == [
        "um", "dois", "tres", "quatro", "cinco", "seis"]
    assert [m["start_ms"] for m in marcas] == [0, 100, 1000, 1100, 3000, 3100]
    assert [m["end_ms"] for m in marcas] == [100, 200, 1100, 1200, 3100, 3200]


def test_coletar_uma_fala_executa_sem_pool(tmp_path, monkeypatch):
    def proibido(*args, **kwargs):
        raise AssertionError("nao deveria criar ThreadPoolExecutor para 1 fala")

    monkeypatch.setattr(tts, "ThreadPoolExecutor", proibido)

    def sintetizar_um(i, fala, destino):
        return [{"inicio": 0.0, "fim": 0.5,
                 "palavras": [{"word": "ola", "start_ms": 0, "end_ms": 500}]}], 0.5

    partes, marcas, sentencas, durs = tts._coletar(
        ["ola"], str(tmp_path),
        lambda i, _f: str(tmp_path / f"fala-{i:02d}.mp3"),
        sintetizar_um)

    assert partes == [str(tmp_path / "fala-01.mp3")]
    assert durs == [0.5]
    assert len(marcas) == 1 and len(sentencas) == 1


def test_sintetizar_gemini_limita_retries_sob_concorrencia(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TTS_WORKERS", raising=False)
    monkeypatch.setattr(tts.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    falas = ["a", "b", "c", "d"]
    chamadas = {i: 0 for i in range(1, len(falas) + 1)}
    trava = threading.Lock()
    primeira_rodada = threading.Barrier(len(falas), timeout=5)

    def cena_com_falha(cena, dest, voz=None, primeira=True):
        with trava:
            chamadas[cena.id] += 1
            n = chamadas[cena.id]
        if n == 1:
            primeira_rodada.wait()
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(tts, "_gemini_cena", cena_com_falha)

    with pytest.raises(RuntimeError, match="falha simulada"):
        tts._sintetizar_gemini(falas, str(tmp_path), None)

    assert sum(1 for n in chamadas.values() if n >= 2) == tts.RETRIES_CENA_MAX
    assert all(n <= 2 for n in chamadas.values())
    assert sum(chamadas.values()) == len(falas) + tts.RETRIES_CENA_MAX


def test_sintetizar_gemini_orcamento_nao_consome_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(tts.time, "sleep", lambda *_a: (_ for _ in ()).throw(
        AssertionError("nao deveria esperar para repetir")))
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    chamadas = []

    def cena_sem_orcamento(cena, dest, voz=None, primeira=True):
        chamadas.append(cena.id)
        raise tts.OrcamentoEsgotado("sem saldo")

    monkeypatch.setattr(tts, "_gemini_cena", cena_sem_orcamento)

    with pytest.raises(tts.OrcamentoEsgotado):
        tts._sintetizar_gemini(["unica"], str(tmp_path), None)

    assert chamadas == [1]


def test_coletar_falha_comum_antes_prioriza_orcamento_sem_fallback_edge(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TTS_WORKERS", raising=False)
    monkeypatch.setattr(tts, "RETRIES_CENA_MAX", 0)
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    monkeypatch.setattr(tts, "_sintetizar_edge", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("nao deveria cair no fallback edge")))

    falas = ["a", "b", "c"]
    comecou = threading.Event()
    liberar_orcamento = threading.Event()
    real_wait = tts.wait

    def wait_espiao(fs, **kw):
        prontos, pendentes = real_wait(fs, **kw)
        if (kw.get("return_when") is tts.FIRST_EXCEPTION
                and any(not f.cancelled() and f.exception() is not None for f in prontos)):
            liberar_orcamento.set()
        return prontos, pendentes

    monkeypatch.setattr(tts, "wait", wait_espiao)

    def cena_com_falha(cena, dest, voz=None, primeira=True):
        if cena.id == 2:
            comecou.set()
            liberar_orcamento.wait(5)
            raise tts.OrcamentoEsgotado("sem saldo")
        comecou.wait(5)
        raise RuntimeError(f"falha comum {cena.id}")

    monkeypatch.setattr(tts, "_gemini_cena", cena_com_falha)

    with pytest.raises(tts.OrcamentoEsgotado):
        tts._sintetizar_en(falas, str(tmp_path), "en-US-ChristopherNeural")


def test_sintetizar_gemini_cena_em_andamento_nao_repete_apos_orcamento(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TTS_WORKERS", raising=False)
    monkeypatch.setattr(tts.time, "sleep", lambda *_a: (_ for _ in ()).throw(
        AssertionError("nao deveria esperar para repetir")))
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    falas = ["a", "b", "c"]
    barreira = threading.Barrier(len(falas), timeout=5)
    esgotou = threading.Event()
    chamadas = {i: 0 for i in range(1, len(falas) + 1)}
    trava = threading.Lock()

    def cena(cena, dest, voz=None, primeira=True):
        with trava:
            chamadas[cena.id] += 1
        barreira.wait()
        if cena.id == 1:
            esgotou.set()
            raise tts.OrcamentoEsgotado("sem saldo")
        esgotou.wait(5)
        threading.Event().wait(0.05)  # deixa a cena 1 marcar o evento interno
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(tts, "_gemini_cena", cena)

    with pytest.raises(tts.OrcamentoEsgotado):
        tts._sintetizar_gemini(falas, str(tmp_path), None)

    assert chamadas == {1: 1, 2: 1, 3: 1}


def test_sintetizar_gemini_orcamento_no_retry_impede_outra_cena_de_repetir(tmp_path, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_TTS_WORKERS", raising=False)
    monkeypatch.setattr(tts.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    falas = ["a", "b"]
    chamadas = {1: 0, 2: 0}
    trava = threading.Lock()
    orcamento_propagado = threading.Event()
    barreira = threading.Barrier(len(falas), timeout=5)
    real_wait = tts.wait

    def wait_espiao(fs, **kw):
        prontos, pendentes = real_wait(fs, **kw)
        if (kw.get("return_when") is tts.FIRST_EXCEPTION
                and any(not f.cancelled() and isinstance(f.exception(), tts.OrcamentoEsgotado)
                        for f in prontos)):
            orcamento_propagado.set()
        return prontos, pendentes

    monkeypatch.setattr(tts, "wait", wait_espiao)

    def cena(cena, dest, voz=None, primeira=True):
        with trava:
            chamadas[cena.id] += 1
            n = chamadas[cena.id]
        if n == 1:
            barreira.wait()
        if cena.id == 1 and n == 1:
            raise RuntimeError("falha comum")
        if cena.id == 1:
            raise tts.OrcamentoEsgotado("sem saldo no retry")
        assert orcamento_propagado.wait(5)
        raise RuntimeError("falha simulada na cena 2")

    monkeypatch.setattr(tts, "_gemini_cena", cena)

    with pytest.raises(tts.OrcamentoEsgotado):
        tts._sintetizar_gemini(falas, str(tmp_path), None)

    assert chamadas == {1: 2, 2: 1}


def test_sintetizar_gemini_um_worker_nao_inicia_cena_apos_orcamento(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_TTS_WORKERS", "1")
    monkeypatch.setattr(tts.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")
    chamadas = []
    trava = threading.Lock()
    real_wait = tts.wait

    def wait_espiao(fs, **kw):
        prontos, pendentes = real_wait(fs, **kw)
        if (kw.get("return_when") is tts.FIRST_EXCEPTION
                and any(not f.cancelled() and f.exception() is not None for f in prontos)):
            # deixa o worker puxar a proxima cena do pool antes do cancelamento
            threading.Event().wait(0.05)
        return prontos, pendentes

    monkeypatch.setattr(tts, "wait", wait_espiao)

    def cena_sem_orcamento(cena, dest, voz=None, primeira=True):
        with trava:
            chamadas.append(cena.id)
        raise tts.OrcamentoEsgotado("sem saldo")

    monkeypatch.setattr(tts, "_gemini_cena", cena_sem_orcamento)

    with pytest.raises(tts.OrcamentoEsgotado):
        tts._sintetizar_gemini(["a", "b", "c"], str(tmp_path), None)

    assert chamadas == [1]
