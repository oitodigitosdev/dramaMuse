"""Regras do /correct: cada teste trava um erro que agentes repetiram (tabela em AGENTS.md)."""
import glob
import os
import re

import pytest

from dramamuse.artifacts import validar_credito_texto

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("sidecar", sorted(glob.glob(os.path.join(RAIZ, "musica", "*.credito.txt"))))
def test_credito_da_biblioteca_no_formato_validado(sidecar):
    # 10/10 e 12/10: credito sem fonte / em PT so reprovou na hora de gerar o E14.
    texto = open(sidecar, encoding="utf-8").read().strip()
    try:
        validar_credito_texto(texto)
    except RuntimeError as exc:
        pytest.fail(f"{os.path.basename(sidecar)}: {exc}. Use o formato de musica.CRED_PADRAO: "
                    "'<Faixa> - Kevin MacLeod (incompetech.com)' + "
                    "'Licensed under Creative Commons: By Attribution 4.0 License'.")
