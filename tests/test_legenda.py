"""Legenda do post sem prompt de imagem (S01E15 foi ao ar com o prefixo de estilo)."""
import json

from dramamuse.legenda import limpar_descricao, limpar_metadados, termos_de_prompt
from dramamuse.verificar import _checar_legenda_sem_prompt

E15 = ("cinematic dark horror, photorealistic, night, fog, 9:16 vertical — a gravedigger's "
       "confession, recorded on the old cemetery road outside Ouro Preto, Minas Gerais.\n"
       "He dug the same grave three times.\n"
       "Would you fill that grave a fourth time, or would you read the stone first?\n"
       "Original fiction inspired by Brazilian folklore.")


def test_tira_o_prefixo_de_estilo_da_legenda_do_e15():
    limpo = limpar_descricao(E15)
    assert limpo.startswith("A gravedigger's confession, recorded on the old cemetery road")
    assert termos_de_prompt(limpo) == []
    assert limpo.endswith("Original fiction inspired by Brazilian folklore.")


def test_legenda_sem_prefixo_volta_igual():
    for texto in ("Night shift, a dead man, and fog. He waited.",
                  "Dark night — he waited at the gate.",
                  "A bus driver stops for a woman in white. Would you open the door?"):
        assert limpar_descricao(texto) == texto


def test_acha_termos_de_prompt():
    assert termos_de_prompt(E15) == ["cinematic", "photorealistic", "9:16"]
    assert termos_de_prompt("Original fiction inspired by Brazilian folklore.") == []
    assert "depth of field" in termos_de_prompt("moonlight, shallow depth of field, no text")


def test_limpar_metadados_mexe_so_na_descricao():
    meta = {"titulo_post": "T | The Night Road Tapes S01E15", "descricao": E15}
    assert limpar_metadados(meta) is meta
    assert meta["descricao"].startswith("A gravedigger's")
    assert meta["titulo_post"] == "T | The Night Road Tapes S01E15"


def _roteiro(descricao):
    return {"metadados": {"titulo_post": "The Third Grave | The Night Road Tapes S01E15",
                          "descricao": descricao, "hashtags": ["#HorrorStories"],
                          "comentario_fixado": "Pick a side."}}


def test_verificador_reprova_legenda_com_prompt(tmp_path):
    c = _checar_legenda_sem_prompt(str(tmp_path), _roteiro(E15))
    assert c.estado == "FAIL" and "photorealistic" in c.valor


def test_verificador_le_tambem_o_post_md(tmp_path):
    (tmp_path / "post.md").write_text(f"# T\n\n{E15}\n\n---\nJev: 8.4\n", encoding="utf-8")
    c = _checar_legenda_sem_prompt(str(tmp_path), _roteiro("A gravedigger's confession."))
    assert c.estado == "FAIL" and "cinematic" in c.valor


def test_verificador_aprova_legenda_limpa(tmp_path):
    limpo = limpar_descricao(E15)
    # o checklist abaixo do --- nao vai ao ar e nao conta
    (tmp_path / "post.md").write_text(f"# T\n\n{limpo}\n\n---\nclose-up checklist\n",
                                      encoding="utf-8")
    c = _checar_legenda_sem_prompt(str(tmp_path), json.loads(json.dumps(_roteiro(limpo))))
    assert c.estado == "PASS", c.valor
