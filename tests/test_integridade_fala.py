"""E7: integridade roteiro x fala x Whisper x legenda x audio final (offline)."""
from __future__ import annotations

import json
import math
import wave
from pathlib import Path

from dramamuse import alinhamento, integridade_fala as integ, verificar


def _wav(destino: Path, partes: list[tuple[str, float]], taxa: int = 8000) -> Path:
    """WAV sintetico real: `tom` = seno 300 Hz, `silencio` = zeros."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destino), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(taxa)
        for tipo, dur in partes:
            total = int(round(dur * taxa))
            quadro = bytearray()
            for i in range(total):
                if tipo == "tom":
                    amostra = int(0.5 * 32767 * math.sin(2 * math.pi * 300 * i / taxa))
                else:
                    amostra = 0
                quadro += amostra.to_bytes(2, "little", signed=True)
            wav.writeframes(bytes(quadro))
    return destino


def _duracao_wav(caminho: Path) -> float:
    with wave.open(str(caminho), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


# --- normalizacao -------------------------------------------------------------

def test_normalizar_expande_contracoes_e_numerais():
    assert integ.normalizar_texto("I don't open it.") == "i do not open it"
    assert integ.normalizar_texto("He can't go, she won't stay.") == (
        "he cannot go she will not stay")
    assert integ.normalizar_texto("That hasn't happened, it isn't here.") == (
        "that has not happened it is not here")
    assert integ.normalizar_palavras("Three doors and 3 windows, twenty times") == [
        "3", "doors", "and", "3", "windows", "20", "times"]
    assert integ.normalizar_palavras("um dois tres nao abri dez portas") == [
        "1", "2", "3", "nao", "abri", "10", "portas"]


def test_extrair_tokens_criticos():
    crit = integ.extrair_tokens_criticos(
        "Maria told Joao Santos that she would never open the door. "
        "Then the shadow swung toward her.")
    assert crit.ultima_palavra == "her"
    assert "never" in crit.negacoes
    assert "maria" in crit.nomes_proprios  # inicio de frase nao funcional conta
    assert "then" not in crit.nomes_proprios  # stopword de inicio nao conta
    assert "santos" in crit.nomes_proprios
    assert crit.ultima_oracao == "Then the shadow swung toward her"


# --- validar roteiro x legenda (funcao pura) ----------------------------------

def test_p0_t1c_ultima_palavra_removida_reprovado():
    roteiro = "The shadow lifted its hand and swung toward her."
    legenda = "The shadow lifted its hand and swung toward"
    res = integ.validar_legenda_vs_roteiro(roteiro, legenda)
    assert res.ok is False
    assert res["aprovado"] is False
    assert res.ultima_palavra_presente is False
    assert res.ultima_palavra_roteiro == "her"
    assert any("her" in p for p in res.problemas)


def test_controle_positivo_tudo_presente_aprovado():
    roteiro = "The shadow lifted its hand and swung toward her."
    res = integ.validar_legenda_vs_roteiro(roteiro, roteiro)
    assert res.ok is True
    assert res.ultima_palavra_presente is True


def test_remocao_de_negacao_reprovado():
    res = integ.validar_legenda_vs_roteiro(
        "You must do not open that door tonight.", "You must do open that door tonight.")
    assert res.ok is False
    assert res.negacoes_faltantes == ("not",)


def test_contracao_equivalente_aprovado():
    res = integ.validar_legenda_vs_roteiro(
        "Please don't open the old door tonight.", "Please do not open the old door tonight.")
    assert res.ok is True
    # E o inverso tambem: roteiro pleno x legenda contraida.
    res2 = integ.validar_legenda_vs_roteiro(
        "Please do not open the old door tonight.", "Please don't open the old door tonight.")
    assert res2.ok is True


def test_quantidade_e_nome_removidos_reprovam():
    res = integ.validar_legenda_vs_roteiro(
        "Maria counted three doors in the Santos house.", "Maria counted doors in the house.")
    assert res.ok is False
    assert "3" in res.quantidades_faltantes
    assert "santos" in res.nomes_proprios_faltantes


def test_nome_proprio_inicio_primeira_oracao_removido_reprovado():
    res = integ.validar_legenda_vs_roteiro("Alice went home", "went home")
    assert res.ok is False
    assert "alice" in res.nomes_proprios_faltantes


def test_nome_proprio_inicio_segunda_oracao_removido_reprovado():
    res = integ.validar_legenda_vs_roteiro("Then. Bob ran.", "Then. ran.")
    assert res.ok is False
    assert "bob" in res.nomes_proprios_faltantes
    crit = integ.extrair_tokens_criticos("Then. Bob ran.")
    assert "bob" in crit.nomes_proprios
    assert "then" not in crit.nomes_proprios


def test_stopword_inicio_oracao_nao_vira_falso_positivo():
    for roteiro, legenda in [
        ("The door opened slowly.", "door opened slowly."),
        ("When the bell rang, Maria smiled.", "the bell rang, Maria smiled."),
        ("Last night the shadow moved.", "night the shadow moved."),
        ("Something moved in the dark.", "moved in the dark."),
        ("In the old house, Alice slept.", "the old house, Alice slept."),
    ]:
        res = integ.validar_legenda_vs_roteiro(roteiro, legenda)
        assert res.ok is True, (roteiro, res.problemas)
        crit = integ.extrair_tokens_criticos(roteiro)
        for stop in ("the", "when", "last", "something", "in"):
            assert stop not in crit.nomes_proprios


def test_numeral_composto_equivalente_aprovado():
    assert integ.normalizar_palavras("There are twenty one doors") == [
        "there", "are", "21", "doors"]
    assert integ.normalizar_palavras("vinte e tres portas") == ["23", "portas"]
    assert integ.normalizar_palavras("thirty five") == ["35"]
    assert integ.normalizar_palavras("noventa e nove") == ["99"]
    assert integ.validar_legenda_vs_roteiro(
        "There are twenty one doors", "There are 21 doors").ok is True
    assert integ.validar_legenda_vs_roteiro(
        "vinte e tres portas", "23 portas").ok is True
    assert integ.validar_legenda_vs_roteiro(
        "Existem trinta e duas portas", "Existem 32 portas").ok is True


# --- energia acustica --------------------------------------------------------

def test_medir_energia_tom_vs_silencio(tmp_path):
    tom = _wav(tmp_path / "tom.wav", [("tom", 1.0)])
    silencio = _wav(tmp_path / "silencio.wav", [("silencio", 1.0)])
    e_tom = integ.medir_energia_janela(tom, 0.2, 0.6)
    assert e_tom["disponivel"] is True and e_tom["tem_energia"] is True
    assert e_tom["silencio"] is False and e_tom["rms_dbfs"] > -20.0
    e_sil = integ.medir_energia_janela(silencio, 0.2, 0.6)
    assert e_sil["disponivel"] is True and e_sil["tem_energia"] is False
    assert e_sil["silencio"] is True
    assert e_sil["rms_dbfs"] is None or e_sil["rms_dbfs"] < -45.0
    e_sem = integ.medir_energia_janela(tmp_path / "nao-existe.wav", 0.0, 0.4)
    assert e_sem["disponivel"] is False and e_sem["rms_dbfs"] is None


# --- classificacao do fim da fala (segunda evidencia) --------------------------

def test_segunda_evidencia_energia_real_vira_incerteza_asr(tmp_path):
    audio = _wav(tmp_path / "fala.wav", [("tom", 1.6)])
    res = integ.classificar_fim_fala(
        "her", ["the", "shadow", "swung", "toward"],
        caminho_audio=audio, fim_legenda_s=1.6)
    assert res.estado == integ.INCERTEZA_ASR
    assert res == "incerteza_asr"
    assert res["energia"]["tem_energia"] is True


def test_segunda_evidencia_silencio_vira_corte_confirmado(tmp_path):
    audio = _wav(tmp_path / "fala.wav", [("tom", 1.2), ("silencio", 0.4)])
    res = integ.classificar_fim_fala(
        "her", ["the", "shadow", "swung", "toward"],
        caminho_audio=audio, fim_legenda_s=1.6)
    assert res.estado == integ.CORTE_CONFIRMADO
    assert res["energia"]["silencio"] is True


def test_ultima_palavra_casada_ok_e_longa_sem_audio_suspeita(tmp_path):
    assert integ.classificar_fim_fala(
        "her", ["swung", "toward", "her"]).estado == integ.OK
    longa = integ.classificar_fim_fala("doorway", ["the", "old"])
    assert longa.estado == integ.CORTE_SUSPEITO
    curta_sem_audio = integ.classificar_fim_fala("her", ["toward"])
    assert curta_sem_audio.estado == integ.CORTE_SUSPEITO


def test_classificar_fim_fala_sem_asr_nao_confirma_corte(tmp_path):
    silencio = _wav(tmp_path / "silencio.wav", [("silencio", 1.0)])
    res = integ.classificar_fim_fala(
        "her", None, caminho_audio=silencio, fim_s=1.0)
    assert res.estado != integ.CORTE_CONFIRMADO
    assert res.estado == integ.INCERTEZA_ASR
    assert "sem ASR" in res.motivo or "Whisper" in res.motivo


def test_evidencia_acustica_cauda_falha_ffmpeg_sem_crash(monkeypatch, tmp_path):
    from types import SimpleNamespace

    falso = tmp_path / "fala.mp3"
    falso.write_bytes(b"nao-e-wav")

    def _rc1(*args, **kwargs):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"erro")

    monkeypatch.setattr(integ.subprocess, "run", _rc1)
    res = integ.evidencia_acustica_cauda(falso, 0.0, 0.4)
    assert res["medida"] is False

    def _oserror(*args, **kwargs):
        raise OSError("ffmpeg ausente")

    monkeypatch.setattr(integ.subprocess, "run", _oserror)
    res2 = integ.evidencia_acustica_cauda(falso, 0.0, 0.4)
    assert res2["medida"] is False


def test_caso_t1c_completo_desvio_menor_que_a_folga():
    """her cortada com 0,36 s de silencio: passaria na folga de 0,5 s, reprova aqui."""
    desvio_fim_legenda = 0.36
    assert desvio_fim_legenda < 0.5  # folga_fim_legenda_s antiga aceitaria
    res = integ.validar_legenda_vs_roteiro(
        "The shadow lifted its hand and swung toward her.",
        "The shadow lifted its hand and swung toward")
    assert res.ok is False


# --- auditoria da cadeia de duracoes ------------------------------------------

def test_auditoria_aponta_primeira_etapa_do_corte():
    cadeia = {"bruto": 10.0, "processado": 9.95, "narracao": 9.35, "mp4": 9.30}
    res = integ.auditar_cadeia_duracoes(cadeia, tolerancia_s=0.25)
    assert res.ok is False
    assert res.primeira_divergencia == "narracao"
    assert res.etapa_anterior == "processado"
    assert res["etapa_corte"] == "narracao"

    res2 = integ.auditar_cadeia_duracoes(
        {"bruto": 10.0, "processado": 9.2, "narracao": 9.2, "mp4": 9.2},
        tolerancia_s=0.25)
    assert res2.primeira_divergencia == "processado"

    res3 = integ.auditar_cadeia_duracoes(
        {"bruto": 10.0, "processado": 9.95, "narracao": 9.9, "mp4": 8.9},
        tolerancia_s=0.25)
    assert res3.primeira_divergencia == "mp4"

    ok = integ.auditar_cadeia_duracoes(
        {"bruto": 10.0, "processado": 9.9, "narracao": 9.85, "mp4": 9.8},
        tolerancia_s=0.25)
    assert ok.ok is True and ok.primeira_divergencia is None


# --- invalidacao de derivados --------------------------------------------------

def test_invalida_derivados_e_preserva_brutos(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    derivados = ["legendas.srt", "legendas.ass", "alinhamento.json",
                 "verificacao.json", "prova.jpg", "short.mp4", "narracao.mp3"]
    for nome in derivados:
        (pasta / nome).write_bytes(b"x")
    (pasta / "roteiro.json").write_text("{}", encoding="utf-8")
    (pasta / "fala-01.wav").write_bytes(b"wav-bruto")
    (pasta / "fala-02.mp3").write_bytes(b"mp3-bruto")

    removidos = integ.invalidar_derivados(pasta)

    for nome in derivados:
        assert not (pasta / nome).exists(), nome
        assert str(pasta / nome) in removidos
    assert (pasta / "roteiro.json").is_file()
    assert (pasta / "fala-01.wav").read_bytes() == b"wav-bruto"
    assert (pasta / "fala-02.mp3").is_file()


# --- integracao com alinhamento.gravar_alinhamento ----------------------------

def test_gravar_alinhamento_enriquece_quando_vem_de_whisper(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    _wav(pasta / "fala-01.wav", [("tom", 1.0)])
    (pasta / "legendas.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nhello her\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("[Events]\n", encoding="utf-8")
    alinhamento.gravar_alinhamento(pasta, [{
        "cena": 1, "arquivo_audio": "fala-01.wav",
        "origem_tempos": "whisper_word_alignment", "fracao_casamento": 0.9,
        "fala": "hello her",
        "palavras_whisper": ["Hello", "her"],
    }])
    cena = json.loads((pasta / "alinhamento.json").read_text(encoding="utf-8"))["cenas"][0]
    assert cena["ultima_palavra_casada"] is True
    assert cena["palavras_whisper_normalizadas"] == ["hello", "her"]
    assert cena["palavras_whisper"] == ["hello", "her"]
    # Campos antigos intactos.
    assert cena["origem_tempos"] == "whisper_word_alignment"
    assert cena["fracao_casamento"] == 0.9


def test_gravar_alinhamento_sem_evidencia_nao_inventa_campos(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    _wav(pasta / "fala-01.wav", [("tom", 0.5)])
    (pasta / "legendas.srt").write_text(
        "1\n00:00:00,000 --> 00:00:00,500\nword\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("[Events]\n", encoding="utf-8")
    alinhamento.gravar_alinhamento(pasta, [{
        "cena": 1, "arquivo_audio": "fala-01.wav",
        "origem_tempos": "whisper_word_alignment", "fracao_casamento": 0.95,
    }])
    cena = json.loads((pasta / "alinhamento.json").read_text(encoding="utf-8"))["cenas"][0]
    assert "ultima_palavra_casada" not in cena
    assert "palavras_whisper_normalizadas" not in cena


# --- integracao com verificar._checar_integridade_fala -------------------------

FALA_T1C = "The shadow lifted its hand and swung toward her."
LEG_T1C = "The shadow lifted its hand and swung toward"


def _episodio_integridade(tmp_path: Path, *, texto_legenda: str,
                          palavras_whisper: list[str], partes: list[tuple[str, float]]):
    pasta = tmp_path / "ep"
    pasta.mkdir(parents=True, exist_ok=True)
    roteiro = {"cenas": [{"fala": FALA_T1C}]}
    audio = _wav(pasta / "fala-01.wav", partes)
    fim = _duracao_wav(audio)
    mm = int(fim // 60)
    ss = int(fim % 60)
    ms = int(round((fim - int(fim)) * 1000))
    (pasta / "legendas.srt").write_text(
        f"1\n00:00:00,000 --> 00:{mm:02d}:{ss:02d},{ms:03d}\n{texto_legenda}\n",
        encoding="utf-8")
    (pasta / "legendas.ass").write_text("[Events]\n", encoding="utf-8")
    alinhamento.gravar_alinhamento(pasta, [{
        "cena": 1, "arquivo_audio": "fala-01.wav",
        "origem_tempos": "whisper_word_alignment", "fracao_casamento": 0.95,
        "palavras_whisper_normalizadas": [integ.normalizar_texto(p) for p in palavras_whisper],
        "ultima_palavra_casada": bool(
            palavras_whisper
            and integ.normalizar_palavras(palavras_whisper[-1])[-1:] == ["her"]),
    }])
    eventos = [(0.0, fim, texto_legenda)]
    return pasta, roteiro, eventos, fim


def test_verificar_integridade_t1c_reprova(tmp_path):
    # Legenda sem a ultima palavra + silencio final: corte real (desvio < 0,5 s).
    pasta, roteiro, eventos, fim = _episodio_integridade(
        tmp_path, texto_legenda=LEG_T1C,
        palavras_whisper=LEG_T1C.split(),
        partes=[("tom", 1.24), ("silencio", 0.36)])
    check = verificar._checar_integridade_fala(
        pasta, roteiro, eventos, str(pasta / "short.mp4"), fim, 0.0)
    assert check.nome == "integridade_fala"
    assert check.ok is False and check.estado == "FAIL"
    assert "her" in check.valor


def test_verificar_integridade_controle_positivo_aprova(tmp_path):
    # Ultima palavra inteira + pausa silenciosa normal de 0,6 s depois dela.
    pasta, roteiro, eventos, fim = _episodio_integridade(
        tmp_path, texto_legenda=FALA_T1C,
        palavras_whisper=FALA_T1C.split(),
        partes=[("tom", 1.0), ("silencio", 0.6)])
    check = verificar._checar_integridade_fala(pasta, roteiro, eventos, fim)
    assert check.ok is True and check.estado == "PASS", check.valor


def test_verificar_integridade_incerteza_asr_nao_aprova(tmp_path):
    # Whisper perdeu 'her', mas ha energia vocal real na janela final.
    pasta, roteiro, eventos, fim = _episodio_integridade(
        tmp_path, texto_legenda=FALA_T1C,
        palavras_whisper=LEG_T1C.split(),
        partes=[("tom", 1.6)])
    check = verificar._checar_integridade_fala(pasta, roteiro, eventos, fim)
    assert check.ok is False
    assert check.estado == "NOT_MEASURED" and check.obrigatoria is True
    assert "incerteza" in check.valor.lower() or "energia" in check.valor.lower()


def test_verificar_integridade_corte_confirmado_pelo_audio(tmp_path):
    # Legenda completa, mas o audio termina em silencio onde o Whisper parou.
    pasta, roteiro, eventos, fim = _episodio_integridade(
        tmp_path, texto_legenda=FALA_T1C,
        palavras_whisper=LEG_T1C.split(),
        partes=[("tom", 1.2), ("silencio", 0.4)])
    check = verificar._checar_integridade_fala(pasta, roteiro, eventos, fim)
    assert check.ok is False and check.estado == "FAIL"
    assert "corte_confirmado" in check.valor


def test_verificar_integridade_fixture_minima_nao_reprova(tmp_path):
    roteiro = {"cenas": [{"fala": "a"}, {"fala": "b"}]}
    check = verificar._checar_integridade_fala(
        str(tmp_path), roteiro, [(0.0, 1.0, "hello")], 1.0)
    assert check.ok is True and check.obrigatoria is False
    assert check.estado == "NOT_MEASURED"


# --- contrato E7: nomes exatos da etapa ----------------------------------------

def test_confrontar_texto_e_legenda_contrato():
    res = integ.confrontar_texto_e_legenda(
        "The shadow swung toward her.",
        [(0.0, 1.0, "The shadow swung toward")])
    assert res["ok"] is False
    assert res["erros"]
    assert res["avisos"] == []
    assert res["ultima_palavra_esperada"] == "her"
    assert res["ultima_palavra_legenda"] == "toward"
    assert res["negacoes_faltantes"] == []
    assert res["quantidades_faltantes"] == []
    assert res["nomes_faltantes"] == []

    ok = integ.confrontar_texto_e_legenda(
        {"cenas": [{"fala": "Please don't open the door."}]},
        [(0.0, 1.0, "Please do not open the door.")])
    assert ok["ok"] is True and ok["ultima_palavra_legenda"] == "door"

    neg = integ.confrontar_texto_e_legenda(
        "You must do not open it.", [(0.0, 1.0, "You must do open it.")])
    assert neg["ok"] is False and neg["negacoes_faltantes"] == ["not"]

    poss = integ.confrontar_texto_e_legenda(
        {"cenas": [{"fala": "Mateo\u2019s voice rises from the cistern."}]},
        [(0.0, 2.0, "Mateo\u2019s voice rises from the cistern.")])
    assert poss["ok"] is True and poss["nomes_faltantes"] == []
    poss_faltando = integ.confrontar_texto_e_legenda(
        {"cenas": [{"fala": "Mateo\u2019s voice rises from the cistern."}]},
        [(0.0, 2.0, "A voice rises from the cistern.")])
    assert poss_faltando["ok"] is False and "mateo" in poss_faltando["nomes_faltantes"]

    ass_quebra = integ.confrontar_texto_e_legenda(
        {"cenas": [{"fala": "Then Mateo calls Elena."}]},
        [(0.0, 2.0, r"{\k22}Then\N{\k2}{\k39}Mateo{\k2} {\k43}calls {\k36}Elena")])
    assert ass_quebra["ok"] is True and ass_quebra["nomes_faltantes"] == []
    assert "map" in integ.normalizar_palavras("Use {map} now")


def test_evidencia_acustica_cauda_contrato(tmp_path):
    tom = _wav(tmp_path / "tom.wav", [("tom", 1.0)])
    sil = _wav(tmp_path / "sil.wav", [("silencio", 1.0)])
    e_tom = integ.evidencia_acustica_cauda(tom, 0.2, 0.6)
    assert e_tom["medida"] is True
    assert e_tom["rms_db"] is not None and e_tom["rms_db"] > -20.0
    assert e_tom["tem_energia_vocal"] is True
    e_sil = integ.evidencia_acustica_cauda(sil, 0.2, 0.6)
    assert e_sil["medida"] is True and e_sil["tem_energia_vocal"] is False
    e_sem = integ.evidencia_acustica_cauda(tmp_path / "x.wav", 0.0, 0.4)
    assert e_sem["medida"] is False and e_sem["rms_db"] is None


def test_avaliar_ultima_palavra_asr_contrato(tmp_path):
    roteiro = "The shadow swung toward her."
    audio_tom = _wav(tmp_path / "tom.wav", [("tom", 1.6)])
    audio_sil = _wav(tmp_path / "sil.wav", [("tom", 1.2), ("silencio", 0.4)])
    cena_sem_her = [{"origem_tempos": "whisper_word_alignment",
                     "palavras_whisper": ["the", "shadow", "swung", "toward"]}]
    cena_com_her = [{"origem_tempos": "whisper_word_alignment",
                     "palavras_whisper_normalizadas": ["swung", "toward", "her"],
                     "ultima_palavra_casada": True}]
    assert integ.avaliar_ultima_palavra_asr(roteiro, cena_com_her)["estado"] == "PASS"
    revisao = integ.avaliar_ultima_palavra_asr(
        roteiro, cena_sem_her, caminho_audio=audio_tom, fim_legenda_s=1.6)
    assert revisao.estado == "REVISAO" and revisao == "REVISAO"
    assert integ.avaliar_ultima_palavra_asr(
        roteiro, cena_sem_her, caminho_audio=audio_sil,
        fim_legenda_s=1.6)["estado"] == "FAIL"
    assert integ.avaliar_ultima_palavra_asr(
        roteiro, cena_sem_her)["estado"] == "FAIL"
    longa = integ.avaliar_ultima_palavra_asr(
        "He entered the doorway.", cena_sem_her, caminho_audio=audio_tom,
        fim_legenda_s=1.6)
    assert longa.estado == "FAIL"


def test_auditar_cadeia_lista_de_tuplas_e_invalida_contrato(tmp_path):
    res = integ.auditar_cadeia_duracoes(
        [("bruto", 10.0), ("processado", 9.95), ("narracao", 9.30), ("mp4", 9.25)])
    assert res.ok is False
    assert res.primeira_divergencia == "narracao"
    assert integ.invalidar_derivados_fala(tmp_path) == []
