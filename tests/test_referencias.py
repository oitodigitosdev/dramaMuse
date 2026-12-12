"""Coleta de virais (treg + storyboard Gemini) offline, com fixtures reais."""
import fcntl
import json
import os
import sys
from pathlib import Path

import pytest

from dramamuse import referencias

FIXTURES = Path(__file__).parent / "fixtures" / "referencias"


def _fixture(nome: str) -> str:
    return (FIXTURES / nome).read_text(encoding="utf-8")


def _busca_json() -> str:
    return _fixture("treg_tiktok_busca.json")


def _busca_uma() -> str:
    dados = json.loads(_busca_json())
    dados["output"]["videos"] = dados["output"]["videos"][:1]
    return json.dumps(dados)


def _tomada(inicio, fim, **extra) -> dict:
    tomada = {"inicio_s": inicio, "fim_s": fim, "tipo": "ilustracao",
              "assunto": "floresta a noite", "enquadramento": "wide",
              "texto_tela": "", "prompt_imagem": "floresta em xilogravura"}
    tomada.update(extra)
    return tomada


STORYBOARD_CURTO = [
    {"start_s": 0.0, "end_s": 10.0, "type": "illustration", "subject": "forest",
     "framing": "wide", "on_screen_text": "DON'T GO"},
    {"start_s": 10.0, "end_s": 20.0, "type": "illustration", "subject": "door",
     "framing": "medium", "on_screen_text": ""},
    {"start_s": 20.0, "end_s": 30.0, "type": "text_card", "subject": "warning",
     "framing": "close", "on_screen_text": "RUN"},
]


def _executor_falso(chamadas, *, busca=None, transcricao=None, storyboard=None,
                    duracao=60.0, stderr_busca="treg: charged $0.001 · x",
                    stderr_captions="treg: charged $0.0011 · y",
                    bytes_video=b"mp4-fixture"):
    def treg(comando, dados):
        chamadas.append((comando, dados))
        if comando == referencias.COMANDO_BUSCA:
            return 0, _busca_json() if busca is None else busca, stderr_busca
        resposta = _fixture("treg_tiktok_transcricao.json") if transcricao is None else transcricao
        return 0, resposta, stderr_captions

    def baixar(_url, destino):
        Path(destino).write_bytes(bytes_video)

    return referencias.Executor(
        treg=treg,
        baixar=baixar,
        storyboard=lambda _caminho, _duracao, _frases: (
            STORYBOARD_CURTO if storyboard is None else storyboard),
        duracao=lambda _caminho: duracao,
    )


# --- parse da busca e filtros -------------------------------------------------

def test_parse_busca_extrai_campos_da_fixture():
    candidatos = referencias.parse_busca(_busca_json())
    assert [c["id"] for c in candidatos] == [
        "7708465641283456269", "7702646512320318734", "7705604752825928991"]
    primeiro = candidatos[0]
    assert primeiro["autor"] == "darkatlastales"
    assert primeiro["url"] == ("https://www.tiktok.com/@darkatlastales/"
                               "video/7708465641283456269")
    assert primeiro["views"] == 1169414
    assert primeiro["duracao_s"] == pytest.approx(72.513)
    assert primeiro["publicado_em"] == "2026-11-15"
    assert primeiro["video_url"].startswith("https://")
    assert "manananggal" in primeiro["descricao"]


def test_filtros_descartam_por_duracao_views_e_pasta_completa(tmp_path):
    base = tmp_path / "referencias"
    assert referencias.motivo_descarte(
        {"id": "111", "duracao_s": 29.9, "views": 500_000}, str(base)) == "duracao"
    assert referencias.motivo_descarte(
        {"id": "222", "duracao_s": 240.1, "views": 500_000}, str(base)) == "duracao"
    assert referencias.motivo_descarte(
        {"id": "333", "duracao_s": 100.0, "views": 99_999}, str(base)) == "views"
    completa = base / "444"
    completa.mkdir(parents=True)
    (completa / "meta.json").write_text("{}", encoding="utf-8")
    (completa / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (completa / "frases.json").write_text("[]", encoding="utf-8")
    (completa / "storyboard.json").write_text("{}", encoding="utf-8")
    assert referencias.motivo_descarte(
        {"id": "444", "duracao_s": 100.0, "views": 500_000}, str(base)) == "ja_coletado"
    assert referencias.motivo_descarte(
        {"id": "555", "duracao_s": 45.0, "views": 100_000}, str(base)) is None
    assert referencias.motivo_descarte(
        {"id": "666", "duracao_s": 145.0, "views": 100_000}, str(base)) is None
    assert referencias.motivo_descarte(
        {"id": "777", "duracao_s": 177.0, "views": 100_000}, str(base)) == "duracao"
    assert referencias.motivo_descarte(
        {"id": "888", "duracao_s": 35.0, "views": 100_000}, str(base)) is None
    assert referencias.motivo_descarte(
        {"id": "999", "duracao_s": 25.0, "views": 100_000}, str(base)) == "duracao"


def test_custo_do_stderr_soma_todas_as_linhas_cobradas():
    stderr = ("treg: charged $0.001 · busca\n"
              "treg: charged $0.0011 · captions\n"
              "treg: cached\n")
    assert referencias.custo_do_stderr(stderr) == pytest.approx(0.0021)
    assert referencias.custo_do_stderr("") == 0.0


# --- transcricao --------------------------------------------------------------

def test_parse_transcricao_e_vtt_com_tempos_certos():
    assert referencias.parse_transcricao('{"output": {"found": false}}') == ""
    assert referencias.parse_transcricao(
        '{"output": {"found": true, "data": {"transcript": "  "}}}') == ""
    transcricao = referencias.parse_transcricao(_fixture("treg_tiktok_transcricao.json"))
    assert transcricao.startswith("WEBVTT")
    frases = referencias.parse_vtt(transcricao)
    assert len(frases) == 31
    assert frases[0] == {
        "inicio_s": pytest.approx(0.72),
        "fim_s": pytest.approx(5.36),
        "texto": "In Ecuador, if your mother calls you from deep inside the forest",
    }
    assert frases[-1]["inicio_s"] == pytest.approx(97.921)
    assert frases[-1]["fim_s"] == pytest.approx(99.361)
    inicios = [frase["inicio_s"] for frase in frases]
    assert inicios == sorted(inicios)


def test_parse_vtt_ignora_cabecalho_note_e_cue_invalido():
    frases = referencias.parse_vtt(
        "WEBVTT\n\nNOTE anotacao\n\nid-1\n"
        "00:00:01.000 --> 00:00:02.500 align:start\nHello <b>world</b>\n\n"
        "00:00:03.000 --> 00:00:02.000\nbackwards\n")
    assert frases == [{"inicio_s": 1.0, "fim_s": 2.5, "texto": "Hello world"}]


def test_parse_vtt_preserva_entidades_escapadas_e_normaliza_espacos():
    frases = referencias.parse_vtt(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "Keep &lt;tag&gt;\n<i></i>\nhere\n")
    assert frases == [{"inicio_s": 1.0, "fim_s": 3.0, "texto": "Keep <tag> here"}]


def test_texto_em_ingles_exige_letras_ascii():
    assert referencias.texto_em_ingles("A scary story about the forest")
    assert not referencias.texto_em_ingles("")
    assert not referencias.texto_em_ingles("怖い話、森の中の女")
    assert not referencias.texto_em_ingles("não há mãe, irmã, avó, órfã, a lenda é má")
    assert not referencias.texto_em_ingles(
        "En un pueblo de Mexico la gente escucha un silbido en la noche y nunca regresa a su casa")
    assert not referencias.texto_em_ingles(
        "Em uma floresta no interior do Brasil uma mulher chama pelo seu nome no meio da noite")


@pytest.mark.parametrize("texto", [
    "In Barrio de la Cruz, people pray to La Santa Muerte. They built an altar to "
    "La Santa Muerte near Calle de la Noche. Never break a promise to La Santa Muerte "
    "or La Santa Muerte will collect.",
    "Top five scary Latin folklore legends. Number one: La Llorona. La Llorona cries "
    "near rivers at night. Number two: El Silbon. El Silbon whistles on dark roads. "
    "Number three: La Lechuza. La Lechuza watches from rooftops. Number four: El Cucuy. "
    "El Cucuy hides under beds. Number five: La Santa Muerte. La Santa Muerte stands at "
    "Barrio de la Cruz. Never mock La Llorona, El Silbon, La Lechuza, El Cucuy, or "
    "La Santa Muerte.",
    "Tonight I saw El Silbon. He stood outside. Don't look. Don't breathe. Run away now.",
    "Um, so last night I saw El Silbon, um, right outside my window, um, whistling.",
])
def test_texto_em_ingles_aceita_ingles_com_nomes_latinos_e_interjeicoes(texto):
    assert referencias.texto_em_ingles(texto)


def test_coleta_language_en_dispensa_heuristica_de_palavras_mas_mantem_ascii(tmp_path):
    vtt_nomes = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:05.000\n"
        "La Llorona. El Silbon. La Santa Muerte. Calle de la Noche.\n"
    )
    resp_en = json.dumps({
        "output": {
            "found": True,
            "data": {"language": "en", "transcript": vtt_nomes},
        }
    })
    resumo_en = referencias.coletar(
        raiz=str(tmp_path / "en"), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma(), transcricao=resp_en))
    assert resumo_en["novas"] == 1

    vtt_jp = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:05.000\n"
        "<c.colorFFFFFF>怖い話、森の中の女</c>\n"
    )
    resp_en_jp = json.dumps({
        "output": {
            "found": True,
            "data": {"language": "en", "transcript": vtt_jp},
        }
    })
    resumo_en_jp = referencias.coletar(
        raiz=str(tmp_path / "en_jp"), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma(), transcricao=resp_en_jp))
    assert resumo_en_jp["novas"] == 0
    assert resumo_en_jp["descartados"]["idioma"] == 1


