from pathlib import Path

from PIL import Image

from dramamuse import acervo_imagens as acervo


def test_busca_retorna_rosto_canonico_aprovado_da_dalva():
    raiz = Path(__file__).resolve().parents[1] / 'assets' / 'acervo'
    pedido = acervo.Necessidade(descricao='referência canônica de rosto', personagem='dalva')
    asset = acervo.buscar(pedido, raiz)
    assert asset is not None
    assert (asset['status'], asset['seed'], asset['modelo']) == ('aprovada', 3333, 'runware:400@2')
    assert asset['aprovado_por'] == 'Marcos'
    assert asset['aprovado_em'] == '2026-11-10T23:46:00-03:00'
    assert asset['card'] == 'OIT-141'
    with Image.open(raiz / asset['arquivo']) as imagem:
        assert imagem.size == (768, 1344)
