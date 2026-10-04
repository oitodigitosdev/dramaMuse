"""A prova commitada do seletor tem que bater com classificar_status.

O JSON nao pode afirmar um id proximo se as linhas Status copiadas dele
nao classificam assim. A temporada real nao e editada: o teste so le o JSON.
"""
import json
from pathlib import Path

import pytest

from dramamuse.temporada import Recusa, classificar_status, escolher, ler_temporada

EVIDENCE = (
    Path(__file__).resolve().parents[1]
    / ".cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json"
)


def _fixture(tmp_path, ev):
    linhas = ev.get("fixture_status")
    if not linhas:
        pytest.fail(
            "evidence afirma um seletor sem fixture_status: "
            "nao da para copiar a linha Status e rodar classificar_status"
        )
    for item in linhas:
        (tmp_path / f"{item['id']}.md").write_text(
            f"# {item['id']}\n\nStatus: {item['status']}\n",
            encoding="utf-8",
        )
    return linhas


def test_evidence_commitada_bate_com_classificar_status(tmp_path):
    ev = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    linhas = _fixture(tmp_path, ev)
    eps = ler_temporada(str(tmp_path))
    por = {e.id: e for e in eps}
    mapa = {m["id"]: m["classe"] for m in ev["selector"]["mapa"]}
    for item in linhas:
        classe = classificar_status(item["status"])
        assert por[item["id"]].classe == classe
        assert mapa[item["id"]] == classe
    claimed = ev["selector"]["id"]
    if ev["selector"].get("pode_gerar"):
        escolhido = escolher(eps)
        assert claimed == escolhido.id
        assert ev["selector"]["classe"] == classificar_status(escolhido.status_linha)
    else:
        assert claimed is None
        with pytest.raises(Recusa):
            escolher(eps)
