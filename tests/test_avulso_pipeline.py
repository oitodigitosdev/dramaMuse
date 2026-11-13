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


def test_cli_avulso_encaminha_roteiro(tmp_path, monkeypatch):
    import sys
    from dramamuse import cli
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    caminho = tmp_path / 'ep01.md'
    caminho.write_text('```json\n' + json.dumps({'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}]}]}) + '\n```', encoding='utf-8')
    chamadas = []
    monkeypatch.setattr(pipeline, 'rodar_tema', lambda *a, **k: chamadas.append((a, k)))
    monkeypatch.setattr(sys, 'argv', ['dramamuse', '--avulso', str(caminho), '--dry-run'])
    cli.main()
    assert chamadas[0][1]['roteiro_avulso']['id'] == 'ep01'


def test_imagens_no_formato_real_aceitam_prompt(tmp_path):
    caminho = tmp_path / 'ep01.md'
    caminho.write_text('```json\n' + json.dumps({'cenas': [{'fala': 'A door opened.', 'imagens': [{'prompt': 'a door'}]}]}) + '\n```', encoding='utf-8')
    roteiro = pipeline.ler_avulso(str(caminho))
    assert roteiro['cenas'][0]['imagens'][0]['descricao'] == 'a door'


def test_contrato_avulso_aceita_265_palavras(monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    cenas = [{'fala': ' '.join(['word'] * (34 if i == 0 else 33)),
              'imagens': [{'descricao': 'a door'}, {'descricao': 'a room'}]}
             for i in range(8)]
    roteiro = {'titulo': 'A casa', 'avulso': True, 'cenas': cenas}
    assert pipeline._normalizar_roteiro(roteiro, 'ep01')['avulso'] is True


def test_runware_avulso_envia_referencia_e_configuracao(tmp_path, monkeypatch):
    import base64
    from pathlib import Path
    from dramamuse import minimax

    monkeypatch.setenv('RUNWARE_API_KEY', 'teste')
    chamadas = []
    imagem = Path('assets/acervo/imagens/dalva/v002.jpg').read_bytes()

    class Resposta:
        status_code = 200
        content = imagem
        def raise_for_status(self):
            pass
        def json(self):
            return {'data': [{'imageURL': 'https://example.invalid/image.jpg'}]}

    def post(url, **kwargs):
        chamadas.append(kwargs['json'][0])
        return Resposta()

    monkeypatch.setattr(minimax.requests, 'post', post)
    monkeypatch.setattr(minimax.requests, 'get', lambda *a, **k: Resposta())
    monkeypatch.setattr(minimax, 'executar_http', lambda func, *a, _servico=None, **k: func(*a, **k))
    for indice, personagens in enumerate((['dalva'], [], 'dalva'), 1):
        img = {'descricao': 'A figure', 'personagens': personagens}
        minimax.gerar_imagem('prompt', str(tmp_path / f'{indice}.jpg'),
                             **pipeline._opcoes_imagem_avulsa(img, indice))
    for item in chamadas:
        assert (item['model'], item['width'], item['height']) == ('runware:400@2', 768, 1344)
    assert [p['seed'] for p in chamadas] == [4242, 4243, 4244]
    esperado = 'data:image/jpeg;base64,' + base64.b64encode(imagem).decode('ascii')
    assert chamadas[0]['inputs']['referenceImages'] == [esperado]
    assert 'inputs' not in chamadas[1]
    assert chamadas[2]['inputs']['referenceImages'] == [esperado]


def test_teto_barra_antes_de_gerar(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    roteiro = {'cenas': [{'imagens': [{}, {}]}]}
    with pytest.raises(ValueError, match='excede --teto-usd'):
        pipeline.rodar_tema('ep01', str(tmp_path), roteiro_avulso=roteiro, teto_usd=0.001)
    assert not list(tmp_path.iterdir())


def test_gerar_imagem_sem_parametros_novos_mantem_fallback(tmp_path, monkeypatch):
    from dramamuse import minimax
    monkeypatch.setenv('RUNWARE_API_KEY', 'teste')
    chamadas = []
    monkeypatch.setattr(minimax, '_gerar_runware', lambda prompt, destino, **kw: chamadas.append(kw))
    assert minimax.gerar_imagem('prompt', str(tmp_path / 'img.jpg')) == 'runware'
    assert chamadas == [{'key': 'teste', 'model': 'runware:400@2', 'seed': None}]
