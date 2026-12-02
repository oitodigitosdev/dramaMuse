"""Propriedades do plano de tomadas com ancoras do roteiro.

Cada ancora manda onde a imagem entra: com as duas metades validas (>= 1,8 s),
a troca de imagem cai no corte da ancora, nunca no meio da fala. As tomadas da
mesma imagem ficam entre 1,8 s e o teto por tomada (4 s) e cobrem o video sem buraco.
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from dramamuse import contrato, render

CENAS = 5
MIN_S = render.TOMADA_MIN_FRAMES / render.FPS
MIN_MODELADO_S = render.MIN_TOMADA_MODELADO_FRAMES / render.FPS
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
    """A imagem A cobre exatamente a fracao da ancora, mesmo quando passa do teto por tomada."""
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


@given(duracoes=st.lists(st.floats(min_value=7.5, max_value=16.0),
                         min_size=CENAS, max_size=CENAS),
       ancora=st.floats(min_value=0.5, max_value=0.75))
def test_tomadas_cobrem_o_video_dentro_da_faixa(duracoes, ancora):
    """Nenhuma tomada fica fora de 1,8 s ao teto por tomada; a soma bate com a duracao do video."""
    plano = render.planejar_tomadas(
        duracoes, _imagens(), ancoras=[[0.0, ancora] for _ in duracoes])
    assert plano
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


@st.composite
def _caso_en_folclore(draw):
    lo_cenas, hi_cenas = contrato.EN_FOLCLORE.cenas
    n_cenas = draw(st.integers(min_value=lo_cenas, max_value=hi_cenas))
    com_ancoras = draw(st.booleans())
    if com_ancoras:
        duracoes = draw(st.lists(
            st.floats(min_value=3.8, max_value=25.0, allow_nan=False, allow_infinity=False),
            min_size=n_cenas, max_size=n_cenas))
        frames_total = int(round(sum(duracoes) * render.FPS))
        quadros_cena = render._distribuir(frames_total, n_cenas, pesos=duracoes)
        ancoras = []
        for fi in quadros_cena:
            margem = (render.TOMADA_MIN_FRAMES + 1) / fi
            troca = draw(st.floats(min_value=margem, max_value=1.0 - margem,
                                   allow_nan=False, allow_infinity=False))
            ancoras.append([0.0, troca])
    else:
        # Cada cena comporta >= 1 tomada de 1,8 s e o total comporta o minimo de 12.
        duracoes = draw(st.lists(
            st.floats(min_value=3.6, max_value=25.0, allow_nan=False, allow_infinity=False),
            min_size=n_cenas, max_size=n_cenas))
        ancoras = None
    return duracoes, ancoras


@given(caso=_caso_en_folclore())
def test_en_folclore_planejar_tomadas_nunca_estoura_limites_tomadas(caso):
    """Dentro do contrato EN_FOLCLORE, planejar_tomadas nunca levanta e cabe em limites_tomadas."""
    duracoes, ancoras = caso
    imagens = [f"cena-{i + 1:02d}-{letra}.png"
               for i in range(len(duracoes)) for letra in ("a", "b")]
    minimo, maximo = contrato.EN_FOLCLORE.limites_tomadas(sum(duracoes))
    plano = render.planejar_tomadas(
        duracoes, imagens, ancoras=ancoras, tomadas_teto=maximo)
    assert minimo <= len(plano) <= maximo
    for tomada in plano:
        assert MIN_S <= tomada["duracao_s"] <= MAX_S
    assert sum(_frames(tomada) for tomada in plano) == round(sum(duracoes) * render.FPS)


@st.composite
def _caso_en_modelado(draw):
    n_cenas = draw(st.integers(min_value=1, max_value=12))
    teto_cena = min(20.0, contrato.EN_MODELADO.duracao_s[1] / n_cenas)
    duracoes = draw(st.lists(
        st.floats(min_value=1.05, max_value=teto_cena,
                  allow_nan=False, allow_infinity=False),
        min_size=n_cenas, max_size=n_cenas))
    por_cena = draw(st.lists(st.integers(min_value=1, max_value=5),
                             min_size=n_cenas, max_size=n_cenas))
    ancoras = []
    cartelas = []
    for k in por_cena:
        if k == 1:
            ancoras.append([0.0])
        else:
            extras = sorted(draw(st.lists(
                st.floats(min_value=0.02, max_value=0.98,
                          allow_nan=False, allow_infinity=False),
                min_size=k - 1, max_size=k - 1, unique=True)))
            ancoras.append([0.0, *extras])
        cartelas.append(draw(st.lists(st.booleans(), min_size=k, max_size=k)))
    return duracoes, por_cena, ancoras, cartelas


@given(caso=_caso_en_modelado())
def test_en_modelado_planejar_tomadas_nunca_estoura_limites_tomadas(caso):
    """Dentro do contrato EN_MODELADO, planejar_tomadas nunca levanta e cabe em limites_tomadas."""
    duracoes, por_cena, ancoras, cartelas = caso
    imagens = [f"imagem-{i + 1:02d}.png" for i in range(sum(por_cena))]
    minimo, maximo = contrato.EN_MODELADO.limites_tomadas(sum(duracoes))
    plano = render.planejar_tomadas(
        duracoes, imagens, ancoras=ancoras, imagens_por_cena=por_cena,
        tomadas_teto=maximo, cartelas=cartelas)
    assert minimo <= len(plano) <= maximo
    for tomada in plano:
        assert MIN_MODELADO_S <= tomada["duracao_s"] <= MAX_S
    assert sum(_frames(tomada) for tomada in plano) == round(sum(duracoes) * render.FPS)
