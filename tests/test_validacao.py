"""OIT-75: filtro anti-slop, rehook de meio e loop invisivel, medidos sem rede."""
import json
from pathlib import Path

import pytest

from dramamuse import fabrica_roteiros, juizes, juizes_llm, llm_prompt, validacao
from dramamuse.contrato import EN_FOLCLORE, PT_40S
from dramamuse.fabrica_roteiros import CONTRATO_DO_CORPUS
from dramamuse.temporada import PALETA_TEMPORADA_PADRAO

PLANO = Path(__file__).resolve().parents[1] / "docs" / "canal-en" / "S01.json"

FICHA_17 = {
    "n": 17, "id": "S01E17", "criatura": "iara", "estrutura": "found_diary",
    "local": "Rio Negro, near Novo Airão, Amazonas",
}


def _roteiro_17() -> dict:
    return fabrica_roteiros.roteiro(17, FICHA_17)


def _com_falas(*falas: str) -> dict:
    return {"cenas": [{"fala": fala} for fala in falas]}


# --- achar_frases_slop -------------------------------------------------------

def test_achar_frases_slop_en_pega_a_fala_sem_caixa():
    roteiro = _com_falas("The cab went quiet. Little did they know what waited.",
                         "The road kept going.")

    assert validacao.achar_frases_slop(roteiro) == ["little did they know"]


def test_achar_frases_slop_pt_pega_titulo_do_post_sem_acento():
    roteiro = {
        "titulo": "A Estrada",
        "metadados": {"titulo_post": "A Estrada | Gelou o Sangue"},
        "cenas": [{"fala": "Ele dirigiu a noite inteira."}],
    }

    assert validacao.achar_frases_slop(roteiro) == ["gelou o sangue"]


@pytest.mark.parametrize("campo", ["titulo", "gancho_proximo"])
def test_achar_frases_slop_mede_titulo_e_gancho(campo):
    roteiro = {"cenas": [{"fala": "Nothing moved on the road."}], campo: "A testament to the night"}

    assert validacao.achar_frases_slop(roteiro) == ["testament to"]


def test_achar_frases_slop_nao_repete_a_mesma_frase():
    roteiro = _com_falas("Blood ran cold.", "Blood ran cold again.", "Blood ran cold.")

    assert validacao.achar_frases_slop(roteiro) == ["blood ran cold"]


def test_achar_frases_slop_roteiro_limpo_devolve_vazio():
    assert validacao.achar_frases_slop(_roteiro_17()) == []


def test_achar_frases_slop_aceita_roteiro_vazio():
    assert validacao.achar_frases_slop({}) == []


# --- validar_rehook_meio -----------------------------------------------------

def test_rehook_declarado_passa_mesmo_sem_marcador_na_cena():
    roteiro = _com_falas("a", "b", "c", "d", "e")
    roteiro["rehook"] = "The rule was not a warning; it was an instruction."

    ok, detalhe = validacao.validar_rehook_meio(roteiro)

    assert ok and "declarado" in detalhe


def test_rehook_marcador_na_cena_3_passa():
    roteiro = _com_falas(
        "The light was on the water.",
        "The fisherman looked away.",
        "The light wasn't following the river; it traced a name.",
        "He would not say it twice.",
        "It came down the sand.",
        "The light stopped at the road.",
    )

    ok, detalhe = validacao.validar_rehook_meio(roteiro)

    assert ok and "cenas 3-4" in detalhe


def test_rehook_subida_reta_reprova():
    roteiro = _com_falas(
        "The light was on the water.",
        "The fisherman looked away.",
        "The light crossed the mangrove unbroken.",
        "He drew it in the sand.",
        "It came down to the sand.",
        "The night ended.",
    )

    ok, detalhe = validacao.validar_rehook_meio(roteiro)

    assert not ok
    assert "rehook de meio ausente" in detalhe


def test_rehook_reprova_sem_cena_3_e_4():
    ok, detalhe = validacao.validar_rehook_meio(_com_falas("a", "b", "c"))

    assert not ok and "cenas" in detalhe


