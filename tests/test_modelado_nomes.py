"""Regressoes de troca de nomes, normalizacao e validacao no roteiro modelado."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from dramamuse import artifacts, llm, modelado


def _criar_ref(tmp_path: Path, identificador: str, frases: list[dict],
               tomadas: list[dict] | None = None,
               descricao: str = "") -> dict:
    pasta = tmp_path / "referencias" / identificador
    pasta.mkdir(parents=True, exist_ok=True)
    duracao = max(f["fim_s"] for f in frases)
    if tomadas is None:
        terco = duracao / 3
        tomadas = [
            {"inicio_s": 0.0, "fim_s": terco, "tipo": "ilustracao",
             "assunto": "a figure", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "a figure in the dark in woodcut"},
            {"inicio_s": terco, "fim_s": terco * 2, "tipo": "ilustracao",
             "assunto": "a shadow", "enquadramento": "medium", "texto_tela": "",
             "prompt_imagem": "a shadow at the door in woodcut"},
            {"inicio_s": terco * 2, "fim_s": duracao, "tipo": "ilustracao",
             "assunto": "a road", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "a road at night in woodcut"},
        ]
    (pasta / "frases.json").write_text(json.dumps(frases), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps({
        "tomadas": tomadas, "estilo": "woodcut", "narrador_em_camera": False,
    }), encoding="utf-8")
    return {
        "id": identificador,
        "pasta": str(pasta),
        "frases": str(pasta / "frases.json"),
        "storyboard": str(pasta / "storyboard.json"),
        "duracao_s": duracao,
        "descricao": descricao,
        "autor": "criador",
        "url": f"https://example.com/{identificador}",
        "views": 1000,
    }


def _fala(roteiro: dict) -> str:
    return " ".join(cena["fala"] for cena in roteiro["cenas"])


# 1. Possessivo 's nao vira variante
def test_possessivo_nao_vira_variante_e_mantem_apostrofo_s(tmp_path):
    ref = _criar_ref(tmp_path, "poss", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "Carlos went to Carlos's house."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "Carlos’s dog barked at the door."},
    ])
    roteiro = modelado.montar_roteiro(ref, [{"de": "Carlos", "para": "Diego"}])
    fala = _fala(roteiro)
    assert fala == "Diego went to Diego's house. Diego’s dog barked at the door."
    assert all("'" not in t["de"] and "’" not in t["de"]
               for t in roteiro["trocas_de_nome"])
    modelado.conferir_literal(ref, roteiro)


# 2. Maria->Sofia com MARIA e María no texto
def test_variantes_caixa_e_acento_de_nome_da_base_viram_o_mesmo_substituto(tmp_path):
    ref = _criar_ref(tmp_path, "maria-var", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "Maria heard MARIA calling."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "Then María opened the door."},
    ])
    roteiro = modelado.montar_roteiro(ref, [{"de": "Maria", "para": "SOFIA"}])
    fala = _fala(roteiro)
    assert fala == "Sofia heard Sofia calling. Then Sofia opened the door."
    modelado.conferir_literal(ref, roteiro)


# 3. de multipalavra nao troca palavras comuns (A vivid -> David)
def test_variante_multipalavra_nunca_troca_palavras_comuns(tmp_path):
    ref = _criar_ref(tmp_path, "john-miller", [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "John Miller could not sleep."},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "A vivid nightmare woke John Miller."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    fala = _fala(roteiro)
    assert fala == "David could not sleep. A vivid nightmare woke David."
    assert "A vivid" in fala
    modelado.conferir_literal(ref, roteiro)


# 4. Nome multipalavra dividido entre dois cues do VTT
def test_nome_multipalavra_dividido_entre_cues_passa_no_conferir_literal(tmp_path):
    ref = _criar_ref(tmp_path, "split-same-scene", [
        {"inicio_s": 0.0, "fim_s": 3.0, "texto": "One night John"},
        {"inicio_s": 3.0, "fim_s": 7.0, "texto": "miller heard a whisper."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    assert _fala(roteiro) == "One night David heard a whisper."
    modelado.conferir_literal(ref, roteiro)


def test_nome_multipalavra_dividido_entre_cenas_passa_no_conferir_literal(tmp_path):
    ref = _criar_ref(tmp_path, "split-cross-scene", [
        {"inicio_s": 0.0, "fim_s": 16.0,
         "texto": "Long into the freezing midnight John"},
        {"inicio_s": 16.0, "fim_s": 22.0,
         "texto": "miller heard footsteps behind him."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "John Miller", "para": "David"}])
    assert len(roteiro["cenas"]) == 2
    assert _fala(roteiro) == (
        "Long into the freezing midnight David heard footsteps behind him.")
    modelado.conferir_literal(ref, roteiro)


# 5. _pessoa_plausivel recusa entidades acentuadas, compostas, hifen e tratamentos com ponto
@pytest.mark.parametrize("nome", [
    "Silbón",
    "Boitatá",
    "Charro Negro",
    "Teyau Kin",
    "Kuchisake-onna",
    "Mr. Smith",
    "Dr. Reyes",
])
def test_pessoa_plausivel_recusa_entidades_e_tratamentos(nome):
    texto = f"Everyone in the village feared {nome} after dark."
    assert not modelado._pessoa_plausivel(nome, texto)


# 6a. cultura_e_trocas: grafia com caixa diferente (Lallo->LALO + nomes [Lalo])
def test_cultura_e_trocas_unifica_grafia_em_caixa_alta_com_nome_inventado(monkeypatch):
    texto = "Lallo walked down the road. Lalo never returned."
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lalo"],
        "grafias": [{"errado": "Lallo", "certo": "LALO"}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-a", evidencia="LALO")
    trocas = modelado.trocas_efetivas(resultado["trocas"], texto)
    fala = modelado.aplicar_trocas(texto, trocas)
    destinos = {t["para"] for t in trocas}
    assert len(destinos) == 1
    substituto = next(iter(destinos))
    assert substituto.casefold() != "lalo"
    assert fala == f"{substituto} walked down the road. {substituto} never returned."


# 6b. cultura_e_trocas: grafia Lallo->Lalo + nomes [Lallo]
def test_cultura_e_trocas_unifica_quando_errado_esta_em_nomes_inventados(monkeypatch):
    texto = "Lallo walked down the road. Lalo never returned."
    monkeypatch.setattr(llm, "completar", lambda mensagens: json.dumps({
        "cultura": "mexicana",
        "nomes_inventados": ["Lallo"],
        "grafias": [{"errado": "Lallo", "certo": "Lalo"}],
    }))
    resultado = modelado.cultura_e_trocas(
        texto, False, referencia_id="lalo-b", evidencia="Lalo")
    trocas = modelado.trocas_efetivas(resultado["trocas"], texto)
    fala = modelado.aplicar_trocas(texto, trocas)
    destinos = {t["para"] for t in trocas}
    assert len(destinos) == 1
    substituto = next(iter(destinos))
    assert substituto.casefold() != "lalo"
    assert "Lalo" not in fala and "Lallo" not in fala
    assert fala == f"{substituto} walked down the road. {substituto} never returned."


# 7. trocas_salvas nao grava cache em resposta invalida e usa escrita atomica
def test_trocas_salvas_nao_grava_cache_em_resposta_invalida(tmp_path, monkeypatch):
    ref = {"pasta": str(tmp_path)}
    respostas = iter([
        {"cultura": None, "trocas": [], "titulo": None, "capa": None},
        {"cultura": "mexicana", "trocas": [{"de": "Lalo", "para": "Diego"}]},
    ])
    chamadas = []

    def calcular():
        chamadas.append(1)
        return next(respostas)

    gravacoes = []
    original_atomic = artifacts.atomic_json

    def espiao_atomic(path, value):
        gravacoes.append(str(path))
        return original_atomic(path, value)

    monkeypatch.setattr(artifacts, "atomic_json", espiao_atomic)

    primeiro = modelado.trocas_salvas(ref, calcular)
    assert primeiro == {"cultura": None, "trocas": []}
    assert not (tmp_path / "trocas.json").exists()
    assert gravacoes == []

    segundo = modelado.trocas_salvas(ref, calcular)
    assert segundo == {"cultura": "mexicana",
                       "trocas": [{"de": "Lalo", "para": "Diego"}]}
    assert (tmp_path / "trocas.json").exists()
    assert len(gravacoes) == 1
    assert len(chamadas) == 2


# 8. _genero_do_nome ignora acento e usa primeiro nome
def test_genero_do_nome_sem_acento_e_primeiro_nome():
    assert modelado._genero_do_nome("María") == "feminino"
    assert modelado._genero_do_nome("Maria Santos") == "feminino"
    assert modelado._genero_do_nome("José García") == "masculino"
    femininos = set(modelado.base_de_nomes()["mexicana"]["feminino"])
    for nome in ("María", "Maria Santos"):
        subst = modelado._escolher_substituto(
            nome, "mexicana", f"{nome} heard a voice.", set(), "ref-gen")
        assert subst in femininos


# 9. _escolher_substituto e _nome_no_texto ignoram caixa e acento
def test_escolher_substituto_evita_nome_em_caixa_alta_ou_acentuado():
    assert modelado._nome_no_texto("Diego", "DIEGO ran into the woods.")
    assert modelado._nome_no_texto("Jose", "José ran into the woods.")
    masculinos = list(modelado.base_de_nomes()["mexicana"]["masculino"])
    outros_usados = {n.casefold() for n in masculinos if n not in ("Diego", "Carlos")}
    subst = modelado._escolher_substituto(
        "Carlos", "mexicana", "Carlos met DIEGO at midnight.",
        outros_usados, "ref-diego")
    assert subst is None


# 10. _titulo_valido e texto_da_capa recusam hashtag, @handle, emoji e nome inventado
@pytest.mark.parametrize("titulo_ruim", [
    "The Door #folklore",
    "The Door @darkcreator",
    "The Door 👻",
    "Carlos at the Door",
    "CARLOS at the Door",
    "María at the Door",
])
def test_titulo_valido_recusa_marcadores_e_nome_inventado(titulo_ruim):
    assert modelado._titulo_valido(
        titulo_ruim, "other description",
        nomes_inventados=["Carlos", "Maria"]) is None


def test_texto_da_capa_nao_vaza_nome_inventado_via_titulo_llm(tmp_path):
    capa = modelado.texto_da_capa(
        None,
        "Diego heard footsteps outside.",
        "Diego heard footsteps outside.",
        titulo_llm="Carlos in the Woods",
        nomes_inventados=["Carlos"],
    )
    assert "Carlos" not in capa

    ref = _criar_ref(tmp_path, "titulo-vaza", [
        {"inicio_s": 0.0, "fim_s": 8.0,
         "texto": "Carlos heard footsteps outside the window."},
    ])
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "Carlos", "para": "Diego"}],
        titulo="Carlos in the Woods", capa=None)
    assert "Carlos" not in roteiro["titulo"]
    assert "Carlos" not in roteiro["gancho_tela"]["texto"]


# 11. conferir_literal recusa reescrita arbitraria em trocas_de_nome
@pytest.mark.parametrize("troca_invalida", [
    {"de": "walked down the road", "para": "ran away quickly"},
    {"de": "night", "para": "day"},
    {"de": "Silbón", "para": "Diego"},
    {"de": "Mr. Smith", "para": "Diego"},
    {"de": "Carlos", "para": "the monster in the basement"},
])
def test_conferir_literal_recusa_troca_arbitraria(tmp_path, troca_invalida):
    fala_orig = (
        "One night Carlos walked down the road with Mr. Smith "
        "and heard Silbón whistle."
    )
    ref = _criar_ref(tmp_path, "literal-tamper", [
        {"inicio_s": 0.0, "fim_s": 8.0, "texto": fala_orig},
    ])
    roteiro = modelado.montar_roteiro(ref, [])
    roteiro["trocas_de_nome"] = [troca_invalida]
    roteiro["cenas"][0]["fala"] = modelado.aplicar_trocas(
        fala_orig, [troca_invalida])
    with pytest.raises(ValueError):
        modelado.conferir_literal(ref, roteiro)


# 12. montar_roteiro usa maior fim_s em cues sobrepostos
def test_montar_roteiro_usa_maior_fim_s_em_cues_sobrepostos(tmp_path):
    frases = [
        {"inicio_s": 0.0, "fim_s": 12.0,
         "texto": "A long whisper echoed across the field"},
        {"inicio_s": 2.0, "fim_s": 4.0,
         "texto": "and froze the air."},
    ]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 4.0, "tipo": "ilustracao",
         "assunto": "shot 1", "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a dark field in woodcut"},
        {"inicio_s": 4.0, "fim_s": 8.0, "tipo": "ilustracao",
         "assunto": "shot 2", "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a tall figure in woodcut"},
        {"inicio_s": 8.0, "fim_s": 12.0, "tipo": "ilustracao",
         "assunto": "shot 3", "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "glowing eyes in woodcut"},
    ]
    ref = _criar_ref(tmp_path, "overlap", frases, tomadas=tomadas)
    roteiro = modelado.montar_roteiro(ref, [])
    assert len(roteiro["cenas"]) == 1
    assert len(roteiro["cenas"][0]["imagens"]) == 3
