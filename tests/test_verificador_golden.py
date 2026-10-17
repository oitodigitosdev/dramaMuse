"""Real OCR frames enter through the same subtitle path used by verificar."""
import json
from pathlib import Path

from PIL import Image
import pytest

from dramamuse import audiovisual
from dramamuse.contrato import Checagem

FIXTURES = Path(__file__).parent / "fixtures" / "verificador-golden"
CASES = json.loads((FIXTURES / "golden.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_subtitle(case, monkeypatch):
    path = FIXTURES / case["file"]
    assert path.stat().st_size < 300_000
    with Image.open(path) as image:
        frame = image.convert("RGB")
    monkeypatch.setattr(audiovisual, "_quadro", lambda *_: frame)
    result = audiovisual._texto("golden-frame", case["time_s"], case["expected"], False,
                                audiovisual.PoliticaAV())
    for key in ("texto_presente", "legibilidade_geometrica"):
        check = Checagem(key, result[key], str(result), case["expected"])
        assert check.estado == case["state"], result
