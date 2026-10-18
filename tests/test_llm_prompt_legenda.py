"""O pedido EN separa o prefixo de estilo (imagens) da legenda do post (S01E15, 17/10/2026)."""
from dramamuse import llm
from dramamuse.contrato import perfil


def test_pedido_en_nao_manda_prefixar_a_legenda_do_post():
    pedido = llm._prompt_usuario_en("tema", perfil("en_folclore"))
    assert "Every descricao must start with" not in pedido
    assert f"Every image descricao (inside imagens) must start with: {llm.ESTILO_FIXO}." in pedido
    assert "metadados.descricao is the caption viewers read" in pedido
