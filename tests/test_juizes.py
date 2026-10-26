from dramamuse import juizes


def test_ligacao_recusada_inclui_gancho_nas_duas_falhas():
    gancho = "The silver mirror swallowed the trucker."
    resultado = juizes.julgar_ligacao(
        {"gancho_proximo": gancho},
        {"abre_do_anterior": "An empty road.", "cenas": [{"fala": "Dogs barked."}]})
    assert resultado["ok"] is False
    for prefixo in ("abre_do_anterior ignora o gancho anterior (",
                    "primeira fala nao retoma o gancho anterior ("):
        assert any(prefixo in problema and f'gancho="{gancho}"' in problema
                   for problema in resultado["problemas"])
