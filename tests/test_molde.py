"""Molde dos concorrentes: sem transcricao de video baixado, recusa.

O molde v1 foi montado por titulo; o v2 tem 14 shorts baixados e transcritos.
A trava exige o link da transcricao e o texto com marcas de tempo em cada linha.
"""
import sys

import pytest

from dramamuse import cli, molde

CORPO = """# His Sister SAVED Him At The Last SECOND

**[0.0s]** In this world when the siren goes off you have sixty seconds to
**[2.6s]** get inside before the fog rolls in and tonight the siren went off
**[5.5s]** while a little boy was still alone at the park nobody knows what
"""


def _transcricao(pasta, nome="abc12345678.md", texto=CORPO):
    destino = pasta / "transcricoes"
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / nome
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def _molde(pasta, *, link="transcricoes/abc12345678.md", linha=None):
    destino = pasta / molde.PADRAO
    celula = f"[abc12345678]({link})" if link else "abc12345678"
    corpo = linha if linha is not None else (
        f"| {celula} | Rako | 25.3M | 64s | 314 | 4.91 | 13 |")
    destino.write_text(
        "# estrutura dos concorrentes — molde MEDIDO\n\n"
        "fonte: shorts baixados com yt-dlp e transcritos com whisper.\n\n"
        "| id | canal | views | dur | palavras | pal/s | pal 0–2s |\n"
        "|---|---|---|---|---|---|---|\n"
        f"{corpo}\n",
        encoding="utf-8")
    return destino


def test_molde_com_transcricao_baixada_passa(tmp_path):
    _transcricao(tmp_path)
    assert molde.conferir(str(_molde(tmp_path))) == []


def test_molde_sem_link_de_transcricao_reprova(tmp_path):
    problemas = molde.conferir(str(_molde(tmp_path, link=None)))
    assert any("sem link de transcricao" in p for p in problemas)
    assert any("molde sem transcricao de video baixado" in p for p in problemas)


def test_molde_com_arquivo_de_transcricao_ausente_reprova(tmp_path):
    problemas = molde.conferir(str(_molde(tmp_path, link="transcricoes/nao-existe.md")))
    assert any("transcricao nao existe" in p for p in problemas)
    assert any("molde sem transcricao de video baixado" in p for p in problemas)


def test_molde_com_transcricao_vazia_reprova(tmp_path):
    _transcricao(tmp_path, texto="# so o titulo\n")
    problemas = molde.conferir(str(_molde(tmp_path)))
    assert any("sem marcas de tempo" in p for p in problemas)
    assert any("molde sem transcricao de video baixado" in p for p in problemas)


def test_raiz_das_transcricoes_resolve_o_link_copiado(tmp_path):
    outra = tmp_path / "outra"
    outra.mkdir()
    _transcricao(outra)
    copia = tmp_path / "molde.md"
    copia.write_text((_molde(tmp_path).read_text(encoding="utf-8")
                      .replace("transcricoes/abc12345678.md",
                               "../../raw/abc12345678.md")), encoding="utf-8")
    assert molde.conferir(str(copia)) != []
    assert molde.conferir(str(copia), raiz=str(outra / "transcricoes")) == []


def test_exigir_levanta_erro_do_molde(tmp_path):
    with pytest.raises(molde.MoldeInvalido, match="sem transcricao"):
        molde.exigir(str(_molde(tmp_path, link=None)))


def test_cli_aprova_molde_com_transcricao(tmp_path, monkeypatch, capsys):
    _transcricao(tmp_path)
    caminho = _molde(tmp_path)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--conferir-molde", str(caminho)])
    cli.main()
    assert "APROVADO molde" in capsys.readouterr().out


def test_cli_reprova_molde_sem_transcricao(tmp_path, monkeypatch, capsys):
    caminho = _molde(tmp_path, link=None)
    monkeypatch.setattr(sys, "argv",
                        ["dramamuse", "--conferir-molde", str(caminho)])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 1
    saida = capsys.readouterr().out
    assert "REPROVADO molde" in saida and "sem transcricao" in saida


def test_gerador_recusa_antes_de_substituir_molde_existente(tmp_path):
    destino = tmp_path / "publicado.md"
    destino.write_text("molde anterior", encoding="utf-8")
    rascunho = _molde(tmp_path, link=None).read_text(encoding="utf-8")
    with pytest.raises(molde.MoldeInvalido, match="sem transcricao"):
        molde.gerar(rascunho, str(destino))
    assert destino.read_text(encoding="utf-8") == "molde anterior"


def test_gerador_grava_molde_com_transcricao(tmp_path):
    _transcricao(tmp_path)
    rascunho = _molde(tmp_path).read_text(encoding="utf-8")
    destino = tmp_path / "publicado.md"
    molde.gerar(rascunho, str(destino))
    assert destino.read_text(encoding="utf-8") == rascunho
    assert molde.conferir(str(destino)) == []


def test_cli_gera_molde_validado(tmp_path, monkeypatch):
    _transcricao(tmp_path)
    rascunho = _molde(tmp_path)
    saida = tmp_path / "final.md"
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--conferir-molde", str(rascunho),
                                     "--saida", str(saida)])
    cli.main()
    assert saida.read_text() == rascunho.read_text()
