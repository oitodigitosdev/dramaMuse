import json

import pytest

from dramamuse import juizo_roteiro, verificar


@pytest.mark.parametrize("alteracao, esperado", [
    ({}, True),
    ({"modelos": ["grok", "gpt"]}, False),
    ({"modelos": ["gpt-5", "gpt-6", "grok"]}, False),
    ({"notas": [8.4, 8.4, 8.4]}, False),
    ({"notas": [7.9, 9.0, 9.0]}, False),
    ({"contradicoes_internas": 1}, False),
])
def test_aprovacao_avulso(tmp_path, alteracao, esperado):
    pasta = tmp_path / "avulsos" / "juizes"
    pasta.mkdir(parents=True)
    registro = {"modelos": ["grok-4", "gpt-6", "deepseek-v4"],
                "notas": [9, 8.5, 8.5], "contradicoes_internas": 0}
    registro.update(alteracao)
    (pasta / "ep01.json").write_text(json.dumps(registro), encoding="utf-8")
    ok, _ = juizo_roteiro.aprovacao_avulso("ep01", str(pasta.parent))
    assert ok is esperado
    check = verificar._checar_aprovacao_juizes(
        str(tmp_path / "out"), {"id": "ep01", "avulso": True,
                                 "pasta_avulsos": str(pasta.parent)}, obrigatoria=True)
    assert check is not None and check.ok is esperado


def test_episodio_de_temporada_nao_pode_se_declarar_avulso(tmp_path):
    pasta = tmp_path / 'juizes'
    pasta.mkdir()
    (pasta / 's01e11.json').write_text(json.dumps({
        'modelos': ['grok-4', 'gpt-6', 'deepseek-v4'],
        'notas': [9, 9, 9], 'contradicoes_internas': 0}), encoding='utf-8')
    check = verificar._checar_aprovacao_juizes(str(tmp_path), {
        'id': 's01e11', 'avulso': True, 'pasta_avulsos': str(tmp_path)}, obrigatoria=True)
    assert check is not None and not check.ok


def test_nomes_alternativos_da_mesma_familia_reprovam(tmp_path):
    pasta = tmp_path / 'juizes'
    pasta.mkdir()
    (pasta / 'ep01.json').write_text(json.dumps({
        'modelos': ['openai/gpt-6', 'gpt-5', 'grok-4'],
        'notas': [9, 9, 9], 'contradicoes_internas': 0}), encoding='utf-8')
    assert not juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]
