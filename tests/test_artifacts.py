"""Testes offline para `dramamuse.artifacts.snapshot` (reflink CoW e fallback)."""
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

def test_snapshot_isola_inode_contra_sobrescrita_in_place(tmp_path):
    pasta = tmp_path / "ep-isolado"
    _ep(pasta)
    bundle, identity = artifacts.snapshot(pasta)
    for nome in ("short.mp4", "imagem-01.png", "manifesto.json"):
        assert os.stat(bundle / nome).st_ino != os.stat(pasta / nome).st_ino
        assert identity["inventory"][nome] == artifacts.sha(bundle / nome)
    (pasta / "short.mp4").write_bytes(b"corrompido-in-place")
    assert (bundle / "short.mp4").read_bytes() == b"video-bytes"

def test_snapshot_tenta_reflink_e_faz_fallback_para_copyfile_em_oserror(tmp_path, monkeypatch):
    pasta = tmp_path / "ep-reflink"
    _ep(pasta)
    chamadas = []
    def _fake_ioctl(dst_fd, req, src_fd):
        chamadas.append(req)
        raise OSError(errno.EOPNOTSUPP, "reflink unsupported")
    monkeypatch.setattr(artifacts.fcntl, "ioctl", _fake_ioctl)
    bundle, identity = artifacts.snapshot(pasta)
    assert chamadas == [artifacts._FICLONE, artifacts._FICLONE]
    for nome in ("short.mp4", "imagem-01.png", "manifesto.json"):
        assert os.stat(bundle / nome).st_ino != os.stat(pasta / nome).st_ino
        assert (bundle / nome).read_bytes() == (pasta / nome).read_bytes() and identity["inventory"][nome] == artifacts.sha(bundle / nome)