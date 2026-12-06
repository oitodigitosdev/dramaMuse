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
# Caso real de producao (01/12/2026): o criador tambem usou #chupacabra e o
# verificar tratava a tag da entidade do nosso roteiro como copiada do viral.
DESCRICAO_CHUPACABRA = "Nightmare in the hills #chupacabra #nightmareroulette"
FALA_CHUPACABRA = ("A farmer in the hills found his goats drained of blood in "
                   "the morning. The villagers blamed the Chupacabra and "
                   "stopped walking after dark. Nobody has ever seen it and "
                   "lived to tell.")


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
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps(resposta))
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
    assert meta["titulo_post"] == "The Rider Who Pays in Gold | Legends in Ink"
    assert meta["descricao"].startswith("El Charro Negro rides the road at night.")
    assert "new narrated version" not in meta["descricao"].casefold()
    assert meta["folklore_note"] == meta["descricao"]
    assert meta["hashtags"] == ["#LegendsInInk", "#FolkloreHorror",
                                "#ScaryStories", "#CharroNegro"]
    assert not HASHTAGS_DO_VIRAL & {tag.casefold() for tag in meta["hashtags"]}
    assert roteiro["referencia"]["descricao"] == DESCRICAO_CHARRO

    gravado = json.loads((Path(ref["pasta"]) / "trocas.json").read_text(encoding="utf-8"))
    assert gravado["titulo"] == "The Rider Who Pays in Gold"

    episodio = Path(tmp_path) / "ep"
    episodio.mkdir()
    pipeline.escrever_post(str(episodio), meta, 60.0)
    post = (episodio / "post.md").read_text(encoding="utf-8")
    assert post.startswith("# The Rider Who Pays in Gold | Legends in Ink\n")
    assert "new narrated version" not in post.casefold()
    assert "#fyp" not in post


def test_lenda_de_myanmar_nao_herda_o_titulo_nem_as_hashtags_do_viral(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "7536047076141010198", DESCRICAO_MYANMAR, FALA_MYANMAR)

    _, roteiro = _montar(raiz, "7536047076141010198", monkeypatch,
                         _resposta("The Bride Under the River"))
    meta = roteiro["metadados"]

    assert roteiro["titulo"] == "The Bride Under the River"
    assert meta["titulo_post"] == "The Bride Under the River | Legends in Ink"
    assert meta["descricao"].startswith("A bride drowned in the river")
    assert "mayanmar" not in meta["descricao"].casefold()
    assert meta["hashtags"] == ["#LegendsInInk", "#FolkloreHorror",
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
        f"{FALLBACK_CHARRO} | Legends in Ink")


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
        " | Legends in Ink")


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
        "The Rider Who Pays in Gold | Legends in Ink")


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
        'El Charro Negro "New narrated version" | Legends in Ink')
    assert not verificar._checar_post_proprio(copiado).ok


def test_post_proprio_aceita_a_hashtag_da_entidade_citada_na_fala(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "chupacabra-na-fala", DESCRICAO_CHUPACABRA,
                      FALA_CHUPACABRA)
    _, roteiro = _montar(raiz, "chupacabra-na-fala", monkeypatch,
                         _resposta("The Goats Drained in the Night"))

    assert roteiro["metadados"]["hashtags"] == [
        "#LegendsInInk", "#FolkloreHorror", "#ScaryStories", "#Chupacabra"]
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_post_proprio_reprova_hashtag_do_viral_mesmo_com_entidade_na_fala(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "chupacabra-e-roulette", DESCRICAO_CHUPACABRA,
                      FALA_CHUPACABRA)
    _, roteiro = _montar(raiz, "chupacabra-e-roulette", monkeypatch,
                         _resposta("The Goats Drained in the Night"))
    copiado = json.loads(json.dumps(roteiro))
    copiado["metadados"]["hashtags"] = [
        "#LegendsInInk", "#FolkloreHorror", "#ScaryStories", "#NightmareRoulette"]

    checagem = verificar._checar_post_proprio(copiado)
    assert not checagem.ok
    assert "#NightmareRoulette" in checagem.valor


