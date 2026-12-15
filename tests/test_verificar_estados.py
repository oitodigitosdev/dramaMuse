import hashlib
import json
from dataclasses import asdict

import pytest
from PIL import Image, ImageDraw

from dramamuse import audiovisual, subs, verificar
from dramamuse.contrato import Checagem, EN_FOLCLORE


@pytest.fixture
def episodio(tmp_path, monkeypatch):
    # Contrato vigente: 63 s, 280 palavras, 15 tomadas.
    abertura = " ".join(["word"] * 3) + ". " + " ".join(["word"] * 37)
    roteiro = {"id": "s01e02",
               "cenas": [{"fala": abertura} for _ in range(7)],
               "metadados": {"titulo_post": "Fixture offline"},
               "humor_bgm": "noturno_neutro"}
    roteiro["narracao"] = " ".join(c["fala"] for c in roteiro["cenas"])
    from dramamuse import temas
    roteiro["jev"] = {"nota": 9.0, "motivo": "fixture", "tentativa": 1, "corte": 8.0,
                      "aprovado": True, "vinculo": temas.vinculo_jev(roteiro, contrato=EN_FOLCLORE)}
    DURACAO, TOMADAS = 63.0, 15
    manifesto = {"perfil": "en_folclore", "imagens": ["minimax"] * 12,
                 "trilha": "fixture.mp3", "credito": "Song — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/",
                 "duracoes_cenas": [DURACAO / 7] * 7,
                 "tomadas": [{"imagem": f"imagem-{i % 12 + 1:02d}.png",
                              "duracao_s": DURACAO / TOMADAS,
                              "movimento": ["zoom_in", "pan_left", "zoom_out", "pan_up",
                                            "hold_drift"][i % 5]}
                             for i in range(TOMADAS)]}
    for nome, dados in (("roteiro.json", roteiro), ("manifesto.json", manifesto)):
        (tmp_path / nome).write_text(json.dumps(dados), encoding="utf-8")
    for i in range(12):
        Image.new("RGB", (2, 2), (i, 20, 30)).save(tmp_path / f"imagem-{i + 1:02d}.png")
    (tmp_path / "short.mp4").write_bytes(b"fixture sem video real")
    (tmp_path / "capa.jpg").write_bytes(b"fixture capa")
    (tmp_path / "capa.json").write_text(json.dumps({
        "offset_ms": 0,
        "short_sha256": hashlib.sha256(b"fixture sem video real").hexdigest(),
        "segundos": 0}), encoding="utf-8")
    (tmp_path / "narracao.mp3").write_bytes(b"fixture sem audio real")
    (tmp_path / "post.md").write_text("Song — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/", encoding="utf-8")
    (tmp_path / "credito.txt").write_text("Song — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/", encoding="utf-8")
    (tmp_path / "legendas.srt").write_text(
        "1\n00:00:00,000 --> 00:01:03,000\nword\n", encoding="utf-8")
    subs.escrever_ass([{"inicio": 0.0, "fim": DURACAO,
                        "palavras": [{"word": "word", "start_ms": 0,
                                      "end_ms": int(DURACAO * 1000)}]}],
                      str(tmp_path / "legendas.ass"))
    monkeypatch.setattr(verificar, "_ffprobe", lambda _: {
        "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1080,
                     "height": 1920, "r_frame_rate": "30/1"},
                    {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"}],
        "format": {"duration": str(DURACAO)}})
    monkeypatch.setattr(verificar, "_moov_antes_de_mdat", lambda _: True)
    monkeypatch.setattr(verificar, "_lufs", lambda _: -14.0)
    monkeypatch.setattr(verificar, "_pausas_mudas", lambda *_: 0)
    monkeypatch.setattr(verificar, "_inicio_da_fala", lambda _: 0.0)
    monkeypatch.setattr(verificar, "_quadro", lambda *_: Image.new("RGB", (100, 100), "yellow"))
    # This fixture isolates legacy verifier states with mocked media.
    monkeypatch.setattr(audiovisual, "medir", lambda *_: ([], {"fixture": "legacy-state-unit"}))
    return tmp_path


