import pytest
import test_journal_r4

from dramamuse import publicar

ready = test_journal_r4.ready  # fixture compartilhada (pytest acha pelo nome no módulo)
journal = test_journal_r4.journal

SCHEDULE = '2026-10-10T18:00:00-03:00'
WRONG = '2026-10-11T18:00:00-03:00'


@pytest.fixture(autouse=True)
def _relogio_antes_das_datas_fixas(monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(publicar, "_agora",
                        lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


def draft(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'draft', 'status': 'draft'})
    publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    op = journal(ready)['operacoes'][0]
    return {'id': 'draft', 'channelId': 'youtube-id', 'channelService': 'youtube',
            'status': 'draft', 'text': op['intencao']['templates']['youtube']['text'],
            'assets': [{'source': op['hosted']['url'], 'type': 'video'}]}


@pytest.mark.parametrize('status,time', [('scheduled', WRONG), ('draft', None)])
def test_create_divergence_retains_causal_id_and_blocks_retry(ready, monkeypatch, status, time):
    creates = []
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: creates.append(a) or {
        'id': 'post', 'status': status, 'dueAt': time})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    state = journal(ready)['operacoes'][0]['destinos']['youtube']['estado']
    assert state['tipo'] == 'incerto'
    assert state['post_id'] == 'post'
    assert len(creates) == 1


def test_create_scheduled_instead_of_draft_is_uncertain(ready, monkeypatch):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'post', 'status': 'scheduled', 'dueAt': SCHEDULE})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    assert journal(ready)['resumo'] == 'incerto'


@pytest.mark.parametrize('time', [SCHEDULE, '2026-10-10T21:00:00Z'])
def test_create_accepts_exact_instant(ready, monkeypatch, time):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'post', 'status': 'scheduled', 'dueAt': time})
    result = publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    assert result[0]['estado_editorial'] == 'agendado'
    assert journal(ready)['resumo'] == 'agendado'


@pytest.mark.parametrize('resposta', [
    {'id': 'post', 'status': 'error'},
    {'id': 'post', 'status': 'desconhecido'},
    {'id': 'post', 'status': 'scheduled', 'dueAt': WRONG},
    {'id': 'post', 'status': None, 'dueAt': SCHEDULE},
    {'id': 'post', 'status': 'sending', 'dueAt': SCHEDULE},
])
def test_create_without_conclusive_observation_is_uncertain(ready, monkeypatch, resposta):
    creates = []
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: creates.append(a) or dict(resposta))
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    state = journal(ready)['operacoes'][0]['destinos']['youtube']['estado']
    assert state['tipo'] == 'incerto'
    assert state['post_id'] == 'post'
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    assert len(creates) == 1


@pytest.mark.parametrize('time,status,success', [(WRONG, 'scheduled', False), (SCHEDULE, 'draft', False),
                                               (SCHEDULE, None, False), ('2026-10-10T21:00:00Z', 'scheduled', True)])
def test_lost_edit_reconciliation_fulfills_frozen_transition(ready, monkeypatch, time, status, success):
    observed = draft(ready, monkeypatch)
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: dict(observed))
    def lost(*a):
        observed.update(status=status, dueAt=time)
        raise TimeoutError('lost edit')
    monkeypatch.setattr(publicar, 'editar_post', lost)
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.agendar_rascunho(ready, ['youtube'], SCHEDULE)
    if success:
        assert publicar.reconciliar_publicacao(ready, 'youtube')['estado_editorial'] == 'agendado'
        assert journal(ready)['resumo'] == 'agendado'
    else:
        with pytest.raises(RuntimeError, match='incerto'):
            publicar.reconciliar_publicacao(ready, 'youtube')
        assert journal(ready)['resumo'] == 'incerto'
    assert journal(ready)['operacoes'][0]['destinos']['youtube']['agendamento']['post_id'] == 'draft'


