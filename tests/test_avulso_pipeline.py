import json

import pytest

from dramamuse import pipeline, estilo_xilogravura


def test_le_roteiro_avulso_e_usa_estilo_atual(tmp_path):
    caminho = tmp_path / 'ep01.md'
    roteiro = {'titulo': 'A casa', 'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}, {'descricao': 'A room'}]}]}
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
    roteiro = {'titulo': 'A casa', 'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}, {'descricao': 'A room'}]}]}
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
    monkeypatch.setattr(cli, 'carregar_dotenv', lambda: None)
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    caminho = tmp_path / 'ep01.md'
    caminho.write_text('```json\n' + json.dumps({'cenas': [{'fala': 'A door opened.', 'imagens': [{'descricao': 'A door'}, {'descricao': 'A room'}]}]}) + '\n```', encoding='utf-8')
    chamadas = []
    monkeypatch.setattr(pipeline, 'rodar_tema', lambda *a, **k: chamadas.append((a, k)))
    monkeypatch.setattr(sys, 'argv', ['dramamuse', '--avulso', str(caminho), '--dry-run'])
    cli.main()
    assert chamadas[0][1]['roteiro_avulso']['id'] == 'ep01'


def test_imagens_no_formato_real_aceitam_prompt(tmp_path):
    caminho = tmp_path / 'ep01.md'
    caminho.write_text('```json\n' + json.dumps({'cenas': [{'fala': 'A door opened.', 'imagens': [{'prompt': 'a door'}, {'prompt': 'a room'}]}]}) + '\n```', encoding='utf-8')
    roteiro = pipeline.ler_avulso(str(caminho))
    assert roteiro['cenas'][0]['imagens'][0]['descricao'] == 'a door'


def test_contrato_avulso_usa_a_faixa_do_perfil(monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    cenas = [{'fala': ' '.join(['word'] * 35),
              'imagens': [{'descricao': 'a door'}, {'descricao': 'a room'}]}
             for _ in range(8)]
    roteiro = {'titulo': 'A casa', 'avulso': True, 'cenas': cenas}
    assert pipeline._normalizar_roteiro(roteiro, 'ep01')['avulso'] is True
    curto = {'titulo': 'A casa', 'avulso': True,
             'cenas': [{'fala': ' '.join(['word'] * 33),
                        'imagens': [{'descricao': 'a door'}, {'descricao': 'a room'}]}
                       for _ in range(8)]}
    assert pipeline._normalizar_roteiro(curto, 'ep01')['avulso'] is True


def test_runware_avulso_envia_configuracao_sem_referencia_da_serie(tmp_path, monkeypatch):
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
    assert 'inputs' not in chamadas[0]
    assert 'inputs' not in chamadas[1]
    assert 'inputs' not in chamadas[2]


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


def test_avulso_exige_runware_antes_de_gerar(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv('MINIMAX_API_KEY', 'teste')
    monkeypatch.setenv('TYPESAFE_API_KEY', 'teste')
    monkeypatch.delenv('RUNWARE_API_KEY', raising=False)
    monkeypatch.setattr(pipeline, '_gerar_episodio', lambda *a, **k: pytest.fail('geracao iniciada'))
    with pytest.raises(RuntimeError, match='RUNWARE_API_KEY ausente'):
        pipeline.rodar_tema('ep01', str(tmp_path), roteiro_avulso={'cenas': []})


def test_avulso_recusa_quantidade_de_imagens_antes_de_gerar(tmp_path):
    import pytest
    for quantidade in (0, 1, 3):
        caminho = tmp_path / 'ep01.md'
        caminho.write_text('```json\n' + json.dumps({'cenas': [{'imagens': [{'descricao': 'porta'}] * quantidade}]}) + '\n```')
        with pytest.raises(ValueError, match='exatamente 2 imagens'):
            pipeline.ler_avulso(str(caminho))


def test_capa_avulsa_nao_mostra_o_id_interno_no_selo(tmp_path, monkeypatch):
    from dramamuse import capa
    dados = []
    textos = []
    caber = capa._caber
    def registrar_texto(d, texto, *args, **kwargs):
        textos.append(texto)
        return caber(d, texto, *args, **kwargs)
    monkeypatch.setattr(capa, '_caber', registrar_texto)
    original = capa.desenhar_gancho
    def registrar(info):
        dados.append(info.copy())
        return original(info)
    monkeypatch.setattr(capa, 'desenhar_gancho', registrar)
    pipeline._capa_do_frame0(str(tmp_path), {'avulso': True,
                                             'id': 'avulso-2026-11-19-manha',
                                             'titulo': 'The Knocks'})
    assert dados[0]['selo'] == ''
    assert 'AVULSO-2026-11-19-MANHA' not in textos and 'S01 · E17' not in textos


def test_capa_avulsa_com_cultura_mostra_o_adjetivo_no_selo(tmp_path, monkeypatch):
    from dramamuse import capa
    textos = []
    caber = capa._caber
    def registrar_texto(d, texto, *args, **kwargs):
        textos.append(texto)
        return caber(d, texto, *args, **kwargs)
    monkeypatch.setattr(capa, '_caber', registrar_texto)
    pipeline._capa_do_frame0(str(tmp_path), {'avulso': True, 'id': 'viral-1',
                                             'cultura': 'chilena',
                                             'titulo': 'The Knocks'})
    assert 'CHILEAN FOLKLORE' in textos
    assert all('VIRAL-1' not in texto for texto in textos)


def test_falha_preserva_relatorio_de_custos(tmp_path, monkeypatch):
    import pytest
    def falhar(pasta, tema, **kwargs):
        conta = kwargs['custo_runware']
        conta['estimado_usd'] = 0.0008
        conta['imagens']['imagem-01.png'] = {'real_usd': 0.0, 'estimado_usd': 0.0008}
        raise RuntimeError('timeout')
    monkeypatch.setattr(pipeline, '_gerar_episodio', falhar)
    with pytest.raises(RuntimeError, match='timeout'):
        pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True)
    relatorios = list(tmp_path.glob('.*.custo-runware.json'))
    assert len(relatorios) == 1
    dados = json.loads(relatorios[0].read_text())
    assert dados['estimado_usd'] == 0.0008
    assert dados['imagens']['imagem-01.png']['estimado_usd'] == 0.0008


def test_retomada_preserva_custo_e_nao_amplia_teto(tmp_path, monkeypatch):
    import pytest
    contas = []
    def gerar(pasta, tema, **kwargs):
        conta = kwargs['custo_runware']
        contas.append(conta.copy())
        if len(contas) == 1:
            conta['real_usd'] = 0.01716
            conta['estimado_usd'] = 0.00169
            conta['maior_custo_usd'] = 0.00169
            raise RuntimeError('concurrentRequestLimitExceeded')
        return {'mp4': pasta + '/short.mp4', 'srt': pasta + '/legendas.srt',
                'post': pasta + '/post.md'}
    monkeypatch.setattr(pipeline, '_gerar_episodio', gerar)
    avulso = {'id': 'ep01', 'cenas': []}
    with pytest.raises(RuntimeError, match='concurrentRequestLimitExceeded'):
        pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True,
                            roteiro_avulso=avulso, teto_usd=0.025)
    pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True,
                        roteiro_avulso=avulso, teto_usd=0.1)
    assert contas[1]['real_usd'] == pytest.approx(0.01716)
    assert contas[1]['estimado_usd'] == pytest.approx(0.00169)
    assert contas[1]['maior_custo_usd'] == pytest.approx(0.00169)
    assert contas[1]['teto_usd'] == 0.025


@pytest.mark.parametrize("alteracao, esperadas", [("nenhuma", {16}), ("corrompida", {1, 16}),
                                              ("alterada", {1, 16}),
                                              ("prompt", set(range(1, 17)))])
def test_retomada_avulso_preserva_imagens_e_custo(tmp_path, monkeypatch, alteracao, esperadas):
    import os
    import pytest
    from PIL import Image
    from dramamuse import minimax, recuperacao
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setattr('dramamuse.juizo_roteiro.aprovacao_avulso', lambda *a: (True, 'ok'))
    monkeypatch.setattr('dramamuse.temas.julgar_roteiro', lambda *a, **k: (9, 'ok'))
    monkeypatch.setattr('dramamuse.musica.escolher', lambda *a, **k: None)
    monkeypatch.setattr('dramamuse.musica.classificar_humor', lambda *a, **k: '')
    original = recuperacao.executar
    def executar(pasta, etapa, produzir):
        if etapa == 'tts':
            return {'audio': 'narracao.mp3', 'durs': [10] * 8, 'marcas': [], 'sentencas': []}
        if etapa == 'legendas':
            raise RuntimeError('fim do teste')
        return original(pasta, etapa, produzir)
    monkeypatch.setattr(recuperacao, 'executar', executar)
    chamadas = []
    primeira = [True]
    def gerar(prompt, destino, **kw):
        chamadas.append((os.path.basename(destino), kw['custo']['real_usd']))
        if os.path.basename(destino) == 'imagem-16.png' and primeira[0]:
            # Permanente simula a execucao interrompida que exige retomada em
            # outro job, sem a retentativa interna que a falha passageira teria.
            raise recuperacao.Permanente('falha simulada')
        Image.new('RGB', (2, 2)).save(destino)
        kw['custo']['real_usd'] += 0.001
        return 'runware'
    monkeypatch.setattr(minimax, 'gerar_imagem', gerar)
    roteiro = {'id': 'ep01', 'avulso': True, 'titulo': 'Teste',
               'cenas': [{'fala': ' '.join(['word'] * 35),
                          'imagens': [{'descricao': f'cena {i} imagem {j}'} for j in range(2)]}
                         for i in range(8)]}
    with pytest.raises(recuperacao.Permanente, match='falha simulada'):
        pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True, roteiro_avulso=roteiro, teto_usd=.1)
    chamadas.clear()
    if alteracao == 'corrompida':
        (tmp_path / 'ep01' / 'imagem-01.png').write_bytes(b'invalida')
    elif alteracao == 'alterada':
        Image.new('RGB', (2, 2), 'red').save(tmp_path / 'ep01' / 'imagem-01.png')
    elif alteracao == 'prompt':
        roteiro['cenas'][0]['imagens'][0]['descricao'] = 'outra cena'
    primeira[0] = False
    if alteracao == 'prompt':
        with pytest.raises(RuntimeError, match='recibo Jev ausente, invalido ou obsoleto'):
            pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True, roteiro_avulso=roteiro, teto_usd=.1)
        assert not chamadas
        return
    with pytest.raises(RuntimeError, match='fim do teste'):
        pipeline.rodar_tema('ep01', str(tmp_path), dry_run=True, roteiro_avulso=roteiro, teto_usd=.1)
    assert {int(nome[7:9]) for nome, _ in chamadas} == esperadas
    assert min(custo for _, custo in chamadas) == pytest.approx(.015)


def test_capa_avulsa_usa_a_imagem_do_episodio_no_fundo(tmp_path):
    """O frame 0 mostra a ameaça da 1a imagem, não um fundo sem o episódio."""
    from PIL import Image
    Image.new('RGB', (768, 1344), (200, 20, 20)).save(tmp_path / 'imagem-01.png')
    caminho = pipeline._capa_do_frame0(
        str(tmp_path), {'avulso': True, 'id': 'avulso-2026-11-18', 'titulo': 'The Knocks'})
    with Image.open(caminho) as im:
        r, g, b = im.convert('RGB').getpixel((540, 960))
    assert r > 100 and r > 2 * g and r > 2 * b