def test_app_sem_primeira_fala_nao_aprova(episodio):
    (episodio / "narracao.mp3").unlink()
    rel = verificar.verificar(str(episodio))
    print("verificar sem audio inicial:", rel["ok"], rel["motivos"])
    assert rel["ok"] is False
    check = next(c for c in rel["checagens"] if c["nome"] == "primeira_fala")
    assert check["ok"] is False
    assert check["estado"] == "NOT_MEASURED"
    assert any("primeira_fala" in m and "nao medido" in m for m in rel["motivos"])
    gravado = json.loads((episodio / "verificacao.json").read_text(encoding="utf-8"))
    assert gravado["ok"] is False
    assert gravado["checagens"] == rel["checagens"]
    assert (episodio / "prova.jpg").is_file()


def test_app_com_evidencia_aprova_e_preserva_json(episodio):
    rel = verificar.verificar(str(episodio))
    assert rel["ok"] is True
    assert rel["motivos"] == []
    assert all(c["estado"] == "PASS" for c in rel["checagens"])
    assert all({"nome", "ok", "valor", "esperado"} <= c.keys() for c in rel["checagens"])
    assert rel["short_sha256"] == verificar.sha256_arquivo(str(episodio / "short.mp4"))


def test_estado_obrigatorio_nao_medido_nao_pode_ter_ok():
    c = Checagem("teste", True, "sem evidencia", "medido", estado="NOT_MEASURED")
    assert c.ok is False
    assert "nao medido" in c.motivo
    assert asdict(Checagem("teste", True, "1", "1"))["estado"] == "PASS"
    assert asdict(Checagem("teste", False, "0", "1"))["estado"] == "FAIL"


@pytest.mark.parametrize("manifesto", [{}, {"provedor_tts": "dry"}])
def test_primeira_fala_ausente_ou_sintetica_reprova(tmp_path, manifesto):
    c = verificar._checar_primeira_fala(str(tmp_path), manifesto)
    assert c.ok is False
    assert c.estado == "NOT_MEASURED"


def test_tomadas_vazias_nao_aprovam_por_listas_vazias(tmp_path):
    checks = verificar._checar_tomadas(EN_FOLCLORE, str(tmp_path), {})
    for nome in ("tomadas_imagens", "imagem_movimento", "tomada_duracao", "tomada_media", "movimentos"):
        c = next(c for c in checks if c.nome == nome)
        assert c.ok is False, nome
        assert c.estado == "NOT_MEASURED", nome


@pytest.mark.parametrize("eventos", [[(1.0, 1.0, "word")], [(2.0, 1.0, "word")]])
def test_evento_legenda_sem_duracao_reprova(monkeypatch, eventos):
    monkeypatch.setattr(verificar, "_quadro", lambda *_: Image.new("RGB", (100, 100), "yellow"))
    c = verificar._checar_legendas("fixture.mp4", eventos)
    assert c.ok is False
    assert c.estado == "FAIL"
    assert "duracao" in c.valor


def test_sem_eventos_legenda_nao_medido():
    c = verificar._checar_legendas("fixture.mp4", [])
    assert c.ok is False
    assert c.estado == "NOT_MEASURED"


@pytest.mark.parametrize("fim", ["0:00:00.00", "invalido"])
def test_gancho_sem_duracao_valida_reprova(tmp_path, fim):
    (tmp_path / "legendas.ass").write_text(
        f"Dialogue: 1,0:00:00.00,{fim},Gancho,HOOK\n", encoding="utf-8")
    assert verificar._checar_gancho(str(tmp_path), "HOOK").ok is False


@pytest.mark.parametrize("texto", [r"word\q", r"{\kf}word", r"{\kf10word", "word\\"])
def test_app_escape_ass_invalido_reprova(episodio, texto):
    (episodio / "legendas.ass").write_text(
        f"Dialogue: 0,0:00:00.00,0:01:15.00,TikTok,{texto}\n", encoding="utf-8")
    rel = verificar.verificar(str(episodio))
    assert rel["ok"] is False
    assert any("ASS" in m and "invalido" in m for m in rel["motivos"])


def test_credito_sem_informacao_nao_aprova(tmp_path):
    (tmp_path / "post.md").write_text("post sem credito", encoding="utf-8")
    c = verificar._checar_credito(str(tmp_path), {"trilha": "fixture.mp3"}, True)
    assert c.ok is False
    assert c.estado == "NOT_MEASURED"


def test_null_credit_for_existing_track_never_waives_evidence(tmp_path):
    (tmp_path / "post.md").write_text("post", encoding="utf-8")
    c = verificar._checar_credito(str(tmp_path), {"trilha": "fixture.mp3", "credito": None}, True)
    assert c.ok is False
    assert c.estado == "NOT_MEASURED"
    assert c.obrigatoria is True


