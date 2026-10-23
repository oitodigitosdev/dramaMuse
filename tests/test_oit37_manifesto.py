import inspect
import json

from dramamuse import pipeline


def test_juiz_visual_nao_apaga_cartela_final_s(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_CAPA", "1")
    p = tmp_path / "manifesto.json"
    # a cartela_final grava cartela_final_s no disco depois da copia em memoria
    p.write_text(json.dumps({"perfil": "en", "duracao": 12.0,
                             "tomadas": [{"dur": 10.0}], "cartela_final_s": 2.0}),
                 encoding="utf-8")
    pipeline.gravar_juiz_visual(str(tmp_path), {"capa": {"ok": True}})
    final = json.loads(p.read_text(encoding="utf-8"))
    assert final["cartela_final_s"] == 2.0
    assert final["juiz_visual"] == {"capa": {"ok": True}}
    total = sum(t["dur"] for t in final["tomadas"]) + final["cartela_final_s"]
    assert abs(total - final["duracao"]) <= 0.15


def test_pipeline_usa_releitura_do_disco():
    fonte = inspect.getsource(pipeline)
    assert "gravar_juiz_visual(pasta, resumo_visual)" in fonte
    assert 'manifesto["juiz_visual"] = resumo_visual\n        with open' not in fonte
