import json
import multiprocessing
from pathlib import Path

import pytest

from dramamuse import artifacts, publicar
from test_publicar import _pasta_verificada


@pytest.fixture(autouse=True)
def _relogio_antes_das_datas_fixas(monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(publicar, "_agora",
                        lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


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
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: accepted.append(wire) or {
        'id': 'original-id', 'status': 'draft'})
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
        return {'id': 'youtube-post', 'status': 'draft'}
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
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: seen.append(wire) or {'id': 'one', 'status': 'scheduled', 'dueAt': wire['dueAt']})
    publicar.publicar_episodio(ready, ['youtube'])
    assert seen[0]['dueAt'] == '2026-10-09T18:00:00-03:00'
    assert journal(ready)['resumo'] == 'agendado'


def test_draft_schedule_change_requires_explicit_schedule_not_new_create(ready, monkeypatch):
    seen = []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: seen.append(wire) or {'id': 'draft', 'status': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='intencao'):
        publicar.publicar_episodio(ready, ['youtube'])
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


def test_confirmed_status_not_inferred_from_dueat(ready, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(publicar, '_agora',
                        lambda: datetime(1999, 12, 31, tzinfo=timezone.utc))
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: {'id': 'known', 'dueAt': '2000-01-01T00:00:00Z'})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar='2000-01-01T00:00:00Z')
    destino = journal(ready)['operacoes'][0]['destinos']['youtube']
    assert destino['estado']['tipo'] == 'incerto'
    assert destino['estado']['post_id'] == 'known'


def test_same_episode_concurrent_public_calls_create_once(ready, monkeypatch, tmp_path):
    accepted = tmp_path / 'accepted.txt'
    def create(token, wire):
        import time
        with accepted.open('a') as stream:
            stream.write('accepted\n')
        time.sleep(.1)
        return {'id': 'unique', 'status': 'draft'}
    monkeypatch.setattr(publicar, 'criar_post', create)
    ctx = multiprocessing.get_context('fork')
    gate = ctx.Event()
    results = ctx.Queue()
    def publish():
        gate.wait()
        try:
            results.put(publicar.publicar_episodio(ready, ['youtube'], rascunho=True)[0]['id'])
        except Exception as exc:
            results.put(type(exc).__name__)
    children = [ctx.Process(target=publish) for _ in range(2)]
    for child in children:
        child.start()
    gate.set()
    for child in children:
        child.join(10)
        assert child.exitcode == 0
    assert [results.get(timeout=2) for _ in children] == ['unique', 'unique']
    assert accepted.read_text().splitlines() == ['accepted']