def test_brilho_informativo_nao_medido_nao_bloqueia(monkeypatch):
    def falhar(*_):
        raise OSError("fixture indisponivel")
    monkeypatch.setattr(verificar, "_quadro", falhar)
    c = verificar._checar_brilho_frame0("fixture.mp4")
    assert c.ok is True
    assert c.estado == "NOT_MEASURED"
    assert c.obrigatoria is False


def test_primeira_fala_falha_de_medicao_reprova(episodio, monkeypatch):
    def falhar(*_):
        raise OSError("fixture indisponivel")
    monkeypatch.setattr(verificar, "_inicio_da_fala", falhar)
    rel = verificar.verificar(str(episodio))
    assert rel["ok"] is False
    assert any("primeira_fala: nao medido" in m and "OSError" in m for m in rel["motivos"])


@pytest.mark.parametrize("arquivo", ["legendas.srt", "legendas.ass"])
def test_app_legendas_sem_eventos_nao_medido(episodio, arquivo):
    (episodio / arquivo).write_text("", encoding="utf-8")
    rel = verificar.verificar(str(episodio))
    assert rel["ok"] is False
    nomes = ("legendas_queimadas", "fim_legenda") if arquivo.endswith("srt") else ("legendas_ass",)
    for nome in nomes:
        c = next(c for c in rel["checagens"] if c["nome"] == nome)
        assert c["ok"] is False and c["estado"] == "NOT_MEASURED"


@pytest.mark.parametrize("texto", [r"{\kf10}word\N{\kf20}word", r"word\nword\hword"])
def test_ass_escapes_do_produtor_validos_aprovam(episodio, texto):
    (episodio / "legendas.ass").write_text(
        f"Dialogue: 0,0:00:00.00,0:01:15.00,TikTok,{texto}\n", encoding="utf-8")
    assert verificar.verificar(str(episodio))["ok"] is True


def test_ass_evento_zero_reprova_no_app(episodio):
    (episodio / "legendas.ass").write_text(
        "Dialogue: 0,0:00:00.00,0:00:00.00,TikTok,word\n", encoding="utf-8")
    rel = verificar.verificar(str(episodio))
    assert rel["ok"] is False
    assert any("ASS invalido: duracao" in m for m in rel["motivos"])


def _detector_por_tempo(monkeypatch, tem_legenda):
    """Simula o detector: guarda o t pedido e decide pela funcao `tem_legenda`."""
    tempos = []

    def quadro(_mp4, t):
        tempos.append(t)
        return Image.new("RGB", (10, 10))

    monkeypatch.setattr(verificar, "_quadro", quadro)
    monkeypatch.setattr(verificar, "_checar_legenda_visivel", lambda _q: tem_legenda(tempos[-1]))
    return tempos


@pytest.mark.parametrize("n", [1, 8, 15, 16])
def test_amostra_de_legendas_cobre_primeiro_e_ultimo(monkeypatch, n):
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(n)]
    tempos = _detector_por_tempo(monkeypatch, lambda _t: True)
    c = verificar._checar_legendas("fixture.mp4", eventos)
    assert c.ok is True, c.valor
    assert len(tempos) == min(n, 8)
    assert tempos[0] == pytest.approx((eventos[0][0] + eventos[0][1]) / 2)
    assert tempos[-1] == pytest.approx((eventos[-1][0] + eventos[-1][1]) / 2)


def test_legenda_so_no_trecho_final_aprova_e_e_amostrada(monkeypatch):
    # 15 eventos de 1 s: o legado amostrava so os 8 primeiros e nao via o fim.
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(15)]
    tempos = _detector_por_tempo(monkeypatch, lambda t: t >= 6.5)
    c = verificar._checar_legendas("fixture.mp4", eventos)
    assert (eventos[-1][0] + eventos[-1][1]) / 2 in tempos
    assert c.ok is True, c.valor
    assert c.valor == "5/8 quadros com legenda"


def test_sem_legenda_no_trecho_final_reprova(monkeypatch):
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(15)]
    _detector_por_tempo(monkeypatch, lambda t: t <= 3.5)
    c = verificar._checar_legendas("fixture.mp4", eventos)
    # So os 4 primeiros eventos tem legenda: 2/8 na amostra espalhada.
    assert c.ok is False, c.valor
    assert c.valor == "2/8 quadros com legenda"


