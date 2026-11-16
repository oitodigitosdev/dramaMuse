from pathlib import Path

from PIL import Image

from dramamuse import acervo_imagens as acervo


def test_referencia_retorna_rosto_canonico_aprovado_da_dalva():
    raiz = Path(__file__).resolve().parents[1] / 'assets' / 'acervo'
    pedido = acervo.Necessidade(descricao='referência canônica de rosto', personagem='dalva')
    asset = acervo.referencia(pedido, raiz)
    assert acervo.buscar(pedido, raiz) is None
    assert asset is not None
    assert (asset['status'], asset['seed'], asset['modelo']) == ('aprovada', 2222, 'runware:400@2')
    assert asset['aprovado_por'] == 'Marcos'
    assert asset['aprovado_em'] == '2026-11-11T21:39:00-03:00'
    assert asset['card'] == 'OIT-141'
    assert asset['versao'] == 2
    anterior = next(a for a in acervo.carregar(raiz) if a['seed'] == 3333)
    assert anterior['status'] == 'rejeitada'
    assert anterior['substituida_por'] == 2
    assert asset['seed'] != anterior['seed']
    with Image.open(raiz / asset['arquivo']) as imagem:
        assert imagem.size == (768, 1344)