def test_coleta_sem_language_aceita_ingles_com_nomes_latinos(tmp_path):
    vtt = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:05.000\n"
        "Tonight I saw El Silbon. He stood outside. Don't look. Don't breathe. Run away now.\n"
    )
    resp = json.dumps({"output": {"found": True, "data": {"transcript": vtt}}})
    resumo = referencias.coletar(
        raiz=str(tmp_path / "sem_lang"), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma(), transcricao=resp))
    assert resumo["novas"] == 1


def test_coleta_rejeita_vtt_japones_com_tags_e_idioma_nao_ingles(tmp_path):
    vtt_japones = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:05.000 align:start position:0% line:85% size:100%\n"
        "<c.colorFFFFFF>怖い話</c>\n"
        "00:00:05.000 --> 00:00:10.000 align:start position:0% line:85% size:100%\n"
        "<c.colorFFFFFF>森の中の女</c>\n"
    )
    resp_jp = json.dumps({"output": {"found": True, "data": {"transcript": vtt_japones}}})
    resumo_jp = referencias.coletar(
        raiz=str(tmp_path / "jp"), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma(), transcricao=resp_jp))
    assert resumo_jp["novas"] == 0
    assert resumo_jp["descartados"]["idioma"] == 1

    resp_es = json.dumps({
        "output": {
            "found": True,
            "data": {
                "language": "es",
                "transcript": "WEBVTT\n\n00:00:00.000 --> 00:00:05.000\nThe forest story\n",
            },
        }
    })
    resumo_es = referencias.coletar(
        raiz=str(tmp_path / "es"), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma(), transcricao=resp_es))
    assert resumo_es["novas"] == 0
    assert resumo_es["descartados"]["idioma"] == 1


# --- storyboard ---------------------------------------------------------------

def test_storyboard_normaliza_lista_em_ingles_da_fixture():
    bruto = json.loads(_fixture("gemini_storyboard.json"))
    storyboard = referencias.normalizar_storyboard(bruto, 103.68)
    assert storyboard is not None
    assert len(storyboard["tomadas"]) == 27
    primeira = storyboard["tomadas"][0]
    assert primeira["inicio_s"] == pytest.approx(0.0)
    assert primeira["fim_s"] == pytest.approx(5.7)
    assert primeira["tipo"] == "ilustracao"
    assert primeira["enquadramento"] == "wide"
    assert primeira["assunto"].startswith("Mangrove forest")
    assert primeira["texto_tela"].startswith("IN ECUADOR")
    assert primeira["prompt_imagem"]
    assert storyboard["tomadas"][-1]["tipo"] == "cartela_fim"
    assert storyboard["narrador_em_camera"] is False


def test_storyboard_normaliza_objeto_em_portugues():
    bruto = {"tomadas": [_tomada(0, 4), _tomada(4, 8), _tomada(8, 12)],
             "estilo": "xilogravura preto e off-white",
             "narrador_em_camera": True}
    storyboard = referencias.normalizar_storyboard(bruto, 12.0)
    assert storyboard is not None
    assert storyboard["estilo"] == "xilogravura preto e off-white"
    assert storyboard["narrador_em_camera"] is True
    assert [tomada["texto_tela"] for tomada in storyboard["tomadas"]] == ["", "", ""]


def test_storyboard_aceita_narrador_em_camera_como_inteiro_um():
    bruto_um = {"tomadas": [_tomada(0, 4), _tomada(4, 8), _tomada(8, 12)],
                "narrador_em_camera": 1}
    bruto_zero = {"tomadas": [_tomada(0, 4), _tomada(4, 8), _tomada(8, 12)],
                  "narrador_em_camera": 0}
    assert referencias.normalizar_storyboard(bruto_um, 12.0)["narrador_em_camera"] is True
    assert referencias.normalizar_storyboard(bruto_zero, 12.0)["narrador_em_camera"] is False


def test_storyboard_aceita_o_limite_de_duracao_com_margem():
    storyboard = referencias.normalizar_storyboard(
        {"tomadas": [_tomada(0, 1), _tomada(1, 2), _tomada(2, 10.5)]}, 10.0)
    assert storyboard is not None
    assert len(storyboard["tomadas"]) == 3


@pytest.mark.parametrize("tempos", [
    [(0, 1), (1, 2)],
    [(0, 1), (2, 3), (3, 11)],
    [(0, 1), (1, 2), (1, 3)],
    [(0, 1), (1, 2), (2, 2)],
    [(0, 1), (1, 2), (-1, 3)],
])
def test_storyboard_descarta_tempos_invalidos(tempos):
    bruto = {"tomadas": [_tomada(inicio, fim) for inicio, fim in tempos]}
    assert referencias.normalizar_storyboard(bruto, 10.0) is None


# --- chamadas externas injetadas ---------------------------------------------