def test_post_proprio_reprova_hashtag_de_entidade_fora_da_fala(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "chupacabra-fora-da-fala", DESCRICAO_CHUPACABRA,
                      FALA_CHARRO)
    _, roteiro = _montar(raiz, "chupacabra-fora-da-fala", monkeypatch,
                         _resposta("The Rider Who Pays in Gold"))
    copiado = json.loads(json.dumps(roteiro))
    copiado["metadados"]["hashtags"] = [
        "#LegendsInInk", "#FolkloreHorror", "#ScaryStories", "#Chupacabra"]
    assert "chupacabra" not in " ".join(
        cena["fala"] for cena in copiado["cenas"]).casefold()

    checagem = verificar._checar_post_proprio(copiado)
    assert not checagem.ok
    assert "#Chupacabra" in checagem.valor


def test_montar_roteiro_nao_gera_hashtag_de_entidade_so_na_descricao_ou_tela(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    pasta = _criar_referencia(raiz, "chupacabra-so-na-tela",
                              DESCRICAO_CHUPACABRA, FALA_MYANMAR)
    sb_path = pasta / "storyboard.json"
    sb = json.loads(sb_path.read_text(encoding="utf-8"))
    sb["tomadas"][0]["texto_tela"] = "Chupacabra"
    sb_path.write_text(json.dumps(sb), encoding="utf-8")

    _, roteiro = _montar(raiz, "chupacabra-so-na-tela", monkeypatch,
                         _resposta("The Bride Under the River"))

    assert roteiro["metadados"]["hashtags"] == [
        "#LegendsInInk", "#FolkloreHorror", "#ScaryStories"]
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_post_proprio_aceita_hashtag_de_entidade_multipalavra_na_fala(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    descricao = "Midnight rider on the road #charronegro #nightmareroulette"
    _criar_referencia(raiz, "charro-multipalavra", descricao, FALA_CHARRO)
    _, roteiro = _montar(raiz, "charro-multipalavra", monkeypatch,
                         _resposta("The Rider Who Pays in Gold"))

    assert roteiro["metadados"]["hashtags"] == [
        "#LegendsInInk", "#FolkloreHorror", "#ScaryStories", "#CharroNegro"]
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


@pytest.mark.parametrize("cenas", ["__ausente__", None, "Chupacabra", {"fala": "Chupacabra"}])
def test_post_proprio_sem_cenas_validas_nao_quebra_e_reprova_tag_do_viral(cenas):
    roteiro = {
        "modo": "modelado",
        "referencia": {"descricao": DESCRICAO_CHUPACABRA},
        "metadados": {
            "titulo_post": "The Goats Drained in the Night | Legends in Ink",
            "descricao": "A farmer found his goats drained before dawn.",
            "hashtags": ["#LegendsInInk", "#FolkloreHorror",
                         "#ScaryStories", "#Chupacabra"],
        },
    }
    if cenas != "__ausente__":
        roteiro["cenas"] = cenas

    checagem = verificar._checar_post_proprio(roteiro)
    assert not checagem.ok
    assert "#Chupacabra" in checagem.valor


# Casos reais de producao (26-27/11/2026): a fala 1 repete trechos da legenda
# do criador, fazendo `post_proprio` reprovar quando `metadados["descricao"]`
# copia a fala 1 sem validar contra `referencia.descricao`.
DESCRICAO_SISIMITE = (
    "SOMETHING TOOK THEM. 🇭🇳 In the mountains of Honduras, babies were "
    "mysteriously disappearing from their hammocks. One mother set a "
    "terrifying trap using a doll filled with ashes. The trail led the "
    "villagers to a cave… and something monstrous hiding inside. They "
    "called it El Sisimite. But even after discovering the creature, the "
    "missing children were never found. Would you have followed the ash "
    "trail?  #ElSisimite #Honduras #HorrorTok #ScaryStories #Folklore"
)
FALA_SISIMITE = (
    "In the mountains of Honduras babies began disappearing from their "
    "hammocks, one after another. No one knew what was taking them until "
    "one mother decided to set a trap. She made a doll the size of a "
    "sleeping baby, filled it with ashes wrapped it in blankets, and cut "
    "a tiny hole underneath."
)
DESCRICAO_MAE_NAK = (
    "If Your Wife Is Waiting With Your Baby… DON'T ASK HOW SHE SURVIVED 🇹🇭 "
    "Mak came home from war to his wife and baby. But they had both died "
    "in childbirth, and she would kill anyone who told him. Would you stay "
    "if you found out? #scarystories #folklore #horrortok #maenak #thailand "
)
FALA_MAE_NAK = (
    "In Thailand, if you come home after a long time away and your wife is "
    "waiting with your baby in her arms don't ask how she survived because "
    "some answers you can never take back. They call her Mae Nak a young "
    "wife from Phra Khanong by a quiet canal in old Bangkok. They say her "
    "husband, Mak was sent away to war while she was pregnant."
)


@pytest.mark.parametrize("identificador,descricao_viral,fala,titulo", [
    ("7711599379756420383", DESCRICAO_SISIMITE, FALA_SISIMITE,
     "The Ash Doll That Exposed El Sisimite"),
    ("7709218119461473550", DESCRICAO_MAE_NAK, FALA_MAE_NAK,
     "A Soldier's Ghostly Homecoming"),
])
def test_fallback_descricao_nao_repete_descricao_do_viral(
        tmp_path, identificador, descricao_viral, fala, titulo):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, identificador, descricao_viral, fala)
    ref = _referencia(raiz, identificador)

    roteiro = modelado.montar_roteiro(ref, [], titulo=titulo)
    descricao = roteiro["metadados"]["descricao"]

    assert descricao
    assert len(descricao) <= modelado.DESCRICAO_MAX
    assert not modelado._repete_descricao(descricao, descricao_viral)
    assert roteiro["metadados"]["folklore_note"] == descricao
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_cultura_e_trocas_usa_descricao_propria_do_llm_e_reusa_na_retomada(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "7711599379756420383", DESCRICAO_SISIMITE, FALA_SISIMITE)
    ref = _referencia(raiz, "7711599379756420383")
    descricao_llm = (
        "A grieving mother crafts a decoy to expose what stalks the mountain "
        "cabins at night. What waits at the end of the trail is far worse "
        "than any bandit."
    )
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "generica",
        "nomes_inventados": [],
        "titulo": "The Ash Doll That Exposed El Sisimite",
        "descricao": descricao_llm,
    }))

    salvas = modelado.trocas_salvas(ref, lambda: modelado.cultura_e_trocas(
        modelado.texto_da_referencia(ref), False, referencia_id=ref["id"],
        evidencia=modelado.evidencia_da_referencia(ref),
        descricao=ref["descricao"]))
    assert salvas["descricao"] == descricao_llm

    # Retomada le trocas.json sem chamar o LLM de novo.
    salvas_retomada = modelado.trocas_salvas(
        ref, lambda: pytest.fail("chamou o LLM na retomada"))
    roteiro = modelado.montar_roteiro(
        ref, salvas_retomada["trocas"], cultura=salvas_retomada["cultura"],
        titulo=salvas_retomada.get("titulo"),
        descricao=salvas_retomada.get("descricao"))

    assert roteiro["metadados"]["descricao"] == descricao_llm
    assert roteiro["metadados"]["folklore_note"] == descricao_llm
    assert verificar._checar_post_proprio(roteiro).ok


