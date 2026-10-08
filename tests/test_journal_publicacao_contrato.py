"""Contrato futuro da issue #38, exercitado pela função pública sem rede."""
import hashlib
import json

import pytest

from dramamuse import publicar


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="issue #38: desenho apenas; retry de resposta perdida ainda duplica",
)
def test_resposta_perdida_exige_reconciliacao_antes_de_retry(tmp_path, monkeypatch):
    def rede_proibida(*args, **kwargs):
        pytest.fail("rede externa proibida neste contrato")

    monkeypatch.setattr("requests.sessions.Session.request", rede_proibida)
    monkeypatch.setattr(publicar, "_graphql", rede_proibida)
    monkeypatch.setattr(publicar, "subir_video", rede_proibida)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("BUFFER_API_KEY", "fake-offline")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda *args: {
        "youtube": {"id": "canal-falso", "name": "Fixture offline"},
    })
    (tmp_path / "short.mp4").write_bytes(b"fixture, nao e video publicavel")
    (tmp_path / "roteiro.json").write_text(
        json.dumps({"metadados": {"titulo_post": "Fixture offline"}}), encoding="utf-8")
    (tmp_path / "verificacao.json").write_text(json.dumps({
        "ok": True,
        "perfil": "en_folclore",
        "short_sha256": hashlib.sha256(b"fixture, nao e video publicavel").hexdigest(),
    }), encoding="utf-8")
    aceitos = []

    def aceitar_e_perder_resposta(token, entrada):
        aceitos.append({"id": f"post-falso-{len(aceitos) + 1}", "dueAt": None})
        if len(aceitos) == 1:
            raise TimeoutError("fixture: aceitou, mas a resposta se perdeu")
        return aceitos[-1]

    monkeypatch.setattr(publicar, "criar_post", aceitar_e_perder_resposta)
    argumentos = {
        "servicos": ["youtube"], "rascunho": True,
        "video_url": "https://fixture.invalid/short.mp4",
    }
    with pytest.raises(RuntimeError, match="publicacao incompleta"):
        publicar.publicar_episodio(str(tmp_path), **argumentos)
    print(f"Depois do timeout: aceitos={len(aceitos)}, "
          f"journal_existe={(tmp_path / 'publicacao.json').exists()}")
    try:
        publicar.publicar_episodio(str(tmp_path), **argumentos)
    except RuntimeError:
        pass
    print(f"Depois do retry: aceitos={len(aceitos)}")
    assert len(aceitos) == 1, "retry de resultado incerto nao pode criar outro post"
    estado = json.loads((tmp_path / "publicacao.json").read_text(encoding="utf-8"))
    assert estado["schema_version"] == 2
    assert estado["operacoes"][0]["estado"]["tipo"] == "incerto"
