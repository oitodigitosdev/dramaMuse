import json
import multiprocessing
from pathlib import Path

import pytest
from dramamuse import publicar
from test_journal_r4 import ready, journal

def test_pending_journal_blocks_cover_before_invalidating_receipt(ready, monkeypatch):
    from dramamuse import capa
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: (_ for _ in ()).throw(TimeoutError('lost')))
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    receipt = (Path(ready) / 'verificacao.json').read_bytes()
    monkeypatch.setattr(capa, '_gerar_capa', lambda *a, **k: pytest.fail('cover changed uncertain publication'))
    with pytest.raises(RuntimeError, match='incerto'):
        capa.gerar_capa(ready)
    assert (Path(ready) / 'verificacao.json').read_bytes() == receipt


def test_missing_or_changed_mp4_never_finishes_season(tmp_path):
    from dramamuse import temporada
    (tmp_path / 'temporada.json').write_text(json.dumps({'id': 's01e13', 'publicado': False}))
    (tmp_path / 'roteiro.json').write_text('{}')
    (tmp_path / 'verificacao.json').write_text(json.dumps({'ok': True}))
    assert temporada.avaliar_saida(str(tmp_path), 's01e13')['terminou'] is False


def test_uncertain_journal_refuses_generation_before_render(ready, monkeypatch):
    from dramamuse import pipeline
    monkeypatch.setattr(publicar, 'criar_post', lambda *a: (_ for _ in ()).throw(TimeoutError('lost')))
    with pytest.raises(RuntimeError):
        publicar.publicar_episodio(ready, ['youtube'], rascunho=True)
    before = {p.name: p.read_bytes() for p in Path(ready).iterdir() if p.is_file()}
    monkeypatch.setenv('DRAMAMUSE_PERFIL', 'pt_40s')
    monkeypatch.setattr(pipeline, 'slugify', lambda _: Path(ready).name)
    monkeypatch.setattr(pipeline, '_gerar_episodio', lambda *a, **k: pytest.fail('paid work before uncertain guard'))
    with pytest.raises(RuntimeError, match='incerto'):
        pipeline.rodar_tema('isolated', str(Path(ready).parent), dry_run=True)
    assert {p.name: p.read_bytes() for p in Path(ready).iterdir() if p.is_file()} == before
    assert not list(Path(ready).parent.glob('.' + Path(ready).name + '.staging-*'))


def test_generation_and_publication_share_lease_and_archive_confirmed_history(ready, monkeypatch):
    from dramamuse import pipeline
    import time
    ctx = multiprocessing.get_context('fork')
    entered, release, rendering = ctx.Event(), ctx.Event(), ctx.Event()
    def create(*a):
        entered.set()
        assert release.wait(5)
        return {'id': 'owned-post', 'status': 'draft'}
    monkeypatch.setattr(publicar, 'criar_post', create)
    monkeypatch.setattr(pipeline, 'slugify', lambda _: Path(ready).name)
    def render(staging, *a, **k):
        rendering.set()
        for name in ['short.mp4', 'legendas.srt', 'post.md']:
            (Path(staging) / name).write_bytes(b'new generation')
        return {'mp4': str(Path(staging) / 'short.mp4'), 'srt': str(Path(staging) / 'legendas.srt'),
                'post': str(Path(staging) / 'post.md')}
    monkeypatch.setattr(pipeline, '_gerar_episodio', render)
    def generate():
        import os
        os.environ['DRAMAMUSE_PERFIL'] = 'pt_40s'
        pipeline.rodar_tema('isolated', str(Path(ready).parent), dry_run=True)
    publisher = ctx.Process(target=lambda: publicar.publicar_episodio(ready, ['youtube'], rascunho=True))
    generator = ctx.Process(target=generate)
    publisher.start()
    assert entered.wait(5)
    generator.start()
    time.sleep(.15)
    assert not rendering.is_set(), 'generation must not inspect/promote while publication owns slot'
    assert (Path(ready) / 'short.mp4').read_bytes() == b'video'
    release.set()
    for child in [publisher, generator]:
        child.join(10)
        assert child.exitcode == 0
    assert rendering.is_set()
    archives = list(Path(ready).parent.glob(Path(ready).name + '.anterior-*'))
    assert len(archives) == 1
    assert journal(archives[0])['posts']['youtube']['id'] == 'owned-post'
    assert not (Path(ready) / 'publicacao.json').exists()
    assert (Path(ready) / 'short.mp4').read_bytes() == b'new generation'
