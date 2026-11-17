import json

from dramamuse import llm, pipeline, temporada, estilo_xilogravura
from dramamuse.contrato import EN_FOLCLORE


def sem_temporada(*args, **kwargs):
    raise AssertionError('o padrão avulso não pode consultar temporada')


def test_prompt_padrao_e_independente_e_xilogravura():
    pedido = llm._prompt_usuario_en('A ferry at midnight', EN_FOLCLORE)
    assert estilo_xilogravura.ESTILO in pedido
    assert 'abre_do_anterior' not in pedido
    assert 'S01ENN' not in pedido
    assert 'standalone' in pedido.lower()


def test_imagem_padrao_nao_volta_ao_fotografico():
    prompt = pipeline._prompt_da_imagem('A wooden gate', perfil='en_folclore')
    assert estilo_xilogravura.ESTILO in prompt
    assert '#D9822B' not in prompt


def test_lote_padrao_sem_temporada_nem_fila(tmp_path, monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setattr(temporada, 'preparar_geracao', sem_temporada)
    calls = []
    monkeypatch.setattr(pipeline, 'rodar_tema', lambda tema, out, **kw: calls.append((tema, kw)) or {'pasta': out})
    assert len(pipeline.rodar_lote(str(tmp_path/'ausente.txt'), str(tmp_path/'out'), dry_run=True)) == 1
    assert calls[0][0].startswith('avulso-')
    assert calls[0][1].get('prep') is None


def test_roteirista_padrao_nao_le_temporada(monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setattr(temporada, 'preparar_geracao', sem_temporada)
    monkeypatch.setattr(llm, '_config_llm', lambda: llm.ConfigLLM(llm.GEMINI_BASE, llm.GEMINI_MODEL, 'fixture', 'high', 32000, 'gemini'))
    script = llm._modelo_local_en('A ferry at midnight')
    monkeypatch.setattr(llm, 'completar', lambda *a, **k: json.dumps(script))
    result = llm.gerar_roteiro('A ferry at midnight')
    assert result['avulso'] is True
    assert 'abre_do_anterior' not in result
    assert 'gancho_proximo' not in result


def test_entrada_cli_aceita_premissa_sem_temporada(tmp_path, monkeypatch):
    import sys
    from dramamuse import cli
    calls = []
    monkeypatch.setattr(pipeline, 'rodar_tema', lambda *a, **kw: calls.append((a, kw)))
    monkeypatch.setattr(sys, 'argv', ['dramamuse', '--tema', 'A ferry at midnight', '--out', str(tmp_path), '--dry-run'])
    cli.main()
    assert calls[0][0][0] == 'A ferry at midnight'