def test_chamar_treg_monta_o_comando_da_fixture(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_TREG", "/opt/treg")
    vistos = []

    def executar(argv):
        vistos.append(argv)
        return 0, "{}", "treg: charged $0.001 · x"

    codigo, saida, erro = referencias.chamar_treg("x.y", {"q": "a", "limit": 20},
                                                  executar=executar)
    assert (codigo, saida) == (0, "{}")
    assert referencias.custo_do_stderr(erro) == pytest.approx(0.001)
    assert vistos == [["/opt/treg", "call", "x.y", "--method", "POST",
                       "--data", '{"q":"a","limit":20}']]


class _RespostaGemini:
    status_code = 200

    def __init__(self, corpo):
        self._corpo = corpo

    def raise_for_status(self):
        return None

    def json(self):
        return self._corpo


def test_pedir_storyboard_envia_o_video_inline_e_le_o_json(monkeypatch, tmp_path):
    import base64

    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("DRAMAMUSE_STORYBOARD_MODEL", "modelo-teste")
    video = tmp_path / "video.mp4"
    video.write_bytes(b"mp4-fixture")
    esperado = {"tomadas": [_tomada(0, 1), _tomada(1, 2), _tomada(2, 3)],
                "estilo": "xilogravura", "narrador_em_camera": False}
    chamadas: list = []
    texto = "```json\n" + json.dumps(esperado) + "\n```"

    def postar(url, headers=None, json=None, timeout=None):
        chamadas.append({"url": url, "headers": headers, "corpo": json})
        return _RespostaGemini({"candidates": [{"content": {
            "parts": [{"text": texto}]}}]})

    recebido = referencias.pedir_storyboard(
        str(video), 12.5,
        [{"inicio_s": 0.0, "fim_s": 1.0, "texto": "hello"}], postar=postar)
    assert recebido == esperado
    chamada = chamadas[0]
    assert chamada["url"] == ("https://generativelanguage.googleapis.com/v1beta/"
                              "models/modelo-teste:generateContent")
    assert chamada["headers"]["x-goog-api-key"] == "fixture-offline"
    partes = chamada["corpo"]["contents"][0]["parts"]
    assert partes[0]["inline_data"] == {
        "mime_type": "video/mp4",
        "data": base64.b64encode(b"mp4-fixture").decode("ascii")}
    assert partes[0]["video_metadata"] == {"fps": 4}
    assert "12.50 seconds" in partes[1]["text"]
    assert "hello" in partes[1]["text"]
    assert chamada["corpo"]["generationConfig"] == {
        "responseMimeType": "application/json", "temperature": 0.2}


def test_storyboard_da_resposta_ignora_partes_thought():
    esperado = {"tomadas": [_tomada(0, 1), _tomada(1, 2), _tomada(2, 3)],
                "estilo": "xilogravura", "narrador_em_camera": False}
    corpo = {"candidates": [{"content": {"parts": [
        {"thought": True, "text": "Vou analisar cada corte antes de responder."},
        {"text": json.dumps(esperado)},
    ]}}]}
    assert referencias._storyboard_da_resposta(corpo) == esperado


def test_pedir_storyboard_registra_gasto_gemini(monkeypatch, tmp_path, capsys):
    from dramamuse import gasto_gemini

    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("DRAMAMUSE_STORYBOARD_MODEL", "modelo-storyboard-teste")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    video = tmp_path / "video.mp4"
    video.write_bytes(b"mp4-fixture")
    esperado = {"tomadas": [_tomada(0, 1), _tomada(1, 2), _tomada(2, 3)],
                "estilo": "xilogravura", "narrador_em_camera": False}
    postar = lambda *a, **k: _RespostaGemini({
        "candidates": [{"content": {"parts": [{"text": json.dumps(esperado)}]}}],
        "usageMetadata": {"promptTokenCount": 4200, "candidatesTokenCount": 310, "totalTokenCount": 4510},
    })
    frases = [{"inicio_s": 0.0, "fim_s": 1.0, "texto": "hello"}]
    assert referencias.pedir_storyboard(str(video), 12.5, frases, postar=postar) == esperado
    reg = json.loads(gasto_gemini.caminho().read_text(encoding="utf-8").strip())
    assert (reg["modelo"], reg["effort"], reg["totalTokenCount"]) == ("modelo-storyboard-teste", "storyboard", 4510)
    monkeypatch.setattr(gasto_gemini, "registrar", lambda *a, **k: (_ for _ in ()).throw(OSError("disco cheio")))
    assert referencias.pedir_storyboard(str(video), 12.5, frases, postar=postar) == esperado
    assert "gasto-gemini: aviso" in capsys.readouterr().err


# --- coleta ponta a ponta -----------------------------------------------------

def test_coleta_cria_referencia_completa_e_e_idempotente(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "DURACAO_MAX_S", 240.0)
    chamadas: list = []
    executor = _executor_falso(chamadas)
    primeiro = referencias.coletar(raiz=str(tmp_path),
                                   termos=["folklore horror story"],
                                   executor=executor)
    assert primeiro["buscas"] == 1
    assert primeiro["candidatos"] == 3
    assert primeiro["novas"] == 3
    assert primeiro["custo_usd"] == pytest.approx(0.001 + 3 * 0.0011)

    base = tmp_path / "referencias"
    pastas = sorted(pasta.name for pasta in base.iterdir()
                    if not pasta.name.startswith("."))
    assert pastas == ["7702646512320318734", "7705604752825928991",
                      "7708465641283456269"]
    for nome in pastas:
        pasta = base / nome
        for arquivo in referencias.ARQUIVOS_COMPLETOS:
            assert (pasta / arquivo).is_file(), f"{nome}/{arquivo}"
        assert (pasta / "video.mp4").is_file()
        meta = json.loads((pasta / "meta.json").read_text(encoding="utf-8"))
        assert meta["id"] == nome
        assert meta["plataforma"] == "tiktok"
        assert meta["termo"] == "folklore horror story"
        assert meta["duracao_s"] == pytest.approx(60.0)
        assert meta["publicado_em"]
        assert meta["coletado_em"]
        assert f"/video/{nome}" in meta["url"]
        frases = json.loads((pasta / "frases.json").read_text(encoding="utf-8"))
        assert frases[0]["texto"].startswith("In Ecuador")
        storyboard = json.loads((pasta / "storyboard.json").read_text(encoding="utf-8"))
        assert len(storyboard["tomadas"]) == 3
        assert (pasta / "transcricao.vtt").read_text(encoding="utf-8").startswith("WEBVTT")

    completas = referencias.listar(str(tmp_path))
    assert len(completas) == 3
    assert all(os.path.isfile(item["meta"]) for item in completas)
    assert all(os.path.isfile(item["storyboard"]) for item in completas)
    assert all(item["video"] and os.path.isfile(item["video"]) for item in completas)

    captions_antes = sum(1 for comando, _ in chamadas
                         if comando == referencias.COMANDO_CAPTIONS)
    assert captions_antes == 3
    segundo = referencias.coletar(raiz=str(tmp_path),
                                  termos=["folklore horror story"],
                                  executor=executor)
    assert segundo["novas"] == 0
    assert segundo["descartados"]["ja_coletado"] == 3
    assert sum(1 for comando, _ in chamadas
               if comando == referencias.COMANDO_CAPTIONS) == captions_antes
    assert sum(1 for comando, _ in chamadas
               if comando == referencias.COMANDO_BUSCA) == 2


def test_coleta_refaz_pasta_incompleta(tmp_path):
    pasta = tmp_path / "referencias" / "7708465641283456269"
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 1
    assert referencias.pasta_completa(str(pasta))


@pytest.mark.parametrize("onde", ["raiz", "referencias", "pasta"])
def test_coleta_preserva_pasta_incompleta_protegida(tmp_path, onde):
    base = tmp_path / "referencias"
    pasta = base / "7708465641283456269"
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    marcador = {"raiz": tmp_path, "referencias": base, "pasta": pasta}[onde]
    (marcador / "NAO-APAGAR.md").write_text("protegido", encoding="utf-8")

    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 0
    assert resumo["descartados"].get("protegido") == 1
    assert any("NAO-APAGAR" in aviso for aviso in resumo["avisos"])
    assert (pasta / "meta.json").is_file()
    assert (marcador / "NAO-APAGAR.md").is_file()


def test_coleta_nao_segue_symlink_ao_refazer_pasta(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    alvo = tmp_path / "fora"
    alvo.mkdir()
    (alvo / "marca.txt").write_text("intacta", encoding="utf-8")
    (base / "7708465641283456269").symlink_to(alvo)

    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 0
    assert (base / "7708465641283456269").is_symlink()
    assert (alvo / "marca.txt").is_file()


def test_coleta_preserva_subpasta_marcada_ao_refazer(tmp_path):
    base = tmp_path / "referencias"
    pasta = base / "7708465641283456269"
    sub = pasta / "sub"
    sub.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    (sub / "NAO-APAGAR.md").write_text("protegido", encoding="utf-8")

    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 0
    assert resumo["descartados"].get("protegido") == 1
    assert (pasta / "meta.json").is_file()
    assert (sub / "NAO-APAGAR.md").is_file()


def test_coleta_preserva_quando_inspecao_da_subpasta_falha(tmp_path, monkeypatch):
    base = tmp_path / "referencias"
    pasta = base / "7708465641283456269"
    sub = pasta / "sub"
    sub.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    real_scandir = os.scandir

    def scandir_falha(caminho):
        if str(caminho) == str(sub):
            raise PermissionError("sem leitura")
        return real_scandir(caminho)

    monkeypatch.setattr(referencias.os, "scandir", scandir_falha)
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 0
    assert resumo["descartados"].get("protegido") == 1
    assert (pasta / "meta.json").is_file()
    assert sub.is_dir()


def test_coleta_preserva_destino_reaparecido_durante_download(tmp_path):
    base = tmp_path / "referencias"
    aweme_id = "7708465641283456269"
    base_exec = _executor_falso([], busca=_busca_uma())
    storyboards = 0

    def baixar_com_destino(_url, destino):
        pasta = base / aweme_id
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "NAO-APAGAR.md").write_text("protegido", encoding="utf-8")
        (pasta / "marca.txt").write_text("intacta", encoding="utf-8")
        Path(destino).write_bytes(b"mp4")

    def storyboard_proibido(caminho, duracao, frases):
        nonlocal storyboards
        storyboards += 1
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg, baixar=baixar_com_destino,
        storyboard=storyboard_proibido, duracao=base_exec.duracao)
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"], executor=executor)

    assert resumo["novas"] == 0
    assert resumo["descartados"].get("duplicado") == 1
    assert any("reapareceu" in aviso for aviso in resumo["avisos"])
    assert storyboards == 0
    assert (base / aweme_id / "marca.txt").is_file()
    assert (base / aweme_id / "NAO-APAGAR.md").is_file()
    assert sorted(p.name for p in base.iterdir()
                  if not p.name.startswith(".")) == [aweme_id]