@pytest.mark.parametrize("vistos_ok", [4, 5])
def test_maioria_estrita_4_de_8_reprova_5_de_8_aprova(monkeypatch, vistos_ok):
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(8)]
    tempos = []
    monkeypatch.setattr(verificar, "_quadro",
                        lambda _mp4, t: tempos.append(t) or Image.new("RGB", (10, 10)))
    limiar = (eventos[vistos_ok - 1][0] + eventos[vistos_ok - 1][1]) / 2
    monkeypatch.setattr(verificar, "_checar_legenda_visivel", lambda _q: tempos[-1] <= limiar)
    c = verificar._checar_legendas("fixture.mp4", eventos)
    assert c.ok is (vistos_ok * 2 > len(eventos)), c.valor
    assert c.valor == f"{vistos_ok}/8 quadros com legenda"


def test_evento_zero_fora_da_amostra_tambem_reprova():
    eventos = [(float(i), float(i + 1), "word") for i in range(20)]
    eventos[1] = (1.0, 1.0, "word")
    c = verificar._checar_legendas("fixture.mp4", eventos)
    assert c.ok is False and c.estado == "FAIL"


def test_ultimo_evento_que_avanca_no_fecho_amostra_na_fala(monkeypatch):
    # O cue final pode ganhar a duracao minima do SRT e passar do video falado
    # (cartela final sem legenda depois). O meio cru cairia no fecho.
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(8)]
    eventos[-1] = (7.0, 8.0, "word")
    tempos = _detector_por_tempo(monkeypatch, lambda t: t < 7.5)
    c = verificar._checar_legendas("fixture.mp4", eventos, fim_fala=7.5)
    assert tempos[-1] == pytest.approx(7.25)
    assert c.ok is True, c.valor
    assert c.valor == "8/8 quadros com legenda"


def test_evento_so_no_fecho_e_ignorado_e_ultimo_da_fala_amostrado(monkeypatch):
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(15)]
    eventos.append((15.2, 15.6, "word"))  # inteiro depois de fim_fala=15.0
    tempos = _detector_por_tempo(monkeypatch, lambda _t: True)
    c = verificar._checar_legendas("fixture.mp4", eventos, fim_fala=15.0)
    assert len(tempos) == 8
    assert tempos[-1] == pytest.approx((eventos[14][0] + eventos[14][1]) / 2)
    assert c.ok is True, c.valor


def test_fecho_com_legenda_nao_aprova_fala_sem_legenda(monkeypatch):
    # A fala (0..7 s) esta sem legenda; so o pedaco do ultimo cue dentro do
    # fecho teria legenda. O portao nao pode usar o fecho para aprovar a fala.
    eventos = [(float(i), float(i) + 1.0, "word") for i in range(7)]
    eventos.append((7.0, 8.0, "word"))
    _detector_por_tempo(monkeypatch, lambda t: t >= 7.0)
    c = verificar._checar_legendas("fixture.mp4", eventos, fim_fala=7.5)
    assert c.ok is False, c.valor
    assert c.valor == "1/8 quadros com legenda"


def test_sem_evento_na_fala_nao_mede(monkeypatch):
    _detector_por_tempo(monkeypatch, lambda _t: True)
    c = verificar._checar_legendas(
        "fixture.mp4", [(8.0, 8.4, "word")], fim_fala=8.0)
    assert c.ok is False
    assert c.estado == "NOT_MEASURED"
    assert "fecho" in c.valor


def test_medir_passa_o_fim_da_fala_para_a_amostra_de_legendas(episodio, monkeypatch):
    manifesto = json.loads((episodio / "manifesto.json").read_text(encoding="utf-8"))
    manifesto["cartela_final_s"] = 0.4
    (episodio / "manifesto.json").write_text(json.dumps(manifesto), encoding="utf-8")
    vistos = []
    real = verificar._checar_legendas

    def registrar(mp4, eventos, **kwargs):
        vistos.append(kwargs)
        return real(mp4, eventos, **kwargs)

    monkeypatch.setattr(verificar, "_checar_legendas", registrar)
    verificar._medir(str(episodio), gerar_prova=False)
    assert vistos
    assert vistos[0]["fim_fala"] == pytest.approx(63.0 - 0.4)


