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


def test_fluxo_avulso_nao_carrega_temporada(tmp_path, monkeypatch):
    from dramamuse import temporada
    caminho = tmp_path / 'ep01.md'
    roteiro = {'titulo': 'A casa', 'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}]}]}
    caminho.write_text('```json\n' + json.dumps(roteiro) + '\n```', encoding='utf-8')
    monkeypatch.setattr(temporada, 'preparar_geracao', lambda: (_ for _ in ()).throw(AssertionError('temporada consultada')))
    capturados = []
    def gerar(pasta, tema, **kwargs):
        capturados.append(kwargs['roteiro_avulso'])
        return {'mp4': pasta + '/short.mp4', 'srt': pasta + '/legendas.srt', 'post': pasta + '/post.md'}
    monkeypatch.setattr(pipeline, '_gerar_episodio', gerar)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    pipeline.rodar_tema('ep01', str(tmp_path / 'out'), dry_run=True,
                         roteiro_avulso=pipeline.ler_avulso(str(caminho)))
    assert capturados[0]['id'] == 'ep01'
