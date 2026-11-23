"""Reescrita de imagens do roteiro modelado pela fala e travas deterministicas."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from dramamuse import cli, llm, modelado, pipeline, referencias, temas, verificar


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


@pytest.mark.parametrize("descricao", [
    "A lonely road under a giant pale moon at night" + modelado.SUFIXO_IMAGEM,
    "A woman behind a shoji screen with lantern light" + modelado.SUFIXO_IMAGEM,
    "A wooden screen door creaking open in the dark" + modelado.SUFIXO_IMAGEM,
    "An elderly woman sleeping in a bed under a wool blanket, Indian people and setting"
    + modelado.SUFIXO_IMAGEM,
    "A dark leather-bound holy book with a metal cross on the cover"
    + modelado.SUFIXO_IMAGEM,
])
def test_trava_aprova_cenas_limpas_e_excecoes(descricao):
    assert modelado.problemas_da_descricao(descricao) == []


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

    def fake_llm(mensagens):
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


def test_reescrever_imagens_fallback_na_original_ou_na_segura(tmp_path, monkeypatch):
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
    monkeypatch.setattr(llm, "completar", lambda m: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "A door covered in glowing text and letters"},
            {"n": 2, "descricao": "An old photograph of a wooden gate"},
        ]
    }))

    novo = modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref)
    d1 = novo["cenas"][0]["imagens"][0]["descricao"]
    d2 = novo["cenas"][1]["imagens"][0]["descricao"]

    # Imagem 1: LLM falhou (text/letters) e original falhou (museum/display case) -> segura da fala
    assert "dramatic scene" in d1
    assert "Indian people and setting" in d1
    assert d1.endswith(modelado.SUFIXO_IMAGEM)
    assert modelado.problemas_da_descricao(d1) == []

    # Imagem 2: LLM falhou (photograph), original passou -> manteve a original
    assert d2 == roteiro["cenas"][1]["imagens"][0]["descricao"]
    assert modelado.problemas_da_descricao(d2, anterior=d1) == []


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
    monkeypatch.setattr(llm, "completar", lambda m: json.dumps({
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

    def fake_llm(mensagens):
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
])
def test_reescrever_imagens_json_invalido_mantem_roteiro_e_avisa(
        tmp_path, monkeypatch, capsys, resposta):
    ref, original = _roteiro_exemplo(tmp_path)
    monkeypatch.setattr(llm, "completar", lambda m: resposta)

    novo = modelado.reescrever_imagens(original, dry_run=False, referencia=ref)

    assert novo == original
    assert "aviso:" in capsys.readouterr().out.lower()
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()


def test_reescrever_imagens_cache_evita_segunda_chamada_e_invalida_ao_mudar(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    ref = _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}], cultura="india")
    chamadas = 0

    def fake_llm(mensagens):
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
                        lambda m: pytest.fail("dry_run nao pode chamar llm.completar"))

    novo = modelado.reescrever_imagens(original, dry_run=True, referencia=ref)

    assert novo == original
    assert novo is not original
    assert not (Path(ref["pasta"]) / modelado.IMAGENS_JSON).exists()


# --- 3. Integracao CLI + retomada + verificador ----------------------------


def test_cli_modelar_reescreve_imagens_antes_do_conferir_literal(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-1")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    etapas: list[str] = []

    def fake_llm(mensagens):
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
    assert roteiro["cenas"][0]["imagens"][0]["descricao"].startswith(
        "Stingy Jack trudging along a muddy night road")


def _tts_falso(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
    durs = [6.0] * len(falas)
    sentencas = [{"inicio": i * 6.0, "fim": (i + 1) * 6.0, "palavras": [], "ritmo": ritmo}
                 for i in range(len(falas))]
    return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry", "sinteses_tts": 0}


def _montar_falso(pasta, tomadas, audio, ass, saida, bgm=None, cena_virada=None):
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

    monkeypatch.setattr(llm, "completar", lambda m: json.dumps({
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


def test_verificar_descricoes_de_imagem_reprova_museum_e_aprova_limpa(tmp_path):
    _, roteiro = _roteiro_exemplo(tmp_path)
    reprovado = verificar._checar_descricoes_de_imagem(roteiro)
    assert reprovado.nome == "descricoes_de_imagem"
    assert reprovado.ok is False
    assert "museum" in reprovado.valor

    limpo = copy.deepcopy(roteiro)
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


def test_script_reescrever_imagens_gera_relatorio_offline(tmp_path, monkeypatch):
    raiz_repo = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "reescrever_imagens_script", raiz_repo / "scripts" / "reescrever_imagens.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    ref, roteiro = _roteiro_exemplo(tmp_path)
    entrada = tmp_path / "roteiro.json"
    entrada.write_text(json.dumps(roteiro), encoding="utf-8")
    saida_md = tmp_path / "relatorio.md"
    saida_json = tmp_path / "relatorio.json"

    monkeypatch.setattr(llm, "completar", lambda m: json.dumps({
        "imagens": [
            {"n": 1, "descricao": "Stingy Jack stumbling across dark misty fields"},
            {"n": 2, "descricao": "Jack gripping a hollowed glowing turnip lantern"},
            {"n": 3, "descricao": "Andres gesturing toward dark trees at dusk"},
        ]
    }))
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)

    assert modulo.main([str(entrada), "--saida", str(saida_md)]) == 0
    md = saida_md.read_text(encoding="utf-8")
    assert "Trecho da fala" in md
    assert "Antes:" in md and "Depois:" in md
    assert json.loads(entrada.read_text(encoding="utf-8")) == roteiro

    assert modulo.main([str(entrada), "--saida", str(saida_json), "--dry-run"]) == 0
    rel = json.loads(saida_json.read_text(encoding="utf-8"))
    assert rel["problemas_antes"] == 2
    assert rel["problemas_depois"] == 2