def test_arquivos_e_imagens_vazios_nao_aprovam(tmp_path):
    (tmp_path / "roteiro.json").write_text(json.dumps({"cenas": []}), encoding="utf-8")
    (tmp_path / "manifesto.json").write_text(json.dumps({"perfil": "pt_40s"}), encoding="utf-8")
    rel = verificar.verificar(str(tmp_path))
    for nome in ("arquivos", "imagens"):
        c = next(c for c in rel["checagens"] if c["nome"] == nome)
        assert c["ok"] is False and c["estado"] == "NOT_MEASURED"


def test_json_antigo_reconstroi_checagem_sem_campos_novos():
    c = Checagem(**{"nome": "fixture", "ok": True, "valor": "1", "esperado": "1"})
    assert c.ok is True and c.estado == "PASS" and c.obrigatoria is True


def test_titulo_ass_ruim_reprova_sem_abrir_mp4(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:01.00,0:00:02.00,Gancho,HOOK\n", encoding="utf-8")
    check = verificar._checar_titulo_fora_do_frame0(
        str(tmp_path), str(tmp_path / "nao-existe.mp4"), 30.0, 40.0,
        {"gancho_tela": {"texto": "HOOK"}})
    assert check.estado == "FAIL"
    assert check.ok is False
    assert "1.00s" in check.valor
    assert "OCR" not in check.valor
    assert "inspecao da fonte ASS" in check.esperado


def test_titulo_da_fonte_nao_afirma_ausencia_no_mp4(tmp_path):
    (tmp_path / "legendas.ass").write_text("", encoding="utf-8")
    check = verificar._checar_titulo_fora_do_frame0(
        str(tmp_path), str(tmp_path / "nao-existe.mp4"), 30.0, 40.0,
        {"titulo": "THE LAUGH IS INSIDE", "gancho_tela": None})
    assert check.estado == "PASS"
    assert "THE LAUGH IS INSIDE" in check.valor
    assert "nao lido no MP4" in check.valor
    assert "texto esperado na fonte (roteiro)" in check.valor
    assert "ausente" not in check.valor.casefold()
    assert "OCR" not in check.valor


def test_ass_malformado_reprova(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 0,0:00:00.00,0:00:00.00,TikTok,word\n", encoding="utf-8")
    check = verificar._checar_ass(str(tmp_path))
    assert check.ok is False
    assert check.estado == "FAIL"
    assert "duracao" in check.valor


def test_srt_sem_eventos_reprova_legenda(tmp_path):
    check = verificar._checar_legendas(str(tmp_path / "ausente.mp4"), [])
    assert check.ok is False
    assert check.estado == "NOT_MEASURED"
    assert check.obrigatoria is True


def test_en_sem_id_recusa_em_vez_de_pular_juizes(episodio):
    arquivo = episodio / "roteiro.json"
    roteiro = json.loads(arquivo.read_text())
    roteiro.pop("id")
    arquivo.write_text(json.dumps(roteiro))
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "modo_episodio")
    assert check["ok"] is False and "sem id" in check["valor"]
    assert rel["ok"] is False


def test_verificador_nao_reprova_duracao_fora_da_meta(episodio, monkeypatch):
    original = verificar._ffprobe
    def probe(pasta):
        info = original(pasta)
        info["format"]["duration"] = "104.467"
        return info
    monkeypatch.setattr(verificar, "_ffprobe", probe)
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "duracao")
    assert check["ok"] is True
    assert "104.5s" in check["valor"]
    assert "orientativa" in check["esperado"]
    assert not any(m.startswith("duracao:") for m in rel["motivos"])


def test_analise_de_audio_nao_processa_video(monkeypatch):
    chamadas = []
    def rodar(argv, **kwargs):
        chamadas.append(argv)
        return type("Saida", (), {"stderr": "I: -14.1 LUFS"})()
    monkeypatch.setattr(verificar.subprocess, "run", rodar)
    assert verificar._lufs("short.mp4") == -14.1
    assert verificar._pausas_mudas("short.mp4", 104.467) == 0
    assert all("-vn" in argv for argv in chamadas)


