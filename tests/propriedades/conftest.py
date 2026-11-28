"""Perfil deterministico dos testes de propriedade.

A CI roda sem rede e a suite precisa ser rapida: `derandomize` fixa os exemplos,
`deadline=None` evita falha por ruido de maquina, `database=None` nao grava o
banco de exemplos (o clone temporario da prova do bug nao pode depender dele).
"""
from hypothesis import HealthCheck, settings

settings.register_profile(
    "ci",
    max_examples=100,
    derandomize=True,
    deadline=None,
    database=None,
    print_blob=True,
    # `monkeypatch`/`tmp_path` sao de escopo de funcao: a fixture nao reinicia
    # entre exemplos, e cada exemplo do teste repete o que precisa.
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.load_profile("ci")
