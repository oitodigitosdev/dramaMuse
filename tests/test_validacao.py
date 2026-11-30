"""Regras anti-slop e estrutura nos prompts, medidos sem rede."""
from dramamuse import llm_prompt
from dramamuse.contrato import EN_FOLCLORE, PT_40S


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