def test_capa_frase_inteira_reprova_palavra_funcional_e_aprova_inteira(episodio):
    # Checagem direta com politica_capa=1 reprova palavra funcional do gate e so pontuacao.
    ruim = verificar._checar_capa_frase_inteira({
        "modo": "modelado",
        "gancho_tela": {"texto": "DID YOU KNOW THAT IN THE", "politica_capa": 1},
    })
    assert ruim.nome == "capa_frase_inteira"
    assert ruim.obrigatoria is True
    assert ruim.ok is False and ruim.estado == "FAIL"
    assert "'the'" in ruim.valor

    ruim_of = verificar._checar_capa_frase_inteira({
        "avulso": True,
        "gancho_tela": {"texto": "", "politica_capa": 1},
        "titulo": "The Curse of",
    })
    assert ruim_of.ok is False and "'of'" in ruim_of.valor

    ruim_pont = verificar._checar_capa_frase_inteira({
        "modo": "modelado",
        "gancho_tela": {"texto": "...", "politica_capa": 1},
    })
    assert ruim_pont.ok is False and ruim_pont.estado == "FAIL"
    assert "sem palavras" in ruim_pont.valor

    # Frases inteiras e terminacoes validas (particulas/auxiliares/pronomes) aprovam no gate.
    for valida in (
        "REJECTED BY HEAVEN AND HELL",
        "NEVER LET IT IN",
        "KEEP THE LIGHTS ON",
        "DID YOU HEAR THAT",
        "IT KNOWS WHERE YOU ARE",
        "RUN WHILE YOU CAN",
        "THE EVIL WITHIN",
        "NOT DEAD YET",
    ):
        bom = verificar._checar_capa_frase_inteira({
            "modo": "modelado",
            "gancho_tela": {"texto": valida, "politica_capa": 1},
        })
        assert bom.ok is True and bom.estado == "PASS", valida
        assert bom.obrigatoria is True

    # Roteiro anterior a politica (sem politica_capa) vira aviso e nunca reprova.
    antigo = verificar._checar_capa_frase_inteira({
        "modo": "modelado",
        "gancho_tela": {"texto": "DID YOU KNOW THAT IN THE"},
    })
    assert antigo.ok is True
    assert antigo.obrigatoria is False
    assert antigo.estado == "NOT_MEASURED"
    assert "politica_capa" in antigo.valor and "'the'" in antigo.valor

    # Integrado no verificar(): roteiro antigo sem marcador nao reprova (evita travar PREPARADO).
    arquivo = episodio / "roteiro.json"
    roteiro = json.loads(arquivo.read_text(encoding="utf-8"))
    roteiro.pop("id")
    roteiro["avulso"] = True
    roteiro["gancho_tela"] = {"texto": "DID YOU KNOW THAT IN THE"}
    arquivo.write_text(json.dumps(roteiro), encoding="utf-8")
    rel_antigo = verificar.verificar(str(episodio))
    check_antigo = next(c for c in rel_antigo["checagens"] if c["nome"] == "capa_frase_inteira")
    assert check_antigo["ok"] is True and check_antigo["obrigatoria"] is False
    assert check_antigo["estado"] == "NOT_MEASURED"

    # Integrado no verificar(): roteiro novo (politica_capa=1) com gancho cortado reprova.
    roteiro["gancho_tela"] = {"texto": "DID YOU KNOW THAT IN THE", "politica_capa": 1}
    arquivo.write_text(json.dumps(roteiro), encoding="utf-8")
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "capa_frase_inteira")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert check["obrigatoria"] is True
    assert rel["ok"] is False

    # Com frase inteira na capa sob a politica nova, capa_frase_inteira aprova.
    roteiro["gancho_tela"] = {"texto": "NEVER LET IT IN", "politica_capa": 1}
    arquivo.write_text(json.dumps(roteiro), encoding="utf-8")
    rel_ok = verificar.verificar(str(episodio))
    check_ok = next(c for c in rel_ok["checagens"] if c["nome"] == "capa_frase_inteira")
    assert check_ok["ok"] is True and check_ok["estado"] == "PASS"


def test_modelado_entra_na_politica_do_verificador():
    from dramamuse.artifacts import verifier_policy
    policy = verifier_policy()
    assert "modelado.py" in policy["source"]
    assert policy["source"]["modelado.py"]


