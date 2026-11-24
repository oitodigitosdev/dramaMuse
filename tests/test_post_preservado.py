"""Recibo editorial não pode apagar direitos ou metadados do episódio pronto."""
import json
import os
import stat

import pytest

from dramamuse import pipeline
from dramamuse.contrato import EN_FOLCLORE

CREDITO = ("Ghostpocalypse - 4 Temptress — Kevin MacLeod (incompetech.com)\n"
           "Licensed under Creative Commons: By Attribution 4.0 License\n"
           "https://incompetech.com/\nhttps://creativecommons.org/licenses/by/4.0/")


@pytest.mark.parametrize("nota,aprovado", [(8.7, True), (6.0, False), (None, False)])
def test_registrar_jev_preserva_post_pronto(tmp_path, nota, aprovado):
    post = tmp_path / "post.md"
    original = "# Título\nDescrição e tags\n" + CREDITO
    post.write_text(original)
    dados = {"cenas": []}
    pipeline._registrar_jev(str(tmp_path), dados, nota, "parecer", 1, aprovado,
                           vinculo={} if nota is not None else None)
    assert post.read_text() == original
    assert json.loads((tmp_path / "roteiro.json").read_text())["jev"]["aprovado"] == aprovado


def test_post_reconstruido_usa_direitos_do_episodio(tmp_path, monkeypatch):
    (tmp_path / "credito.txt").write_text(CREDITO)
    monkeypatch.setattr(pipeline.musica, "credito", lambda _: pytest.fail("catálogo vivo consultado"))
    pipeline.escrever_post(str(tmp_path), {"titulo_post": "The road"}, 104.467,
                           trilha="ghostpocalypse-4-temptress.mp3", ct=EN_FOLCLORE,
                           jev={"nota": 8.7, "motivo": "ok"})
    assert CREDITO in (tmp_path / "post.md").read_text()
    assert "Jev: 8.7/10" in (tmp_path / "post.md").read_text()
    assert (tmp_path / "credito.txt").read_text() == CREDITO


def test_gravar_roteiro_preserva_modo_0644_e_modo_existente(tmp_path):
    destino = pipeline.gravar_roteiro(str(tmp_path), {"cenas": []})
    assert stat.S_IMODE(os.stat(destino).st_mode) == 0o644

    os.chmod(destino, 0o640)
    pipeline.gravar_roteiro(str(tmp_path), {"cenas": [{"fala": "ok"}]})
    assert stat.S_IMODE(os.stat(destino).st_mode) == 0o640
