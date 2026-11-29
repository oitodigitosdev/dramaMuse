"""OIT-67: multiplas vozes por personagem no TTS (campo opcional `voz_personagem`).

Tudo offline: nenhuma chamada real ao Gemini/edge. O contrato de custo por caractere
esta preservado — a voz troca mas o texto enviado (falas) nunca muda.
"""
import json

from dramamuse import llm, tts, tts_gemini


# --- tabela de vozes e fallback -------------------------------------------------

def test_voz_de_personagem_mapeia_papeis_conhecidos():
    assert tts.voz_de_personagem("narrador") == "Kore"
    assert tts.voz_de_personagem("protagonista") == "Puck"
    assert tts.voz_de_personagem("antagonista") == "Charon"
    # chave e insensivel a caixa e espacos
    assert tts.voz_de_personagem("  Protagonista ") == "Puck"


def test_voz_de_personagem_desconhecida_ou_vazia_cai_na_narracao():
    assert tts.voz_de_personagem(None) is None
    assert tts.voz_de_personagem("") is None
    assert tts.voz_de_personagem("criatura_do_episodio") is None


# --- o campo opcional nao muda as falas -----------------------------------------

def _en_com_voz_personagem(vozes):
    """Roteiro EN minimo valido, com `voz_personagem` opcional por cena."""
    cenas = []
    for i in range(7):
        cena = {
            "fala": f"Scene {i} " + " ".join(["river"] * 33),  # 7 x 35 = 245 palavras
            "estilo_voz": "hushed and close",
            "imagens": [
                {"ancora": 0.3, "descricao": f"river road at night, frame {i}-a",
                 "personagens": "one 40-year-old driver", "enquadramento": "wide shot"},
                {"ancora": 0.65, "descricao": f"bus cab at night, frame {i}-b",
                 "personagens": "none", "enquadramento": "close-up"},
            ],
        }
        if vozes[i] is not None:
            cena["voz_personagem"] = vozes[i]
        cenas.append(cena)
    return {
        "titulo": "The Night Bus", "estrutura": "found_diary", "criatura": "boiuna",
        "local": "the river road", "gancho": "hook", "tipo_twist": "twist",
        "desfecho": "ending", "continuidade": "tape 7", "cenas": cenas,
        "abre_do_anterior": "The shadow by the corral gate returned.",
        "fio_que_avanca": "The driver advances one thread.",
        "gancho_proximo": "The river keeps this scene alive.",
        "metadados": {"titulo_post": "The Night Bus", "descricao": "desc",
                      "hashtags": ["#horror"], "comentario_fixado": "Would you drive it?",
                      "formato_titulo": "question", "folklore_note": "note"},
    }


def test_normalizar_en_preserva_voz_personagem_e_nao_toca_na_fala(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    original = _en_com_voz_personagem(["narrador", None, "protagonista",
                                       None, "antagonista", None, None])
    dados = llm._normalizar(json.loads(json.dumps(original)), "tema")

    assert [c.get("voz_personagem") for c in dados["cenas"]] == [
        "narrador", None, "protagonista", None, "antagonista", None, None]
    # a fala permanece byte a byte: nenhum caractere novo vai para o TTS
    assert [c["fala"] for c in dados["cenas"]] == [c["fala"] for c in original["cenas"]]
    assert dados["narracao"] == " ".join(c["fala"] for c in original["cenas"])


def test_normalizar_en_sem_voz_personagem_fica_igual(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    dados = llm._normalizar(json.loads(json.dumps(_en_com_voz_personagem([None] * 7))), "tema")
    assert all("voz_personagem" not in c for c in dados["cenas"])


# --- a voz Gemini por cena ------------------------------------------------------

def test_tts_gemini_voz_sobrescreve_o_speech_config(monkeypatch, tmp_path, audio_wav):
    import base64
    monkeypatch.setenv("GEMINI_API_KEY", "chave-fake")
    monkeypatch.delenv("GEMINI_TTS_VOZ", raising=False)
    capturado = {}

    class _Resposta:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"steps": [{"type": "model_output", "content": [
                {"type": "audio", "data": base64.b64encode(audio_wav).decode()}]}]}

    def post_falso(url, headers=None, json=None, timeout=None, allow_redirects=True):
        capturado["json"] = json
        return _Resposta()

    monkeypatch.setattr(tts_gemini.requests, "post", post_falso)
    tts_gemini.sintetizar("hello", str(tmp_path / "x.wav"), "hushed", voz="Puck")
    assert capturado["json"]["generation_config"]["speech_config"] == [{"voice": "Puck"}]


def test_sintetizar_gemini_sem_vozes_mantem_chamada_antiga(monkeypatch, tmp_path):
    """Sem `voz_personagem`, a chamada ao Gemini e exatamente a de antes (sem o kwarg
    `voz`): audio e timestamps das legendas continuam identicos no contrato."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    chamadas = []

    def sintetizar(*args, **kwargs):
        chamadas.append((args, kwargs))
        # o adaptador real grava o wav da cena; o recibo por cena exige o arquivo
        with open(args[1], "wb") as f:
            f.write(b"RIFF")

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar)
    monkeypatch.setattr(tts, "duracao_audio", lambda c: 1.0)
    monkeypatch.setattr(tts, "cortar_silencio_inicial", lambda c: True)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")

    tts._sintetizar_gemini(["one two", "three four"], str(tmp_path),
                           ["hushed and close", "urgent"])

    assert chamadas == [
        (("one two", str(tmp_path / "fala-01.wav"), "hushed and close"), {}),
        (("three four", str(tmp_path / "fala-02.wav"), "urgent"), {}),
    ]


def test_sintetizar_gemini_com_vozes_mapeia_personagem_e_faz_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    chamadas = []

    def sintetizar(*args, **kwargs):
        chamadas.append((args, kwargs))
        # o adaptador real grava o wav da cena; o recibo por cena exige o arquivo
        with open(args[1], "wb") as f:
            f.write(b"RIFF")

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar)
    monkeypatch.setattr(tts, "duracao_audio", lambda c: 1.0)
    monkeypatch.setattr(tts, "cortar_silencio_inicial", lambda c: True)
    monkeypatch.setattr(tts, "_concatenar", lambda partes, pasta: "narracao.mp3")

    tts._sintetizar_gemini(["one two", "three four"], str(tmp_path),
                           ["hushed and close", "urgent"],
                           ["protagonista", None])

    assert chamadas[0][1]["voz"] == "Puck"
    assert "voz" not in chamadas[1][1]  # None -> fallback para a narracao


def test_pipeline_vozes_personagem_so_devolve_quando_ha_voz(monkeypatch):
    from dramamuse import pipeline
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    sem = {"cenas": [{"fala": "a", "estilo_voz": "x", "imagens": []},
                     {"fala": "b", "estilo_voz": "y", "imagens": []}]}
    assert pipeline.vozes_personagem(sem) is None
    com = {"cenas": [{"fala": "a", "estilo_voz": "x", "imagens": [],
                      "voz_personagem": "antagonista"},
                     {"fala": "b", "estilo_voz": "y", "imagens": []}]}
    assert pipeline.vozes_personagem(com) == ["antagonista", None]