def _ajustar_fim_legenda(episodio, fim_s: float, *, com_recibo_whisper: bool = False,
                         origem: str = "whisper_word_alignment",
                         origens_por_cena: dict[int, str] | None = None,
                         fracoes_por_cena: dict[int, float | None] | None = None) -> None:
    from dramamuse import alinhamento

    m = int(fim_s // 60)
    s = int(fim_s % 60)
    ms = int(round((fim_s - int(fim_s)) * 1000))
    (episodio / "legendas.srt").write_text(
        f"1\n00:00:00,000 --> 00:{m:02d}:{s:02d},{ms:03d}\nword\n",
        encoding="utf-8",
    )
    subs.escrever_ass(
        [{"inicio": 0.0, "fim": fim_s,
          "palavras": [{"word": "word", "start_ms": 0, "end_ms": int(round(fim_s * 1000))}]}],
        str(episodio / "legendas.ass"),
    )
    recibo = episodio / "alinhamento.json"
    if recibo.exists():
        recibo.unlink()
    if com_recibo_whisper:
        roteiro = json.loads((episodio / "roteiro.json").read_text(encoding="utf-8"))
        cenas = []
        for idx in range(1, len(roteiro["cenas"]) + 1):
            wav = episodio / f"fala-{idx:02d}.wav"
            wav.write_bytes(f"wav-{idx}".encode("utf-8"))
            cenas.append({
                "cena": idx,
                "arquivo_audio": wav.name,
                "origem_tempos": (origens_por_cena or {}).get(idx, origem),
                "fracao_casamento": (fracoes_por_cena or {}).get(idx, 0.95),
            })
        alinhamento.gravar_alinhamento(episodio, cenas)


def test_fim_legenda_cauda_whisper_passa(episodio):
    _ajustar_fim_legenda(episodio, 62.4, com_recibo_whisper=True)
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "fim_legenda")
    assert check["ok"] is True and check["estado"] == "PASS"
    assert rel["ok"] is True


def test_fim_legenda_alem_do_video_reprova_mesmo_com_whisper(episodio):
    _ajustar_fim_legenda(episodio, 63.6, com_recibo_whisper=True)
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "fim_legenda")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert rel["ok"] is False


def test_fim_legenda_cauda_sem_recibo_whisper_valido_reprova(episodio):
    # Sem alinhamento.json: limite permanece 0,5 s.
    _ajustar_fim_legenda(episodio, 62.4, com_recibo_whisper=False)
    rel_sem = verificar.verificar(str(episodio))
    check_sem = next(c for c in rel_sem["checagens"] if c["nome"] == "fim_legenda")
    assert check_sem["ok"] is False and check_sem["estado"] == "FAIL"

    # Recibo com origem estimada (nao Whisper): limite permanece 0,5 s.
    _ajustar_fim_legenda(episodio, 62.4, com_recibo_whisper=True,
                         origem="estimated_acoustic_distribution")
    rel_est = verificar.verificar(str(episodio))
    check_est = next(c for c in rel_est["checagens"] if c["nome"] == "fim_legenda")
    assert check_est["ok"] is False and check_est["estado"] == "FAIL"

    # Recibo Whisper adulterado (audio alterado depois de gravar): limite permanece 0,5 s.
    _ajustar_fim_legenda(episodio, 62.4, com_recibo_whisper=True)
    (episodio / "fala-01.wav").write_bytes(b"wav-adulterado")
    rel_tamper = verificar.verificar(str(episodio))
    check_tamper = next(c for c in rel_tamper["checagens"] if c["nome"] == "fim_legenda")
    assert check_tamper["ok"] is False and check_tamper["estado"] == "FAIL"

    # Mesmo com recibo Whisper valido, cauda acima de 1,0 s reprova.
    _ajustar_fim_legenda(episodio, 61.9, com_recibo_whisper=True)
    rel_longa = verificar.verificar(str(episodio))
    check_longa = next(c for c in rel_longa["checagens"] if c["nome"] == "fim_legenda")
    assert check_longa["ok"] is False and check_longa["estado"] == "FAIL"


def test_fim_legenda_cena_do_meio_estimada_e_ultima_whisper_passa(episodio):
    _ajustar_fim_legenda(
        episodio,
        62.4,
        com_recibo_whisper=True,
        origens_por_cena={3: "estimated_acoustic_distribution"},
        fracoes_por_cena={3: None},
    )
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "fim_legenda")
    assert check["ok"] is True and check["estado"] == "PASS"
    assert rel["ok"] is True


def test_fim_legenda_ultima_cena_estimada_reprova(episodio):
    _ajustar_fim_legenda(
        episodio,
        62.4,
        com_recibo_whisper=True,
        origens_por_cena={7: "estimated_acoustic_distribution"},
        fracoes_por_cena={7: None},
    )
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "fim_legenda")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert rel["ok"] is False


