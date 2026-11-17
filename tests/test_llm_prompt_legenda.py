"""O pedido EN separa o prefixo de estilo (imagens) da legenda do post (S01E15, 17/10/2026)."""
from dramamuse import llm
from dramamuse.contrato import perfil


def test_pedido_en_nao_manda_prefixar_a_legenda_do_post():
    pedido = llm._prompt_usuario_en("tema", perfil("en_folclore"))
    assert "Every descricao must start with" not in pedido
    from dramamuse.estilo_xilogravura import ESTILO
    assert f"All descriptions start with {ESTILO}." in pedido
    assert "No image-prompt words in viewer captions" in pedido