@pytest.mark.parametrize("descricao_ruim", [
    "",
    "D" * 301,
    "In the mountains of Honduras babies vanished from their hammocks.",
    "A chilling tale from the mountains #folklore",
    ["A ghost story."],
    True,
    "A chilling tale from the mountains 👻",
    "A chilling tale told by @creator on a dark road.",
])
def test_descricao_invalida_do_llm_cai_no_fallback_sem_repetir_viral(
        tmp_path, monkeypatch, descricao_ruim):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "sisimite-ruim", DESCRICAO_SISIMITE, FALA_SISIMITE)
    ref = _referencia(raiz, "sisimite-ruim")
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "generica",
        "nomes_inventados": [],
        "titulo": "The Ash Doll That Exposed El Sisimite",
        "descricao": descricao_ruim,
    }))

    salvas = modelado.trocas_salvas(ref, lambda: modelado.cultura_e_trocas(
        modelado.texto_da_referencia(ref), False, referencia_id=ref["id"],
        evidencia=modelado.evidencia_da_referencia(ref),
        descricao=ref["descricao"]))
    assert "descricao" not in salvas

    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"), descricao=salvas.get("descricao"))
    assert verificar._checar_post_proprio(roteiro).ok


def test_fallback_descricao_quando_todas_as_frases_repetem_o_viral(tmp_path):
    raiz = tmp_path / "dados"
    fala = (
        "Every midnight the lantern floats above the flooded bridge. "
        "Nobody crosses the wooden planks after the bell strikes twelve. "
        "Those who answer the whisper vanish before sunrise."
    )
    _criar_referencia(raiz, "tudo-repetido", fala, fala)
    ref = _referencia(raiz, "tudo-repetido")

    roteiro = modelado.montar_roteiro(ref, [], titulo="The Lantern Over the Water")
    descricao = roteiro["metadados"]["descricao"]

    assert descricao
    assert len(descricao) <= modelado.DESCRICAO_MAX
    assert not modelado._repete_descricao(descricao, fala)
    assert verificar._checar_post_proprio(roteiro).ok


