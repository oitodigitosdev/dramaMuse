"""Quadros historicos permanecem no repo. O verificar nao faz OCR neles."""
import json
from pathlib import Path

PASTA = Path(__file__).parent / "fixtures" / "verificador-golden"
REMOVIDOS = (
    "ep01-carmim.jpg",
    "ep01-xilogravura.jpg",
    "ep01-xilogravura-sem-legenda.jpg",
)


def test_golden_historico_permanece_e_os_jpeg_de_ocr_saem():
    casos = json.loads((PASTA / "golden.json").read_text(encoding="utf-8"))
    assert casos
    vistos = set()
    for caso in casos:
        arquivo = PASTA / caso["file"]
        assert arquivo.is_file()
        assert arquivo.stat().st_size < 300_000
        assert caso["file"] not in REMOVIDOS
        vistos.add(caso["file"])
    assert {"pr-83.jpg", "e14_2.5095.png", "e15f23.png", "e21_26.0655.png", "no-subtitle.png"} <= vistos
    for nome in REMOVIDOS:
        assert not (PASTA / nome).exists()