@pytest.mark.parametrize('entry', ['schedule', 'reconcile'])
@pytest.mark.parametrize('var,value', [('BUFFER_ORG', 'different-org'), ('DRAMAMUSE_PERFIL', 'pt_40s'),
                                      ('BUFFER_CHANNEL_YOUTUBE', 'different-channel')])
def test_all_public_entries_refuse_changed_context_before_network(ready, monkeypatch, entry, var, value):
    draft(ready, monkeypatch)
    monkeypatch.setenv(var, value)
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: pytest.fail('query before context validation'))
    monkeypatch.setattr(publicar, 'editar_post', lambda *a: pytest.fail('edit before context validation'))
    with pytest.raises(RuntimeError):
        if entry == 'schedule':
            publicar.agendar_rascunho(ready, ['youtube'], SCHEDULE)
        else:
            publicar.reconciliar_publicacao(ready, 'youtube')
    assert journal(ready)['resumo'] == 'rascunho'


@pytest.mark.parametrize('observed_time,success', [(WRONG, False), ('2026-10-10T21:00:00Z', True)])
def test_divergent_create_reconciles_only_exact_frozen_creation(ready, monkeypatch, observed_time, success):
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: {'id': 'created', 'status': 'scheduled', 'dueAt': WRONG})
    with pytest.raises(RuntimeError, match='incerto'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    op = journal(ready)['operacoes'][0]
    observed = {'id': 'created', 'channelId': 'youtube-id', 'channelService': 'youtube',
                'status': 'scheduled', 'dueAt': observed_time,
                'text': op['intencao']['templates']['youtube']['text'],
                'assets': [{'source': op['hosted']['url'], 'type': 'video'}]}
    monkeypatch.setattr(publicar, 'consultar_post', lambda *a: observed)
    if success:
        assert publicar.reconciliar_publicacao(ready, 'youtube')['id'] == 'created'
        assert journal(ready)['resumo'] == 'agendado'
    else:
        with pytest.raises(RuntimeError, match='incerto'):
            publicar.reconciliar_publicacao(ready, 'youtube')
        assert journal(ready)['resumo'] == 'incerto'
    assert len(journal(ready)['operacoes'][0]['destinos']['youtube']['tentativas']) == 1


def test_prepared_journal_replaces_intention_keeping_hosted_media(ready, monkeypatch):
    uploads = []
    monkeypatch.setattr(publicar, '_host_verified', lambda path, sha: (
        uploads.append(sha),
        publicar.HostedMedia(sha, 'immutable-version', 'https://offline.invalid/video.mp4'))[1])
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: (_ for _ in ()).throw(
        publicar.BufferRecusou('Buffer: recusou sem criar post')))

    with pytest.raises(RuntimeError, match='Buffer recusou'):
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    assert journal(ready)['resumo'] == 'preparado'
    assert len(uploads) == 1

    novo = '2026-10-11T18:00:00-03:00'
    criados = []
    monkeypatch.setattr(publicar, 'criar_post', lambda token, wire: criados.append(wire) or {
        'id': 'post', 'status': 'scheduled', 'dueAt': wire['dueAt']})

    result = publicar.publicar_episodio(ready, ['youtube'], agendar=novo)

    op = journal(ready)['operacoes'][0]
    assert op['intencao']['schedule'] == novo
    assert criados[0]['dueAt'] == novo
    assert len(uploads) == 1
    assert op['hosted']['url'] == 'https://offline.invalid/video.mp4'
    assert result[0]['estado_editorial'] == 'agendado'


def test_create_error_keeps_buffer_reason(ready, monkeypatch):
    """Resultado incerto continua bloqueando retry, mas o motivo do Buffer aparece."""
    def recusa(*a):
        raise RuntimeError('Buffer: dueAt must be in the future')
    monkeypatch.setattr(publicar, 'criar_post', recusa)
    with pytest.raises(RuntimeError, match='incerto') as exc:
        publicar.publicar_episodio(ready, ['youtube'], agendar=SCHEDULE)
    assert 'dueAt must be in the future' in str(exc.value)
    assert journal(ready)['resumo'] == 'incerto'
