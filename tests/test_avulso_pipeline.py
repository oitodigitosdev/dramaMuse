import json

from dramamuse import pipeline, estilo_xilogravura


def test_le_roteiro_avulso_e_usa_estilo_atual(tmp_path):
    caminho = tmp_path / 'ep01.md'
    roteiro = {'titulo': 'A casa', 'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}]}]}
    caminho.write_text('```en\nA door opened.\n```\n```pt\nUma porta abriu.\n```\n```json\n' + json.dumps(roteiro) + '\n```', encoding='utf-8')
    lido = pipeline.ler_avulso(str(caminho))
    assert lido['cenas'] == roteiro['cenas']
    assert lido['id'] == 'ep01' and lido['avulso'] is True
    prompt = pipeline._prompt_da_imagem('A door', perfil='en_folclore', avulso=True)
    assert estilo_xilogravura.ESTILO in prompt
    assert '#D9822B' not in prompt