def test_response_saved_failure_blocks_second_create(ready, monkeypatch):
    accepted = []
    original = artifacts.atomic_json
    def fail_confirmed(path, value):
        if any(d['estado']['tipo'] == 'confirmado' for op in value.get('operacoes', []) for d in op['destinos'].values()):
            raise OSError('disk failed after remote accept')
        return original(path, value)
    monkeypatch.setattr(artifacts, 'atomic_json', fail_confirmed)
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: accepted.append('one') or {
        'id': 'one', 'status': 'draft'})
    with pytest.raises(OSError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    monkeypatch.setattr(artifacts, 'atomic_json', original)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert accepted == ['one']


@pytest.mark.parametrize('name', ['short.mp4', 'roteiro.json'])
def test_altered_publication_artifact_refuses_without_network(ready, monkeypatch, name):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'one', 'status': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    old = journal(ready)
    (Path(ready) / name).write_bytes(b'corrupted or changed')
    monkeypatch.setattr(publicar, 'canais_do_perfil', lambda *a: pytest.fail('unexpected network'))
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert journal(ready) == old


def test_exact_id_draft_becomes_scheduled_through_edit_not_create(ready, monkeypatch):
    created, edited = [], []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: created.append(wire) or {'id': 'draft', 'status': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    schedule = '2026-10-09T18:00:00-03:00'
    remote = {'id': 'draft', 'channelId': 'youtube-id', 'channelService': 'youtube', 'status': 'draft',
              'text': journal(ready)['operacoes'][0]['intencao']['templates']['youtube']['text'],
              'assets': [{'source': 'https://offline.invalid/video.mp4', 'type': 'video'}]}
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: dict(remote))
    def edit(token, wire):
        assert wire == {'id': 'draft', 'mode': 'customScheduled', 'dueAt': schedule,
                        'saveToDraft': False, 'schedulingType': 'automatic'}
        assert journal(ready)['operacoes'][0]['destinos']['youtube']['estado']['tipo'] == 'tentando'
        edited.append(wire)
        remote.update(status='scheduled', dueAt=schedule)
        return dict(remote)
    monkeypatch.setattr(publicar, 'editar_post', edit)
    result = publicar.publicar_episodio(ready, ['youtube'], agendar=schedule)
    assert result[0]['id'] == 'draft'
    publicar.publicar_episodio(ready, ['youtube'], agendar=schedule)
    assert len(created) == len(edited) == 1
    assert journal(ready)['resumo'] == 'agendado'


def test_lost_edit_response_retains_id_and_recovers_by_exact_query(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'draft', 'status': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    schedule = '2026-10-09T18:00:00-03:00'
    remote = {'id': 'draft', 'channelId': 'youtube-id', 'channelService': 'youtube', 'status': 'draft',
              'text': journal(ready)['operacoes'][0]['intencao']['templates']['youtube']['text'],
              'assets': [{'source': 'https://offline.invalid/video.mp4', 'type': 'video'}]}
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: dict(remote))
    def lost(*a):
        remote.update(status='scheduled', dueAt=schedule)
        raise TimeoutError('edit accepted')
    monkeypatch.setattr(publicar, 'editar_post', lost)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=schedule)
    assert journal(ready)['posts']['youtube']['id'] == 'draft'
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    with pytest.raises(RuntimeError, match='intencao de agendamento mudou'):
        publicar.publicar_episodio(ready, ['youtube'], agendar='2026-10-10T18:00:00-03:00')
    assert publicar.reconciliar_publicacao(ready, 'youtube')['estado_editorial'] == 'agendado'
    monkeypatch.setattr(publicar, 'editar_post', lambda *a: pytest.fail('repeated edit'))
    publicar.publicar_episodio(ready, ['youtube'], agendar=schedule)


def test_provider_query_and_edit_wire_matches_documented_schema(monkeypatch):
    calls = []
    def graphql(token, query, variables):
        calls.append((query, variables))
        if 'editPost(' in query:
            return {'editPost': {'post': {'id': 'existing'}}}
        return {'post': {'id': 'existing'}}
    monkeypatch.setattr(publicar, '_graphql', graphql)
    publicar.consultar_post('fake', 'existing')
    wire = {'id': 'existing', 'saveToDraft': False, 'mode': 'customScheduled', 'dueAt': '2026-10-09T21:00:00Z', 'schedulingType': 'automatic'}
    publicar.editar_post('fake', wire)
    assert calls[0][1] == {'input': {'id': 'existing'}}
    assert 'PostInput!' in calls[0][0] and 'channelId channelService status dueAt text' in calls[0][0]
    assert calls[1][1] == {'input': wire}
    assert 'EditPostInput!' in calls[1][0] and 'editPost(input: $input)' in calls[1][0]




def test_unobserved_scheduled_or_sent_response_is_uncertain_not_accepted(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'known', 'status': 'error'})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert journal(ready)['resumo'] == 'incerto'
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: {
        'id': 'known', 'channelId': 'youtube-id', 'channelService': 'youtube', 'status': 'error'})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.reconciliar_publicacao(ready, 'youtube')
    assert journal(ready)['operacoes'][0]['destinos']['youtube']['estado']['post_id'] == 'known'


def test_changed_host_binding_is_not_reused(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: (_ for _ in ()).throw(TimeoutError('lost')))
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    data = journal(ready)
    data['operacoes'][0]['hosted']['url'] = 'https://different.invalid/video.mp4'
    (Path(ready) / 'publicacao.json').write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match='journal'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)


