import json
from pathlib import Path

import pytest

from dramamuse import artifacts, publicar
from test_journal_r4 import ready, journal
from test_publicar import _pasta_verificada
from test_publication_expectations import draft, SCHEDULE, WRONG


def lost_edit(ready, monkeypatch):
    remote = draft(ready, monkeypatch)
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: dict(remote))
    def lose(*a):
        remote.update(status='scheduled', dueAt=SCHEDULE)
        raise TimeoutError('accepted edit lost')
    monkeypatch.setattr(publicar, 'editar_post', lose)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.agendar_rascunho(ready, ['youtube'], SCHEDULE)
    return remote


def prohibit_mutations(monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: pytest.fail('unexpected create'))
    monkeypatch.setattr(publicar, 'editar_post', lambda *a: pytest.fail('unexpected edit'))
    monkeypatch.setattr(publicar, '_host_verified', lambda *a: pytest.fail('unexpected upload'))


@pytest.mark.parametrize('change', ['policy', 'reapprove', 'missing_receipt', 'changed_video'])
def test_historical_known_id_survives_current_artifact_changes(ready, monkeypatch, change):
    remote = lost_edit(ready, monkeypatch)
    before = journal(ready)['operacoes'][0]
    policy = artifacts.verifier_policy()
    monkeypatch.setattr(artifacts, 'verifier_policy', lambda: {**policy, 'audiovisual.py': 'new-policy'})
    if change == 'reapprove':
        _pasta_verificada(Path(ready))
    elif change == 'missing_receipt':
        (Path(ready) / 'verificacao.json').unlink()
    elif change == 'changed_video':
        (Path(ready) / 'short.mp4').write_bytes(b'different video')
    queries = []
    monkeypatch.setattr(publicar, 'consultar_post', lambda token, ident: queries.append(ident) or remote)
    prohibit_mutations(monkeypatch)
    result = publicar.reconciliar_publicacao(ready, 'youtube')
    after = journal(ready)['operacoes'][0]
    assert result['id'] == 'draft'
    assert result['estado_editorial'] == 'agendado'
    assert queries == ['draft']
    assert after['intencao'] == before['intencao']
    assert after['intencao_sha256'] == before['intencao_sha256']
    assert after['hosted'] == before['hosted']
    assert after['destinos']['youtube']['tentativas'] == before['destinos']['youtube']['tentativas']
    for mutation in [lambda: publicar.publicar_episodio(ready, ['youtube'], rascunho=True),
                     lambda: publicar.agendar_rascunho(ready, ['youtube'], SCHEDULE)]:
        with pytest.raises((RuntimeError, FileNotFoundError)):
            mutation()
    assert queries == ['draft']


@pytest.mark.parametrize('field,value', [('text', 'different caption'), ('assets', []), ('dueAt', WRONG),
                                        ('channelId', 'other'), ('channelService', 'instagram')])
def test_historical_query_does_not_complete_divergent_remote(ready, monkeypatch, field, value):
    remote = lost_edit(ready, monkeypatch)
    remote[field] = value
    (Path(ready) / 'verificacao.json').unlink()
    prohibit_mutations(monkeypatch)
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: remote)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.reconciliar_publicacao(ready, 'youtube')
    op = journal(ready)['operacoes'][0]
    assert journal(ready)['resumo'] == 'incerto'
    assert op['destinos']['youtube']['estado']['post_id'] == 'draft'


@pytest.mark.parametrize('field', ['intention_hash', 'host_hash', 'wire_hash', 'missing_host', 'wrong_wire_identity'])
def test_corrupt_historical_binding_refuses_before_query(ready, monkeypatch, field):
    lost_edit(ready, monkeypatch)
    data = journal(ready)
    op = data['operacoes'][0]
    if field == 'intention_hash':
        op['intencao_sha256'] = 'bad'
    elif field == 'host_hash':
        op['hosted_sha256'] = 'bad'
    elif field == 'wire_hash':
        op['destinos']['youtube']['wire_sha256'] = 'bad'
    elif field == 'missing_host':
        del op['hosted']
    else:
        dest = op['destinos']['youtube']
        dest['wire']['id'] = 'not-the-causal-id'
        dest['wire_sha256'] = artifacts.digest(dest['wire'])
    (Path(ready) / 'publicacao.json').write_text(json.dumps(data))
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: pytest.fail('query with corrupted historical binding'))
    prohibit_mutations(monkeypatch)
    with pytest.raises(RuntimeError):
        publicar.reconciliar_publicacao(ready, 'youtube')


@pytest.mark.parametrize('var,value', [('BUFFER_ORG', 'other'), ('DRAMAMUSE_PERFIL', 'pt_40s'),
                                      ('BUFFER_CHANNEL_YOUTUBE', 'other')])
def test_historical_context_mismatch_without_receipt_has_zero_queries(ready, monkeypatch, var, value):
    lost_edit(ready, monkeypatch)
    (Path(ready) / 'verificacao.json').unlink()
    monkeypatch.setenv(var, value)
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: pytest.fail('query before historical context validation'))
    prohibit_mutations(monkeypatch)
    with pytest.raises(RuntimeError):
        publicar.reconciliar_publicacao(ready, 'youtube')
    assert journal(ready)['resumo'] == 'incerto'
