import json
from pathlib import Path

from dramamuse.contrato import EN_FOLCLORE
from dramamuse.verificar import _checar_roteiro_com_dispensa


def test_dispensa_exclusiva_para_falas_aprovadas():
    roteiro = json.loads((Path(__file__).parent / 'fixtures/oit142/roteiro.json').read_text())
    palavra = lambda r: next(c for c in _checar_roteiro_com_dispensa(EN_FOLCLORE, r) if c.nome == 'palavras')
    assert palavra(roteiro).ok
    fala_original = roteiro['cenas'][0]['fala']
    roteiro['cenas'][0]['fala'] += ' another'
    assert not palavra(roteiro).ok
    roteiro['cenas'][0]['fala'] = fala_original
    roteiro['avulso'] = False
    assert not palavra(roteiro).ok
