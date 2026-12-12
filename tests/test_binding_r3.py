import json
from pathlib import Path

import pytest

from dramamuse import publicar, verificar


@pytest.fixture(autouse=True)
def _relogio_antes_das_datas_fixas(monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(publicar, "_agora",
                        lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))


def episode(tmp_path):
    (tmp_path / "short.mp4").write_bytes(b"video")
    (tmp_path / "roteiro.json").write_text(json.dumps({"metadados": {"descricao": "Original"}}))
    (tmp_path / "manifesto.json").write_text(json.dumps({"perfil": "pt_40s", "trilha": None, "credito": None}))
    (tmp_path / "verificacao.json").write_text(json.dumps({"ok": True, "short_sha256": verificar.sha256_arquivo(str(tmp_path / "short.mp4")), "perfil": "pt_40s"}))
    return tmp_path


def test_legacy_video_only_receipt_is_not_publication_approval(tmp_path):
    pasta = episode(tmp_path)
    with pytest.raises(RuntimeError):
        publicar.exigir_verificacao(str(pasta))


def test_failed_reverification_revokes_previous_approval(tmp_path):
    pasta = episode(tmp_path)
    (pasta / "roteiro.json").write_text("broken")
    with pytest.raises(ValueError):
        verificar.verificar(str(pasta))
    assert json.loads((pasta / "verificacao.json").read_text())["ok"] is False


def approve(tmp_path, monkeypatch):
    pasta = episode(tmp_path)
    (pasta / "roteiro.json").write_text(json.dumps({"metadados": {"descricao": "Original", "titulo_post": "Title", "hashtags": ["#story"]}}))
    (pasta / "post.md").write_text("Original")
    from dramamuse.artifacts import record_render_rights
    record_render_rights(pasta, None)
    monkeypatch.setattr(verificar, "_medir", lambda path: {"ok": True, "perfil": "pt_40s", "short_sha256": verificar.sha256_arquivo(str(Path(path) / "short.mp4")), "checagens": []})
    verificar.verificar(str(pasta))
    return pasta


@pytest.mark.parametrize("file", ["roteiro.json", "manifesto.json", "legendas.srt", "legendas.ass", "credito.txt", "capa.json", "post.md", "fala-01.wav", "alinhamento.json", "remotion_episode.tsx"])
def test_every_changed_input_revokes_publication_before_network(tmp_path, monkeypatch, file):
    pasta = approve(tmp_path, monkeypatch)
    (pasta / file).write_text("changed")
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda *args: pytest.fail("network touched stale approval"))
    with pytest.raises(RuntimeError, match="verification required"):
        publicar.publicar_episodio(str(pasta))


def test_failed_proof_revokes_old_approval(tmp_path, monkeypatch):
    pasta = approve(tmp_path, monkeypatch)
    (pasta / "short.mp4").write_bytes(b"changed-video")
    def fail(path):
        raise OSError("proof failed")
    monkeypatch.setattr(verificar, "_medir", fail)
    with pytest.raises(OSError):
        verificar.verificar(str(pasta))
    with pytest.raises(RuntimeError):
        publicar.exigir_verificacao(str(pasta))


def transport(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("BUFFER_API_KEY", "fake")
    monkeypatch.setenv("BUFFER_CHANNEL_YOUTUBE", "exact-youtube")
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda token, services: {"youtube": {"id": "exact-youtube", "organizationId": "exact-org"}})


def test_verified_bundle_and_literal_intent_reach_proven_adapter(tmp_path, monkeypatch):
    pasta = approve(tmp_path, monkeypatch)
    transport(monkeypatch)
    seen = []
    def host(path, expected):
        assert Path(path).parent != pasta
        assert Path(path).read_bytes() == b"video"
        return publicar.HostedMedia(expected, "immutable-17", "https://immutable.test/video.mp4")
    monkeypatch.setattr(publicar, "_host_verified", host)
    monkeypatch.setattr(publicar, "criar_post", lambda token, wire: seen.append(wire) or {
        "id": "post-1", "status": "scheduled", "dueAt": wire.get("dueAt")})
    result = publicar.publicar_episodio(str(pasta), ["youtube"], agendar="2026-10-09T18:00:00-03:00")
    assert result == [{"servico": "youtube", "id": "post-1", "canal": "exact-youtube", "dueAt": "2026-10-09T18:00:00-03:00", "estado_editorial": "agendado"}]
    assert seen[0]["text"] == "Original\n\n#story"
    assert seen[0]["channelId"] == "exact-youtube"
    assert seen[0]["assets"] == [{"video": {"url": "https://immutable.test/video.mp4", "metadata": {"title": "Title"}}}]
    assert seen[0]["dueAt"] == "2026-10-09T18:00:00-03:00"
    journal = json.loads((pasta / "publicacao.json").read_text())
    assert journal["operacoes"][0]["intencao"]["organization"] == "exact-org"


