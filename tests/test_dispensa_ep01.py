import json
from pathlib import Path

from dramamuse.contrato import EN_FOLCLORE


def test_palavras_nao_bloqueiam_piloto_nem_outros_roteiros():
    roteiro = json.loads((Path(__file__).parent / 'fixtures/oit142/roteiro.json').read_text())
    for avulso in (True, False):
        roteiro['avulso'] = avulso
        assert not any(c.nome == 'palavras' and not c.ok
                       for c in EN_FOLCLORE.checar_roteiro(roteiro))