# Caso real de producao (01/12/2026): o titulo do LLM repetiu a descricao do
# criador e o reserva (1a fala) tambem; o verificar reprovou o post proprio.
DESCRICAO_SIGUANABA = (
    "SHE NEVER SHOWED HER FACE. 🇸🇻 In El Salvador, men were warned about a "
    "beautiful woman who appeared near rivers at night. Those who followed "
    "her would discover something terrifying hiding beneath her l"
)
FALA_SIGUANABA = (
    "In El Salvador, men were warned about a beautiful woman waiting beside "
    "rivers at night. Her long black hair covered her face, and those who "
    "followed her sometimes never found the road home. They call her La "
    "Siguanaba."
)


def test_titulo_reserva_do_caso_real_siguanaba_nao_repete_o_viral(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "siguanaba", DESCRICAO_SIGUANABA, FALA_SIGUANABA)

    _, roteiro = _montar(
        raiz, "siguanaba", monkeypatch,
        # O LLM devolveu um titulo que copia a descricao do criador.
        _resposta("In El Salvador, men were warned about a beautiful woman"))

    assert roteiro["titulo"] == "Her long black hair covered her face"
    assert roteiro["gancho_tela"]["texto"].startswith("In El Salvador")
    assert not modelado._repete_descricao(
        roteiro["titulo"], DESCRICAO_SIGUANABA)
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor
    assert checagem.estado == "PASS"


def test_titulo_reserva_considera_marca_do_canal_na_fronteira_com_descricao(
        tmp_path):
    raiz = tmp_path / "dados"
    descricao = (
        "Scary urban legends in Mexico. "
        "In the dark woods, a shadow waited beside the bridge."
    )
    fala = (
        "In the dark woods, a shadow waited beside the bridge. "
        "The stories are urban. Nobody returned."
    )
    _criar_referencia(raiz, "fronteira-marca", descricao, fala)
    ref = _referencia(raiz, "fronteira-marca")

    roteiro = modelado.montar_roteiro(
        ref, [], titulo="In the dark woods, a shadow waited")

    assert roteiro["titulo"] == "Nobody returned."
    assert roteiro["metadados"]["titulo_post"] == (
        "Nobody returned. | Legends in Ink")
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_titulo_reserva_cai_em_frase_fixa_sem_duplicar_marca(tmp_path):
    raiz = tmp_path / "dados"
    fala = (
        "Every midnight the lantern floats above the flooded bridge. "
        "Nobody crosses the wooden planks after the bell strikes twelve. "
        "Those who answer the whisper vanish before sunrise."
    )
    # A propria descricao tambem bloqueia "A Dark Folklore Tale" para testar
    # que o fallback avanca sem duplicar "Legends in Ink".
    descricao = f"{fala} A Dark Folklore Tale."
    _criar_referencia(raiz, "tudo-repetido-fixa", descricao, fala)
    ref = _referencia(raiz, "tudo-repetido-fixa")

    roteiro = modelado.montar_roteiro(
        ref, [], titulo="Every midnight the lantern floats")

    assert roteiro["titulo"] == "Folklore Retelling"
    assert roteiro["metadados"]["titulo_post"] == (
        "Folklore Retelling | Legends in Ink")
    assert roteiro["metadados"]["titulo_post"].count("Legends in Ink") == 1
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_titulo_reserva_cai_no_nome_da_entidade_quando_todas_as_frases_repetem(
        tmp_path):
    raiz = tmp_path / "dados"
    descricao = (
        "In the mountains of Honduras babies vanished from their hammocks at "
        "night. The villagers blamed the Chupacabra and stopped walking after "
        "dark. Nobody has ever seen it and lived to tell."
    )
    _criar_referencia(raiz, "tudo-repetido-entidade", descricao, descricao)
    ref = _referencia(raiz, "tudo-repetido-entidade")

    roteiro = modelado.montar_roteiro(
        ref, [], titulo="In the mountains of Honduras babies vanished")

    assert roteiro["titulo"] == "The legend of Chupacabra"
    assert not modelado._repete_descricao(roteiro["titulo"], descricao)
    checagem = verificar._checar_post_proprio(roteiro)
    assert checagem.ok, checagem.valor


