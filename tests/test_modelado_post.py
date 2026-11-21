"""Post do episodio modelado: titulo, descricao e hashtags sao do canal.

Os dois virais abaixo sao os casos reais de producao (20-21/11/2026): o post
publicado copiava a descricao e as hashtags do criador. Tudo offline.
"""
import json
import re
from pathlib import Path

import pytest

from dramamuse import llm, modelado, pipeline, verificar

DESCRICAO_CHARRO = ('El Charro Negro "New narrated version" '
                    '#folklore#horrorstory#scarystory#fyp#shortstory')
FALA_CHARRO = ("El Charro Negro rides the road at night. "
               "He offers gold to every traveler who passes. "
               "Take the gold and you take his place.")
DESCRICAO_MYANMAR = ("Mayanmar's Drowning Bride - Urban Legend  "
                     "#urbanlegend #animation #scarystory #unitedstates #horrortok ")
FALA_MYANMAR = ("A bride drowned in the river on her wedding day. "
                "Every night she pulls one more man into the water. "
                "The village still hears her dress in the current.")
FALLBACK_CHARRO = "El Charro Negro rides the road at night."
HASHTAGS_DO_VIRAL = {"#folklore", "#horrorstory", "#scarystory", "#fyp",
                     "#shortstory", "#urbanlegend", "#animation",
                     "#unitedstates", "#horrortok"}


def _criar_referencia(raiz, identificador: str, descricao: str, fala: str):
    sentencas = re.split(r"(?<=[.!?…])\s+", " ".join(fala.split()))
    frases = [{"inicio_s": i * 3.0, "fim_s": i * 3.0 + 3.0, "texto": texto}
              for i, texto in enumerate(sentencas)]
    tomadas = [{"inicio_s": i * 3.0, "fim_s": i * 3.0 + 3.0, "tipo": "ilustracao",
                "assunto": f"scene {i + 1}", "enquadramento": "wide",
                "texto_tela": "", "prompt_imagem": f"woodcut scene {i + 1}"}
               for i in range(len(sentencas))]
    pasta = Path(raiz) / "referencias" / identificador
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text(json.dumps({
        "id": identificador, "plataforma": "tiktok", "autor": "criador",
        "url": f"https://example.invalid/video/{identificador}", "views": 900000,
        "duracao_s": 9.0, "publicado_em": "2026-11-20", "descricao": descricao,
        "coletado_em": "2026-11-21T00:00:00+00:00",
    }), encoding="utf-8")
    (pasta / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(frases), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps({
        "tomadas": tomadas, "estilo": "woodcut", "narrador_em_camera": False,
    }), encoding="utf-8")
    return pasta


def _referencia(raiz, identificador: str) -> dict:
    dados = json.loads((Path(raiz) / "referencias" / identificador / "meta.json")
                       .read_text(encoding="utf-8"))
    pasta = Path(raiz) / "referencias" / identificador
    return {**dados, "pasta": str(pasta),
            "frases": str(pasta / "frases.json"),
            "storyboard": str(pasta / "storyboard.json")}


def _montar(raiz, identificador: str, monkeypatch, resposta: dict) -> tuple[dict, dict]:
    ref = _referencia(raiz, identificador)
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps(resposta))
    salvas = modelado.trocas_salvas(ref, lambda: modelado.cultura_e_trocas(
        modelado.texto_da_referencia(ref), False, referencia_id=ref["id"],
        evidencia=modelado.evidencia_da_referencia(ref),
        descricao=ref["descricao"]))
    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"))
    return ref, roteiro


def _resposta(titulo: str) -> dict:
    return {"cultura": "mexicana", "nomes_inventados": [], "titulo": titulo}


def test_charro_negro_publica_titulo_descricao_e_hashtags_proprios(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "7707951368941636877", DESCRICAO_CHARRO, FALA_CHARRO)

    ref, roteiro = _montar(raiz, "7707951368941636877", monkeypatch,
                           _resposta("The Rider Who Pays in Gold"))
    meta = roteiro["metadados"]

    assert roteiro["titulo"] == "The Rider Who Pays in Gold"
    assert meta["titulo_post"] == "The Rider Who Pays in Gold | The Night Road Tapes"
    assert meta["descricao"].startswith("El Charro Negro rides the road at night.")
    assert "new narrated version" not in meta["descricao"].casefold()
    assert meta["folklore_note"] == meta["descricao"]
    assert meta["hashtags"] == ["#TheNightRoadTapes", "#FolkloreHorror",
                                "#ScaryStories", "#CharroNegro"]
    assert not HASHTAGS_DO_VIRAL & {tag.casefold() for tag in meta["hashtags"]}
    assert roteiro["referencia"]["descricao"] == DESCRICAO_CHARRO

    gravado = json.loads((Path(ref["pasta"]) / "trocas.json").read_text(encoding="utf-8"))
    assert gravado["titulo"] == "The Rider Who Pays in Gold"

    episodio = Path(tmp_path) / "ep"
    episodio.mkdir()
    pipeline.escrever_post(str(episodio), meta, 60.0)
    post = (episodio / "post.md").read_text(encoding="utf-8")
    assert post.startswith("# The Rider Who Pays in Gold | The Night Road Tapes\n")
    assert "new narrated version" not in post.casefold()
    assert "#fyp" not in post