def test_listar_ignora_staging_com_ponto_e_evita_duplicata(tmp_path):
    base = tmp_path / "referencias"
    orfao = base / ".7708465641283456269.abc123"
    orfao.mkdir(parents=True)
    (orfao / "meta.json").write_text(
        json.dumps({"id": "7708465641283456269", "views": 500_000}), encoding="utf-8")
    (orfao / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (orfao / "frases.json").write_text("[]", encoding="utf-8")
    (orfao / "storyboard.json").write_text("{}", encoding="utf-8")

    assert referencias.listar(str(tmp_path)) == []

    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 1
    listadas = referencias.listar(str(tmp_path))
    assert [item["id"] for item in listadas] == ["7708465641283456269"]
    assert listadas[0]["pasta"] == str(base / "7708465641283456269")


@pytest.mark.parametrize("arquivo_corrompido", [
    "meta.json", "frases.json", "storyboard.json",
])
def test_pasta_corrompida_nao_e_listada_nem_ja_coletada_e_e_refeita(
        tmp_path, arquivo_corrompido):
    pasta = tmp_path / "referencias" / "7708465641283456269"
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text('{"id": "7708465641283456269"}', encoding="utf-8")
    (pasta / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (pasta / "frases.json").write_text("[]", encoding="utf-8")
    (pasta / "storyboard.json").write_text("{}", encoding="utf-8")
    (pasta / arquivo_corrompido).write_text("{corrompido", encoding="utf-8")

    assert not referencias.pasta_completa(str(pasta))
    assert referencias.listar(str(tmp_path)) == []
    assert referencias.motivo_descarte(
        {"id": "7708465641283456269", "duracao_s": 72.5, "views": 500_000},
        str(tmp_path / "referencias")) is None

    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 1
    assert referencias.pasta_completa(str(pasta))
    assert len(referencias.listar(str(tmp_path))) == 1


def test_coleta_sem_raiz_usa_dramamuse_dados(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    resumo = referencias.coletar(termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma()))
    assert resumo["novas"] == 1
    assert (tmp_path / "referencias" / "7708465641283456269" / "meta.json").is_file()


def test_coleta_para_no_limite_de_referencias_novas(tmp_path):
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"], limite=1,
                                 executor=_executor_falso([]))
    assert resumo["novas"] == 1


def test_coleta_descarta_narrador_em_camera(tmp_path):
    bruto = {"tomadas": [_tomada(0, 10), _tomada(10, 20), _tomada(20, 30)],
             "estilo": "xilogravura", "narrador_em_camera": True}
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([], busca=_busca_uma(),
                                                          storyboard=bruto))
    assert resumo["novas"] == 0
    assert resumo["descartados"]["narrador"] == 1
    assert not (tmp_path / "referencias" / "7708465641283456269").exists()


def test_coleta_descarta_video_acima_do_limite_inline(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "DURACAO_MAX_S", 240.0)
    monkeypatch.setattr(referencias, "TAMANHO_MAX_VIDEO", 4)
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                 executor=_executor_falso([]))
    assert resumo["novas"] == 0
    assert resumo["descartados"]["tamanho"] == 3


def test_teto_de_custo_interrompe_a_busca(tmp_path):
    chamadas: list = []
    executor = _executor_falso(chamadas, busca='{"output": {"videos": []}}',
                               stderr_busca="treg: charged $0.4 · busca")
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["um", "dois"],
                                 teto_usd=0.30, executor=executor)
    assert resumo["buscas"] == 1
    assert resumo["custo_usd"] == pytest.approx(0.4)
    assert chamadas == [(referencias.COMANDO_BUSCA, {"q": "um", "limit": 20})]