def test_rehook_declarado_curto_demais_reprova():
    roteiro = _com_falas("a", "b", "c", "d", "e")
    roteiro["rehook"] = "but then"

    ok, _ = validacao.validar_rehook_meio(roteiro)

    assert not ok


# --- validar_loop_invisivel --------------------------------------------------

def test_loop_com_loop_fim_inicio_passa():
    roteiro = _com_falas("The vine waits.", "The truck is gone.", "The vine is tied.")
    roteiro["loop_fim_inicio"] = "the vine"

    ok, detalhe = validacao.validar_loop_invisivel(roteiro)

    assert ok and "the vine" in detalhe


@pytest.mark.parametrize("despedida", [
    "That was the whole story. The end.",
    "So drive safe, and thanks for watching.",
    "If you liked the tape, subscribe.",
    "Come back tomorrow and follow for more.",
])
def test_loop_reprova_despedida(despedida):
    roteiro = _com_falas("The vine waits.", despedida)
    roteiro["loop_fim_inicio"] = "the vine"

    ok, detalhe = validacao.validar_loop_invisivel(roteiro)

    assert not ok and "assina embaixo" in detalhe


def test_loop_ponte_lexical_entre_cena_1_e_ultima_passa():
    roteiro = _com_falas(
        "The vine waits at the trailhead tonight.",
        "The truck is gone.",
        "Nobody finds the vine again.",
    )

    ok, detalhe = validacao.validar_loop_invisivel(roteiro)

    assert ok and "ponte lexical" in detalhe


def test_loop_sem_ponte_e_sem_campo_reprova():
    roteiro = _com_falas("The river was black.", "The truck is gone.", "I drove home.")

    ok, detalhe = validacao.validar_loop_invisivel(roteiro)

    assert not ok and "loop invisivel ausente" in detalhe


def test_loop_sem_fala_reprova():
    ok, detalhe = validacao.validar_loop_invisivel({"cenas": []})

    assert not ok and "sem fala" in detalhe


# --- juiz de estrutura -------------------------------------------------------

def test_juiz_reprova_slop_no_titulo_nomeando_a_frase():
    roteiro = _roteiro_17()
    roteiro["titulo"] = "Blood Ran Cold"

    rel = juizes.julgar_episodio(roteiro)

    assert not rel["ok"]
    assert any("blood ran cold" in p for p in rel["problemas"])
    nota = next(n for n in rel["notas"] if n["nome"] == "anti_slop")
    assert nota["ok"] is False and "blood ran cold" in nota["detalhe"]


def test_juiz_aprova_o_roteiro_autorado_com_as_notas_novas():
    rel = juizes.julgar_episodio(_roteiro_17(), ct=CONTRATO_DO_CORPUS)

    assert rel["ok"], rel["problemas"]
    nomes = {n["nome"] for n in rel["notas"]}
    assert {"anti_slop", "rehook_meio", "loop_invisivel"} <= nomes


def test_avaliar_estrutura_exige_rehook_fora_da_fabrica():
    roteiro = _com_falas("The light was on the water.", "The fisherman looked away.",
                         "The light crossed the mangrove.", "He drew it in the sand.",
                         "It came down to the sand.", "The night ended.")

    rel = juizes.avaliar_estrutura(roteiro, EN_FOLCLORE)

    assert not rel["ok"]
    assert rel["perfil"] == "en_folclore"
    assert any("rehook de meio" in p for p in rel["problemas"])


def test_avaliar_estrutura_aceita_o_roteiro_autorado():
    rel = juizes.avaliar_estrutura(_roteiro_17(), CONTRATO_DO_CORPUS)

    assert rel["ok"], rel["problemas"]


# --- prompts -----------------------------------------------------------------

def test_prompt_en_pede_rehook_loop_e_anti_slop():
    pedido = llm_prompt._prompt_usuario_en("s01e17 season outline", EN_FOLCLORE)

    assert "MID-VIDEO REHOOK" in pedido
    assert "SEAMLESS LOOP" in pedido
    assert "NO AI CLICHES" in pedido
    assert "little did they know" in pedido
    assert "rehook" in pedido and "loop_fim_inicio" in pedido


