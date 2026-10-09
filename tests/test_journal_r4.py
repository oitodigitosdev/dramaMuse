import json
import multiprocessing
from pathlib import Path

import pytest

from dramamuse import artifacts, publicar
from test_publicar import _pasta_verificada


@pytest.fixture
def ready(tmp_path, monkeypatch):
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'en_folclore')
    monkeypatch.setenv('BUFFER_API_KEY', 'offline-token')
    for service in ('youtube', 'instagram', 'tiktok'):
        monkeypatch.setenv('BUFFER_CHANNEL_' + service.upper(), service + '-id')
    monkeypatch.setattr('requests.sessions.Session.request', lambda *a, **k: pytest.fail('external network'))
    monkeypatch.setattr(publicar, 'canais_do_perfil', lambda token, services: {
        s: {'id': s + '-id', 'organizationId': 'org-id'} for s in services})
    monkeypatch.setattr(publicar, '_host_verified', lambda path, sha: publicar.HostedMedia(
        sha, 'immutable-version', 'https://offline.invalid/video.mp4'))
    return _pasta_verificada(tmp_path)


def journal(path):
    return json.loads((Path(path) / 'publicacao.json').read_text())


def test_confirmed_retry_returns_same_id_without_new_create(ready, monkeypatch):
    accepted = []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: accepted.append(wire) or {'id': 'original-id'})
    first = publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    second = publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert first == second
    assert len(accepted) == 1
    assert journal(ready)['operacoes'][0]['destinos']['youtube']['estado']['tipo'] == 'confirmado'


def test_lost_response_is_durable_and_blocks_retry(ready, monkeypatch):
    accepted = []
    def lost(token, wire):
        accepted.append(wire)
        raise TimeoutError('accepted but response lost')
    monkeypatch.setattr(publicar, 'criar_post', lost)
    with pytest.raises(RuntimeError, match='publicacao incompleta'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert len(accepted) == 1
    assert journal(ready)['operacoes'][0]['destinos']['youtube']['estado']['tipo'] == 'incerto'


def test_partial_subset_does_not_erase_other_destination(ready, monkeypatch):
    accepted = []
    def create(token, wire):
        accepted.append(wire['channelId'])
        if wire['channelId'] == 'instagram-id':
            raise TimeoutError('ambiguous')
        return {'id': 'youtube-post'}
    monkeypatch.setattr(publicar, 'criar_post', create)
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube', 'instagram', 'tiktok'], rascunho=True)
    returned = publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert returned[0]['id'] == 'youtube-post'
    operation = journal(ready)['operacoes'][0]
    assert set(operation['destinos']) == {'youtube', 'instagram', 'tiktok'}
    assert operation['destinos']['instagram']['estado']['tipo'] == 'incerto'
    assert operation['destinos']['tiktok']['estado']['tipo'] == 'preparado'
    assert journal(ready)['resumo'] == 'incerto'
    assert accepted == ['youtube-id', 'instagram-id']


def test_schedule_frozen_after_host_failure(ready, monkeypatch):
    times = iter(['2026-10-09T18:00:00-03:00', '2026-10-10T18:00:00-03:00'])
    monkeypatch.setattr(publicar, 'proximo_horario_padrao', lambda: next(times))
    def fail(*args):
        raise OSError('upload interrupted before create')
    monkeypatch.setattr(publicar, '_host_verified', fail)
    with pytest.raises(OSError):
        publicar.publicar_episodio(ready, ['youtube'])
    monkeypatch.setattr(publicar, '_host_verified', lambda path, sha: publicar.HostedMedia(sha, 'v1', 'https://offline.invalid/v'))
    seen = []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: seen.append(wire) or {'id': 'one'})
    publicar.publicar_episodio(ready, ['youtube'])
    assert seen[0]['dueAt'] == '2026-10-09T18:00:00-03:00'
    assert journal(ready)['resumo'] == 'agendado'


def test_draft_schedule_change_requires_remote_transition_not_new_create(ready, monkeypatch):
    seen = []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: seen.append(wire) or {'id': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='intencao'):
        publicar.publicar_episodio(ready, ['youtube'], agendar='2026-10-09T18:00:00-03:00')
    assert journal(ready)['resumo'] == 'rascunho'
    assert len(seen) == 1


def test_attempting_loaded_after_crash_becomes_uncertain(ready, monkeypatch):
    def crash(token, wire):
        raise SystemExit(17)
    monkeypatch.setattr(publicar, 'criar_post', crash)
    with pytest.raises(SystemExit):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert journal(ready)['operacoes'][0]['destinos']['youtube']['estado']['tipo'] == 'incerto'


def test_corrupt_journal_refuses_before_network(ready, monkeypatch):
    (Path(ready) / 'publicacao.json').write_text('{')
    monkeypatch.setattr(publicar, 'canais_do_perfil', lambda *a: pytest.fail('network before journal guard'))
    with pytest.raises(RuntimeError, match='journal'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)


def test_legacy_missing_destination_is_uncertain_not_new_create(ready, monkeypatch):
    (Path(ready) / 'publicacao.json').write_text(json.dumps({'short_sha256': artifacts.sha(Path(ready) / 'short.mp4'),
                                                         'posts': {'youtube': {'id': 'old-id'}}}))
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: pytest.fail('legacy missing destination duplicated'))
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['instagram'], rascunho=True)
    assert journal(ready)['posts']['youtube']['id'] == 'old-id'
    assert journal(ready)['operacoes'][0]['destinos']['instagram']['estado']['tipo'] == 'incerto'


def test_persistence_failure_before_attempt_prevents_create(ready, monkeypatch):
    original = artifacts.atomic_json
    def fail(path, value):
        if any(d['estado']['tipo'] == 'tentando' for o in value.get('operacoes', []) for d in o['destinos'].values()):
            raise OSError('fsync failed')
        original(path, value)
    monkeypatch.setattr(artifacts, 'atomic_json', fail)
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: pytest.fail('mutation before durable intent'))
    with pytest.raises(OSError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)


def test_reconcile_requires_exact_causal_receipt(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: (_ for _ in ()).throw(TimeoutError('ambiguous')))
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='causal'):
        publicar.reconciliar_publicacao(ready, 'youtube', {'search_empty': True})
    assert journal(ready)['resumo'] == 'incerto'
