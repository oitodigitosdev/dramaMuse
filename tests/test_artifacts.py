"""Testes offline para `dramamuse.artifacts.snapshot` (hardlink e fallback)."""
import errno
import json
import os
from dramamuse import artifacts

def _ep(pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "short.mp4").write_bytes(b"video-bytes")
    (pasta / "imagem-01.png").write_bytes(b"png-bytes")
    m = {"perfil": "en_folclore", "trilha": None, "tomadas": [{"imagem": "imagem-01.png", "duracao_s": 4, "movimento": "zoom_in"}]}
    (pasta / "manifesto.json").write_text(json.dumps(m), encoding="utf-8")

def test_snapshot_usa_hardlink_no_mesmo_filesystem(tmp_path):
    pasta = tmp_path / "ep-link"
    _ep(pasta)
    bundle, identity = artifacts.snapshot(pasta)
    for nome in ("short.mp4", "imagem-01.png"):
        s1, s2 = os.stat(pasta / nome), os.stat(bundle / nome)
        assert (s2.st_ino, s2.st_dev) == (s1.st_ino, s1.st_dev)
        assert identity["inventory"][nome] == artifacts.sha(bundle / nome)
    assert os.stat(bundle / "manifesto.json").st_ino != os.stat(pasta / "manifesto.json").st_ino

def test_snapshot_faz_fallback_para_copyfile_em_oserror(tmp_path, monkeypatch):
    pasta = tmp_path / "ep-copy"
    _ep(pasta)
    monkeypatch.setattr(artifacts.os, "link", lambda s, d: (_ for _ in ()).throw(OSError(errno.EXDEV, "exdev")))
    bundle, identity = artifacts.snapshot(pasta)
    for nome in ("short.mp4", "imagem-01.png", "manifesto.json"):
        assert os.stat(bundle / nome).st_ino != os.stat(pasta / nome).st_ino
        assert (bundle / nome).read_bytes() == (pasta / nome).read_bytes() and identity["inventory"][nome] == artifacts.sha(bundle / nome)