def test_prompt_pt_pede_rehook_loop_e_anti_slop():
    pedido = llm_prompt._prompt_usuario("tema", PT_40S)

    assert "REHOOK DE MEIO" in pedido
    assert "LOOP INVISIVEL" in pedido
    assert "SEM CLICHE DE IA" in pedido


def test_system_en_carrega_as_regras_de_estrutura():
    assert "MID-VIDEO REHOOK" in llm_prompt.SYSTEM_EN
    assert "SEAMLESS LOOP" in llm_prompt.SYSTEM_EN
    assert "NO AI CLICHES" in llm_prompt.SYSTEM_EN


def test_rubrica_do_juiz_llm_avalia_rehook_loop_e_slop():
    prompt = juizes_llm._prompt_episodio(_roteiro_17(), "", None, None)

    assert "MID-VIDEO REHOOK" in prompt
    assert "SEAMLESS LOOP" in prompt
    assert "slop" in prompt
    assert "blood ran cold" in prompt


def test_juiz_llm_reprova_slop_da_lista_compartilhada_no_texto_falado():
    assert "blood ran cold" in juizes_llm._clichas_literais("My blood ran cold.")


# --- fabrica autorada --------------------------------------------------------

def test_todo_episodio_autorado_cumpre_o_padrao_oit_75():
    plano = json.loads(PLANO.read_text(encoding="utf-8"))
    fichas = {item["n"]: item for item in plano["episodios"]}
    for numero in range(16, 31):
        roteiro = fabrica_roteiros.roteiro(numero, fichas[numero])
        assert validacao.achar_frases_slop(roteiro) == [], numero
        assert validacao.validar_rehook_meio(roteiro)[0], numero
        assert validacao.validar_loop_invisivel(roteiro)[0], numero
        assert roteiro["rehook"].strip(), numero
        assert roteiro["loop_fim_inicio"].strip(), numero
        assert roteiro["loop_bridge"].strip(), numero
        assert roteiro["paleta_temporada"] == PALETA_TEMPORADA_PADRAO, numero
        assert juizes.julgar_episodio(roteiro, "", fichas[numero],
                                      ct=CONTRATO_DO_CORPUS)["ok"], numero


@pytest.mark.parametrize(("roteiro", "campo", "termo"), [
    ({"titulo": "The BRAZILIAN   Night"}, "titulo", "brazilian night"),
    ({"titulo_post": "A TRUE STORY"}, "titulo_post", "true story"),
    ({"metadados": {"titulo_post": "Based on a true story"}},
     "metadados.titulo_post", "based on a true story"),
    ({"gancho_proximo": "A real event"}, "gancho_proximo", "real event"),
    ({"gancho_tela": "Real footage"}, "gancho_tela", "real footage"),
    ({"gancho_tela": {"texto": "Brazilian Night"}}, "gancho_tela", "brazilian night"),
    ({"cenas": [{"fala": "Real footage"}]}, "cena 1", "real footage"),
    ({"cenas": [{"prompt_imagem": "BLOOD"}]}, "prompt_imagem", "blood"),
    ({"cenas": [{"imagens": ["real EVENT"]}]}, "imagens[1]", "real event"),
    ({"cenas": [{"imagens": [{"personagens": "a KID"}]}]}, "imagens[1]", "kid"),
])
def test_conformidade_reprova_texto(roteiro, campo, termo):
    erros = validacao.validar_conformidade_canal(roteiro)
    assert any(campo in erro and termo in erro for erro in erros)


def test_conformidade_aceita_substrings_e_termos_de_imagem_em_fala():
    assert validacao.validar_conformidade_canal({
        "cenas": [{"fala": "The child traced the bloodline.",
                   "prompt_imagem": "Bloodline sigil in foreground",
                   "imagens": ["childhood home", {"descricao": "A minority of the trees"}]}],
    }) == []


@pytest.mark.parametrize("termo", ["child", "kid", "minor", "gore", "blood", "mutilated"])
def test_conformidade_reprova_palavra_de_imagem_com_pontuacao(termo):
    erros = validacao.validar_conformidade_canal(
        {"cenas": [{}, {"prompt_imagem": f"Fog, ({termo.upper()})."}]})
    assert len(erros) == 1
    assert "cena 2.prompt_imagem" in erros[0] and termo in erros[0]