def test_lost_response_blocks_second_create(tmp_path, monkeypatch):
    pasta = approve(tmp_path, monkeypatch)
    transport(monkeypatch)
    monkeypatch.setattr(publicar, "_host_verified", lambda path, sha: publicar.HostedMedia(sha, "immutable-17", "https://immutable.test/video.mp4"))
    seen = []
    def lost(token, wire):
        seen.append(wire)
        raise TimeoutError("accepted but response lost")
    monkeypatch.setattr(publicar, "criar_post", lost)
    with pytest.raises(RuntimeError, match="publicacao incompleta"):
        publicar.publicar_episodio(str(pasta), ["youtube"])
    with pytest.raises(RuntimeError, match="incerto"):
        publicar.publicar_episodio(str(pasta), ["youtube"])
    assert len(seen) == 1
    journal = json.loads((pasta / "publicacao.json").read_text())
    assert journal["operacoes"][0]["destinos"]["youtube"]["estado"]["tipo"] == "incerto"


def test_external_video_url_rejected_without_network(tmp_path, monkeypatch):
    pasta = approve(tmp_path, monkeypatch)
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda *a: pytest.fail("network"))
    with pytest.raises(RuntimeError, match="external video URL"):
        publicar.publicar_episodio(str(pasta), video_url="https://other.test/video.mp4")


def test_default_host_blocks_before_create(tmp_path, monkeypatch):
    pasta = approve(tmp_path, monkeypatch)
    transport(monkeypatch)
    for key in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET', 'DRAMAMUSE_HOST'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(publicar, "criar_post", lambda *a: pytest.fail("unbound create"))
    with pytest.raises(RuntimeError, match="Cloudinary"):
        publicar.publicar_episodio(str(pasta), ["youtube"])


def test_full_credit_preview_and_publication_are_identical(tmp_path, monkeypatch):
    from dramamuse import pipeline, musica
    track = tmp_path / "music.mp3"
    track.write_bytes(b"music")
    (tmp_path / "music.credito.txt").write_text("Track — Author\nhttps://source.test/song\nCC-BY 4.0")
    pipeline.escrever_post(str(tmp_path), {"descricao": "Story"}, 40, trilha=str(track))
    (tmp_path / "manifesto.json").write_text(json.dumps({"trilha": "music.mp3"}))
    expected = "Track — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/"
    assert expected in (tmp_path / "post.md").read_text()
    assert publicar.texto_do_post({"descricao": "Story", "credito": publicar.credito_do_episodio(str(tmp_path))}) == "Story\n\n🎵 " + expected


def test_missing_track_rights_never_inherits_waiver(tmp_path):
    from dramamuse.artifacts import rights
    with pytest.raises(RuntimeError, match="missing"):
        rights(tmp_path, {"trilha": "music.mp3", "credito": None})


def test_contract_change_invalidates_approval(tmp_path, monkeypatch):
    from dataclasses import replace
    from dramamuse import artifacts
    pasta = approve(tmp_path, monkeypatch)
    original = artifacts.perfil
    monkeypatch.setattr(artifacts, "perfil", lambda name: replace(original(name), fps=60))
    with pytest.raises(RuntimeError, match="contract changed"):
        publicar.exigir_verificacao(str(pasta))


def _lease_worker(path, entered, released):
    from dramamuse.artifacts import slot
    with slot(path):
        entered.set()
        released.wait(5)


