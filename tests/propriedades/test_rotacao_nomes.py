"""Equivalencia entre `_canonico` e `nome == slugify(nome)`.

A rotação pula pastas não canônicas pelo regex rápido; se ele divergir do
`slugify`, a contagem passa a considerar ou ignorar episódios errados.
"""
from __future__ import annotations

from hypothesis import given, strategies as st

from dramamuse.templates import registro
from dramamuse.utils import slugify

# Minúsculas, dígitos, hífens, separadores que o slugify substitui, acentos,
# marcas combinantes, ideogramas e espaços: tudo que muda ou some na normalização.
ALFABETO = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
            "-_. \u00e1\u00e3\u00e7\u00e9\u0301\u4e2d")


@given(nome=st.text(alphabet=ALFABETO, max_size=70))
def test_canonico_equivale_ao_slugify(nome):
    assert registro._canonico(nome) == (nome == slugify(nome))


@given(nome=st.text(max_size=70))
def test_canonico_equivale_ao_slugify_em_qualquer_unicode(nome):
    assert registro._canonico(nome) == (nome == slugify(nome))