def test_teto_zero_e_teto_exato_nao_iniciam_chamada_paga(tmp_path):
    chamadas_zero: list = []
    resumo_zero = referencias.coletar(
        raiz=str(tmp_path), termos=["um"], teto_usd=0.0,
        executor=_executor_falso(chamadas_zero, busca=_busca_uma()))
    assert resumo_zero["buscas"] == 0
    assert resumo_zero["custo_usd"] == 0.0
    assert chamadas_zero == []

    chamadas_exato: list = []
    executor_exato = _executor_falso(
        chamadas_exato, busca=_busca_uma(),
        stderr_busca="treg: charged $0.10 · busca",
        stderr_captions="treg: charged $0.10 · captions")
    resumo_exato = referencias.coletar(
        raiz=str(tmp_path), termos=["um", "dois"], teto_usd=0.10,
        executor=executor_exato)
    assert resumo_exato["buscas"] == 1
    assert resumo_exato["custo_usd"] == pytest.approx(0.10)
    assert chamadas_exato == [(referencias.COMANDO_BUSCA, {"q": "um", "limit": 20})]


def test_oserror_apos_captions_soma_custo_e_respeita_teto(tmp_path, monkeypatch):
    chamadas: list = []
    executor = _executor_falso(
        chamadas,
        stderr_busca="treg: charged $0.05 · busca",
        stderr_captions="treg: charged $0.15 · captions")
    monkeypatch.setattr(referencias, "DURACAO_MAX_S", 240.0)
    monkeypatch.setattr(
        referencias.tempfile, "mkdtemp",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disco cheio")))
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["um"], teto_usd=0.20, executor=executor)
    assert resumo["descartados"]["erro"] == 1
    assert resumo["custo_usd"] == pytest.approx(0.20)
    captions = [c for c, _ in chamadas if c == referencias.COMANDO_CAPTIONS]
    assert len(captions) == 1


def test_mesmo_aweme_id_descartado_e_avaliado_uma_vez_por_execucao(tmp_path):
    chamadas: list = []
    storyboards = 0
    bruto = {"tomadas": [_tomada(0, 10), _tomada(10, 20), _tomada(20, 30)],
             "estilo": "xilogravura", "narrador_em_camera": True}
    base_exec = _executor_falso(chamadas, busca=_busca_uma(), storyboard=bruto)

    def storyboard_contado(caminho, duracao, frases):
        nonlocal storyboards
        storyboards += 1
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg,
        baixar=base_exec.baixar,
        storyboard=storyboard_contado,
        duracao=base_exec.duracao,
    )
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["um", "dois"], executor=executor)
    assert resumo["novas"] == 0
    assert resumo["descartados"]["narrador"] == 1
    assert resumo["descartados"]["duplicado"] == 1
    assert storyboards == 1
    captions = [c for c, _ in chamadas if c == referencias.COMANDO_CAPTIONS]
    assert len(captions) == 1


@pytest.mark.parametrize("duracao_real", [29.9, 146.0])
def test_duracao_real_fora_da_faixa_descarta_antes_do_gemini(tmp_path, duracao_real):
    storyboards = 0
    base_exec = _executor_falso([], busca=_busca_uma(), duracao=duracao_real)

    def storyboard_proibido(caminho, duracao, frases):
        nonlocal storyboards
        storyboards += 1
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg,
        baixar=base_exec.baixar,
        storyboard=storyboard_proibido,
        duracao=base_exec.duracao,
    )
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"], executor=executor)
    assert resumo["novas"] == 0
    assert resumo["descartados"]["duracao"] == 1
    assert storyboards == 0


def test_limpar_videos_antigos_apaga_so_o_mp4_velho(tmp_path):
    base = tmp_path / "referencias"
    for nome in ("novo", "velho"):
        pasta = base / nome
        pasta.mkdir(parents=True)
        (pasta / "meta.json").write_text("{}", encoding="utf-8")
        (pasta / "video.mp4").write_bytes(b"x")
    agora = 1000.0 + 20 * 86400
    os.utime(base / "novo" / "video.mp4", (agora, agora))
    os.utime(base / "velho" / "video.mp4", (1000.0, 1000.0))
    removidos = referencias.limpar_videos_antigos(str(tmp_path), agora=agora)
    assert removidos == [str(base / "velho" / "video.mp4")]
    assert (base / "velho" / "meta.json").is_file()
    assert (base / "novo" / "video.mp4").is_file()


