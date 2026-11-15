import json

from dramamuse import manifesto


def test_atualizar_manifesto_preserva_cartela_final_s(tmp_path):
    p = tmp_path / "manifesto.json"
    p.write_text(json.dumps({"perfil": "en", "duracao": 12.0,
                             "tomadas": [{"dur": 10.0}], "cartela_final_s": 2.0}),
                 encoding="utf-8")
    manifesto.atualizar(str(tmp_path), juiz_visual={"capa": {"ok": True}})
    final = json.loads(p.read_text(encoding="utf-8"))
    assert final["cartela_final_s"] == 2.0
    assert final["juiz_visual"] == {"capa": {"ok": True}}
    total = sum(t["dur"] for t in final["tomadas"]) + final["cartela_final_s"]
    assert abs(total - final["duracao"]) <= 0.15
