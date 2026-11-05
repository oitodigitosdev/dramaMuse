"""A aprovação do segundo-cérebro dispensa novo julgamento de texto no app."""
import json
from pathlib import Path

import pytest

from dramamuse import auto_proximo, fabrica, juizes, juizes_llm

FIXTURE = Path(__file__).parent / "fixtures" / "s01e21_aprovado.md"


@pytest.fixture
def episodio(tmp_path, monkeypatch):
    monkeypatch.setenv(auto_proximo.VARIAVEL, "1")
    monkeypatch.setenv(auto_proximo.VARIAVEL_ROTEIROS, str(tmp_path / "sem-json"))
    caminho = tmp_path / "s01e21.md"
    caminho.write_bytes(FIXTURE.read_bytes())
    return caminho


def proibido(*args, **kwargs):
    raise AssertionError("roteiro aprovado não pode passar por reescrita/gate de texto")


@pytest.mark.parametrize("troca,esperado", [
    (None, True),
    (("8.52", "8,5"), True),
    (("8.52", "8.49"), False),
    (("**aprovado**", "aguardando"), False),
    (("**aprovado**", "proposta **aprovado**"), False),
    (("**aprovado**", "rascunho **aprovado**"), False),
    (("**aprovado**", "aguardando **aprovado**"), False),
    (("Status:", "Observação:"), False),
    (("média 8.52", "sem nota"), False),
    (("## Roteiro dos gates", "## Esboço"), False),
])
def test_detectar_aprovacao(troca, esperado):
    texto = FIXTURE.read_text(encoding="utf-8")
    if troca:
        texto = texto.replace(*troca)
    assert auto_proximo.aprovado_no_segundo_cerebro(texto) is esperado


def test_aprovado_pula_texto_e_preserva_secao_byte_a_byte(episodio, monkeypatch):
    original = episodio.read_bytes()
    for modulo, nome in [(auto_proximo.jr, "aprovar"),
                         (juizes_llm, "reescrever_guiado"),
                         (juizes, "julgar_episodio"),
                         (juizes, "julgar_ligacao")]:
        monkeypatch.setattr(modulo, nome, proibido)
    avisos = []
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"),
                             completar=proibido, aviso=avisos.append)
    assert rel["ok"] and rel["regens"] == 0
    assert rel["det"] is rel["ligacao"] is rel["llm"] is None
    novo = episodio.read_bytes()
    assert novo.split(b"## Roteiro dos gates", 1)[1] == original.split(
        b"## Roteiro dos gates", 1)[1]
    assert fabrica.roteiro_dos_gates(novo.decode())["cenas"] == fabrica.roteiro_dos_gates(
        original.decode())["cenas"]
    assert b"Status: proximo" in novo
    assert "auto proximo: s01e21 aprovado no segundo-cerebro: pulando reescrita e gates de texto" in avisos


def test_nao_aprovado_continua_julgando(episodio, monkeypatch):
    episodio.write_text(episodio.read_text().replace("roteiro en+espelho pt **aprovado**. ", ""))
    chamadas = []

    def aprovar(roteiro, **kwargs):
        chamadas.append(roteiro)
        return {"pass": True, "roteiro": roteiro, "regens": 0,
                "det": {"ok": True}, "ligacao": {"ok": True}, "llm": {"ok": True}}

    monkeypatch.setattr(auto_proximo.jr, "aprovar", aprovar)
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"), completar=proibido)
    assert rel["ok"] and len(chamadas) == 1


@pytest.mark.parametrize("numero", [11, 12, 13, 14, 15, 16, 20])
def test_protegidos_nao_sao_candidatos(episodio, numero):
    texto = episodio.read_text().replace("s01e21", f"s01e{numero:02d}").replace(
        "S01E21", f"S01E{numero:02d}").replace('"episodio": 21', f'"episodio": {numero}')
    episodio.unlink()
    (episodio.parent / f"s01e{numero:02d}.md").write_text(texto)
    if numero == 20:
        gerado = episodio.parent / "out" / "e20"
        gerado.mkdir(parents=True)
        (gerado / "temporada.json").write_text(json.dumps({"id": "s01e20"}))
        (gerado / "publicacao-tentativa.json").write_text("{}")
    assert auto_proximo.escolher(str(episodio.parent), pastas=[],
                                 out=str(episodio.parent / "out")) is None