def _intencao_rebind(short_sha='a' * 64, receipt_sha='b' * 64, perfil='en_folclore', organization='org1'):
    return {
        'organization': organization,
        'bundle_id': 'b1',
        'short_sha256': short_sha,
        'perfil': perfil,
        'receipt_sha256': receipt_sha,
        'destinations': {'youtube': 'yt1'},
        'schedule': '2099-01-01T21:00:00-03:00',
        'draft': False,
        'templates': {'youtube': {'channelId': 'yt1', 'text': 'x'}},
    }


def test_journal_rebind_exige_mesmo_perfil_e_organizacao(tmp_path):
    from dramamuse.journal_publicacao import Journal

    j = Journal(str(tmp_path))
    base = _intencao_rebind()
    j.prepare(base)
    antes = journal(tmp_path)

    with pytest.raises(RuntimeError, match='perfil'):
        j.rebind(_intencao_rebind(receipt_sha='c' * 64, perfil='pt_40s'), 'perfil diferente')
    with pytest.raises(RuntimeError, match='organizacao'):
        j.rebind(_intencao_rebind(receipt_sha='c' * 64, organization='org-outra'), 'org diferente')

    assert journal(tmp_path) == antes
    assert 'intencoes_anteriores' not in journal(tmp_path)['operacoes'][0]


def test_journal_rebind_recusa_legado_e_migrado(tmp_path):
    from dramamuse.journal_publicacao import Journal

    short_sha = 'a' * 64
    nova = _intencao_rebind(short_sha=short_sha, receipt_sha='c' * 64)

    # 1. Journal legado puro (sem schema_version; j.legacy is True)
    p_legado = tmp_path / 'legado'
    p_legado.mkdir()
    (p_legado / 'publicacao.json').write_text(
        json.dumps({'short_sha256': short_sha, 'posts': {'youtube': {'id': 'old-id'}}}),
        encoding='utf-8',
    )
    j_legado = Journal(str(p_legado))
    assert j_legado.legacy is True
    with pytest.raises(RuntimeError, match='legado'):
        j_legado.rebind(nova, 'teste legado')

    # 2. Journal migrado via migrate() (intencao.legacy=True e destino incerto)
    with pytest.raises(RuntimeError, match='legada incerto'):
        j_legado.migrate(['youtube'], short_sha)
    j_migrado = Journal(str(p_legado))
    with pytest.raises(RuntimeError):
        j_migrado.rebind(nova, 'teste migrado')

    # 3. Journal v2 preparado com intencao.legacy=True (isola a guarda anterior.get('legacy'))
    p_intent_legacy = tmp_path / 'intent_legacy'
    p_intent_legacy.mkdir()
    intencao_legada = {**_intencao_rebind(short_sha=short_sha), 'legacy': True}
    dados_legados = {
        'schema_version': 2,
        'revisao': 1,
        'short_sha256': short_sha,
        'bundle_id': 'b1',
        'posts': {},
        'operacoes': [{
            'id': 'op-legacy',
            'intencao': intencao_legada,
            'intencao_sha256': artifacts.digest(intencao_legada),
            'destinos': {'youtube': {'canal': 'yt1', 'estado': {'tipo': 'preparado'}, 'tentativas': []}},
        }],
    }
    artifacts.atomic_json(p_intent_legacy / 'publicacao.json', dados_legados)
    j_intent_legacy = Journal(str(p_intent_legacy))
    with pytest.raises(RuntimeError):
        j_intent_legacy.rebind(nova, 'teste intencao legacy')

    # 4. Journal v2 preparado com legacy_marker presente (isola self.legacy_marker is not None)
    p_marker = tmp_path / 'marker'
    p_marker.mkdir()
    j_marker_init = Journal(str(p_marker))
    j_marker_init.prepare(_intencao_rebind(short_sha=short_sha))
    dados_marker = journal(p_marker)
    dados_marker['migracao_marker'] = {'short_sha256': short_sha}
    artifacts.atomic_json(p_marker / 'publicacao.json', dados_marker)
    artifacts.atomic_json(p_marker / 'publicacao-tentativa.json', {'short_sha256': short_sha})
    j_marker = Journal(str(p_marker))
    assert j_marker.legacy_marker is not None
    with pytest.raises(RuntimeError, match='legado'):
        j_marker.rebind(nova, 'teste marker')
