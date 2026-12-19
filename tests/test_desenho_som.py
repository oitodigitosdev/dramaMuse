"""E6 desenho de som: pronuncia, ritmo, pausas criticas, mono e corte.

Tudo offline: WAV sintetico real em `tmp_path` (stdlib `wave`) para a
analise mono/clareza e para o corte/compressao de pausas do `tts`.
"""
import math
import struct
import subprocess
import wave

import pytest

from dramamuse import desenho_som, render, tts

SR = 8000


def _escrever_wav(caminho, amostras_estereo, sr=SR):
    """Amostras [(esq, dir)] em [-1, 1] -> WAV PCM16 estereo."""
    quadros = bytearray()
    for esq, dir_ in amostras_estereo:
        for valor in (esq, dir_):
            v = max(-32768, min(32767, int(round(valor * 32767))))
            quadros += struct.pack("<h", v)
    with wave.open(str(caminho), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(bytes(quadros))
    return str(caminho)


def _tom_silencio(caminho, partes, sr=SR):
    """`partes`: lista de ('tom'|'silencio', segundos) em WAV mono."""
    destino = caminho
    quadros = bytearray()
    fase = 0.0
    for tipo, dur in partes:
        n = int(round(dur * sr))
        for _ in range(n):
            if tipo == "tom":
                fase += 2 * math.pi * 330.0 / sr
                valor = 0.5 * math.sin(fase)
            else:
                valor = 0.0
            quadros += struct.pack("<h", int(round(valor * 32767)))
    with wave.open(str(destino), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(bytes(quadros))
    return str(destino)


def _sine(amp, freq=800.0):
    return [amp * math.sin(2 * math.pi * freq * i / SR) for i in range(SR)]


def _estereo(amostras_esq, amostras_dir):
    return list(zip(amostras_esq, amostras_dir, strict=True))


# --- Pronuncia -------------------------------------------------------------

def test_pronuncia_isolada_e_na_frase_en_preserva_caixa_e_pontuacao():
    assert desenho_som.aplicar_pronuncias("Saci", "en") == "Sah-see"
    assert desenho_som.aplicar_pronuncias("saci", "en") == "sah-see"
    assert desenho_som.aplicar_pronuncias("SACI", "en") == "SAH-SEE"
    frase = "The Saci ran, and the curupira laughed."
    aplicada = desenho_som.aplicar_pronuncias(frase, "en")
    assert aplicada == "The Sah-see ran, and the koo-roo-pee-rah laughed."
    # Estrutura fora dos termos fica intacta.
    assert aplicada.replace("Sah-see", "Saci").replace(
        "koo-roo-pee-rah", "curupira") == frase


def test_pronuncia_pt_e_mapa_extra_sem_hardcode():
    assert desenho_som.aplicar_pronuncias("O boitata apareceu.", "pt") == \
        "O boitatá apareceu."
    assert desenho_som.aplicar_pronuncias("Boitata sumiu.", "pt") == \
        "Boitatá sumiu."
    assert desenho_som.aplicar_pronuncias("A iara cantou.", "pt") == \
        "A iara cantou."
    # Mapa extra do chamador sobrescreve o padrao e vale em termo novo.
    assert desenho_som.aplicar_pronuncias(
        "O xama chegou.", "en", {"xama": "shah-mah"}) == "O shah-mah chegou."
    assert desenho_som.aplicar_pronuncias(
        "saci", "en", {"saci": "custom"}) == "custom"
    # Termos do glossario padrao citados na tarefa existem nos dois idiomas.
    for termo in ("saci", "curupira", "aswang", "boitata", "iaras", "cuca", "mula"):
        assert termo in desenho_som.PRONUNCIAS_PADRAO["en"]
        assert termo in desenho_som.PRONUNCIAS_PADRAO["pt"]


def test_validar_pronuncias_frase_isolado_e_contexto():
    frase = "When the Aswang came, the Saci hid."
    resultado = desenho_som.validar_pronuncias_frase(frase, "en")
    assert resultado["ok"] is True
    assert set(resultado["encontrados"]) == {"aswang", "saci"}
    assert resultado["texto_aplicado"] == \
        "When the As-wahng came, the Sah-see hid."
    detalhe = resultado["detalhes"]["saci"]
    assert detalhe["ok"] is True
    assert detalhe["na_frase_ok"] is True

    extra = desenho_som.validar_pronuncias_frase(
        "O xama e o saci.", "pt", {"xama": "xamã"})
    assert extra["ok"] is True
    assert set(extra["encontrados"]) == {"xama", "saci"}

    sem_termo = desenho_som.validar_pronuncias_frase("Nada conhecido aqui.", "en")
    assert sem_termo["ok"] is True
    assert sem_termo["encontrados"] == []


def test_validar_pronuncias_rejeita_pronuncia_vazia_ou_so_espacos():
    for grafia in ("", "   "):
        resultado = desenho_som.validar_pronuncias_frase(
            "O saci chegou.", "en", {"saci": grafia})
        assert resultado["ok"] is False
        assert "pronuncia vazia/invalida para 'saci'" in resultado["erros"]
        assert resultado["detalhes"]["saci"]["ok"] is False
        assert resultado["detalhes"]["saci"]["erro"] == \
            "pronuncia vazia/invalida para 'saci'"
        # Nunca o termo apagado ("O  chegou."): a entrada e rejeitada e
        # vale a grafia padrao do glossario.
        assert resultado["texto_aplicado"] == "O sah-see chegou."
        assert desenho_som.aplicar_pronuncias(
            "O saci chegou.", "en", {"saci": grafia}) == "O sah-see chegou."


# --- Ritmo / WPM -----------------------------------------------------------

def test_wpm_caso_t1c_corrido_e_ritmo_ok():
    texto_238 = " ".join(["palavra"] * 238)
    # 238 palavras em 65,2 s = ~219 WPM (caso T1C citado na tarefa).
    assert desenho_som.calcular_wpm(texto_238, 65.2) == pytest.approx(219.0, abs=0.5)
    corrido = desenho_som.avaliar_ritmo_fala(texto_238, 65.2)
    assert corrido["status"] == "corrido"
    assert corrido["ok"] is False
    assert corrido["wpm"] == pytest.approx(219.0, abs=0.5)

    texto_150 = " ".join(["palavra"] * 150)
    tranquilo = desenho_som.avaliar_ritmo_fala(texto_150, 60.0)
    assert tranquilo["ok"] is True
    assert tranquilo["status"] == "ok"
    assert tranquilo["wpm"] == pytest.approx(150.0)

    # Teto PT (195) aceita o que o teto EN (185) reprova como corrido.
    texto_190 = " ".join(["palavra"] * 190)
    assert desenho_som.avaliar_ritmo_fala(texto_190, 60.0, idioma="en")["status"] == "corrido"
    assert desenho_som.avaliar_ritmo_fala(texto_190, 60.0, idioma="pt")["ok"] is True
    lento = desenho_som.avaliar_ritmo_fala("devagar", 60.0)
    assert lento["status"] == "lento" and lento["ok"] is False


# --- Pausas criticas no TTS ------------------------------------------------

def test_cortar_silencio_bordas_preserva_cauda_final(tmp_path):
    partes = [("tom", 0.5), ("silencio", 1.0)]
    padrao = _tom_silencio(tmp_path / "padrao.wav", partes)
    resto = _tom_silencio(tmp_path / "resto.wav", partes)

    tts.cortar_silencio_bordas(padrao, inicio=False)
    dur_padrao = tts.duracao_audio(padrao)
    # Padrao mantem so a margem de 0,06 s no fim.
    assert dur_padrao == pytest.approx(0.56, abs=0.06)

    tts.cortar_silencio_bordas(resto, inicio=False, preservar_cauda_final_s=0.35)
    dur_resto = tts.duracao_audio(resto)
    # Com a cauda preservada sobram ~0,35 s de respiro apos a ultima palavra.
    assert dur_resto == pytest.approx(0.85, abs=0.06)
    assert dur_resto > dur_padrao + 0.2


def test_comprimir_pausas_preserva_janela_da_revelacao(tmp_path):
    partes = [("tom", 0.5), ("silencio", 1.0), ("tom", 0.5),
              ("silencio", 1.0), ("tom", 0.5)]
    caminho = _tom_silencio(tmp_path / "fala.wav", partes)
    # Janela que intercepta a primeira pausa (antes da revelacao): ela fica.
    removidos = tts.comprimir_pausas(caminho, preservar_janelas_s=[(0.6, 1.4)])

    assert len(removidos) == 1
    assert removidos[0] == pytest.approx((2.125, 2.875), abs=0.05)
    assert tts.duracao_audio(caminho) == pytest.approx(2.75, abs=0.06)

    pausas = tts._silencios(caminho)
    duracoes = sorted(fim - ini for ini, fim in pausas)
    assert duracoes[-1] == pytest.approx(1.0, abs=0.05)  # revelacao intacta
    assert duracoes[0] == pytest.approx(0.25, abs=0.05)  # outra comprimida

    # Sem a janela, as duas pausas longas seriam comprimidas (controle).
    outro = _tom_silencio(tmp_path / "fala2.wav", partes)
    assert len(tts.comprimir_pausas(outro)) == 2


# --- Mono: downmix, contraste perto/longe e clareza ------------------------

def test_downmix_mono_wav_media_dos_canais(tmp_path):
    esquerda = _sine(0.8)
    silencio = [0.0] * SR
    caminho = _escrever_wav(tmp_path / "pan.wav",
                            _estereo(esquerda, silencio))
    amostras, taxa = desenho_som.downmix_mono_wav(caminho)
    assert taxa == SR
    assert len(amostras) == SR
    # Pan esquerdo puro vira metade da amplitude no mono (media dos canais).
    assert max(abs(v) for v in amostras) == pytest.approx(0.4, abs=0.02)


def test_downmix_mono_wav_mono_pcm16_direto(tmp_path):
    valores = [0, 16384, -16384, 32767, -32768, 8192]
    caminho = tmp_path / "mono.wav"
    with wave.open(str(caminho), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SR)
        wav.writeframes(b"".join(struct.pack("<h", v) for v in valores))
    amostras, taxa = desenho_som.downmix_mono_wav(caminho)
    assert taxa == SR
    # Mono direto: sem media de canais, escala PCM16 crua.
    assert amostras == pytest.approx([v / 32768.0 for v in valores])


def test_contraste_mono_pan_sozinho_falha_e_ganho_real_passa(tmp_path):
    onda = _sine(0.8)
    silencio = [0.0] * SR
    # Longe = pan esquerda, perto = pan direita, mesma amplitude: em mono
    # os dois viram a mesma coisa -> reprova.
    pan = _escrever_wav(
        tmp_path / "pan.wav",
        _estereo(onda, silencio) + _estereo(silencio, onda))
    so_pan = desenho_som.avaliar_contraste_mono(pan, (1.0, 2.0), (0.0, 1.0))
    assert so_pan["ok"] is False
    assert so_pan["diferenca_db"] == pytest.approx(0.0, abs=0.5)

    # Ganho/proximidade real: perto cheio, longe a -20 dB nos dois canais.
    perto = _sine(0.8)
    longe = _sine(0.08)
    ganho = _escrever_wav(
        tmp_path / "ganho.wav",
        _estereo(longe, longe) + _estereo(perto, perto))
    real = desenho_som.avaliar_contraste_mono(ganho, (1.0, 2.0), (0.0, 1.0))
    assert real["ok"] is True
    assert real["diferenca_db"] == pytest.approx(20.0, abs=1.0)


def test_clareza_volume_baixo_snr_fala_vs_fundo(tmp_path):
    fundo_quieto = _sine(0.08, freq=200.0)
    fala = _sine(0.8, freq=800.0)
    # Fala sobre fundo baixo passa com folga no mono.
    audivel = _escrever_wav(
        tmp_path / "audivel.wav",
        _estereo(fundo_quieto, fundo_quieto) + _estereo(fala, fala))
    passa = desenho_som.avaliar_clareza_volume_baixo(
        audivel, [(1.0, 2.0)], [(0.0, 1.0)])
    assert passa["ok"] is True
    assert passa["snr_db"] > 6.0

    # Trilha alta cobrindo tudo + fala sussurrada: SNR ~0 dB -> reprova.
    fundo_alto = _sine(0.8, freq=200.0)
    sussurro = _sine(0.08, freq=800.0)
    misto = [max(-0.99, min(0.99, a + b)) for a, b in zip(fundo_alto, sussurro, strict=True)]
    coberto = _escrever_wav(
        tmp_path / "coberto.wav",
        _estereo(fundo_alto, fundo_alto) + _estereo(misto, misto))
    falha = desenho_som.avaliar_clareza_volume_baixo(
        coberto, [(1.0, 2.0)], [(0.0, 1.0)])
    assert falha["ok"] is False
    assert falha["snr_db"] < 6.0


# --- Corte de trilha/nota ---------------------------------------------------

def test_filtro_corte_nota_gera_volume_no_instante_exato():
    filtro = desenho_som.filtro_corte_nota([12.5])
    assert filtro.startswith("asetnsamples=n=441:p=0")
    assert "12.500" in filtro
    assert "12.850" in filtro  # 12,5 + 0,35 s de silencio
    assert "0.015849" in filtro  # -36 dB
    assert desenho_som.filtro_corte_nota([]) == ""
    assert desenho_som.filtro_corte_nota([0.0, -1.0]) == ""


def test_filtro_audio_cortes_trilha_so_quando_pedido():
    base = render.filtro_audio(30.0)
    assert "asetnsamples=n=441:p=0" not in base  # grafo atual intacto

    com_corte = render.filtro_audio(30.0, cortes_trilha_s=[12.5])
    assert com_corte != base
    assert "asetnsamples=n=441:p=0" in com_corte
    assert "12.500" in com_corte and "12.850" in com_corte
    # O corte cai na cadeia [trilha], antes do rotulo.
    assert com_corte.index("12.500") < com_corte.index("[trilha]")
    # So o trecho do corte muda: prefixo da trilha e o resto sao os mesmos.
    assert com_corte.split("asetnsamples")[0] == base.split("[trilha]")[0] + ","
    assert com_corte.endswith(base.split("[trilha];", 1)[1])

    # Tempos fora de (0, total) nao alteram o grafo.
    assert render.filtro_audio(30.0, cortes_trilha_s=[0.0, 30.0, -2.0]) == base
    assert render.filtro_audio(30.0, cortes_trilha_s=[]) == base

    # Drop existente continua presente junto do corte.
    com_ambos = render.filtro_audio(30.0, drop_s=20.0, cortes_trilha_s=[12.5])
    assert "19.800" in com_ambos and "12.500" in com_ambos


def test_filtro_audio_corte_trilha_real_cai_em_db_no_ffmpeg(tmp_path):
    """Grafo completo no ffmpeg real: trilha de 440 Hz cai apos o corte."""
    dur_total = 5.0
    n = SR * int(dur_total)
    voz = _escrever_wav(tmp_path / "voz.wav", [(0.0, 0.0)] * n)
    trilha_440 = [0.8 * math.sin(2 * math.pi * 440.0 * i / SR) for i in range(n)]
    trilha = _escrever_wav(tmp_path / "trilha.wav",
                           _estereo(trilha_440, trilha_440))
    saida = tmp_path / "mix.wav"
    grafo = render.filtro_audio(dur_total, idx_voz=0, idx_trilha=1,
                                cortes_trilha_s=[2.0])
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", voz, "-i", trilha,
         "-filter_complex", grafo, "-map", "[a]", "-c:a", "pcm_s16le",
         str(saida)],
        check=True)

    amostras, taxa = desenho_som.downmix_mono_wav(saida)

    def nivel_db(ini_s, fim_s):
        trecho = amostras[int(round(ini_s * taxa)):int(round(fim_s * taxa))]
        rms = math.sqrt(sum(v * v for v in trecho) / len(trecho))
        return 20.0 * math.log10(rms)

    antes = nivel_db(1.0, 2.0)
    depois = nivel_db(2.0, 2.35)
    assert depois < antes - 10.0
    contraste = desenho_som.avaliar_contraste_mono(
        saida, (1.0, 2.0), (2.0, 2.35))
    assert contraste["ok"] is True
    assert contraste["diferenca_assinada_db"] > 10.0