def test_fim_legenda_ultima_cena_whisper_com_fracao_null_reprova(episodio):
    _ajustar_fim_legenda(
        episodio,
        62.4,
        com_recibo_whisper=True,
        fracoes_por_cena={7: None},
    )
    rel = verificar.verificar(str(episodio))
    check = next(c for c in rel["checagens"] if c["nome"] == "fim_legenda")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert rel["ok"] is False


def _quadro_atlas(fundo=(255, 159, 67), *, faixa_clara=False, texto=False):
    imagem = Image.new("RGB", (1080, 1920), fundo)
    desenho = ImageDraw.Draw(imagem)
    if faixa_clara:
        # Bela faixa creme uniforme na altura da legenda, sem contorno escuro.
        desenho.rectangle((0, 1380, 1080, 1540), fill=(255, 248, 232))
    if texto:
        # "Palavra" creme com contorno escuro #14060a em 76% da altura.
        for x in (320, 400, 480, 560, 640):
            desenho.rectangle((x - 11, 1399 - 11, x + 28 + 11, 1519 + 11),
                              fill=(20, 6, 10))
            desenho.rectangle((x, 1399, x + 28, 1519), fill=(255, 248, 232))
    return imagem


def test_atlas_sem_texto_ceu_laranja_nao_aprova():
    ceu = _quadro_atlas((255, 159, 67))
    sol = _quadro_atlas((255, 208, 138))
    assert verificar._checar_legenda_visivel_t4(ceu) is False
    assert verificar._checar_legenda_visivel_t4(sol) is False


def test_atlas_faixa_clara_uniforme_nao_aprova():
    assert verificar._checar_legenda_visivel_t4(_quadro_atlas(faixa_clara=True)) is False
    assert verificar._checar_legenda_visivel_t4(
        Image.new("RGB", (1080, 1920), (255, 248, 232))) is False


def test_atlas_texto_creme_com_contorno_escuro_aprova():
    assert verificar._checar_legenda_visivel_t4(_quadro_atlas(texto=True)) is True


def test_atlas_hastes_largas_com_borda_aprovam():
    for largura in (18, 22, 28, 40):
        imagem = Image.new("RGB", (1080, 1920), (180, 210, 240))
        desenho = ImageDraw.Draw(imagem)
        x0, y0 = 500, 1400
        desenho.rectangle((x0 - 6, y0 - 6, x0 + largura + 5, y0 + 120 + 6),
                          fill=(20, 6, 10))
        desenho.rectangle((x0, y0, x0 + largura - 1, y0 + 120), fill=(255, 248, 232))
        assert verificar._checar_legenda_visivel_t4(imagem) is True, largura


def test_atlas_borda_so_de_um_lado_reprova():
    imagem = Image.new("RGB", (1080, 1920), (180, 210, 240))
    desenho = ImageDraw.Draw(imagem)
    x0, y0 = 500, 1400
    desenho.rectangle((x0 - 6, y0 - 6, x0, y0 + 120 + 6), fill=(20, 6, 10))
    desenho.rectangle((x0, y0, x0 + 34, y0 + 120), fill=(255, 248, 232))
    assert verificar._checar_legenda_visivel_t4(imagem) is False


def test_checar_legendas_t4_reprova_ceu_e_aprova_texto(monkeypatch):
    eventos = [(0.0, 1.0, "word")]
    monkeypatch.setattr(verificar, "_quadro", lambda *_: _quadro_atlas())
    assert verificar._checar_legendas("fixture.mp4", eventos, t4=True).ok is False
    monkeypatch.setattr(verificar, "_quadro", lambda *_: _quadro_atlas(texto=True))
    assert verificar._checar_legendas("fixture.mp4", eventos, t4=True).ok is True


def test_medir_passa_t4_para_legendas_no_atlas(episodio, monkeypatch):
    manifesto = json.loads((episodio / "manifesto.json").read_text(encoding="utf-8"))
    manifesto["renderer"] = "remotion_t4"
    (episodio / "manifesto.json").write_text(json.dumps(manifesto), encoding="utf-8")
    vistos = []

    def registrar(mp4, eventos, **kwargs):
        vistos.append(kwargs)
        return Checagem("legendas_queimadas", True, "fixture", "fixture")

    monkeypatch.setattr(verificar, "_checar_legendas", registrar)
    verificar._medir(str(episodio), gerar_prova=False)
    assert vistos and vistos[0]["t4"] is True
    assert vistos[0]["t2"] is False