def test_limpar_videos_antigos_varre_staging_com_ponto_e_ignora_trava(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    agora = 1000.0 + 20 * 86400

    staging_velho = base / ".7708465641283456269.abcd1234"
    staging_velho.mkdir()
    video_velho = staging_velho / "video.mp4"
    video_velho.write_bytes(b"x")
    os.utime(video_velho, (1000.0, 1000.0))

    staging_novo = base / ".7708465641283456269.efgh5678"
    staging_novo.mkdir()
    video_novo = staging_novo / "video.mp4"
    video_novo.write_bytes(b"x")
    os.utime(video_novo, (agora, agora))

    dot_nao_staging = base / ".tmp"
    dot_nao_staging.mkdir()
    video_dot = dot_nao_staging / "video.mp4"
    video_dot.write_bytes(b"x")
    os.utime(video_dot, (1000.0, 1000.0))

    trava = base / ".7708465641283456269.lock"
    trava.write_text("", encoding="utf-8")
    os.utime(trava, (1000.0, 1000.0))

    removidos = referencias.limpar_videos_antigos(str(tmp_path), agora=agora)

    assert removidos == [str(video_velho)]
    assert not video_velho.exists()
    assert staging_velho.is_dir()
    assert video_novo.is_file()
    assert staging_novo.is_dir()
    assert video_dot.is_file()
    assert trava.is_file()


@pytest.mark.parametrize("onde", ["raiz", "referencias", "pasta"])
def test_limpar_videos_antigos_respeita_nao_apagar(tmp_path, onde):
    base = tmp_path / "referencias"
    pasta = base / "velho"
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    video = pasta / "video.mp4"
    video.write_bytes(b"x")
    os.utime(video, (1000.0, 1000.0))
    marcador = {"raiz": tmp_path, "referencias": base, "pasta": pasta}[onde]
    (marcador / "NAO-APAGAR.md").write_text("protegido", encoding="utf-8")
    agora = 1000.0 + 20 * 86400

    assert referencias.limpar_videos_antigos(str(tmp_path), agora=agora) == []
    assert video.is_file()


def test_limpar_videos_antigos_marcador_symlink_quebrado_protege(tmp_path):
    base = tmp_path / "referencias"
    pasta = base / "velho"
    pasta.mkdir(parents=True)
    video = pasta / "video.mp4"
    video.write_bytes(b"x")
    os.utime(video, (1000.0, 1000.0))
    (pasta / "NAO-APAGAR.md").symlink_to(tmp_path / "nao-existe")

    assert referencias.limpar_videos_antigos(
        str(tmp_path), agora=1000.0 + 20 * 86400) == []
    assert video.is_file()


def test_limpar_videos_antigos_preserva_video_symlink(tmp_path):
    base = tmp_path / "referencias"
    pasta = base / "velho"
    pasta.mkdir(parents=True)
    alvo = tmp_path / "alvo.mp4"
    alvo.write_bytes(b"x")
    os.utime(alvo, (1000.0, 1000.0))
    (pasta / "video.mp4").symlink_to(alvo)
    agora = 1000.0 + 20 * 86400

    assert referencias.limpar_videos_antigos(str(tmp_path), agora=agora) == []
    assert (pasta / "video.mp4").is_symlink()
    assert alvo.is_file()


def test_limpar_videos_antigos_nao_segue_symlink_da_pasta(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    alvo = tmp_path / "fora"
    alvo.mkdir()
    video = alvo / "video.mp4"
    video.write_bytes(b"x")
    os.utime(video, (1000.0, 1000.0))
    (base / "velho").symlink_to(alvo, target_is_directory=True)
    agora = 1000.0 + 20 * 86400

    assert referencias.limpar_videos_antigos(str(tmp_path), agora=agora) == []
    assert video.is_file()
    assert (base / "velho").is_symlink()


@pytest.mark.parametrize("operacao", ["limpar", "coletar"])
def test_preserva_quando_marcador_nao_pode_ser_lido(tmp_path, monkeypatch, operacao):
    real_lstat = os.lstat

    def lstat_falha(caminho, **kwargs):
        if str(caminho).endswith("NAO-APAGAR.md"):
            raise PermissionError("sem leitura")
        return real_lstat(caminho, **kwargs)

    monkeypatch.setattr(referencias.os, "lstat", lstat_falha)
    base = tmp_path / "referencias"
    pasta = base / "7708465641283456269"
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text("{}", encoding="utf-8")
    if operacao == "limpar":
        video = pasta / "video.mp4"
        video.write_bytes(b"x")
        os.utime(video, (1000.0, 1000.0))
        assert referencias.limpar_videos_antigos(
            str(tmp_path), agora=1000.0 + 20 * 86400) == []
        assert video.is_file()
    else:
        resumo = referencias.coletar(
            raiz=str(tmp_path), termos=["x"],
            executor=_executor_falso([], busca=_busca_uma()))
        assert resumo["novas"] == 0
        assert (pasta / "meta.json").is_file()


def test_raiz_padrao_usa_dramamuse_dados_e_senao_o_diretorio_atual(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    assert referencias.pasta_referencias() == os.path.join(str(tmp_path), "referencias")
    monkeypatch.delenv("DRAMAMUSE_DADOS")
    monkeypatch.chdir(tmp_path)
    assert referencias.pasta_referencias() == os.path.join(".", "referencias")


# --- CLI ----------------------------------------------------------------------

def test_cli_coletar_virais_sem_treg_sai_1_com_mensagem_clara(monkeypatch, capsys):
    from dramamuse import cli

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setattr(referencias, "caminho_treg", lambda: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 1
    saida = capsys.readouterr().out
    assert "treg" in saida and "DRAMAMUSE_TREG" in saida


def test_cli_coletar_virais_sem_gemini_sai_1(monkeypatch, capsys):
    from dramamuse import cli

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(referencias, "caminho_treg", lambda: "/usr/bin/treg")
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais"])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().out


def test_cli_coletar_virais_imprime_resumo_e_repassa_as_opcoes(monkeypatch, capsys):
    from dramamuse import cli

    recebido: dict = {}

    def coletar_falso(**kwargs):
        recebido.update(kwargs)
        return {"buscas": 2, "candidatos": 5,
                "descartados": {"duracao": 1, "views": 2}, "novas": 1,
                "ids_novos": ["123"], "custo_usd": 0.0024,
                "avisos": ["aviso um"]}

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(referencias, "coletar", coletar_falso)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais",
                                      "--limite", "3", "--min-views", "5000",
                                      "--teto-usd", "0.5"])
    cli.main()
    assert recebido == {"termos": None, "limite": 3, "min_views": 5000,
                        "teto_usd": 0.5}
    saida = capsys.readouterr().out
    for trecho in ("buscas=2", "candidatos=5", "duracao=1", "views=2",
                   "referencias novas: 1", "US$ 0.0024", "aviso: aviso um",
                   "123"):
        assert trecho in saida


def test_cli_coletar_virais_le_os_termos_do_arquivo(monkeypatch, tmp_path):
    from dramamuse import cli

    arquivo = tmp_path / "termos.txt"
    arquivo.write_text("# comentario\nfolklore horror story\n\nlenda urbana\n",
                       encoding="utf-8")
    recebido: dict = {}

    def coletar_falso(**kwargs):
        recebido.update(kwargs)
        return {"buscas": 0, "candidatos": 0, "descartados": {}, "novas": 0,
                "ids_novos": [], "custo_usd": 0.0, "avisos": []}

    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(referencias, "coletar", coletar_falso)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais",
                                      "--termos", str(arquivo)])
    cli.main()
    assert recebido["termos"] == ["folklore horror story", "lenda urbana"]
    assert recebido["limite"] == referencias.LIMITE_PADRAO
    assert recebido["min_views"] == referencias.VIEWS_MIN_PADRAO
    assert recebido["teto_usd"] == referencias.TETO_USD_PADRAO


# --- piso de estoque livre ----------------------------------------------------

def _gravar_ref_livre(raiz: Path, aweme_id: str, *,
                      narrador: bool = False, recusada: bool = False) -> Path:
    pasta = raiz / "referencias" / aweme_id
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "meta.json").write_text(
        json.dumps({"id": aweme_id, "views": 500_000, "duracao_s": 60.0}),
        encoding="utf-8")
    (pasta / "transcricao.vtt").write_text(
        "WEBVTT\n\n00:00:00.000 --> 00:00:05.000\nA shadow stood by the door.\n",
        encoding="utf-8")
    (pasta / "frases.json").write_text(
        json.dumps([{"inicio_s": 0.0, "fim_s": 5.0,
                     "texto": "A shadow stood by the door."}]), encoding="utf-8")
    (pasta / "storyboard.json").write_text(
        json.dumps({"tomadas": [_tomada(0, 10), _tomada(10, 20), _tomada(20, 30)],
                    "estilo": "xilogravura", "narrador_em_camera": narrador}),
        encoding="utf-8")
    if recusada:
        (pasta / "recusa.json").write_text(
            json.dumps({"referencia_id": aweme_id, "nota": 4.0, "motivo": "fraco"}),
            encoding="utf-8")
    return pasta


def _executor_proibido():
    def falhar(*_args, **_kwargs):
        raise AssertionError("nao deveria fazer chamada externa/paga")
    return referencias.Executor(
        treg=falhar, baixar=falhar, storyboard=falhar, duracao=falhar)


def test_contar_livres_ignora_usadas_recusadas_narrador_e_incompletas(tmp_path):
    _gravar_ref_livre(tmp_path, "livre-1")
    _gravar_ref_livre(tmp_path, "livre-2")
    _gravar_ref_livre(tmp_path, "recusada-1", recusada=True)
    _gravar_ref_livre(tmp_path, "narrador-1", narrador=True)
    _gravar_ref_livre(tmp_path, "usada-1")
    ep = tmp_path / "out" / "ep-usado"
    ep.mkdir(parents=True)
    (ep / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "usada-1"}}), encoding="utf-8")
    incompleta = tmp_path / "referencias" / "incompleta-1"
    incompleta.mkdir(parents=True)
    (incompleta / "meta.json").write_text("{}", encoding="utf-8")
    assert referencias.contar_livres(str(tmp_path)) == 2


def test_coleta_pula_quando_estoque_livre_atinge_o_piso(tmp_path, monkeypatch, capsys):
    for i in range(3):
        _gravar_ref_livre(tmp_path, f"ref-{i}")
    monkeypatch.setenv("DRAMAMUSE_COLETA_ESTOQUE_MIN", "3")
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"], executor=_executor_proibido())
    assert (resumo["pulada"], resumo["livres"], resumo["estoque_min"]) == (True, 3, 3)
    assert (resumo["buscas"], resumo["novas"], resumo["custo_usd"]) == (0, 0, 0.0)
    assert "Coleta pulada: estoque livre (3) >= piso (3)" in capsys.readouterr().out


