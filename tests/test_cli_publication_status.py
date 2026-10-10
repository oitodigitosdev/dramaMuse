from types import SimpleNamespace

import pytest

from dramamuse import cli, publicar


@pytest.mark.parametrize("estado,horario", [("rascunho", None), ("agendado", "2026-10-10T18:00:00Z"), ("no_ar", None), ("aceito", None)])
def test_publication_cli_reports_only_observed_editorial_state(tmp_path, monkeypatch, capsys, estado, horario):
    (tmp_path / "short.mp4").write_bytes(b"fixture: publication adapter mocked")
    monkeypatch.setattr(publicar, "publicar_episodio", lambda *args, **kwargs: [
        {"servico": "youtube", "estado_editorial": estado, "dueAt": horario, "id": "private-provider-id"}])
    args = SimpleNamespace(episodio=str(tmp_path), canais=None, agendar=None, rascunho=False, video_url=None)
    cli._publicar_ja_verificado(args)
    output = capsys.readouterr().out
    assert f"youtube: {estado}" in output
    assert bool(horario and horario in output) == bool(horario)
    assert "private-provider-id" not in output