def test_slot_lease_survives_directory_rename(tmp_path):
    import multiprocessing
    from dramamuse.artifacts import slot
    context = multiprocessing.get_context("fork")
    destination = tmp_path / "episode"
    destination.mkdir()
    entered, released = context.Event(), context.Event()
    child = context.Process(target=_lease_worker, args=(str(destination), entered, released))
    with slot(destination):
        destination.rename(tmp_path / "archive")
        destination.mkdir()
        child.start()
        assert not entered.wait(0.2)
    assert entered.wait(3)
    released.set()
    child.join(3)
    assert child.exitcode == 0


def test_known_credit_schema_gets_license_uri(tmp_path):
    from dramamuse.artifacts import rights
    from conftest import CRED_PADRAO
    (tmp_path / "credito.txt").write_text("Track " + CRED_PADRAO)
    credit = rights(tmp_path, {"trilha": "track.mp3"})
    assert "Kevin MacLeod" in credit
    assert "https://creativecommons.org/licenses/by/4.0/" in credit


def test_license_missing_refused(tmp_path):
    from dramamuse.artifacts import rights
    (tmp_path / "credito.txt").write_text("Track — Author\nhttps://source.test")
    with pytest.raises(RuntimeError, match="license"):
        rights(tmp_path, {"trilha": "track.mp3"})


def test_no_track_metadata_alone_cannot_waive_rights(tmp_path):
    from dramamuse.artifacts import rights
    (tmp_path / "short.mp4").write_bytes(b"video")
    with pytest.raises(RuntimeError, match="render evidence"):
        rights(tmp_path, {"trilha": None, "credito": None})


def test_author_missing_cannot_be_replaced_by_source_and_license(tmp_path):
    from dramamuse.artifacts import rights
    (tmp_path / "credito.txt").write_text("https://source.test/song\nCC-BY 4.0")
    with pytest.raises(RuntimeError, match="author"):
        rights(tmp_path, {"trilha": "song.mp3"})


def test_full_credit_literal_wire_on_all_destinations(tmp_path, monkeypatch):
    from dramamuse import artifacts
    pasta = approve(tmp_path, monkeypatch)
    transport(monkeypatch)
    credit = "Song — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by/4.0/"
    (pasta / "credito.txt").write_text(credit)
    (pasta / "post.md").write_text("Original\n\n🎵 " + credit + "\n\n#story")
    (pasta / "manifesto.json").write_text(json.dumps({"perfil": "pt_40s", "trilha": "song.mp3"}))
    verificar.verificar(str(pasta))
    monkeypatch.setenv("BUFFER_CHANNEL_INSTAGRAM", "exact-instagram")
    monkeypatch.setenv("BUFFER_CHANNEL_TIKTOK", "exact-tiktok")
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda token, services: {s: {"id": "exact-" + s, "organizationId": "exact-org"} for s in services})
    monkeypatch.setattr(publicar, "_host_verified", lambda p, sha: publicar.HostedMedia(sha, "immutable-17", "https://immutable.test/video.mp4"))
    seen = []
    monkeypatch.setattr(publicar, "criar_post", lambda token, wire: seen.append(wire) or {
        "id": wire["channelId"], "status": "draft"})
    publicar.publicar_episodio(str(pasta), rascunho=True)
    assert len(seen) == 3
    assert [wire["channelId"] for wire in seen] == ["exact-youtube", "exact-instagram", "exact-tiktok"]
    for wire in seen:
        assert wire["text"] == "Original\n\n🎵 " + credit + "\n\n#story"
        assert "dueAt" not in wire
        assert wire["saveToDraft"] is True


def _publish_worker(path, results):
    try:
        publicar.publicar_episodio(path, ["youtube"], rascunho=True)
        results.put("confirmed")
    except RuntimeError as exc:
        results.put(str(exc))


