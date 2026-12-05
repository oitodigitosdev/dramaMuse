"""Testes da abertura regra de sobrevivencia (`DRAMAMUSE_GANCHO_SOBREVIVENCIA=1`)."""
from __future__ import annotations

from dramamuse import abertura, contrato, llm_prompt


def test_gancho_sobrevivencia_desligado_por_padrao(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_GANCHO_SOBREVIVENCIA", raising=False)
    assert llm_prompt.gancho_sobrevivencia_ativo() is False
    assert llm_prompt.regras_gancho_en() == llm_prompt.REGRAS_GANCHO_EN
    prompt = llm_prompt._prompt_avulso("El Silbon", contrato.EN_FOLCLORE)
    assert llm_prompt.REGRAS_GANCHO_EN in prompt
    assert llm_prompt.REGRAS_GANCHO_SOBREVIVENCIA_EN not in prompt


def test_gancho_sobrevivencia_ligado_injeta_formula_no_prompt(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_GANCHO_SOBREVIVENCIA", "1")
    assert llm_prompt.gancho_sobrevivencia_ativo() is True
    prompt = llm_prompt._prompt_avulso("El Silbon", contrato.EN_FOLCLORE)
    assert llm_prompt.REGRAS_GANCHO_SOBREVIVENCIA_EN in prompt
    assert "survival rule" in prompt.lower()
    assert "Zero backstory" in prompt


def test_exemplo_regra_de_sobrevivencia_passa_no_portao_abertura():
    roteiro = {
        "criatura": "El Silbon",
        "gancho": "If the whistle sounds distant, he stands right behind you.",
        "gancho_tela": {
            "texto": "A distant whistle means death",
            "imagem_frame0": "Close-up of El Silbon holding a bone sack in red mist",
        },
        "cenas": [
            {
                "fala": "If the whistle sounds distant, he stands right behind you. "
                        "Mateo froze on the dirt road.",
                "imagens": [
                    {
                        "ancora": 0.0,
                        "descricao": "Close-up of El Silbon towering over the road with crimson eyes",
                    },
                    {
                        "ancora": 0.5,
                        "descricao": "Mateo gripping a rusted lantern in dark forest",
                    },
                ],
            }
        ],
    }
    problemas = abertura.checar_abertura(roteiro, contrato.EN_FOLCLORE)
    assert problemas == []
