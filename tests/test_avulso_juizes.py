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


def test_pareceres_individuais_markdown_usam_ultima_rodada(tmp_path):
    pasta = tmp_path / 'juizes'
    pasta.mkdir()
    for familia in ('glm', 'minimax', 'deepseek'):
        for rodada in (1, 2):
            dado = {'episodio': 'ep01', 'notas': {'gancho': 9, 'coerencia': 8.5},
                    'contradicoes': ['erro'] if rodada == 1 else []}
            (pasta / f'ep01-{familia}-r{rodada}.md').write_text(
                f'# ep01 — {familia}-model — rodada {rodada}\n```json\n{json.dumps(dado)}\n```', encoding='utf-8')
    assert juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]
    arquivo = pasta / 'ep01-glm-r2.md'
    arquivo.write_text(arquivo.read_text().replace('"contradicoes": []', '"contradicoes": ["erro"]'), encoding='utf-8')
    assert not juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]


def test_pareceres_markdown_recusam_dois_modelos_da_mesma_familia(tmp_path):
    pasta = tmp_path / 'juizes'
    pasta.mkdir()
    for modelo in ('gpt', 'openai', 'grok'):
        dado = {'episodio': 'ep01', 'notas': {'gancho': 9}, 'contradicoes': []}
        (pasta / f'ep01-{modelo}-r1.md').write_text(
            f'# ep01 — {modelo}-model — rodada 1\n```json\n{json.dumps(dado)}\n```', encoding='utf-8')
    assert not juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]


def test_consolidado_markdown_tabela_falha_fechada(tmp_path):
    pasta = tmp_path / 'juizes'
    pasta.mkdir()
    arquivo = pasta / 'ep01.md'
    texto = '| Modelo | Nota |\n|---|---|\n| glm-5 | 9 |\n| minimax | 9.5 |\n| deepseek | 8.8 |\n\nContradições internas: 0\n'
    arquivo.write_text(texto, encoding='utf-8')
    assert juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]
    arquivo.write_text(texto.replace('Contradições internas: 0', ''), encoding='utf-8')
    assert not juizo_roteiro.aprovacao_avulso('ep01', str(tmp_path))[0]