def test_coleta_executa_normalmente_abaixo_do_piso(tmp_path, monkeypatch):
    _gravar_ref_livre(tmp_path, "ref-0")
    monkeypatch.setenv("DRAMAMUSE_COLETA_ESTOQUE_MIN", "3")
    chamadas: list = []
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"],
        executor=_executor_falso(chamadas, busca=_busca_uma()))
    assert (resumo["pulada"], resumo["livres"], resumo["estoque_min"]) == (False, 1, 3)
    assert resumo["novas"] == 1
    assert len(chamadas) == 2


def test_coleta_estoque_min_zero_e_forcar_coletam_com_estoque_cheio(tmp_path, monkeypatch):
    for i in range(6):
        _gravar_ref_livre(tmp_path, f"ref-{i}")
    monkeypatch.setenv("DRAMAMUSE_COLETA_ESTOQUE_MIN", "0")
    resumo_zero = referencias.coletar(
        raiz=str(tmp_path), termos=["x"],
        executor=_executor_falso([], busca=_busca_uma()))
    assert (resumo_zero["pulada"], resumo_zero["estoque_min"], resumo_zero["novas"]) == (False, 0, 1)

    for i in range(2):
        _gravar_ref_livre(tmp_path / "f", f"ref-{i}")
    monkeypatch.setenv("DRAMAMUSE_COLETA_ESTOQUE_MIN", "2")
    resumo_forcar = referencias.coletar(
        raiz=str(tmp_path / "f"), termos=["x"], forcar=True,
        executor=_executor_falso([], busca=_busca_uma()))
    assert (resumo_forcar["pulada"], resumo_forcar["novas"]) == (False, 1)


@pytest.mark.parametrize("valor", ["-1", "abc", "3.5"])
def test_coleta_estoque_min_invalido_levanta_value_error(tmp_path, monkeypatch, valor):
    monkeypatch.setenv("DRAMAMUSE_COLETA_ESTOQUE_MIN", valor)
    with pytest.raises(ValueError):
        referencias.coletar(raiz=str(tmp_path), termos=["x"], executor=_executor_proibido())


def test_cli_coletar_virais_forcar_e_pulo_por_estoque(tmp_path, monkeypatch, capsys):
    from dramamuse import cli

    for i in range(6):
        _gravar_ref_livre(tmp_path, f"ref-{i}")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(referencias, "caminho_treg", lambda: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais"])
    cli.main()
    assert "Coleta pulada: estoque livre (6) >= piso (6)" in capsys.readouterr().out

    recebido: dict = {}
    monkeypatch.setattr(
        referencias, "coletar",
        lambda **kw: (recebido.update(kw) or {"buscas": 0, "candidatos": 0,
                                              "descartados": {}, "novas": 0,
                                              "ids_novos": [], "custo_usd": 0.0,
                                              "avisos": []}))
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--coletar-virais", "--forcar"])
    cli.main()
    assert recebido["forcar"] is True


# --- video_url, streaming e teto ---------------------------------------------

def _video(aweme_id: str, *, url="https://cdn.example/v.mp4",
           views=500_000, duracao_ms=60_000) -> dict:
    play_addr = {"url_list": [url]} if url is not None else {}
    return {"aweme_info": {
        "aweme_id": aweme_id,
        "author": {"unique_id": "darkatlastales"},
        "statistics": {"play_count": views},
        "video": {"duration": duracao_ms, "play_addr": play_addr},
        "create_time": 1_700_000_000,
        "desc": "x",
    }}


def _busca_custom(*videos) -> str:
    return json.dumps({"output": {"videos": list(videos)}})


@pytest.mark.parametrize("valor", [None, "", "   ", 123, b"https://x"])
def test_video_url_ausente_nula_vazia_ou_invalida(valor):
    assert not referencias._video_url_valida(valor)


def test_video_url_com_texto_e_valida():
    assert referencias._video_url_valida("https://cdn.example/v.mp4")
    assert referencias._video_url_valida("  https://cdn.example/v.mp4  ")


def test_coleta_descarta_video_url_antes_de_captions_e_preserva_id_valido(
        tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "DURACAO_MAX_S", 240.0)
    chamadas: list = []
    busca = _busca_custom(
        _video("7708465641283456269", url=None),
        _video("7708465641283456269"),
    )
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"],
        executor=_executor_falso(chamadas, busca=busca))
    assert resumo["descartados"]["download"] == 1
    assert resumo["novas"] == 1
    captions = [c for c, _ in chamadas if c == referencias.COMANDO_CAPTIONS]
    assert len(captions) == 1
    assert referencias.pasta_completa(
        str(tmp_path / "referencias" / "7708465641283456269"))


def test_coleta_nao_rmtree_pasta_quando_video_url_ausente(tmp_path):
    pasta = tmp_path / "referencias" / "7708465641283456269"
    pasta.mkdir(parents=True)
    (pasta / "marca.txt").write_text("intacta", encoding="utf-8")
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"],
        executor=_executor_falso([], busca=_busca_custom(
            _video("7708465641283456269", url=None))))
    assert resumo["descartados"]["download"] == 1
    assert (pasta / "marca.txt").is_file()


class _RespostaStream:
    def __init__(self, pedacos, status=200):
        self._pedacos = pedacos
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http invalido")

    def iter_content(self, _tamanho):
        for pedaco in self._pedacos:
            if isinstance(pedaco, Exception):
                raise pedaco
            yield pedaco


def test_baixar_video_streaming_grava_dentro_do_limite(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "TAMANHO_MAX_VIDEO", 10)
    monkeypatch.setattr(
        referencias.requests, "get",
        lambda *a, **k: _RespostaStream([b"12345", b"67890"]))
    destino = tmp_path / "video.mp4"
    referencias.baixar_video("https://cdn.example/v.mp4", str(destino))
    assert destino.read_bytes() == b"1234567890"
    assert not (tmp_path / "video.mp4.part").exists()


def test_baixar_video_aborta_e_limpa_ao_passar_do_limite(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "TAMANHO_MAX_VIDEO", 9)
    monkeypatch.setattr(
        referencias.requests, "get",
        lambda *a, **k: _RespostaStream([b"12345", b"67890"]))
    destino = tmp_path / "video.mp4"
    with pytest.raises(referencias.VideoMuitoGrande):
        referencias.baixar_video("https://cdn.example/v.mp4", str(destino))
    assert not destino.exists()
    assert not (tmp_path / "video.mp4.part").exists()


def test_baixar_video_limpa_parcial_quando_o_stream_falha(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "TAMANHO_MAX_VIDEO", 100)
    monkeypatch.setattr(
        referencias.requests, "get",
        lambda *a, **k: _RespostaStream([b"abc", OSError("caiu")]))
    destino = tmp_path / "video.mp4"
    with pytest.raises(OSError):
        referencias.baixar_video("https://cdn.example/v.mp4", str(destino))
    assert not destino.exists()
    assert not (tmp_path / "video.mp4.part").exists()


