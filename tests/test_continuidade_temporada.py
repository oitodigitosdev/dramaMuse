import pytest
"""Continuidade da temporada: canon.md no contexto, continuidade.txt e campos de topo."""
import json
import os

from dramamuse import pipeline, temporada

CANON = """# Cânone S01

## Personagens

- **A pescadora velha de Soure (E13).** Testemunha calma da Matinta Perera.

## Gancho final e retomada

Gancho final do E11, copiado do arquivo:

> That was the first tape with no sender. Under the gravedigger's voice, something was whistling.
"""


def _temporada(tmp_path, canon=CANON):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "README.md").write_text("# Biblia\n- uma fita, uma lenda\n", encoding="utf-8")
    if canon is not None:
        (pasta / "canon.md").write_text(canon, encoding="utf-8")
    (pasta / "s01e11.md").write_text(
        "Status: feito\n\n# S01E11\n- continuity: the shadow by the corral gate\n",
        encoding="utf-8")
    (pasta / "s01e12.md").write_text(
        "Status: proximo\n\n# S01E12 (draft outline)\n- the night bus on the river road\n",
        encoding="utf-8")
    return pasta


def test_contexto_termina_com_canon_e_le_o_texto_real(tmp_path):
    pasta = _temporada(tmp_path)
    eps = temporada.ler_temporada(str(pasta))
    ep = temporada.escolher(eps)

    texto = temporada.contexto(eps, ep)

    assert texto.rstrip().endswith("something was whistling.")
    assert "CHARACTERS AND ARCS (canon.md):" in texto
    assert "A pescadora velha de Soure" in texto
    # o bloco de gancho continua antes da biblia (o PR #92 gruda ali)
    assert texto.index("HOOK RULES") < texto.index("SEASON BIBLE") < texto.index(
        "CHARACTERS AND ARCS")


def test_contexto_sem_canon_diz_unavailable(tmp_path):
    pasta = _temporada(tmp_path, canon=None)
    eps = temporada.ler_temporada(str(pasta))

    texto = temporada.contexto(eps, temporada.escolher(eps))

    assert "CHARACTERS AND ARCS (canon.md): unavailable (" in texto


def test_gancho_final_usa_a_linha_do_episodio_anterior(tmp_path):
    assert temporada.gancho_final(CANON, 11) == (
        "THAT WAS THE FIRST TAPE WITH")
    assert temporada.gancho_final("# nada aqui\n", 11) is None


def test_aplicar_continuidade_nao_sobrescreve_o_que_existe(tmp_path):
    pasta = _temporada(tmp_path)
    prep = temporada.preparar_geracao(str(pasta))

    roteiro = {}
    temporada.aplicar_continuidade(roteiro, prep)
    assert roteiro["fonte_continuidade"] == "temporada"
    assert roteiro["gancho_tela"] == "THAT WAS THE FIRST TAPE WITH"

    existente = {"fonte_continuidade": "outra", "gancho_tela": {"texto": "JA APROVADO"}}
    temporada.aplicar_continuidade(existente, prep)
    assert existente["fonte_continuidade"] == "outra"
    assert existente["gancho_tela"] == {"texto": "JA APROVADO"}

    sem_gancho = {}
    temporada.aplicar_continuidade(sem_gancho, prep, gancho=False)
    assert sem_gancho == {"fonte_continuidade": "temporada"}


def test_gravar_continuidade_grava_o_texto_do_pedido(tmp_path):
    destino = temporada.gravar_continuidade(str(tmp_path), "contexto do pedido")

    assert os.path.basename(destino) == "continuidade.txt"
    assert open(destino, encoding="utf-8").read() == "contexto do pedido"


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_dry_run_grava_continuidade_e_campos_sem_publicar(tmp_path, monkeypatch):
    pasta = _temporada(tmp_path)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    monkeypatch.delenv("DRAMAMUSE_ALERTA", raising=False)
    out = tmp_path / "out"

    # Temporada so com contexto explicito: o lote padrao agora gera avulso.
    prep = temporada.preparar_geracao()
    pipeline.rodar_tema(prep.tema, str(out), dry_run=True, prep=prep)

    episodios = [p for p in out.iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert len(episodios) == 1
    ep = episodios[0]
    continuidade = (ep / "continuidade.txt").read_text(encoding="utf-8")
    assert "CHARACTERS AND ARCS (canon.md):" in continuidade
    assert "A pescadora velha de Soure" in continuidade
    roteiro = json.loads((ep / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["fonte_continuidade"] == "temporada"
    assert "gancho_tela" in roteiro
    assert not (ep / "publicacao.json").exists()
    assert not (ep / "publicacao-tentativa.json").exists()