def test_titulo_reserva_sem_descricao_do_viral_mantem_a_primeira_frase(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "sem-descricao", "", FALA_CHARRO)
    ref = _referencia(raiz, "sem-descricao")

    roteiro = modelado.montar_roteiro(ref, [])

    assert roteiro["titulo"] == FALLBACK_CHARRO
    assert roteiro["metadados"]["titulo_post"] == (
        f"{FALLBACK_CHARRO} | Legends in Ink")


@pytest.mark.parametrize("invalida", [
    ["A ghost story."],
    True,
    123,
    {"texto": "A ghost story."},
    "A chilling tale in the fog 👻",
    "In the hills of Honduras 🇭🇳 a shadow waits.",
    "A chilling tale told by @creator on the road.",
])
def test_descricao_valida_recusa_nao_string_emoji_e_handle(invalida):
    assert modelado._descricao_valida(invalida, DESCRICAO_SISIMITE) is None


def test_descricao_do_llm_com_nome_trocado_nao_vaza_no_turno_novo(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    fala = (
        "Lalo walked alone down the dusty road at midnight. "
        "He heard a sharp whistle behind the dry trees. "
        "Nobody in the village ever saw Lalo again."
    )
    descricao_viral = "Scary Mexican legend from the hills #folklore #horrortok"
    _criar_referencia(raiz, "lalo-turno-novo", descricao_viral, fala)
    ref = _referencia(raiz, "lalo-turno-novo")
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lalo"],
        "titulo": "The Whistle on the Midnight Road",
        "descricao": "Lalo hears a strange whistle on the midnight road.",
    }))

    salvas = modelado.trocas_salvas(ref, lambda: modelado.cultura_e_trocas(
        modelado.texto_da_referencia(ref), False, referencia_id=ref["id"],
        evidencia=modelado.evidencia_da_referencia(ref),
        descricao=ref["descricao"]))
    assert any(t["de"] == "Lalo" for t in salvas["trocas"])
    assert "descricao" not in salvas

    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"), descricao=salvas.get("descricao"))
    substituto = next(t["para"] for t in salvas["trocas"] if t["de"] == "Lalo")

    assert substituto in roteiro["cenas"][0]["fala"]
    assert "lalo" not in roteiro["metadados"]["descricao"].casefold()
    assert "lalo" not in roteiro["metadados"]["folklore_note"].casefold()
    assert verificar._checar_post_proprio(roteiro).ok


def test_retomada_com_trocas_json_contendo_nome_trocado_na_descricao_nao_vaza(
        tmp_path):
    raiz = tmp_path / "dados"
    fala = (
        "Lalo walked alone down the dusty road at midnight. "
        "He heard a sharp whistle behind the dry trees. "
        "Nobody in the village ever saw Lalo again."
    )
    descricao_viral = "Scary Mexican legend from the hills #folklore #horrortok"
    pasta = _criar_referencia(raiz, "lalo-retomada", descricao_viral, fala)
    (pasta / "trocas.json").write_text(json.dumps({
        "cultura": "mexicana",
        "trocas": [{"de": "Lalo", "para": "Juan"}],
        "titulo": "The Whistle on the Midnight Road",
        "descricao": "Lalo hears a strange whistle on the midnight road.",
    }), encoding="utf-8")
    ref = _referencia(raiz, "lalo-retomada")

    salvas = modelado.trocas_salvas(
        ref, lambda: pytest.fail("chamou o LLM na retomada"))
    roteiro = modelado.montar_roteiro(
        ref, salvas["trocas"], cultura=salvas["cultura"],
        titulo=salvas.get("titulo"), descricao=salvas.get("descricao"))

    assert "Juan" in roteiro["cenas"][0]["fala"]
    assert "lalo" not in roteiro["metadados"]["descricao"].casefold()
    assert "Juan" in roteiro["metadados"]["descricao"]
    assert roteiro["metadados"]["folklore_note"] == roteiro["metadados"]["descricao"]
    assert verificar._checar_post_proprio(roteiro).ok
