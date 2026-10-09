import json
from pathlib import Path

import pytest

from dramamuse import publicar, verificar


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
