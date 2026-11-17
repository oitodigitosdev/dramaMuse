"""Hook dos primeiros segundos: texto falado, texto de tela e as duas imagens.

O piloto 'Frangipani on the Flood' abriu com aviso generico e imagens de
atmosfera; o Jev antigo so via o texto. Estes testes fixam a regra local, o
pedido do roteiro e o estado que o Jev recebe.
"""
import copy

import pytest

from dramamuse import abertura, llm_prompt, temas
from dramamuse.contrato import EN_FOLCLORE


PILOTO = {
    "titulo": "Frangipani on the Flood",
    "criatura": "Pontianak",
    "gancho": ("Never trust frangipani scent on floodwater when every flower "
               "tree in the valley is drowned."),
    "gancho_tela": {
        "texto": "Never trust frangipani scent on floodwater",
        "imagem_frame0": (
            "dark woodcut print, linocut engraving, high contrast black and "
            "off-white with deep red accent, carved line texture, a lone wooden "
            "and aluminum skiff drifting through submerged stilt houses under "
            "heavy rain, pale frangipani petals floating on black floodwater "
            "with a single deep red blossom accent near the bow"),
    },
    "cenas": [{
        "fala": (
            "Never trust frangipani scent on floodwater when every flower tree "
            "in the valley is drowned. Farid braced his boots in the rocking "
            "skiff, steering through the flooded kampong, racing the flood to "
            "bring one last neighbor to the ridge."),
        "estilo_voz": "steady, low, urgent narrative tone",
        "imagens": [
            {"ancora": 1.0,
             "descricao": (
                 "dark woodcut print, linocut engraving, high contrast black and "
                 "off-white with deep red accent, carved line texture, Farid, a "
                 "lean 34-year-old Malaysian man with short wet black hair, "
                 "bracing his boots inside a rocking skiff while gripping the "
                 "outboard tiller amid submerged house stilts"),
             "personagens": "Farid (34)", "enquadramento": "medium wide shot"},
            {"ancora": 0.0,
             "descricao": (
                 "dark woodcut print, linocut engraving, high contrast black and "
                 "off-white with deep red accent, carved line texture, close view "
                 "of off-white floodwater lapping over drowned banana leaves and "
                 "wooden roof eaves, with a deep red reflection from the skiff's "
                 "stern light cutting across the current"),
             "personagens": "", "enquadramento": "low-angle close-up"},
        ],
    }],
}


def _regra_local(roteiro: dict) -> list[str]:
    funcao = getattr(abertura, "checar_gancho_forte", None)
    assert funcao is not None, "regra local do hook nao existe"
    return funcao(roteiro)


def test_piloto_com_imagem_de_atmosfera_e_aviso_generico_reprova():
    problemas = _regra_local(PILOTO)
    assert any("frame 0" in p and "criatura/ameaca" in p and "pontianak" in p
               for p in problemas), problemas
    assert any("1a imagem da cena 1" in p and "criatura/ameaca" in p
               for p in problemas), problemas
    assert any("aviso generico" in p and "never" in p.lower() for p in problemas), problemas


def test_frame0_com_a_criatura_e_gancho_concreto_passa():
    dados = copy.deepcopy(PILOTO)
    dados["gancho"] = "The pontianak's nail scraped the hull beneath the skiff."
    dados["cenas"][0]["fala"] = (
        "The pontianak's nail scraped the hull beneath my skiff. Farid braced "
        "his boots in the rocking skiff, racing the flood to the ridge.")
    dados["gancho_tela"] = {
        "texto": "THE PONTIANAK IS UNDER THE SKIFF",
        "imagem_frame0": (
            "dark woodcut print close-up of the pontianak's pale hand and long "
            "red nail scraping the wooden hull beneath black floodwater"),
    }
    dados["cenas"][0]["imagens"][1]["descricao"] = (
        "dark woodcut print close-up of the pontianak's pale face in the "
        "floodwater, one deep red eye under the skiff")
    assert _regra_local(dados) == []


@pytest.mark.parametrize("fala, motivo", [
    ("What is under the skiff? Farid braced his boots.", "pergunta"),
    ("Don't look under the skiff. Farid braced his boots.", "aviso generico"),
    ("Don’t look under the skiff. Farid braced his boots.", "aviso generico"),
])
def test_gancho_falado_em_pergunta_ou_aviso_reprova(fala, motivo):
    dados = copy.deepcopy(PILOTO)
    dados["cenas"][0]["fala"] = fala
    assert any(motivo in p for p in _regra_local(dados))


def test_frame0_ausente_reprova():
    dados = copy.deepcopy(PILOTO)
    dados["gancho_tela"] = {"texto": "Never trust frangipani scent"}
    assert any("frame 0 ausente" in p for p in _regra_local(dados))


def test_pedido_do_roteiro_tem_as_regras_de_hook_de_texto_e_imagem():
    regras = ("at most 10 words", "generic warning", "rhetorical question",
              "anchor-0 image of scene 1", "close-up or medium shot",
              "deep red accent", "scenery-only")
    avulso = llm_prompt._prompt_avulso("A ferry at midnight", EN_FOLCLORE)
    for regra in regras:
        assert regra in avulso, regra
    serie = llm_prompt._prompt_usuario_en("s01e14", EN_FOLCLORE, "continuity")
    for regra in regras:
        assert regra in serie, regra


def test_payload_do_gancho_leva_frame0_e_primeira_imagem(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    capturado = {}

    def consultar(estado, perguntas):
        capturado["estado"], capturado["perguntas"] = estado, perguntas
        return {
            "qualidade": {"type": "score", "score": 9},
            "gancho": {"type": "score", "score": 9,
                       "criteria": [str(i) for i in range(10)]},
        }

    monkeypatch.setattr(temas, "consultar_jev", consultar)
    temas.julgar_roteiro(copy.deepcopy(PILOTO))

    estado = capturado["estado"]
    assert estado["hook_pieces"]["frame_zero_image"] == (
        PILOTO["gancho_tela"]["imagem_frame0"])
    assert estado["hook_pieces"]["first_scene_image"] == (
        PILOTO["cenas"][0]["imagens"][1]["descricao"])
    instrucao = capturado["perguntas"]["gancho"]["instructions"]
    assert "frame-zero and first images" in instrucao
    assert "generic warnings" in instrucao
    assert "not image prompts" in (
        capturado["perguntas"]["qualidade"]["instructions"])


def test_vinculo_jev_muda_quando_so_a_imagem_frame0_muda():
    antes = copy.deepcopy(PILOTO)
    depois = copy.deepcopy(PILOTO)
    depois["gancho_tela"]["imagem_frame0"] = (
        "dark woodcut print close-up of the pontianak's pale hand under the skiff")
    estado_antes = temas.montar_estado_roteiro(antes)
    estado_depois = temas.montar_estado_roteiro(depois)
    assert estado_antes["hook_pieces"] != estado_depois["hook_pieces"]
    vinculo_antes = temas.vinculo_jev(antes)
    vinculo_depois = temas.vinculo_jev(depois)
    assert vinculo_antes["estado_sha256"] != vinculo_depois["estado_sha256"]
    assert vinculo_antes != vinculo_depois
