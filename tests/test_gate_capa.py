import json, os
from PIL import Image
import pytest
from dramamuse import gate_capa as g


def _resp(leg=0.9, tbox=(0.2, 0.3, 0.1, 0.8), face=0.9, fbox=(0.35, 0.6, 0.3, 0.6), gen=0.1):
    box = lambda b: {"box": dict(zip(("top", "bottom", "left", "right"), b, strict=True)), "confidence": 0.8}
    return {"model": "jev-preview", "answers": {
        "title_legible": {"noul": leg}, "title_box": box(tbox),
        "face_present": {"noul": face}, "face_box": box(fbox),
        "look": {"choice": "handmade", "probabilities": {"generic_ai": gen}}}}


@pytest.fixture
def img(tmp_path):
    p = tmp_path / "capa.jpg"
    Image.new("RGB", (540, 960), "red").save(p)
    return tmp_path


def test_header_e_modelo(img, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    vistos = {}
    def postar(url, headers, json, timeout):
        vistos.update(url=url, headers=headers, corpo=json)
        return _resp()
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=postar)
    assert vistos["headers"]["TypeSafe-Danger-Zone-Images"] == "true"
    assert vistos["corpo"]["model"] == "jev-preview"
    assert vistos["url"].endswith("/systemone")
    assert r["alertas"] == [] and r["titulo_safe_area"] is True and r["rosto_posicao"] == "meio"


def test_safe_area_rosto_e_ia(img):
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa",
                 postar=lambda *a, **k: _resp(tbox=(0.75, 0.9, 0.1, 0.9), fbox=(0.7, 0.95, 0.3, 0.6), gen=0.8))
    assert r["titulo_safe_area"] is False
    assert r["rosto_posicao"].startswith("baixo")
    assert "titulo fora da safe area" in r["alertas"] and any("cara de IA" in a for a in r["alertas"])


def test_sem_titulo(img):
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=lambda *a, **k: _resp(leg=0.1))
    assert "sem titulo legivel" in r["alertas"] and r["titulo_box"] is None


def test_nunca_levanta(img):
    def boom(*a, **k):
        raise RuntimeError("rede")
    r = g.julgar(str(img / "capa.jpg"), rotulo="capa", postar=boom)
    assert r["erro"] == "RuntimeError"


def test_rodar_loga_jsonl(img, monkeypatch, capsys):
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    log = img / "g.jsonl"
    res = g.rodar(str(img), episodio="s01e99", log=str(log), postar=lambda *a, **k: _resp())
    assert len(res) == 1
    linha = json.loads(log.read_text().splitlines()[0])
    assert linha["modo"] == "shadow" and linha["episodio"] == "s01e99"
    assert "gate-capa(shadow) s01e99 capa:" in capsys.readouterr().out


def test_pula_sem_chave_e_desligado(img, monkeypatch, capsys):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert g.rodar(str(img), postar=lambda *a, **k: pytest.fail("chamou")) == []
    monkeypatch.setenv("TYPESAFE_API_KEY", "x")
    monkeypatch.setenv("DRAMAMUSE_GATE_CAPA", "off")
    assert g.rodar(str(img), postar=lambda *a, **k: pytest.fail("chamou")) == []
    assert g.main([]) == 0


def test_job_chama_gate_em_shadow():
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    s = open(os.path.join(raiz, "scripts", "dramamuse-job-2030-en.sh"), encoding="utf-8").read()
    assert "-m dramamuse.gate_capa" in s and "|| true" in s.split("-m dramamuse.gate_capa", 1)[1].splitlines()[0]