def test_lenda_de_myanmar_nao_herda_o_titulo_nem_as_hashtags_do_viral(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "7536047076141010198", DESCRICAO_MYANMAR, FALA_MYANMAR)

    _, roteiro = _montar(raiz, "7536047076141010198", monkeypatch,
                         _resposta("The Bride Under the River"))
    meta = roteiro["metadados"]

    assert roteiro["titulo"] == "The Bride Under the River"
    assert meta["titulo_post"] == "The Bride Under the River | The Night Road Tapes"
    assert meta["descricao"].startswith("A bride drowned in the river")
    assert "mayanmar" not in meta["descricao"].casefold()
    assert meta["hashtags"] == ["#TheNightRoadTapes", "#FolkloreHorror",
                                "#ScaryStories"]
    assert not HASHTAGS_DO_VIRAL & {tag.casefold() for tag in meta["hashtags"]}


def test_trocas_json_antigo_sem_titulo_usa_a_primeira_frase_da_cena(tmp_path):
    pasta = _criar_referencia(tmp_path / "dados", "antigo", DESCRICAO_CHARRO, FALA_CHARRO)
    (pasta / "trocas.json").write_text(json.dumps(
        {"cultura": "mexicana", "trocas": []}), encoding="utf-8")
    ref = _referencia(tmp_path / "dados", "antigo")

    salvas = modelado.trocas_salvas(ref, lambda: pytest.fail("chamou o LLM"))
    assert "titulo" not in salvas
    roteiro = modelado.montar_roteiro(ref, salvas["trocas"], cultura=salvas["cultura"])

    assert roteiro["titulo"] == FALLBACK_CHARRO
    assert roteiro["metadados"]["titulo_post"] == (
        f"{FALLBACK_CHARRO} | The Night Road Tapes")


@pytest.mark.parametrize("titulo", [
    "",                                                 # vazio
    "T" * 61,                                           # maior que 60
    'El Charro Negro "New narrated version"',           # copia a descricao
])
def test_titulo_invalido_do_llm_cai_no_fallback(tmp_path, monkeypatch, titulo):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-ruim", DESCRICAO_CHARRO, FALA_CHARRO)

    _, roteiro = _montar(raiz, "viral-ruim", monkeypatch, _resposta(titulo))

    assert roteiro["titulo"] == FALLBACK_CHARRO
    assert len(roteiro["titulo"]) <= 60
    assert roteiro["metadados"]["titulo_post"].endswith(
        " | The Night Road Tapes")


def test_trocas_json_com_titulo_e_reusado_na_retomada(tmp_path):
    pasta = _criar_referencia(tmp_path / "dados", "retomada", DESCRICAO_CHARRO, FALA_CHARRO)
    (pasta / "trocas.json").write_text(json.dumps({
        "cultura": "mexicana", "trocas": [],
        "titulo": "The Rider Who Pays in Gold"}), encoding="utf-8")
    ref = _referencia(tmp_path / "dados", "retomada")

    salvas = modelado.trocas_salvas(ref, lambda: pytest.fail("chamou o LLM"))
    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"))

    assert salvas["titulo"] == "The Rider Who Pays in Gold"
    assert roteiro["titulo"] == "The Rider Who Pays in Gold"
    assert roteiro["metadados"]["titulo_post"] == (
        "The Rider Who Pays in Gold | The Night Road Tapes")


def test_fallback_corta_a_primeira_frase_no_limite_de_palavra(tmp_path):
    fala = ("The black horseman waited for every traveler on the long dusty road "
            "at midnight. He asked for one coin. Nobody refused.")
    _criar_referencia(tmp_path / "dados", "fala-longa", DESCRICAO_CHARRO, fala)
    ref = _referencia(tmp_path / "dados", "fala-longa")

    roteiro = modelado.montar_roteiro(ref, [])
    primeira_frase = fala.split(". ")[0] + "."

    assert len(roteiro["titulo"]) <= 60
    assert primeira_frase.startswith(roteiro["titulo"])
    assert not primeira_frase[len(roteiro["titulo"])].isalnum()


def test_entidade_compara_sem_acento_e_caixa():
    assert modelado.entidade("EL SILBÓN waits by the river") == "silbon"
    assert modelado.entidade("El Charro Negro rides") == "charro negro"


@pytest.mark.parametrize("texto,nome", [
    ("The Imbunche cries under the house", "imbunche"),
    ("Hachishakusama is taller than the door", "hachishakusama"),
    ("Teyau Kin follows the hunters", "teyau kin"),
])
def test_entidade_casa_entidades_de_varias_palavras(texto, nome):
    assert modelado.entidade(texto) == nome


def test_entidade_nao_casa_pedaco_de_palavra():
    assert modelado.entidade("the imbunches are loud") is None


def test_post_proprio_do_roteiro_gerado_aprova_e_reprova_a_copia(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "7707951368941636877", DESCRICAO_CHARRO, FALA_CHARRO)
    _, roteiro = _montar(raiz, "7707951368941636877", monkeypatch,
                         _resposta("The Rider Who Pays in Gold"))

    assert verificar._checar_post_proprio(roteiro).ok
    copiado = json.loads(json.dumps(roteiro))
    copiado["metadados"]["titulo_post"] = (
        'El Charro Negro "New narrated version" | The Night Road Tapes')
    assert not verificar._checar_post_proprio(copiado).ok