def test_two_publishers_create_exactly_one_remote_post(tmp_path, monkeypatch):
    import multiprocessing
    pasta = approve(tmp_path, monkeypatch)
    transport(monkeypatch)
    count = tmp_path.parent / (tmp_path.name + "-creates.log")
    monkeypatch.setattr(publicar, "_host_verified", lambda p, sha: publicar.HostedMedia(sha, "immutable-17", "https://immutable.test/video.mp4"))
    def create(token, wire):
        with count.open("a") as f:
            f.write("accepted\n")
        return {"id": "post-1", "status": "draft"}
    monkeypatch.setattr(publicar, "criar_post", create)
    context = multiprocessing.get_context("fork")
    results = context.Queue()
    workers = [context.Process(target=_publish_worker, args=(str(pasta), results)) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(5)
        assert worker.exitcode == 0
    outcomes = [results.get(timeout=1) for _ in workers]
    assert outcomes.count("confirmed") == 2
    assert count.read_text() == "accepted\n"


def test_independent_slots_do_not_serialize(tmp_path):
    import multiprocessing
    from dramamuse.artifacts import slot
    context = multiprocessing.get_context("fork")
    entered, released = context.Event(), context.Event()
    child = context.Process(target=_lease_worker, args=(str(tmp_path / "other"), entered, released))
    with slot(tmp_path / "episode"):
        child.start()
        assert entered.wait(3)
        released.set()
        child.join(3)
    assert child.exitcode == 0


def test_cli_publish_never_silently_reverifies_changed_inputs(tmp_path, monkeypatch):
    from dramamuse import cli
    pasta = approve(tmp_path, monkeypatch)
    (pasta / "roteiro.json").write_text("changed")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(verificar, "verificar", lambda *a: pytest.fail("silent reapproval"))
    monkeypatch.setattr("sys.argv", ["dramamuse", "--publicar", "--episodio", str(pasta)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1


def _generate_worker(out, started, results):
    from dramamuse import pipeline
    started.set()
    try:
        pipeline.rodar_tema("theme", out, dry_run=True)
        results.put("promoted")
    except RuntimeError as exc:
        results.put(str(exc))


def test_generation_cannot_replace_slot_during_publication(tmp_path, monkeypatch):
    import multiprocessing
    from dramamuse import pipeline
    folder = tmp_path / "theme"
    folder.mkdir()
    pasta = approve(folder, monkeypatch)
    transport(monkeypatch)
    context = multiprocessing.get_context("fork")
    in_create, release, generation_started = context.Event(), context.Event(), context.Event()
    publish_results, generation_results = context.Queue(), context.Queue()
    monkeypatch.setattr(publicar, "_host_verified", lambda p, sha: publicar.HostedMedia(sha, "immutable-17", "https://immutable.test/video.mp4"))
    def create(token, wire):
        in_create.set()
        assert release.wait(5)
        return {"id": "post-1", "status": "draft"}
    monkeypatch.setattr(publicar, "criar_post", create)
    def render(path, *args, **kwargs):
        for name, data in (("short.mp4", b"new video"), ("legendas.srt", b"new captions"), ("post.md", b"new text")):
            (Path(path) / name).write_bytes(data)
        return {"mp4": str(Path(path) / "short.mp4"), "srt": str(Path(path) / "legendas.srt"), "post": str(Path(path) / "post.md")}
    monkeypatch.setattr(pipeline, "_gerar_episodio", render)
    publisher = context.Process(target=_publish_worker, args=(str(pasta), publish_results))
    generator = context.Process(target=_generate_worker, args=(str(tmp_path), generation_started, generation_results))
    publisher.start()
    assert in_create.wait(3)
    generator.start()
    assert generation_started.wait(3)
    assert (pasta / "short.mp4").read_bytes() == b"video"
    release.set()
    publisher.join(5)
    generator.join(5)
    assert publisher.exitcode == generator.exitcode == 0
    assert publish_results.get(timeout=1) == "confirmed"
    assert generation_results.get(timeout=1) == "promoted"
    anteriores = list(tmp_path.glob("theme.anterior-*"))
    assert len(anteriores) == 1
    assert (anteriores[0] / "short.mp4").read_bytes() == b"video"
    assert json.loads((anteriores[0] / "publicacao.json").read_text())["posts"]["youtube"]["id"] == "post-1"
    assert (pasta / "short.mp4").read_bytes() == b"new video"


def test_verifier_policy_change_invalidates_approval(tmp_path, monkeypatch):
    from dramamuse import artifacts
    pasta = approve(tmp_path, monkeypatch)
    monkeypatch.setattr(artifacts, "verifier_policy", lambda: {"verificar.py": "updated-policy"})
    with pytest.raises(RuntimeError, match="policy changed"):
        publicar.exigir_verificacao(str(pasta))
