"""Propriedades da limpeza do VTT e do idioma da transcricao.

A tag do VTT e removida ANTES do unescape: `&lt;b&gt;` e texto da fala, nao tag.
`_booleano` aceita 1/true e rejeita o resto; o idioma de `output.data.language`
decide quando presente.
"""
from __future__ import annotations

import json

from hypothesis import given, strategies as st

from dramamuse import referencias

ACEITOS = {"true", "sim", "yes", "1"}
LETRAS = st.from_regex(r"[A-Za-z][a-z]{0,8}", fullmatch=True)
NOME_TAG = st.from_regex(r"[a-z]{1,4}", fullmatch=True)


@given(tag=NOME_TAG, primeiro=LETRAS, segundo=LETRAS)
def test_tag_e_removida_antes_do_unescape(tag, primeiro, segundo):
    linha = f"&lt;{tag}&gt;{primeiro}&lt;/{tag}&gt; <{tag}>{segundo}</{tag}>"
    limpo = referencias._texto_limpo([linha])
    assert f"<{tag}>{primeiro}</{tag}>" in limpo
    assert segundo.strip() in limpo


@given(valor=st.one_of(st.booleans(), st.just(1), st.just(1.0), st.just(0),
                       st.just(0.0), st.integers(min_value=-5, max_value=5),
                       st.floats(min_value=-5, max_value=5, allow_nan=False),
                       st.text(max_size=8), st.none()))
def test_booleano_aceita_so_1_e_true(valor):
    if isinstance(valor, bool):
        esperado = valor
    elif isinstance(valor, (int, float)):
        esperado = valor == 1
    elif isinstance(valor, str):
        esperado = valor.strip().lower() in ACEITOS
    else:
        esperado = False
    assert referencias._booleano(valor) is esperado


@given(idioma=st.sampled_from(["EN-us", " en ", "es", "Pt-BR", "eng", ""]),
       achado=st.booleans(), presente=st.booleans())
def test_idioma_da_transcricao_vem_de_output_data_language(idioma, achado, presente):
    dados: dict = {"output": {"found": achado, "data": {}}}
    if presente:
        dados["output"]["data"]["language"] = idioma
    esperado = idioma.strip().lower() if achado and presente else ""
    assert referencias.parse_idioma_transcricao(json.dumps(dados)) == esperado


NOMES_LATINOS = ["El Silbón", "La Llorona", "La Santa Muerte", "El Cucuy",
                 "Calle de la Noche", "La Lechuza"]


@given(nomes=st.lists(st.sampled_from(NOMES_LATINOS), min_size=1, max_size=3))
def test_nome_latino_nao_derruba_o_ingles(nomes):
    """Nome proprio latino e particula ("La", "El", "de") nao contam como espanhol."""
    texto = f"Tonight I saw {' and '.join(nomes)}. He stood outside. Don't look. Run away now."
    assert referencias.texto_em_ingles(texto)
