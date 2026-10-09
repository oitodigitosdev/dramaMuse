"""Contrato futuro da issue #38, exercitado pela função pública sem rede."""
import hashlib
import json

import pytest

from dramamuse import publicar


def test_resposta_perdida_exige_reconciliacao_antes_de_retry(tmp_path, monkeypatch):
    def rede_proibida(*args, **kwargs):
        pytest.fail("rede externa proibida neste contrato")

    monkeypatch.setattr("requests.sessions.Session.request", rede_proibida)
    monkeypatch.setattr(publicar, "_graphql", rede_proibida)
    monkeypatch.setattr(publicar, "subir_video", rede_proibida)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("BUFFER_API_KEY", "fake-offline")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    from test_publicar import _pasta_verificada
    monkeypatch.setenv("BUFFER_CHANNEL_YOUTUBE", "canal-falso")
    monkeypatch.setattr(publicar, "canais_do_perfil", lambda *args: {
        "youtube": {"id": "canal-falso", "organizationId": "org-falsa"}})
    _pasta_verificada(tmp_path)
    monkeypatch.setattr(publicar, "_host_verified", lambda path, sha: publicar.HostedMedia(
        sha, "immutable-offline-version", "https://fixture.invalid/short.mp4"))
    aceitos = []

    def aceitar_e_perder_resposta(token, entrada):
        aceitos.append({"id": f"post-falso-{len(aceitos) + 1}", "dueAt": None})
        if len(aceitos) == 1:
            raise TimeoutError("fixture: aceitou, mas a resposta se perdeu")
        return aceitos[-1]

    monkeypatch.setattr(publicar, "criar_post", aceitar_e_perder_resposta)
    argumentos = {
        "servicos": ["youtube"], "rascunho": True,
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
