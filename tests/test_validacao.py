"""OIT-75: filtro anti-slop, rehook de meio e loop invisivel, medidos sem rede."""
import pytest

from dramamuse import llm_prompt, validacao
from dramamuse.contrato import EN_FOLCLORE, PT_40S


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
    roteiro = _com_falas("The cab went quiet on the river road.",
                         "The recorder kept running.")

    assert validacao.achar_frases_slop(roteiro) == []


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


# --- prompts -----------------------------------------------------------------

def test_prompt_en_pede_rubrica_compartilhada_e_anti_slop():
    pedido = llm_prompt._prompt_usuario_en("A ferry at midnight", EN_FOLCLORE)

    assert EN_FOLCLORE.regras.rubrica in pedido
    assert "NO AI CLICHES" in pedido
    assert "little did they know" in pedido


def test_prompt_pt_pede_rehook_loop_e_anti_slop():
    pedido = llm_prompt._prompt_usuario("tema", PT_40S)

    assert "REHOOK DE MEIO" in pedido
    assert "LOOP INVISIVEL" in pedido
    assert "SEM CLICHE DE IA" in pedido


def test_system_en_mantem_anti_slop_sem_estrutura_mecanica():
    assert "MID-VIDEO REHOOK" not in llm_prompt.SYSTEM_EN
    assert "SEAMLESS LOOP" not in llm_prompt.SYSTEM_EN
    assert "NO AI CLICHES" in llm_prompt.SYSTEM_EN