def test_coleta_descarta_tamanho_quando_baixar_estoura_e_limpa_staging(
        tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "DURACAO_MAX_S", 240.0)
    chamadas: list = []
    base_exec = _executor_falso(chamadas, busca=_busca_uma())

    def baixar_estoura(_url, _destino):
        raise referencias.VideoMuitoGrande("grande demais")

    executor = referencias.Executor(
        treg=base_exec.treg, baixar=baixar_estoura,
        storyboard=base_exec.storyboard, duracao=base_exec.duracao)
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["x"], executor=executor)
    assert resumo["novas"] == 0
    assert resumo["descartados"]["tamanho"] == 1
    restos = [p.name for p in (tmp_path / "referencias").iterdir()
              if not p.name.startswith(".")]
    assert restos == []


@pytest.mark.parametrize("valor", [
    float("nan"), float("inf"), float("-inf"), -0.01, "0.1", True,
])
def test_coleta_rejeita_teto_usd_invalido_antes_de_qualquer_efeito(
        tmp_path, valor):
    alvo = tmp_path / "nunca"
    with pytest.raises(ValueError):
        referencias.coletar(raiz=str(alvo), termos=["x"], teto_usd=valor,
                            executor=_executor_proibido())
    assert not alvo.exists()


def test_coleta_teto_usd_none_usa_o_padrao_e_para_na_busca(tmp_path):
    chamadas: list = []
    executor = _executor_falso(
        chamadas, busca='{"output": {"videos": []}}',
        stderr_busca="treg: charged $0.4 · busca")
    resumo = referencias.coletar(
        raiz=str(tmp_path), termos=["um", "dois"], teto_usd=None,
        executor=executor)
    assert resumo["buscas"] == 1
    assert resumo["custo_usd"] == pytest.approx(0.4)
    assert chamadas == [(referencias.COMANDO_BUSCA, {"q": "um", "limit": 20})]


# --- limpeza com symlink no caminho ------------------------------------------

@pytest.mark.parametrize("onde", ["raiz", "base"])
def test_limpar_videos_antigos_avisa_e_preserva_com_symlink_no_caminho(
        tmp_path, capsys, onde):
    real = tmp_path / "real"
    base = real / "referencias"
    pasta = base / "velho"
    pasta.mkdir(parents=True)
    video = pasta / "video.mp4"
    video.write_bytes(b"x")
    os.utime(video, (1000.0, 1000.0))
    agora = 1000.0 + 20 * 86400

    if onde == "raiz":
        raiz = tmp_path / "link-raiz"
        raiz.symlink_to(real, target_is_directory=True)
    else:
        raiz = real
        destino = tmp_path / "fora-referencias"
        base.rename(destino)
        (real / "referencias").symlink_to(destino, target_is_directory=True)

    assert referencias.limpar_videos_antigos(str(raiz), agora=agora) == []
    assert video.is_file()
    assert "symlink" in capsys.readouterr().err.lower()


# --- trava por referencia e coleta concorrente -------------------------------

def test_coleta_respeita_trava_de_referencia_em_andamento(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    aweme_id = "7708465641283456269"
    trava = base / f".{aweme_id}.lock"
    chamadas: list = []
    base_exec = _executor_falso(chamadas, busca=_busca_uma())
    storyboards = 0

    def storyboard_proibido(caminho, duracao, frases):
        nonlocal storyboards
        storyboards += 1
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg, baixar=base_exec.baixar,
        storyboard=storyboard_proibido, duracao=base_exec.duracao)
    with open(trava, "a+b") as dono:
        fcntl.flock(dono, fcntl.LOCK_EX)
        resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"],
                                     executor=executor)

    assert resumo["novas"] == 0
    assert resumo["descartados"].get("duplicado") == 1
    assert storyboards == 0
    assert not [c for c, _ in chamadas if c == referencias.COMANDO_CAPTIONS]
    assert trava.is_file()
    assert not (base / aweme_id).exists()
    assert any("concorrente" in aviso for aviso in resumo["avisos"])


def test_trava_de_referencia_ativa_e_liberada_no_fechamento(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    aweme_id = "7708465641283456269"

    dono = referencias._reservar_referencia(str(base), aweme_id)
    assert dono is not None
    try:
        assert referencias._reservar_referencia(str(base), aweme_id) is None
    finally:
        referencias._liberar_referencia(dono)

    # Liberada no close e sem unlink: arquivo fica, trava nao.
    assert (base / f".{aweme_id}.lock").is_file()
    segundo = referencias._reservar_referencia(str(base), aweme_id)
    assert segundo is not None
    referencias._liberar_referencia(segundo)


def test_reserva_de_referencia_nao_segue_symlink_de_trava(tmp_path):
    base = tmp_path / "referencias"
    base.mkdir(parents=True)
    alvo = tmp_path / "fora"
    alvo.write_text("intacto", encoding="utf-8")
    (base / ".1.lock").symlink_to(alvo)

    with pytest.raises(OSError):
        referencias._reservar_referencia(str(base), "1")
    assert alvo.read_text(encoding="utf-8") == "intacto"


def test_coleta_revalida_pasta_completa_criada_apos_a_reserva(tmp_path, monkeypatch):
    aweme_id = "7708465641283456269"
    chamadas: list = []
    base_exec = _executor_falso(chamadas, busca=_busca_uma())
    storyboards = 0

    def storyboard_proibido(caminho, duracao, frases):
        nonlocal storyboards
        storyboards += 1
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg, baixar=base_exec.baixar,
        storyboard=storyboard_proibido, duracao=base_exec.duracao)
    real = referencias._reservar_referencia

    def reservar_com_pasta(base_dir, id_):
        _gravar_ref_livre(tmp_path, id_)
        return real(base_dir, id_)

    monkeypatch.setattr(referencias, "_reservar_referencia", reservar_com_pasta)
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"], executor=executor)

    pasta = tmp_path / "referencias" / aweme_id
    assert resumo["novas"] == 0
    assert resumo["descartados"].get("ja_coletado") == 1
    assert storyboards == 0
    assert not [c for c, _ in chamadas if c == referencias.COMANDO_CAPTIONS]
    assert (pasta / "meta.json").is_file()
    # A trava fica no disco, mas o close libera: nova reserva funciona.
    assert (tmp_path / "referencias" / f".{aweme_id}.lock").is_file()
    nova = real(str(tmp_path / "referencias"), aweme_id)
    assert nova is not None
    referencias._liberar_referencia(nova)


def test_coleta_nao_sobrescreve_destino_que_reaparece_apos_storyboard(tmp_path):
    base = tmp_path / "referencias"
    aweme_id = "7708465641283456269"
    base_exec = _executor_falso([], busca=_busca_uma())

    def storyboard_cria_destino(caminho, duracao, frases):
        pasta = base / aweme_id
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "NAO-APAGAR.md").write_text("protegido", encoding="utf-8")
        (pasta / "marca.txt").write_text("intacta", encoding="utf-8")
        return base_exec.storyboard(caminho, duracao, frases)

    executor = referencias.Executor(
        treg=base_exec.treg, baixar=base_exec.baixar,
        storyboard=storyboard_cria_destino, duracao=base_exec.duracao)
    resumo = referencias.coletar(raiz=str(tmp_path), termos=["x"], executor=executor)

    pasta = base / aweme_id
    assert resumo["novas"] == 0
    assert resumo["descartados"].get("duplicado") == 1
    assert (pasta / "marca.txt").is_file()
    assert (pasta / "NAO-APAGAR.md").is_file()
    assert not (pasta / "meta.json").exists()
    assert sorted(p.name for p in base.iterdir()
                  if not p.name.startswith(".")) == [aweme_id]
