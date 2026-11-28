"""Propriedades do plano de tomadas com ancoras do roteiro.

Cada ancora manda onde a imagem entra: com as duas metades validas (>= 1,8 s),
a troca de imagem cai no corte da ancora, nunca no meio da fala. As tomadas da
mesma imagem ficam entre 1,8 s e 6 s e cobrem o video sem buraco.
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from dramamuse import render

CENAS = 5
MIN_S = render.TOMADA_MIN_FRAMES / render.FPS
MAX_S = render.TOMADA_MAX_FRAMES / render.FPS


def _imagens() -> list[str]:
    return [f"cena-{cena + 1:02d}-{letra}.png"
            for cena in range(CENAS) for letra in ("a", "b")]


def _frames(tomada: dict) -> int:
    return round(tomada["duracao_s"] * render.FPS)


@settings(max_examples=60)
@given(duracoes=st.lists(st.floats(min_value=12.0, max_value=14.0),
                         min_size=CENAS, max_size=CENAS),
       ancora=st.floats(min_value=0.5, max_value=0.55))
def test_ancora_divide_a_cena_sem_ignorar_o_corte(duracoes, ancora):
    """A imagem A cobre exatamente a fracao da ancora, mesmo quando passa de 6 s."""
    plano = render.planejar_tomadas(
        duracoes, _imagens(), ancoras=[[0.0, ancora] for _ in duracoes])
    assert sum(_frames(tomada) for tomada in plano) == round(sum(duracoes) * render.FPS)
    for cena in range(CENAS):
        tomadas = [tomada for tomada in plano if tomada["cena"] == cena + 1]
        assert tomadas
        frames = sum(_frames(tomada) for tomada in tomadas)
        imagem_a = f"cena-{cena + 1:02d}-a.png"
        corte, viu_b = 0, False
        for tomada in tomadas:
            if tomada["imagem"] == imagem_a and not viu_b:
                corte += _frames(tomada)
            else:
                viu_b = True
        assert abs(corte - round(ancora * frames)) <= 1


@given(duracoes=st.lists(st.floats(min_value=12.0, max_value=14.0),
                         min_size=CENAS, max_size=CENAS),
       ainda=st.floats(min_value=0.5, max_value=0.55))
def test_tomadas_cobrem_o_video_dentro_da_faixa(duracoes, ainda):
    """Nenhuma tomada fica fora de 1,8-6 s; a soma bate com a duracao do video."""
    plano = render.planejar_tomadas(
        duracoes, _imagens(), ancoras=[[0.0, ainda] for _ in duracoes])
    assert 12 <= len(plano) <= 22
    for tomada in plano:
        assert MIN_S <= tomada["duracao_s"] <= MAX_S
    assert sum(_frames(tomada) for tomada in plano) == round(sum(duracoes) * render.FPS)


@given(marcas=st.lists(st.booleans(), min_size=2 * CENAS, max_size=2 * CENAS))
def test_cartela_sai_estatica_e_sem_camera(marcas):
    """Imagem marcada como cartela nao recebe movimento nem camera."""
    duracoes = [12.0] * CENAS
    cartelas = [marcas[2 * cena:2 * cena + 2] for cena in range(CENAS)]
    plano = render.planejar_tomadas(
        duracoes, _imagens(), ancoras=[[0.0, 0.5] for _ in duracoes],
        imagens_por_cena=[2] * CENAS, cartelas=cartelas)
    assert plano
    for tomada in plano:
        _, cena_txt, letra_txt = tomada["imagem"].split("-")[:3]
        cena, letra = int(cena_txt), letra_txt[0]
        if cartelas[cena - 1]["ab".index(letra)]:
            assert tomada["movimento"] == render.MOVIMENTO_ESTATICO
            assert "camera" not in tomada
