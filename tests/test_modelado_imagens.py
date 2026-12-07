"""Reescrita de imagens do roteiro modelado pela fala e travas deterministicas."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from dramamuse import (capa, cli, estilo_xilogravura, llm, minimax, modelado,
                       pipeline, referencias, temas, verificar)


def _criar_referencia(raiz: Path, identificador: str = "viral-1",
                      frases: list[dict] | None = None,
                      tomadas: list[dict] | None = None,
                      duracao_s: float | None = None) -> dict:
    pasta = raiz / "referencias" / identificador
    pasta.mkdir(parents=True, exist_ok=True)
    frases = frases or [
        {"inicio_s": 0.0, "fim_s": 6.0,
         "texto": "In Ireland, Stingy Jack wandered through the dark fields."},
        {"inicio_s": 6.0, "fim_s": 12.0,
         "texto": "Lalo warned him never to make a deal with shadows."},
    ]
    tomadas = tomadas or [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao",
         "assunto": "museum display", "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "A historic carved turnip head displayed in a museum case"},
        {"inicio_s": 3.0, "fim_s": 6.0, "tipo": "ilustracao",
         "assunto": "sepia children", "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "An old sepia-toned photograph of children holding a lantern"},
        {"inicio_s": 6.0, "fim_s": 12.0, "tipo": "ilustracao",
         "assunto": "man warning", "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "A pale villager pointing down a misty lane"},
    ]
    duracao = float(duracao_s or max(frases[-1]["fim_s"], tomadas[-1]["fim_s"]))
    storyboard = referencias.normalizar_storyboard(
        {"tomadas": tomadas, "estilo": "woodcut", "narrador_em_camera": False},
        duracao,
    )
    assert storyboard is not None
    meta = {
        "id": identificador,
        "plataforma": "tiktok",
        "url": f"https://www.tiktok.com/@autor/video/{identificador}",
        "autor": "autor",
        "views": 100_000,
        "duracao_s": duracao,
        "publicado_em": "2026-01-01",
        "descricao": "Old folk tale",
        "coletado_em": "2026-11-19T00:00:00+00:00",
    }
    (pasta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(frases), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps(storyboard), encoding="utf-8")
    (pasta / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    return {
        **meta,
        "pasta": str(pasta),
        "meta": str(pasta / "meta.json"),
        "frases": str(pasta / "frases.json"),
        "storyboard": str(pasta / "storyboard.json"),
        "transcricao": str(pasta / "transcricao.vtt"),
    }


def _roteiro_exemplo(tmp_path: Path) -> tuple[dict, dict]:
    ref = _criar_referencia(tmp_path / "dados")
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "Lalo", "para": "Andres"}], cultura="india", titulo="The Lantern Bargain")
    return ref, roteiro


# --- 1. Travas deterministicas (problemas_da_descricao) ----------------------


@pytest.mark.parametrize("descricao", [
    "",
    "   ",
    "woodcut style",
    "in black, off-white and red woodcut style, Indian people and setting"
    + modelado.SUFIXO_IMAGEM,
    "a small ghost" + modelado.SUFIXO_IMAGEM,
    "rendered in woodcut art with red accents" + modelado.SUFIXO_IMAGEM,
])
def test_trava_sem_assunto_reprova(descricao):
    problemas = modelado.problemas_da_descricao(descricao)
    assert any("sem assunto" in p for p in problemas), problemas


@pytest.mark.parametrize("termo,descricao", [
    ("photograph", "An old photograph of a cabin in the woods"),
    ("photo", "A faded photo lying on a wooden table"),
    ("sepia", "A sepia village street under heavy mist"),
    ("vintage photo", "A vintage photo of two farmers by a barn"),
    ("museum", "A carved mask inside a quiet museum hall"),
    ("display case", "A rusty iron key inside a glass display case"),
    ("exhibit", "An ancient bone relic on exhibit under lights"),
    ("screenshot", "A grainy screenshot of a forest clearing"),
    ("screen", "A glowing screen illuminating a dark bedroom"),
    ("poster", "A torn carnival poster nailed to a dead tree"),
    ("map", "A weathered parchment map spread on an oak table"),
    ("diagram", "An anatomical diagram of a human hand"),
    ("infographic", "A historical infographic of village folklore"),
    ("dark background", "A lone figure against a dark background"),
    ("black background", "A glowing turnip against a pitch-black background"),
    ("blank", "A blank stone wall at the end of a narrow alley"),
])
def test_trava_documentario_reprova_todos_os_termos(termo, descricao):
    problemas = modelado.problemas_da_descricao(descricao + modelado.SUFIXO_IMAGEM)
    assert any("documentario" in p for p in problemas), (termo, problemas)


@pytest.mark.parametrize("termo,descricao", [
    ("text", "Closed wooden doors covered in glowing foreign text"),
    ("writing", "A stone pillar covered in strange ancient writing"),
    ("written", "A torn parchment with curses written across it"),
    ("handwritten", "A yellowed handwritten note pinned to a wooden door"),
    ("handwriting", "Crooked dark handwriting smeared along a cellar wall"),
    ("manuscript", "A tattered medieval manuscript lying on a candlelit desk"),
    ("letters", "A wooden sign with carved letters hanging by a gate"),
    ("words", "A hand tracing glowing words onto a doorway"),
    ("script", "An old scroll covered in delicate script"),
    ("inscription", "A stone tombstone bearing a faded inscription"),
    ("sign", "A crooked wooden sign at a misty crossroads"),
    ("signage", "Rusty village signage swaying in the night wind"),
    ("chalk writing", "A dark doorway marked with white chalk writing"),
    ("calligraphy", "An ink brush painting dark calligraphy on paper"),
    ("newspaper", "A folded newspaper lying on wet cobblestones"),
    ("book cover title", "A leather book showing a gilded book cover title"),
    ("label", "An apothecary glass bottle with a paper label"),
])
def test_trava_escrita_reprova_todos_os_termos(termo, descricao):
    problemas = modelado.problemas_da_descricao(descricao + modelado.SUFIXO_IMAGEM)
    assert any("escrita" in p for p in problemas), (termo, problemas)


@pytest.mark.parametrize("termo,descricao", [
    ("smartphone", "A teenager staring at his smartphone in a dark bedroom"),
    ("phone", "A trembling hand holding an old phone in the dark"),
    ("cellphone", "A glowing cellphone resting beside a bedside lamp"),
    ("laptop", "A tired student leaning over an open laptop at midnight"),
    ("tablet", "A cracked tablet lying on a dusty wooden floor"),
    ("app", "A glowing map app lighting up a quiet hallway"),
    ("notification", "A sudden red notification flashing on a bedside table"),
    ("selfie", "Two hikers posing for a night selfie beside fog"),
    ("texting", "A nervous passenger texting in the back seat at dusk"),
    ("text message", "A frantic text message lighting a dark room"),
    ("screen", "A bright glowing screen illuminating a dark bedroom"),
])
def test_trava_celular_tela_reprova_todos_os_termos(termo, descricao):
    problemas = modelado.problemas_da_descricao(descricao + modelado.SUFIXO_IMAGEM)
    assert any("celular/tela" in p for p in problemas), (termo, problemas)


def test_prompt_reescrever_imagens_proibe_celular_e_tela():
    prompt = modelado.PROMPT_REESCREVER_IMAGENS.casefold()
    for termo in ("smartphone", "phone", "cellphone", "laptop", "tablet",
                  "app", "notification", "selfie", "screen"):
        assert termo in prompt, termo


@pytest.mark.parametrize("descricao", [
    "A lonely road under a giant pale moon at night" + modelado.SUFIXO_IMAGEM,
    "A woman behind a shoji screen with lantern light" + modelado.SUFIXO_IMAGEM,
    "A woman behind a shoji-screen with lantern light" + modelado.SUFIXO_IMAGEM,
    "A painted folding-screen standing beside a lantern" + modelado.SUFIXO_IMAGEM,
    "A shadowy corridor divided by a paper-screen panel" + modelado.SUFIXO_IMAGEM,
    "A wooden screen door creaking open in the dark" + modelado.SUFIXO_IMAGEM,
    "A wooden screen-door creaking open in the dark" + modelado.SUFIXO_IMAGEM,
    "An elderly woman sleeping in a bed under a wool blanket, Indian people and setting"
    + modelado.SUFIXO_IMAGEM,
    "A dark leather-bound holy book with a metal cross on the cover"
    + modelado.SUFIXO_IMAGEM,
    "A pale apparition with blank eyes peering through the mist" + modelado.SUFIXO_IMAGEM,
    "A silent villager holding a blank stare in candlelight" + modelado.SUFIXO_IMAGEM,
    "A motionless guest with a blank expression at the doorway" + modelado.SUFIXO_IMAGEM,
    "A pale figure with a blank face watching from the window" + modelado.SUFIXO_IMAGEM,
    "An antique four-poster bed draped in dark heavy curtains" + modelado.SUFIXO_IMAGEM,
    "An abandoned mountain village with no sign of life at night" + modelado.SUFIXO_IMAGEM,
    "A trembling priest making the sign of the cross by the gate" + modelado.SUFIXO_IMAGEM,
    "An ornate iron gate with intricate design in cold moonlight" + modelado.SUFIXO_IMAGEM,
    "A lone railway lantern casting a faint red signal in fog" + modelado.SUFIXO_IMAGEM,
    "A hooded traveler walking towards an abandoned chapel at dusk" + modelado.SUFIXO_IMAGEM,
    "Two rusted iron swords crossed above a dark stone hearth" + modelado.SUFIXO_IMAGEM,
    "A weathered woman touching a rough textured stone wall at dusk"
    + modelado.SUFIXO_IMAGEM,
])
def test_trava_aprova_cenas_limpas_excecoes_e_falsos_positivos(descricao):
    assert modelado.problemas_da_descricao(descricao) == []


def test_limpar_trecho_e_descricao_segura_removem_celular_e_exigem_assunto_puro():
    trecho_celular = "A teenager staring at his smartphone in a dark bedroom"
    limpo = modelado._limpar_trecho_para_fallback(trecho_celular)
    assert "smartphone" not in limpo.casefold()
    segura = modelado._descricao_segura(trecho_celular, cultura="india")
    assert modelado.problemas_da_descricao(segura) == []
    assert "smartphone" not in segura.casefold()

    # Menos de MIN_PALAVRAS_ASSUNTO no resumo puro (apos remover termos proibidos)
    # cai no fallback fixo, sem depender de ", dramatic scene" para passar.
    curta = modelado._descricao_segura("Only two words", cultura="india")
    assert modelado._FALLBACK_CENA in curta
    assert "Only two" not in curta
    assert modelado.problemas_da_descricao(curta) == []

    so_tela = modelado._descricao_segura("his smartphone screen", cultura="india")
    assert modelado._FALLBACK_CENA in so_tela
    assert modelado.problemas_da_descricao(so_tela) == []

    for cenario in (
        "A woman behind a shoji-screen, lantern light",
        "A painted folding-screen in the hallway",
        "A wooden screen-door creaking at night",
    ):
        assert modelado._sem_tela(cenario) == cenario


def test_trava_repetida_normalizada():
    anterior = (
        "A tall cloaked figure standing in a misty hallway, Indian people and setting"
        + modelado.SUFIXO_IMAGEM)
    repetida = "a tall cloaked figure standing in a misty hallway."
    problemas = modelado.problemas_da_descricao(repetida, anterior=anterior)
    assert any("repetida" in p for p in problemas)


@pytest.mark.parametrize("descricao,esperado", [
    ("A historic carved turnip head displayed in a museum case" + modelado.SUFIXO_IMAGEM,
     "documentario"),
    ("An old sepia-toned photograph of children holding a primitive jack-o-lantern"
     + modelado.SUFIXO_IMAGEM, "documentario"),
    ("An old vintage photograph of two children wearing creepy rustic masks"
     + modelado.SUFIXO_IMAGEM, "documentario"),
    ("A completely dark background scene" + modelado.SUFIXO_IMAGEM, "documentario"),
    ("in black, off-white and red woodcut style, Indian people and setting"
     + modelado.SUFIXO_IMAGEM, "sem assunto"),
    ("A dark silhouette of a figure standing outside closed wooden double doors with "
     "glowing foreign text, Indian people and setting" + modelado.SUFIXO_IMAGEM,
     "escrita"),
    ("A hand using chalk to write words in an Indian script on a dark wooden door surface, "
     "Indian people and setting" + modelado.SUFIXO_IMAGEM, "escrita"),
    ("A tall dark figure standing in a hallway facing a door with chalk writing, then "
     "turning away to walk down the corridor, Indian people and setting"
     + modelado.SUFIXO_IMAGEM, "escrita"),
])
def test_trava_marca_os_exemplos_reais_dos_episodios(descricao, esperado):
    problemas = modelado.problemas_da_descricao(descricao)
    assert any(esperado in p for p in problemas), (descricao, problemas)


# --- 2. reescrever_imagens ---------------------------------------------------


def test_reescrever_imagens_aplica_uma_chamada_sem_mutar_e_atualiza_frame0(tmp_path, monkeypatch):
    ref, original = _roteiro_exemplo(tmp_path)
    copia_antes = copy.deepcopy(original)
    chamadas: list[list[dict]] = []

    def fake_llm(mensagens, **_kw):
        chamadas.append(mensagens)
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Stingy Jack walking alone across dark misty fields at night"},
                {"n": 2, "descricao": "Stingy Jack glancing back toward twisted trees under moonlight"},
                {"n": 3, "descricao": "Andres raising a hand in warning on a lantern-lit village path"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)

    assert len(chamadas) == 1
    assert original == copia_antes
    prompt = chamadas[0][0]["content"]
    assert "india" in prompt.lower()
    assert "Lalo -> Andres" in prompt
    assert "In Ireland, Stingy Jack" in prompt
    assert "Andres warned him" in prompt
    assert "1." in prompt and "2." in prompt and "3." in prompt
    assert "A historic carved turnip head displayed in a museum case" in prompt

    img1 = novo["cenas"][0]["imagens"][0]
    img2 = novo["cenas"][0]["imagens"][1]
    img3 = novo["cenas"][1]["imagens"][0]
    assert img1["descricao"] == (
        "Stingy Jack walking alone across dark misty fields at night"
        ", Indian people and setting" + modelado.SUFIXO_IMAGEM)
    assert img2["descricao"].startswith("Stingy Jack glancing back")
    assert img3["descricao"].startswith("Andres raising a hand in warning")
    assert img1["ancora"] == original["cenas"][0]["imagens"][0]["ancora"]
    assert img1["negativo"] == original["cenas"][0]["imagens"][0]["negativo"]
    assert img1["enquadramento"] == "wide"
    assert img1["personagens"] == ""
    assert novo["gancho_tela"]["imagem_frame0"] == (
        "Stingy Jack walking alone across dark misty fields at night, Indian people and setting")
    assert modelado.conferir_literal(ref, novo) is None


def test_reescrever_imagens_fallback_na_original_ou_na_segura(tmp_path, monkeypatch, capsys):
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "Only two words could hold the doorway shut tonight."},
            {"inicio_s": 6.0, "fim_s": 12.0,
             "texto": "A pale traveler waited outside the wooden gate."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 6.0, "tipo": "ilustracao",
             "assunto": "museum", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "A carved wooden door inside a museum display case"},
            {"inicio_s": 6.0, "fim_s": 12.0, "tipo": "ilustracao",
             "assunto": "traveler", "enquadramento": "medium", "texto_tela": "",
             "prompt_imagem": "A pale traveler standing outside a wooden village gate"},
            {"inicio_s": 12.0, "fim_s": 13.0, "tipo": "ilustracao",
             "assunto": "lane", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "A winding dirt path at midnight"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [], cultura="india")
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A door covered in glowing text and letters"},
            {"n": 2, "descricao": "An old photograph of a wooden gate"},
        ]
    }))

    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    d2 = novo["cenas"][1]["imagens"][0]["descricao"]

    # Imagem 1: LLM falhou (text/letters) e original falhou (museum/display case) -> segura da fala
    assert d1 != roteiro["cenas"][0]["imagens"][0]["descricao"]
    assert "museum" not in d1.casefold()
    assert "doorway" in d1.casefold()
    assert "Indian people and setting" in d1
    assert d1.endswith(modelado.SUFIXO_IMAGEM)
    assert modelado.problemas_da_descricao(d1) == []

    # Imagem 2: LLM falhou (photograph), original passou -> manteve a original
    assert d2 == roteiro["cenas"][1]["imagens"][0]["descricao"]
    assert modelado.problemas_da_descricao(d2, anterior=d1) == []

    # Nenhuma descricao do LLM aproveitada -> avisa e nao envenena o cache
    assert "aviso:" in capsys.readouterr().out.lower()
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()


def test_reescrever_imagens_corrige_duplicada_consecutiva(tmp_path, monkeypatch):
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "She crossed the dark hallway toward the wooden door."},
            {"inicio_s": 6.0, "fim_s": 12.0,
             "texto": "She reached for the iron latch in the shadows."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 6.0, "tipo": "ilustracao",
             "assunto": "hallway", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "An old photograph of an empty hallway"},
            {"inicio_s": 6.0, "fim_s": 12.0, "tipo": "ilustracao",
             "assunto": "latch", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "A museum photo of a rusty iron latch"},
            {"inicio_s": 12.0, "fim_s": 13.0, "tipo": "ilustracao",
             "assunto": "courtyard", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "A misty courtyard beyond the gate"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [])
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A ghostly woman walking down a dark hallway"},
            {"n": 2, "descricao": "A ghostly woman walking down a dark hallway"},
        ]
    }))

    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    d2 = novo["cenas"][1]["imagens"][0]["descricao"]
    assert d1 != d2
    assert modelado.problemas_da_descricao(d1) == []
    assert modelado.problemas_da_descricao(d2, anterior=d1) == []


def test_reescrever_imagens_mantem_cartela_intocada(tmp_path, monkeypatch):
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "Andres heard the whistle behind the wooden door."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 2.0, "tipo": "ilustracao",
             "assunto": "door", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "A dark wooden door in a village house"},
            {"inicio_s": 2.0, "fim_s": 4.0, "tipo": "cartela_texto",
             "assunto": "card", "enquadramento": "wide", "texto_tela": "Lalo knew",
             "prompt_imagem": "on-screen text card"},
            {"inicio_s": 4.0, "fim_s": 6.0, "tipo": "ilustracao",
             "assunto": "shadow", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "A tall shadow outside the window"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}])
    cartela_antes = copy.deepcopy(roteiro["cenas"][0]["imagens"][1])
    prompts: list[str] = []

    def fake_llm(mensagens, **_kw):
        prompts.append(mensagens[0]["content"])
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Andres pressing his ear against a dark wooden door"},
                {"n": 2, "descricao": "A towering shadow creeping past a shuttered window"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)

    assert "on-screen text card" not in prompts[0]
    assert "3." not in prompts[0]
    assert novo["cenas"][0]["imagens"][1] == cartela_antes
    assert novo["cenas"][0]["imagens"][0]["descricao"].startswith("Andres pressing his ear")
    assert novo["cenas"][0]["imagens"][2]["descricao"].startswith("A towering shadow creeping")


@pytest.mark.parametrize("resposta", [
    "nao e json",
    '{"cultura": "generica"}',
    '{"imagens": "invalido"}',
    '{"imagens": []}',
    '{"imagens": [{"n": 1, "description": "A misty village road at night"}]}',
])
def test_reescrever_imagens_resposta_invalida_ou_vazia_aplica_fallback_sem_cache(
        tmp_path, monkeypatch, capsys, resposta):
    ref, original = _roteiro_exemplo(tmp_path)
    copia = copy.deepcopy(original)
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: resposta)

    novo = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)

    assert original == copia
    assert "aviso:" in capsys.readouterr().out.lower()
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()

    # Imagens 1 e 2 (museum / sepia photograph) recebem fallback seguro e passam nas travas
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    d2 = novo["cenas"][0]["imagens"][1]["descricao"]
    d3 = novo["cenas"][1]["imagens"][0]["descricao"]
    assert "museum" not in d1.casefold()
    assert "sepia" not in d2.casefold() and "photograph" not in d2.casefold()
    assert modelado.problemas_da_descricao(d1) == []
    assert modelado.problemas_da_descricao(d2, anterior=d1) == []
    # Imagem 3 era limpa no storyboard -> preservada
    assert d3 == original["cenas"][1]["imagens"][0]["descricao"]
    assert modelado.problemas_da_descricao(d3, anterior=d2) == []
    assert verificar._checar_descricoes_de_imagem(novo).ok is True


def test_mapa_imagens_por_n_so_aceita_n_inteiro_finito_e_descricao_str():
    resultado = modelado._mapa_imagens_por_n([
        {"n": True, "descricao": "ignored bool"},
        {"n": float("inf"), "descricao": "ignored inf"},
        {"n": float("-inf"), "descricao": "ignored neg inf"},
        {"n": float("nan"), "descricao": "ignored nan"},
        {"n": 1.5, "descricao": "ignored float"},
        {"n": "inf", "descricao": "ignored str inf"},
        {"n": 1, "description": "wrong key"},
        {"n": 1, "descricao": 123},
        {"n": 1, "descricao": ["list", "value"]},
        {"n": 1, "descricao": None},
        {"n": 1, "descricao": "   "},
        {"n": 1, "descricao": "A misty village road"},
        {"n": 1, "descricao": "Duplicate ignored"},
        {"n": 2.0, "descricao": "A lantern on damp stone"},
        {"n": " 3 ", "descricao": "A dark forest trail"},
    ])
    assert resultado == {
        1: "A misty village road",
        2: "A lantern on damp stone",
        3: "A dark forest trail",
    }


def test_reescrever_imagens_grava_cache_quando_ao_menos_uma_do_llm_e_usada(
        tmp_path, monkeypatch):
    ref, original = _roteiro_exemplo(tmp_path)
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "Stingy Jack walking across dark misty fields at night"},
            {"n": 2, "descricao": "An old vintage photo of children"},
        ]
    }))

    novo = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)
    assert novo["cenas"][0]["imagens"][0]["descricao"].startswith("Stingy Jack walking")
    assert (Path(ref["pasta"]) / modelado.IMAGENS_JSON).is_file()
    assert verificar._checar_descricoes_de_imagem(novo).ok is True


def test_reescrever_imagens_rejeita_smartphone_do_llm(tmp_path, monkeypatch, capsys):
    ref, original = _roteiro_exemplo(tmp_path)
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A teenager staring at his smartphone in a dark bedroom"},
            {"n": 2, "descricao": "A glowing lantern hovering above wet grass"},
            {"n": 3, "descricao": "Andres raising a hand down a foggy lane"},
        ]
    }))

    novo = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    assert "smartphone" not in d1.casefold()
    assert modelado.problemas_da_descricao(d1) == []
    assert verificar._checar_descricoes_de_imagem(novo).ok is True


def test_pasta_referencia_do_roteiro_rejeita_escape_e_exige_filho_direto(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz, "viral-1")
    fora = tmp_path / "fora"
    fora.mkdir()
    sub = Path(ref["pasta"]) / "sub"
    sub.mkdir()
    symlink = raiz / "referencias" / "atalho"
    symlink.symlink_to(fora)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))

    for ruim in ("", " ", ".", "..", "a..b", "../fora", "..\\fora", "viral-1/sub",
                 str(fora), "atalho", "viral-1\x00x"):
        roteiro = {"referencia": {"id": ruim}}
        assert modelado._pasta_referencia_do_roteiro(roteiro) is None, ruim

    # Campo `pasta` dentro do roteiro.json nunca pode apontar para fora da raiz
    assert modelado._pasta_referencia_do_roteiro(
        {"referencia": {"pasta": str(fora), "id": "../fora"}}) is None
    assert modelado._pasta_referencia_do_roteiro(
        {"referencia": {"pasta": str(fora)}}) is None

    assert modelado._pasta_referencia_do_roteiro(
        {"referencia": {"id": "viral-1"}}) == str(Path(ref["pasta"]).resolve())


def test_reescrever_imagens_usar_cache_false_nao_le_nem_grava_cache(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}], cultura="india")
    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": f"Stingy Jack walking through dark fields v{chamadas}"},
                {"n": 2, "descricao": f"Lantern light flickering over damp stones v{chamadas}"},
                {"n": 3, "descricao": f"Andres pointing down a foggy village path v{chamadas}"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    primeiro = modelado.reescrever_imagens(roteiro, dry_run=False, usar_cache=False)
    assert chamadas == 1
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()

    # Mesmo depois de gravar o cache, usar_cache=False ignora o cache existente
    com_cache = modelado.reescrever_imagens(roteiro, dry_run=False, usar_cache=True)
    assert chamadas == 2
    assert (Path(ref["pasta"]) / modelado.IMAGENS_JSON).is_file()

    sem_cache = modelado.reescrever_imagens(roteiro, dry_run=False, usar_cache=False)
    assert chamadas == 3
    assert sem_cache["cenas"][0]["imagens"][0]["descricao"] != com_cache["cenas"][0]["imagens"][0]["descricao"]
    assert primeiro["cenas"][0]["imagens"][0]["descricao"] != sem_cache["cenas"][0]["imagens"][0]["descricao"]


@pytest.mark.parametrize("mutacao", ["cultura", "trocas_de_nome", "ancora"])
def test_reescrever_imagens_cache_invalida_por_cultura_trocas_e_ancora(
        tmp_path, monkeypatch, mutacao):
    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}], cultura="india")
    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": f"Stingy Jack walking through fields attempt {chamadas}"},
                {"n": 2, "descricao": f"A carved turnip lantern glowing bright attempt {chamadas}"},
                {"n": 3, "descricao": f"Andres warning beside a foggy fence attempt {chamadas}"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    primeiro = modelado.reescrever_imagens(roteiro, dry_run=False)
    assert chamadas == 1

    alterado = copy.deepcopy(roteiro)
    if mutacao == "cultura":
        alterado["cultura"] = "japonesa"
    elif mutacao == "trocas_de_nome":
        alterado["trocas_de_nome"] = [{"de": "Lalo", "para": "Mateo"}]
    elif mutacao == "ancora":
        alterado["cenas"][0]["imagens"][1]["ancora"] = 0.75

    segundo = modelado.reescrever_imagens(alterado, dry_run=False)
    assert chamadas == 2
    assert segundo["cenas"][0]["imagens"][0]["descricao"] != primeiro["cenas"][0]["imagens"][0]["descricao"]


@pytest.mark.parametrize("conteudo_corrompido", [
    "{json quebrado",
    json.dumps(["lista", "nao", "objeto"]),
    json.dumps({"sha256": "MESMO", "imagens": "nao-lista"}),
    json.dumps({"sha256": "MESMO", "imagens": [
        {"n": 1, "descricao": "An old museum display case with a turnip" + modelado.SUFIXO_IMAGEM},
        {"n": 2, "descricao": "A lantern on damp ground" + modelado.SUFIXO_IMAGEM},
        {"n": 3, "descricao": "Andres standing on a foggy trail" + modelado.SUFIXO_IMAGEM},
    ]}),
])
def test_reescrever_imagens_ignora_cache_corrompido_e_chama_llm(
        tmp_path, monkeypatch, conteudo_corrompido):
    ref, roteiro = _roteiro_exemplo(tmp_path)
    sha = modelado._sha256_entrada_imagens(roteiro)
    cache_path = Path(ref["pasta"]) / modelado.IMAGENS_JSON
    cache_path.write_text(conteudo_corrompido.replace("MESMO", sha), encoding="utf-8")
    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Stingy Jack walking along a dark muddy field"},
                {"n": 2, "descricao": "A glowing hollowed turnip resting in wet grass"},
                {"n": 3, "descricao": "Andres raising a lantern near a wooden fence"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    assert chamadas == 1
    assert novo["cenas"][0]["imagens"][0]["descricao"].startswith("Stingy Jack walking")
    assert verificar._checar_descricoes_de_imagem(novo).ok is True


def test_reescrever_imagens_cartela_como_primeira_preserva_frame0(tmp_path, monkeypatch):
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "Andres crossed the narrow stone bridge after midnight."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 2.0, "tipo": "cartela_titulo",
             "assunto": "title card", "enquadramento": "wide", "texto_tela": "THE BRIDGE",
             "prompt_imagem": "on-screen text card"},
            {"inicio_s": 2.0, "fim_s": 4.0, "tipo": "ilustracao",
             "assunto": "bridge", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "An old photograph of a bridge"},
            {"inicio_s": 4.0, "fim_s": 6.0, "tipo": "ilustracao",
             "assunto": "water", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "Dark river water rushing under stone arches"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [], cultura="mexicana")
    assert roteiro["gancho_tela"]["imagem_frame0"] == "on-screen text card: THE BRIDGE"
    cartela_antes = copy.deepcopy(roteiro["cenas"][0]["imagens"][0])

    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Andres stepping onto a narrow stone bridge under fog"},
                {"n": 2, "descricao": "Black river water swirling beneath cold stone arches"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    assert chamadas == 1
    assert novo["cenas"][0]["imagens"][0] == cartela_antes
    assert novo["gancho_tela"]["imagem_frame0"] == "on-screen text card: THE BRIDGE"
    assert novo["cenas"][0]["imagens"][1]["descricao"].startswith("Andres stepping onto")

    # No hit de cache tambem preserva frame0 da cartela
    do_cache = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    assert chamadas == 1
    assert do_cache["gancho_tela"]["imagem_frame0"] == "on-screen text card: THE BRIDGE"
    assert do_cache == novo


def test_repeticao_consecutiva_atravessando_cartela(tmp_path, monkeypatch):
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "Andres watched the dark doorway while shadows crept across the floor."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 2.0, "tipo": "ilustracao",
             "assunto": "door", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "An old photo of a doorway"},
            {"inicio_s": 2.0, "fim_s": 4.0, "tipo": "cartela_texto",
             "assunto": "card", "enquadramento": "wide", "texto_tela": "DO NOT LOOK",
             "prompt_imagem": "on-screen text card"},
            {"inicio_s": 4.0, "fim_s": 6.0, "tipo": "ilustracao",
             "assunto": "shadows", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "A museum exhibit of a hallway"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [])

    # Verificador reprova repeticao consecutiva entre imagem 1 e imagem 3 separadas por cartela
    repetido = copy.deepcopy(roteiro)
    repetido["politica_imagens"] = modelado.POLITICA_IMAGENS
    mesma = "A tall cloaked figure standing outside a wooden door" + modelado.SUFIXO_IMAGEM
    repetido["cenas"][0]["imagens"][0]["descricao"] = mesma
    repetido["cenas"][0]["imagens"][2]["descricao"] = mesma
    check = verificar._checar_descricoes_de_imagem(repetido)
    assert check.ok is False
    assert "imagem 3" in check.valor and "repetida" in check.valor

    # Reescrita tambem detecta repeticao atravessando a cartela e diferencia a imagem 3
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A tall cloaked figure standing outside a wooden door"},
            {"n": 2, "descricao": "A tall cloaked figure standing outside a wooden door"},
        ]
    }))
    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    d3 = novo["cenas"][0]["imagens"][2]["descricao"]
    assert d1 != d3
    assert novo["cenas"][0]["imagens"][1]["tipo"] == "cartela"
    assert verificar._checar_descricoes_de_imagem(novo).ok is True


def test_reescrever_imagens_cache_evita_segunda_chamada_e_invalida_ao_mudar(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}], cultura="india")
    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": f"Stingy Jack walking through dark fields v{chamadas}"},
                {"n": 2, "descricao": f"Lantern light flickering over wet cobblestones v{chamadas}"},
                {"n": 3, "descricao": f"Andres gesturing down a foggy village trail v{chamadas}"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    primeiro = modelado.reescrever_imagens(roteiro, dry_run=False)
    assert chamadas == 1
    assert (Path(ref["pasta"]) / modelado.IMAGENS_JSON).is_file()

    # Sem passar `referencia`, ainda encontra via DRAMAMUSE_DADOS + id e reusa o cache.
    segundo = modelado.reescrever_imagens(roteiro, dry_run=False)
    assert chamadas == 1
    assert segundo == primeiro

    # Alterar fala ou trocas invalida o sha256 da entrada.
    alterado = copy.deepcopy(roteiro)
    alterado["cenas"][0]["fala"] += " At midnight."
    terceiro = modelado.reescrever_imagens(alterado, dry_run=False)
    assert chamadas == 2
    assert terceiro["cenas"][0]["imagens"][0]["descricao"] != primeiro["cenas"][0]["imagens"][0]["descricao"]


def test_reescrever_imagens_dry_run_nao_chama_llm_nem_grava_cache(tmp_path, monkeypatch):
    ref, original = _roteiro_exemplo(tmp_path)
    monkeypatch.setattr(llm, "completar",
                        lambda m, **_kw: pytest.fail("dry_run nao pode chamar llm.completar"))

    novo = modelado.reescrever_imagens(original, dry_run=True, referencia=ref)

    assert novo is not original
    assert "politica_imagens" not in original
    assert novo["politica_imagens"] == modelado.POLITICA_IMAGENS
    assert {k: v for k, v in novo.items() if k != "politica_imagens"} == original
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()


# --- 3. Integracao CLI + retomada + verificador ----------------------------


def test_cli_modelar_reescreve_imagens_antes_do_conferir_literal(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-1")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    etapas: list[str] = []

    def fake_llm(mensagens, **_kw):
        texto = mensagens[0]["content"]
        if "nomes_inventados" in texto:
            etapas.append("trocas")
            return '{"cultura": "india", "nomes_inventados": ["Lalo"], "titulo": "Lantern Deal"}'
        etapas.append("reescrever_llm")
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Stingy Jack trudging along a muddy night road"},
                {"n": 2, "descricao": "A pale hand gripping a hollowed turnip lantern"},
                {"n": 3, "descricao": "Andres pointing down a dark foggy footpath"},
            ]
        })

    orig_conferir = modelado.conferir_literal

    def spy_conferir(ref_arg, rot_arg):
        etapas.append("conferir_literal")
        return orig_conferir(ref_arg, rot_arg)

    chamadas_pipeline: list[dict] = []
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(llm, "completar", fake_llm)
    monkeypatch.setattr(modelado, "conferir_literal", spy_conferir)
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas_pipeline.append(k["roteiro_avulso"]))
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--modelar", "--tema", "ep-1",
                         "--out", str(tmp_path / "out")])

    cli.main()

    assert etapas == ["trocas", "reescrever_llm", "conferir_literal"]
    roteiro = chamadas_pipeline[0]
    assert roteiro["politica_imagens"] == modelado.POLITICA_IMAGENS
    assert roteiro["cenas"][0]["imagens"][0]["descricao"].startswith(
        "Stingy Jack trudging along a muddy night road")
    # Recibo Jev vinculado ao roteiro com politica_imagens continua valido.
    jev = {
        "nota": 8.6, "motivo": "forte", "tentativa": 1, "corte": 8,
        "aprovado": True, "vinculo": temas.vinculo_jev(roteiro, False),
    }
    assert temas.recibo_jev_valido(jev, roteiro, False) is True


def _tts_falso(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
    durs = [6.0] * len(falas)
    sentencas = [{"inicio": i * 6.0, "fim": (i + 1) * 6.0, "palavras": [], "ritmo": ritmo}
                 for i in range(len(falas))]
    return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry", "sinteses_tts": 0}


def _montar_falso(pasta, tomadas, audio, ass, saida, bgm=None, cena_virada=None, capa=None):
    Path(saida).write_bytes(b"short modelado")
    return saida


def _queimar_falso(video_in, capa_jpg, video_out):
    Path(video_out).write_bytes(Path(video_in).read_bytes())
    return video_out


def test_retomada_modelado_preserva_roteiro_aprovado_mesmo_com_reescrita(
        tmp_path, monkeypatch):
    from PIL import Image

    from dramamuse import capa, minimax, musica, recuperacao, render, tts

    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz, "viral-1")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    out = tmp_path / "out"
    pasta = out / "ep-retomada"
    pasta.mkdir(parents=True)

    salvo = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}])
    salvo["jev"] = {
        "nota": 8.6, "motivo": "forte", "tentativa": 1, "corte": 8,
        "aprovado": True, "vinculo": temas.vinculo_jev(salvo, True),
    }
    (pasta / "roteiro.json").write_text(json.dumps(salvo), encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())

    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A fresh rewritten scene that must not overwrite salvo"},
            {"n": 2, "descricao": "Another fresh rewritten scene by speech"},
            {"n": 3, "descricao": "Andres running down a misty hillside"},
        ]
    }))
    monkeypatch.setattr(temas, "julgar_roteiro",
                        lambda *a, **k: pytest.fail("nao deveria re-julgar"))
    prompts_gerados: list[str] = []

    def fake_imagem(prompt, dest, **kwargs):
        prompts_gerados.append(prompt)
        Image.new("RGB", (768, 1344), (8, 8, 14)).save(dest)
        return "placeholder"

    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(minimax, "gerar_imagem", fake_imagem)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)

    reconstruido = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}])
    reescrito = modelado.reescrever_imagens(reconstruido, dry_run=False, referencia=ref)
    assert reescrito["cenas"][0]["imagens"][0]["descricao"] != salvo["cenas"][0]["imagens"][0]["descricao"]

    pipeline.rodar_tema("ep-retomada", str(out), dry_run=True, roteiro_avulso=reescrito)
    final_salvo = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert final_salvo["cenas"] == salvo["cenas"]
    assert "A fresh rewritten scene" not in prompts_gerados[0]


@pytest.mark.parametrize("onde", ["destino", "staging_orfao"])
def test_cli_modelar_retomada_nao_chama_llm(tmp_path, monkeypatch, onde):
    from PIL import Image

    from dramamuse import capa, minimax, musica, recuperacao, render, tts

    raiz = tmp_path / "dados"
    # Segunda referencia com mais views: no staging orfao o CLI ainda precisa
    # manter a referencia salva da retomada sem chamar LLM.
    _criar_referencia(raiz, "viral-maior", duracao_s=12.0)
    (raiz / "referencias" / "viral-maior" / "meta.json").write_text(json.dumps({
        **json.loads((raiz / "referencias" / "viral-maior" / "meta.json").read_text(encoding="utf-8")),
        "views": 900_000,
    }), encoding="utf-8")
    ref = _criar_referencia(raiz, "viral-1")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    out = tmp_path / "out"
    pasta = (out / "ep-retomada" if onde == "destino"
             else out / ".ep-retomada.staging-crash")
    pasta.mkdir(parents=True)

    salvo = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}], cultura="india")
    salvo["cenas"][0]["imagens"][0]["descricao"] = (
        "Stingy Jack walking under cold rain, Indian people and setting"
        + modelado.SUFIXO_IMAGEM)
    salvo["avulso"] = True
    salvo["id"] = "ep-retomada"
    salvo["jev"] = {
        "nota": 8.6, "motivo": "forte", "tentativa": 1, "corte": 8,
        "aprovado": True, "vinculo": temas.vinculo_jev(salvo, False),
    }
    (pasta / "roteiro.json").write_text(json.dumps(salvo), encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()
    assert not (Path(ref["pasta"]) / "trocas.json").exists()

    # Trilha com credito completo para rodar `pipeline.rodar_tema` real sem dry_run.
    trilha = tmp_path / "trilha.mp3"
    trilha.write_bytes(b"ID3")
    (tmp_path / "trilha.credito.txt").write_text(
        "Inner Sanctum — Kevin MacLeod (incompetech.com)\n"
        "Licensed under Creative Commons: By Attribution 4.0 License\n"
        "https://incompetech.com/\n"
        "https://creativecommons.org/licenses/by/4.0/\n",
        encoding="utf-8",
    )

    prompts_gerados: list[str] = []

    def fake_imagem(prompt, dest, **kwargs):
        prompts_gerados.append(prompt)
        Image.new("RGB", (768, 1344), (8, 8, 14)).save(dest)
        return "placeholder"

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-teste-offline")
    monkeypatch.setenv("RUNWARE_API_KEY", "chave-teste-offline")
    monkeypatch.setattr(llm, "completar",
                        lambda m, **_kw: pytest.fail("retomada nao pode chamar llm.completar"))
    monkeypatch.setattr(temas, "julgar_roteiro",
                        lambda *a, **k: pytest.fail("retomada nao pode re-julgar"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(minimax, "gerar_imagem", fake_imagem)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: str(trilha))
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--modelar", "--tema", "ep-retomada",
                         "--out", str(out)])

    cli.main()

    final = json.loads((out / "ep-retomada" / "roteiro.json").read_text(encoding="utf-8"))
    assert final["referencia"]["id"] == "viral-1"
    assert final["cenas"] == salvo["cenas"]
    assert "Stingy Jack walking under cold rain" in prompts_gerados[0]
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()


def test_verificar_integracao_descricoes_obrigatoria_no_modelado_e_ausente_fora(
        tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")

    # 1. Modelado com politica_imagens e descricao proibida (museum) -> checagem obrigatoria reprova
    _, roteiro_ruim = _roteiro_exemplo(tmp_path / "m_ruim")
    roteiro_ruim["politica_imagens"] = modelado.POLITICA_IMAGENS
    pasta_ruim = tmp_path / "ep_modelado_ruim"
    pasta_ruim.mkdir()
    (pasta_ruim / "roteiro.json").write_text(json.dumps(roteiro_ruim), encoding="utf-8")
    (pasta_ruim / "manifesto.json").write_text(
        json.dumps({"perfil": "en_modelado", "imagens": ["runware"] * 3}),
        encoding="utf-8")
    (pasta_ruim / "post.md").write_text("# titulo\n", encoding="utf-8")
    rel_ruim = verificar.verificar(str(pasta_ruim))
    check_ruim = next(
        (c for c in rel_ruim["checagens"] if c["nome"] == "descricoes_de_imagem"), None)
    assert check_ruim is not None
    assert check_ruim["obrigatoria"] is True
    assert check_ruim["ok"] is False
    assert check_ruim["estado"] == "FAIL"
    assert "museum" in check_ruim["valor"]
    assert rel_ruim["ok"] is False

    # 1b. Modelado antigo (sem politica_imagens) com "museum" -> aviso NOT_MEASURED, nao reprova
    _, roteiro_antigo = _roteiro_exemplo(tmp_path / "m_antigo")
    assert "politica_imagens" not in roteiro_antigo
    pasta_antiga = tmp_path / "ep_modelado_antigo"
    pasta_antiga.mkdir()
    (pasta_antiga / "roteiro.json").write_text(json.dumps(roteiro_antigo), encoding="utf-8")
    (pasta_antiga / "manifesto.json").write_text(
        json.dumps({"perfil": "en_modelado", "imagens": ["runware"] * 3}),
        encoding="utf-8")
    (pasta_antiga / "post.md").write_text("# titulo\n", encoding="utf-8")
    rel_antigo = verificar.verificar(str(pasta_antiga))
    check_antigo = next(
        (c for c in rel_antigo["checagens"] if c["nome"] == "descricoes_de_imagem"), None)
    assert check_antigo is not None
    assert check_antigo["obrigatoria"] is False
    assert check_antigo["ok"] is True
    assert check_antigo["estado"] == "NOT_MEASURED"
    assert "politica_imagens" in check_antigo["valor"]
    assert "museum" in check_antigo["valor"]
    assert "descricoes_de_imagem" not in rel_antigo["motivos"]

    # 2. Modelado com descricoes limpas -> checagem obrigatoria aprova
    roteiro_limpo = copy.deepcopy(roteiro_ruim)
    roteiro_limpo["cenas"][0]["imagens"][0]["descricao"] = (
        "Stingy Jack walking across dark misty fields" + modelado.SUFIXO_IMAGEM)
    roteiro_limpo["cenas"][0]["imagens"][1]["descricao"] = (
        "A glowing turnip lantern resting on damp moss" + modelado.SUFIXO_IMAGEM)
    pasta_limpa = tmp_path / "ep_modelado_limpo"
    pasta_limpa.mkdir()
    (pasta_limpa / "roteiro.json").write_text(json.dumps(roteiro_limpo), encoding="utf-8")
    (pasta_limpa / "manifesto.json").write_text(
        json.dumps({"perfil": "en_modelado", "imagens": ["runware"] * 3}),
        encoding="utf-8")
    (pasta_limpa / "post.md").write_text("# titulo\n", encoding="utf-8")
    rel_limpo = verificar.verificar(str(pasta_limpa))
    check_limpo = next(
        (c for c in rel_limpo["checagens"] if c["nome"] == "descricoes_de_imagem"), None)
    assert check_limpo is not None
    assert check_limpo["obrigatoria"] is True
    assert check_limpo["ok"] is True
    assert check_limpo["estado"] == "PASS"

    # 3. Fora do modelado (avulso en_folclore com "museum") -> checagem nao entra
    roteiro_avulso = {
        "avulso": True,
        "id": "avulso-2026-11-23",
        "titulo": "Museum Night",
        "cenas": [{
            "fala": "A cold draft rolled through the hall.",
            "imagens": [
                {"ancora": 0.0, "descricao": "A carved turnip inside a museum case"},
                {"ancora": 0.5, "descricao": "An old photograph on a wooden table"},
            ],
        }],
        "metadados": {"titulo_post": f"Museum Night | {capa.SERIE_PADRAO}"},
    }
    pasta_avulso = tmp_path / "ep_avulso"
    pasta_avulso.mkdir()
    (pasta_avulso / "roteiro.json").write_text(json.dumps(roteiro_avulso), encoding="utf-8")
    (pasta_avulso / "manifesto.json").write_text(
        json.dumps({"perfil": "en_folclore", "imagens": ["runware", "runware"]}),
        encoding="utf-8")
    (pasta_avulso / "post.md").write_text("# titulo\n", encoding="utf-8")
    rel_avulso = verificar.verificar(str(pasta_avulso))
    assert all(c["nome"] != "descricoes_de_imagem" for c in rel_avulso["checagens"])


def test_verificar_descricoes_de_imagem_reprova_museum_e_aprova_limpa(tmp_path):
    _, roteiro = _roteiro_exemplo(tmp_path)

    # Sem marcador de politica_imagens (roteiro anterior): vira aviso NOT_MEASURED e nao reprova
    antigo = verificar._checar_descricoes_de_imagem(roteiro)
    assert antigo.nome == "descricoes_de_imagem"
    assert antigo.ok is True
    assert antigo.obrigatoria is False
    assert antigo.estado == "NOT_MEASURED"
    assert "politica_imagens" in antigo.valor and "museum" in antigo.valor

    # Valores invalidos de politica_imagens (bool, 0, str) nao ativam a politica
    for invalido in (False, True, 0, "1", None):
        r = copy.deepcopy(roteiro)
        r["politica_imagens"] = invalido
        c = verificar._checar_descricoes_de_imagem(r)
        assert c.ok is True and c.obrigatoria is False and c.estado == "NOT_MEASURED"

    # Com marcador de politica_imagens: reprova descricao com museum
    com_politica = copy.deepcopy(roteiro)
    com_politica["politica_imagens"] = modelado.POLITICA_IMAGENS
    reprovado = verificar._checar_descricoes_de_imagem(com_politica)
    assert reprovado.nome == "descricoes_de_imagem"
    assert reprovado.ok is False
    assert reprovado.obrigatoria is True
    assert "museum" in reprovado.valor

    limpo = copy.deepcopy(com_politica)
    limpo["cenas"][0]["imagens"][0]["descricao"] = (
        "Stingy Jack walking through dark fields" + modelado.SUFIXO_IMAGEM)
    limpo["cenas"][0]["imagens"][1]["descricao"] = (
        "A glowing turnip lantern resting on damp moss" + modelado.SUFIXO_IMAGEM)
    limpo["cenas"][0]["imagens"].append({
        "tipo": "cartela", "texto": "HE NEVER LEFT", "ancora": 0.9,
        "descricao": "on-screen text card", "personagens": "", "enquadramento": "wide",
    })
    aprovado = verificar._checar_descricoes_de_imagem(limpo)
    assert aprovado.ok is True
    assert aprovado.obrigatoria is True


def test_reescrever_imagens_grava_politica_no_fallback_seguro_e_no_cache(tmp_path, monkeypatch):
    ref, original = _roteiro_exemplo(tmp_path)
    assert "politica_imagens" not in original

    # Fallback seguro (resposta invalida do LLM): ainda grava politica_imagens
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: "nao e json")
    fallback = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)
    assert fallback["politica_imagens"] == modelado.POLITICA_IMAGENS
    assert "politica_imagens" not in original
    check_fb = verificar._checar_descricoes_de_imagem(fallback)
    assert check_fb.ok is True and check_fb.obrigatoria is True

    # Caminho normal e cache hit tambem gravam politica_imagens
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "Stingy Jack trudging along a muddy road"},
            {"n": 2, "descricao": "A glowing hollowed turnip resting on wet stone"},
            {"n": 3, "descricao": "Andres running down a narrow foggy alley"},
        ]
    }))
    primeiro = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)
    assert primeiro["politica_imagens"] == modelado.POLITICA_IMAGENS
    monkeypatch.setattr(llm, "completar",
                        lambda m, **_kw: pytest.fail("cache deveria atender sem LLM"))
    do_cache = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)
    assert do_cache["politica_imagens"] == modelado.POLITICA_IMAGENS


def test_script_reescrever_imagens_gera_relatorio_offline(tmp_path, monkeypatch):
    raiz_repo = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "reescrever_imagens_script", raiz_repo / "scripts" / "reescrever_imagens.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "Lalo", "para": "Andres"}], cultura="india", titulo="The Lantern Bargain")
    entrada = tmp_path / "roteiro.json"
    entrada.write_text(json.dumps(roteiro), encoding="utf-8")
    saida_md = tmp_path / "relatorio.md"
    saida_json = tmp_path / "relatorio.json"

    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "Stingy Jack stumbling across dark misty fields"},
                {"n": 2, "descricao": "Jack gripping a hollowed glowing turnip lantern"},
                {"n": 3, "descricao": "Andres gesturing toward dark trees at dusk"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)

    # Por padrao usar_cache=False: nao grava imagens.json na pasta da referencia
    assert modulo.main([str(entrada), "--saida", str(saida_md)]) == 0
    assert chamadas == 1
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()
    md = saida_md.read_text(encoding="utf-8")
    assert "Trecho da fala" in md
    assert "Antes:" in md and "Depois:" in md
    assert json.loads(entrada.read_text(encoding="utf-8")) == roteiro

    # Com --usar-cache grava e reusa o cache
    assert modulo.main([str(entrada), "--saida", str(saida_md), "--usar-cache"]) == 0
    assert chamadas == 2
    assert (Path(ref["pasta"]) / modelado.IMAGENS_JSON).is_file()
    assert modulo.main([str(entrada), "--saida", str(saida_md), "--usar-cache"]) == 0
    assert chamadas == 2

    assert modulo.main([str(entrada), "--saida", str(saida_json), "--dry-run"]) == 0
    rel = json.loads(saida_json.read_text(encoding="utf-8"))
    assert rel["problemas_antes"] == 2
    assert rel["problemas_depois"] == 2


# --- 4. Ameaca na imagem 1 (fundo da capa) ---------------------------------


def _roteiro_tikbalang(tmp_path: Path) -> tuple[dict, dict]:
    ref = _criar_referencia(
        tmp_path / "dados",
        frases=[
            {"inicio_s": 0.0, "fim_s": 6.0,
             "texto": "In the Philippines, hikers whisper a rule about the mountain. "
                      "Long legs. A horse's head. A tikbalang."},
            {"inicio_s": 6.0, "fim_s": 12.0,
             "texto": "The fog lifted and the hiker found the road home."},
        ],
        tomadas=[
            {"inicio_s": 0.0, "fim_s": 4.0, "tipo": "ilustracao",
             "assunto": "trail", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "A blue t-shirt hovering above a misty mountain trail"},
            {"inicio_s": 4.0, "fim_s": 8.0, "tipo": "ilustracao",
             "assunto": "shadow", "enquadramento": "medium", "texto_tela": "",
             "prompt_imagem": "A tall shadow between the dark trees"},
            {"inicio_s": 8.0, "fim_s": 12.0, "tipo": "ilustracao",
             "assunto": "hiker", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "A pale hiker running toward the sunrise"},
        ],
    )
    roteiro = modelado.montar_roteiro(ref, [], cultura="filipina")
    return ref, roteiro


def test_problemas_da_descricao_imagem_1_exige_a_entidade_ou_dois_sinais(tmp_path):
    _, roteiro = _roteiro_tikbalang(tmp_path)
    ameaca = modelado.ameaca_da_primeira_imagem(roteiro)

    assert ameaca.nome == "tikbalang"
    assert ameaca.grafia == "Tikbalang"
    assert ameaca.termos == ("tikbalang",)
    assert "long legs" in (ameaca.traco or "")
    assert "horse head" in (ameaca.traco or "")

    neutral = "A wide mountain trail under pale moonlight" + modelado.SUFIXO_IMAGEM
    assert any("sem a ameaca" in p for p in
               modelado.problemas_da_descricao(neutral, ameaca=ameaca))
    # Sem o contexto da imagem 1 a trava nao muda o comportamento antigo.
    assert modelado.problemas_da_descricao(neutral) == []
    # Um sinal fisico solto sem o nome da entidade nao basta.
    assert modelado.problema_da_ameaca(
        "A horse's head looming between the trees" + modelado.SUFIXO_IMAGEM, ameaca)

    for descricao in (
        "The Tikbalang with long legs between the trees" + modelado.SUFIXO_IMAGEM,
        "The silhouette of Tikbalang's" + modelado.SUFIXO_IMAGEM,
        "Long legs and a horse's head in the fog" + modelado.SUFIXO_IMAGEM,
    ):
        assert modelado.problemas_da_descricao(descricao, ameaca=ameaca) == [], descricao


def test_imagem_1_que_descreve_a_criatura_sem_o_nome_nao_e_falso_positivo():
    """Yuki-onna: cabelo preto longo + quimono branco aprova; um sinal solto reprova."""
    roteiro = {
        "modo": "modelado",
        "cultura": "japonesa",
        "titulo": "A Secret Kept Until the Snow Fell",
        "cenas": [{
            "fala": "On blizzard nights in Japan, a woman in white walks the snow. "
                    "They call her Yuki-onna, the Snow Woman.",
            "imagens": [{"ancora": 0.0, "descricao": ""}],
        }],
    }
    ameaca = modelado.ameaca_da_primeira_imagem(roteiro)
    assert ameaca.nome == "yuki onna"
    assert ameaca.grafia == "Yuki-onna"
    assert ameaca.termos == ("yuki onna",)

    criatura = ("A tall pale Japanese woman with long black hair in a flowing "
                "white kimono walking through a howling blizzard") + modelado.SUFIXO_IMAGEM
    assert modelado.problemas_da_descricao(criatura, ameaca=ameaca) == []

    # Um sinal solto segue reprovando: roupa pendurada, objeto ou cenario vazio.
    for neutra in (
        "A white kimono hanging on a wooden line in the dark",
        "A blue t-shirt hovering above a mountain trail",
        "A wide mountain trail under pale moonlight",
    ):
        assert modelado.problema_da_ameaca(neutra + modelado.SUFIXO_IMAGEM, ameaca)


def test_regressoes_ameaca_sinais_flexao_tokens_e_grafia():
    """Regressoes: shadow, silhouette+shadow, veiled figure, witches, car jack, acento e hifen."""
    # 1. shadow na fala nao entra em ameaca.termos nem aprova shadow/silhouette na imagem 1.
    roteiro_shadow = {
        "modo": "modelado",
        "cenas": [{"fala": "A tall shadow followed hikers near the Tikbalang trail.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_tik = modelado.ameaca_da_primeira_imagem(roteiro_shadow)
    assert am_tik.termos == ("tikbalang",)
    assert modelado.problema_da_ameaca("A tall shadow over the mountain trail", am_tik)
    assert modelado.problema_da_ameaca("A dark silhouette casting a long shadow", am_tik)

    # 2. 'veiled figure' conta 1 sinal (sem sobrepor 'figure'), nao 2.
    roteiro_sig = {
        "modo": "modelado",
        "cenas": [{"fala": "They warn about La Siguanaba, a veiled figure by the river.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_sig = modelado.ameaca_da_primeira_imagem(roteiro_sig)
    assert am_sig.termos == ("siguanaba",)
    assert modelado.problema_da_ameaca("A veiled figure standing by a dark river", am_sig)

    # 3. Sem entidade: termo principal de criatura casa plural/flexao ('witches').
    roteiro_witch = {
        "modo": "modelado",
        "cenas": [{"fala": "Villagers whisper about a witch who knocks at night.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_witch = modelado.ameaca_da_primeira_imagem(roteiro_witch)
    assert am_witch.nome is None
    assert am_witch.termos == ("witch",)
    assert modelado.problema_da_ameaca("Three witches gathered around a fire", am_witch) is None
    assert modelado.problema_da_ameaca("A dark hallway at night with closed doors", am_witch)

    # 4. Token solto de nome composto ('jack') nao aprova 'car jack'.
    roteiro_jack = {
        "modo": "modelado",
        "cenas": [{"fala": "That is the fate of Stingy Jack, who tricked the devil.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_jack = modelado.ameaca_da_primeira_imagem(roteiro_jack)
    assert am_jack.termos == ("stingy jack",)
    assert modelado.problema_da_ameaca("A rusty car jack on the garage floor", am_jack)
    assert modelado.problema_da_ameaca("Stingy Jack's lantern in the mist", am_jack) is None

    # 5. Acento, hifen e possessivo no fim da string preservados e normalizados.
    roteiro_silbon = {
        "modo": "modelado",
        "cenas": [{"fala": "In Venezuela, people fear EL SILBÓN on lonely roads.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_silbon = modelado.ameaca_da_primeira_imagem(roteiro_silbon)
    assert am_silbon.grafia == "Silbón"
    assert modelado.problema_da_ameaca("The whistle of Silbón's", am_silbon) is None

    roteiro_kuchisake = {
        "modo": "modelado",
        "cenas": [{"fala": "Never answer Kuchisake-onna on a foggy street.",
                   "imagens": [{"ancora": 0.0, "descricao": ""}]}],
    }
    am_kuchi = modelado.ameaca_da_primeira_imagem(roteiro_kuchisake)
    assert am_kuchi.nome == "kuchisake onna"
    assert am_kuchi.grafia == "Kuchisake-onna"
    assert modelado.problema_da_ameaca("The shadow of Kuchisake-onna's", am_kuchi) is None


def test_imagem_1_sem_entidade_e_corrigida_pelo_fallback_e_prompt_pede_ameaca(
        tmp_path, monkeypatch):
    ref, roteiro = _roteiro_tikbalang(tmp_path)
    prompts: list[str] = []

    def fake_llm(mensagens, **_kw):
        prompts.append(mensagens[0]["content"])
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "A blue t-shirt hovering above a misty mountain path"},
                {"n": 2, "descricao": "A tall shadow between the dark trees"},
                {"n": 3, "descricao": "A pale hiker running toward the sunrise"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(
        roteiro, dry_run=False, referencia=ref, usar_cache=False)

    assert "EPISODE THREAT: Tikbalang" in prompts[0]
    assert "IMAGE 1" in prompts[0]
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    assert "tikbalang" in d1.casefold()
    assert "long legs" in d1.casefold()
    # O fallback compoe com o cenario do storyboard em vez de troca-lo.
    assert "behind it:" in d1
    assert "blue t-shirt hovering above a misty mountain trail" in d1.casefold()
    assert modelado.problemas_da_descricao(
        d1, ameaca=modelado.ameaca_da_primeira_imagem(novo)) == []
    assert novo["gancho_tela"]["imagem_frame0"].casefold().startswith("the tikbalang")


def test_cache_com_imagem_1_sem_ameaca_e_ignorado_e_nao_grava_invalido(
        tmp_path, monkeypatch):
    ref, roteiro = _roteiro_tikbalang(tmp_path)
    cache_path = Path(ref["pasta"]) / modelado.IMAGENS_JSON
    sha = modelado._sha256_entrada_imagens(roteiro)
    cache_path.write_text(json.dumps({
        "sha256": sha,
        "imagens": [
            {"n": 1, "descricao": "A blue t-shirt hovering above a misty mountain path"
             + modelado.SUFIXO_IMAGEM},
            {"n": 2, "descricao": "A tall shadow between the dark trees"
             + modelado.SUFIXO_IMAGEM},
            {"n": 3, "descricao": "A pale hiker running toward the sunrise"
             + modelado.SUFIXO_IMAGEM},
        ],
    }), encoding="utf-8")

    chamadas = 0

    def fake_llm(mensagens, **_kw):
        nonlocal chamadas
        chamadas += 1
        return json.dumps({
            "imagens": [
                {"n": 1, "descricao": "A blue t-shirt hovering above a misty mountain path"},
                {"n": 2, "descricao": "A tall shadow between the dark trees"},
                {"n": 3, "descricao": "A pale hiker running toward the sunrise"},
            ]
        })

    monkeypatch.setattr(llm, "completar", fake_llm)
    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)

    # Cache antigo nao vale: a imagem 1 nao mostra a ameaca.
    assert chamadas == 1
    ameaca = modelado.ameaca_da_primeira_imagem(novo)
    assert modelado.problema_da_ameaca(
        novo["cenas"][0]["imagens"][0]["descricao"], ameaca) is None
    gravado = json.loads(cache_path.read_text(encoding="utf-8"))
    entrada_1 = next(item for item in gravado["imagens"] if item["n"] == 1)
    assert modelado.problema_da_ameaca(entrada_1["descricao"], ameaca) is None

    # Cache novo e aceito sem nova chamada ao LLM.
    monkeypatch.setattr(llm, "completar",
                        lambda m, **_kw: pytest.fail("cache valido nao chama LLM"))
    do_cache = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    assert do_cache["cenas"][0]["imagens"][0]["descricao"] == (
        novo["cenas"][0]["imagens"][0]["descricao"])


def test_verificar_ameaca_na_primeira_imagem_so_e_obrigatoria_na_politica_v2(
        tmp_path):
    _, roteiro = _roteiro_exemplo(tmp_path)
    neutral = "A dark hallway at night with closed doors" + modelado.SUFIXO_IMAGEM

    # Roteiro anterior a politica: aviso NOT_MEASURED, nunca reprova.
    for versao in (None, 1):
        antigo = copy.deepcopy(roteiro)
        antigo["cenas"][0]["imagens"][0]["descricao"] = neutral
        antigo.pop("politica_imagens", None)
        if versao is not None:
            antigo["politica_imagens"] = versao
        check = verificar._checar_ameaca_na_primeira_imagem(antigo)
        assert check.nome == "ameaca_na_primeira_imagem"
        assert check.ok is True and check.obrigatoria is False
        assert check.estado == "NOT_MEASURED"
        assert "politica_imagens" in check.valor

    # Politica v2: imagem 1 neutra reprova; com a entidade passa.
    novo = copy.deepcopy(roteiro)
    novo["politica_imagens"] = modelado.POLITICA_IMAGENS
    novo["cenas"][0]["imagens"][0]["descricao"] = neutral
    reprovado = verificar._checar_ameaca_na_primeira_imagem(novo)
    assert reprovado.ok is False and reprovado.obrigatoria is True
    assert reprovado.estado == "FAIL"
    assert "Stingy Jack" in reprovado.valor

    novo["cenas"][0]["imagens"][0]["descricao"] = (
        "Stingy Jack walking across dark misty fields" + modelado.SUFIXO_IMAGEM)
    aprovado = verificar._checar_ameaca_na_primeira_imagem(novo)
    assert aprovado.ok is True and aprovado.obrigatoria is True
    assert aprovado.estado == "PASS"

    # Sem entidade/termo de ameaca no roteiro: aviso, nao reprovacao.
    sem_ameaca = {
        "modo": "modelado", "politica_imagens": modelado.POLITICA_IMAGENS,
        "cenas": [{"fala": "Only two words could hold the doorway shut.",
                   "imagens": [{"ancora": 0.0, "descricao": neutral}]}],
    }
    aviso = verificar._checar_ameaca_na_primeira_imagem(sem_ameaca)
    assert aviso.ok is True and aviso.obrigatoria is False
    assert aviso.estado == "NOT_MEASURED"


def test_verificar_episodio_antigo_sem_politica_nao_reprova_pela_ameaca(
        tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    _, roteiro = _roteiro_exemplo(tmp_path / "dados")
    roteiro["cenas"][0]["imagens"][0]["descricao"] = (
        "A dark hallway at night with closed doors" + modelado.SUFIXO_IMAGEM)
    pasta = tmp_path / "ep_modelado_antigo_sem_politica"
    pasta.mkdir()
    (pasta / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    (pasta / "manifesto.json").write_text(
        json.dumps({"perfil": "en_modelado", "imagens": ["runware"] * 2}),
        encoding="utf-8")
    (pasta / "post.md").write_text("# titulo\n", encoding="utf-8")

    rel = verificar.verificar(str(pasta))
    check = next(c for c in rel["checagens"]
                 if c["nome"] == "ameaca_na_primeira_imagem")
    assert check["ok"] is True
    assert check["obrigatoria"] is False
    assert check["estado"] == "NOT_MEASURED"
    assert "ameaca_na_primeira_imagem" not in rel["motivos"]


def test_fallback_da_imagem_1_poe_a_ameaca_na_frente_do_cenario_original(
        tmp_path, monkeypatch):
    """Pelo contrato publico: LLM devolve imagem 1 neutra e o fallback compoe com o cenario."""
    ref, roteiro = _roteiro_tikbalang(tmp_path)
    roteiro["cenas"][0]["imagens"][0]["descricao"] = (
        "Wide view of a lush tropical Philippine mountain trail winding into "
        "misty peaks, with warm lantern light on the ferns") + modelado.SUFIXO_IMAGEM
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A quiet forest path under pale moonlight"},
            {"n": 2, "descricao": "A tall shadow between the dark trees"},
            {"n": 3, "descricao": "A pale hiker running toward the sunrise"},
        ]
    }))

    novo = modelado.reescrever_imagens(
        roteiro, dry_run=False, referencia=ref, usar_cache=False)
    corrigida = novo["cenas"][0]["imagens"][0]["descricao"]

    assert corrigida.startswith(
        "The Tikbalang (horse head, long legs) looms in the foreground")
    assert "behind it: wide view of a lush tropical philippine mountain trail" in (
        corrigida.casefold())
    assert corrigida.casefold().count("filipino people and setting") == 1
    assert corrigida.count("fully clothed, no nudity, no text, no letters") == 1
    assert verificar._checar_ameaca_na_primeira_imagem(novo).ok is True


def test_fallback_da_imagem_1_sem_traco_fisico_cai_no_formato_curto(monkeypatch):
    """Sem sinal fisico na fala e sem cenario aproveitavel, o formato curto continua."""
    roteiro = {
        "modo": "modelado",
        "cultura": "india",
        "titulo": "The Ride She Never Gave Back",
        "cenas": [{
            "fala": "A chudail looks beautiful and asks for a ride.",
            "imagens": [{"ancora": 0.0, "enquadramento": "wide",
                         "descricao": "Don't look at my feet. On, dramatic scene"}],
        }],
    }
    assert modelado.ameaca_da_primeira_imagem(roteiro).traco is None
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [{"n": 1, "descricao": "An empty dirt highway under dark clouds"}]
    }))

    novo = modelado.reescrever_imagens(roteiro, dry_run=False, usar_cache=False)
    corrigida = novo["cenas"][0]["imagens"][0]["descricao"]

    assert "asks for a ride" not in corrigida.casefold()
    assert "behind it" not in corrigida.casefold()
    assert modelado._FALLBACK_CENA in corrigida
    assert corrigida.casefold().startswith("chudail")
    assert verificar._checar_ameaca_na_primeira_imagem(novo).ok is True


def test_fallback_da_imagem_1_trunca_o_cenario_e_preserva_a_ameaca(
        tmp_path, monkeypatch):
    """Cenario maior que o prompt da Runware e cortado; a ameaca fica inteira."""
    ref, roteiro = _roteiro_tikbalang(tmp_path)
    roteiro["cenas"][0]["imagens"][0]["descricao"] = (
        "A narrow mountain trail " +
        "winding between wet ferns and carved stones " * 80)
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "An empty stone trail in the fog"},
            {"n": 2, "descricao": "A tall shadow between the dark trees"},
            {"n": 3, "descricao": "A pale hiker running toward the sunrise"},
        ]
    }))

    novo = modelado.reescrever_imagens(
        roteiro, dry_run=False, referencia=ref, usar_cache=False)
    corrigida = novo["cenas"][0]["imagens"][0]["descricao"]

    assert corrigida.startswith(
        "The Tikbalang (horse head, long legs) looms in the foreground")
    assert "behind it: a narrow mountain trail" in corrigida.casefold()
    assert len(estilo_xilogravura.prompt_final(corrigida)) <= minimax.LIMITE_PROMPT
    assert verificar._checar_ameaca_na_primeira_imagem(novo).ok is True
