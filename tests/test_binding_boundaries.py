import json

import pytest

from dramamuse import artifacts, capa, verificar
from dramamuse.contrato import perfil
from test_binding_r3 import approve


def manifest_episode(tmp_path, image):
    (tmp_path / 'short.mp4').write_bytes(b'video')
    manifest = {'perfil': 'en_folclore', 'trilha': 'song.mp3',
                'tomadas': [{'imagem': image, 'duracao_s': 4, 'movimento': 'zoom_in'}]}
    (tmp_path / 'manifesto.json').write_text(json.dumps(manifest))
    return manifest


@pytest.mark.parametrize('kind', ['absolute', 'traversal', 'unlisted', 'symlink'])
def test_manifest_dependency_cannot_escape_owned_inventory(tmp_path, kind):
    outside = tmp_path.parent / (tmp_path.name + '-external.png')
    outside.write_bytes(b'external')
    image = {'absolute': str(outside), 'traversal': '../' + outside.name,
             'unlisted': 'external.png', 'symlink': 'imagem-01.png'}[kind]
    if kind == 'unlisted':
        (tmp_path / image).write_bytes(b'unlisted')
    if kind == 'symlink':
        (tmp_path / image).symlink_to(outside)
    manifest = manifest_episode(tmp_path, image)
    with pytest.raises(RuntimeError):
        artifacts.snapshot(tmp_path)
    with pytest.raises(RuntimeError):
        verificar._checar_tomadas(perfil('en_folclore'), str(tmp_path), manifest)


def test_owned_manifest_dependency_copied_and_bound(tmp_path):
    manifest_episode(tmp_path, 'imagem-01.png')
    (tmp_path / 'imagem-01.png').write_bytes(b'owned image')
    bundle, identity = artifacts.snapshot(tmp_path)
    assert (bundle / 'imagem-01.png').read_bytes() == b'owned image'
    assert identity['inventory']['imagem-01.png'] == artifacts.sha(bundle / 'imagem-01.png')


def test_license_url_is_not_a_separate_source(tmp_path):
    (tmp_path / 'credito.txt').write_text('Song by Author\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/')
    with pytest.raises(RuntimeError, match='source'):
        artifacts.rights(tmp_path, {'trilha': 'song.mp3'})


@pytest.mark.parametrize('url', ['https://', 'https:///song', 'https://creativecommons.org/licenses/by/4.0/?source=1'])
def test_source_uri_requires_valid_nonlicense_origin(tmp_path, url):
    (tmp_path / 'credito.txt').write_text('Song by Author\nCC-BY 4.0\n' + url)
    with pytest.raises(RuntimeError):
        artifacts.rights(tmp_path, {'trilha': 'song.mp3'})


def test_cartela_cannot_mint_waiver_from_null_metadata(tmp_path, monkeypatch):
    manifest_episode(tmp_path, 'imagem-01.png')
    (tmp_path / 'manifesto.json').write_text(json.dumps({'trilha': None}))
    monkeypatch.setattr(capa, '_gerar_capa', lambda p: 'fake-cover')
    monkeypatch.setattr(capa, '_duracao', lambda p: 1)
    def render(command, **kwargs):
        (tmp_path / 'short.mp4.cartela.mp4').write_bytes(b'new video')
    monkeypatch.setattr(capa.subprocess, 'run', render)
    with pytest.raises(RuntimeError, match='render evidence'):
        capa.cartela_final(str(tmp_path))
    assert (tmp_path / 'short.mp4').read_bytes() == b'video'
    assert not (tmp_path / 'direitos.json').exists()


def test_cartela_carries_existing_exact_media_provenance(tmp_path, monkeypatch):
    manifest_episode(tmp_path, 'imagem-01.png')
    (tmp_path / 'manifesto.json').write_text(json.dumps({'trilha': None}))
    artifacts.record_render_rights(tmp_path, None)
    monkeypatch.setattr(capa, '_gerar_capa', lambda p: 'fake-cover')
    monkeypatch.setattr(capa, '_duracao', lambda p: 1)
    def render(command, **kwargs):
        (tmp_path / 'short.mp4.cartela.mp4').write_bytes(b'new video')
    monkeypatch.setattr(capa.subprocess, 'run', render)
    capa.cartela_final(str(tmp_path))
    assert artifacts.rights(tmp_path, {'trilha': None}) is None
    assert json.loads((tmp_path / 'direitos.json').read_text())['short_sha256'] == artifacts.sha(tmp_path / 'short.mp4')


def test_prior_receipt_cannot_be_restored_after_failed_new_attempt(tmp_path, monkeypatch):
    approve(tmp_path, monkeypatch)
    prior = (tmp_path / 'verificacao.json').read_bytes()
    artifacts.invalidate(tmp_path, 'in_progress')
    (tmp_path / 'verificacao.json').write_bytes(prior)
    with pytest.raises(RuntimeError, match='attempt'):
        artifacts.verified(tmp_path)


@pytest.mark.parametrize('attribution', ['Song by https://source.test/author', 'Song — https://source.test/author'])
def test_source_url_cannot_replace_named_author(tmp_path, attribution):
    (tmp_path / 'credito.txt').write_text(attribution + '\nhttps://source.test/song\nCC-BY 4.0')
    with pytest.raises(RuntimeError, match='author'):
        artifacts.rights(tmp_path, {'trilha': 'song.mp3'})


def test_failed_receipt_write_still_revokes_old_attempt(tmp_path, monkeypatch):
    approve(tmp_path, monkeypatch)
    (tmp_path / "short.mp4").write_bytes(b"changed-video")
    original = artifacts.atomic_json
    def fail_receipt(path, value):
        if str(path).endswith('/verificacao.json'):
            raise OSError('fixture receipt persistence failed')
        original(path, value)
    monkeypatch.setattr(artifacts, 'atomic_json', fail_receipt)
    with pytest.raises(OSError):
        verificar.verificar(str(tmp_path))
    with pytest.raises(RuntimeError, match='attempt'):
        artifacts.verified(tmp_path)
