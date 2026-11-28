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


ESPACOS = st.sampled_from(["", " ", "  ", "\t", "\n"])


def _variar_caixa(palavra: str, mascara: list[bool]) -> str:
    return "".join(
        letra.upper() if maiuscula else letra.lower()
        for letra, maiuscula in zip(palavra, mascara, strict=False)
    ) + palavra[len(mascara):]


@given(valor=st.booleans())
def test_booleano_preserva_bool(valor):
    assert referencias._booleano(valor) is valor


@given(valor=st.one_of(
    st.just(1),
    st.just(1.0),
    st.builds(
        lambda pre, palavra, mascara, pos: f"{pre}{_variar_caixa(palavra, mascara)}{pos}",
        ESPACOS,
        st.sampled_from(sorted(ACEITOS)),
        st.lists(st.booleans(), min_size=4, max_size=4),
        ESPACOS,
    ),
))
def test_booleano_aceita_um_e_strings_afirmativas(valor):
    assert referencias._booleano(valor) is True


@given(valor=st.one_of(
    st.none(),
    st.integers().filter(lambda numero: numero != 1),
    st.floats(allow_nan=True, allow_infinity=True).filter(lambda numero: numero != 1.0),
    st.text(max_size=12).filter(lambda texto: texto.strip().lower() not in ACEITOS),
))
def test_booleano_rejeita_outros_numeros_none_e_strings_desconhecidas(valor):
    assert referencias._booleano(valor) is False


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
