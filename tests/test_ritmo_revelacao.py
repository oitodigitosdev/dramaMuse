"""E5 ritmo/revelacao/repeticao: offline, sem rede/midia paga."""
from __future__ import annotations

import copy

import pytest
from PIL import Image, ImageDraw

from dramamuse import direcao_visual, ritmo_revelacao
from test_direcao_visual import CAPTIONS, TOTAL, _plano, _valida


def _batida(ini, fim, recorte="hero", apoio=None, **extra):
    b = {"inicio_frame": ini, "fim_frame": fim, "recorte": recorte,
         "apoio": apoio or []}
    b.update(extra)
    return b


def _pista(**extra):
    p = {
        "id": "mancha", "recorte": "ameaca_close",
        "primeiro_instante_permitido": 270, "instante_percebido": 270,
        "funcao_posterior": {"inicio_frame": 315, "fim_frame": 360,
                             "descricao": "a mancha volta no plano final"},
    }
    p.update(extra)
    return p


def _batidas_pista():
    return [
        _batida(0, 45, "narrador_menino"),
        _batida(45, 270, "primo_antes"),
        _batida(270, 315, "ameaca_close"),
        _batida(315, 360, "vizinha_monstro"),
    ]


def test_limiares_do_formato():
    assert ritmo_revelacao.LIMIAR_ESTAGNACAO_PADRAO_S == 8.0
    assert ritmo_revelacao.LIMIAR_ESTAGNACAO_POR_FORMATO == {
        "dossie": 8.0, "animado": 8.0, "ficha": 7.0, "atlas": 8.0, "roleta": 7.0}


def test_pista_valida_aceita():
    assert ritmo_revelacao.validar_janelas_pistas(
        [_pista()], _batidas_pista(), total_frames=TOTAL) == []


def test_pista_antes_do_permitido_rejeitada():
    problemas = ritmo_revelacao.validar_janelas_pistas(
        [_pista(primeiro_instante_permitido=315, instante_percebido=315)],
        _batidas_pista(), total_frames=TOTAL)
    assert any("antecipacao involuntaria" in p for p in problemas)


def test_pista_sem_cobertura_no_percebido_e_funcao_irreal():
    problemas = ritmo_revelacao.validar_janelas_pistas(
        [_pista(instante_percebido=300,
                funcao_posterior={"inicio_frame": 316, "fim_frame": 360,
                                  "descricao": "x"})],
        _batidas_pista(), total_frames=TOTAL)
    # instante 300 esta coberto (270..315), mas a funcao nao e batida real.
    assert any("nao e intervalo real" in p for p in problemas)

    problemas = ritmo_revelacao.validar_janelas_pistas(
        [_pista(instante_percebido=330)],
        _batidas_pista(), total_frames=TOTAL)
    assert any("instante_percebido" in p and "nao coberto" in p for p in problemas)


def test_voltar_a_apresentacao_apos_revelacao_rejeita():
    direcao = {"revelacao_frame": 225}
    batidas = [_batida(180, 225, "antes", papel_narrativo="apresentacao"),
               _batida(225, 270, "depois", papel_narrativo="apresentacao")]
    problemas = ritmo_revelacao.validar_nao_voltar_apresentacao(direcao, batidas)
    assert len(problemas) == 1 and "apos `revelacao_frame`" in problemas[0]

    batidas[1] = _batida(225, 270, "depois", estagio="apresentacao")
    assert ritmo_revelacao.validar_nao_voltar_apresentacao(direcao, batidas)

    batidas[1] = _batida(225, 270, "depois", papel_narrativo="revelacao")
    assert ritmo_revelacao.validar_nao_voltar_apresentacao(direcao, batidas) == []


def test_batida_apresentacao_cruzando_revelacao_rejeitada():
    direcao = {"revelacao_frame": 50}
    batidas = [_batida(0, 100, "antes", papel_narrativo="apresentacao")]
    problemas = ritmo_revelacao.validar_nao_voltar_apresentacao(direcao, batidas)
    assert len(problemas) == 1 and "apos `revelacao_frame`" in problemas[0]

    batidas = [_batida(0, 100, "antes", estagio="apresentacao")]
    assert ritmo_revelacao.validar_nao_voltar_apresentacao(direcao, batidas)


def test_conhece_ameaca_sem_regra_intervalo():
    ok = {"conhece_ameaca_sem_regra": {"inicio_frame": 90, "fim_frame": 180}}
    assert ritmo_revelacao.validar_nao_voltar_apresentacao(ok, []) == []
    ruim = {"conhece_ameaca_sem_regra": {"inicio_frame": 180, "fim_frame": 90}}
    assert ritmo_revelacao.validar_nao_voltar_apresentacao(ruim, [])


def test_estagnacao_so_movimento_e_zoom_detecta():
    batidas = [
        _batida(0, 90, "hero", movimento="zoom", escala="hero"),
        _batida(90, 180, "hero", movimento="pan", escala="detalhe"),
        _batida(180, 270, "hero", movimento="zoom_out", escala="apoio"),
    ]
    achados = ritmo_revelacao.detectar_estagnacao_plano(batidas)
    assert len(achados) == 1
    assert achados[0]["inicio_frame"] == 0 and achados[0]["fim_frame"] == 270
    assert achados[0]["duracao_s"] == pytest.approx(9.0)
    assert achados[0]["recorte"] == "hero" and "estagnacao" in achados[0]["motivo"]


def test_espera_tensao_aceita_e_nova_informacao_quebra():
    tensas = [_batida(i * 100, (i + 1) * 100, "mancha_crescendo",
                      espera_tensao=True) for i in range(3)]
    assert ritmo_revelacao.detectar_estagnacao_plano(tensas) == []

    batidas = [
        _batida(0, 120, "hero"), _batida(120, 240, "hero"),
        _batida(240, 360, "hero", nova_informacao="revela a regra"),
        _batida(360, 480, "hero"), _batida(480, 600, "hero"),
    ]
    assert ritmo_revelacao.detectar_estagnacao_plano(batidas) == []
    # 7,5s: abaixo do padrao 8s, acima do limiar de ficha/roleta (7s).
    assert ritmo_revelacao.detectar_estagnacao_plano(batidas[:2] + batidas[2:3]) == []
    bloco = [_batida(0, 225, "hero")]
    assert ritmo_revelacao.detectar_estagnacao_plano(bloco, formato="ficha")
    assert ritmo_revelacao.detectar_estagnacao_plano(bloco, formato="dossie") == []


def test_espera_tensao_e_nova_informacao_estritos():
    # "banana"/123/dict sao truthy, mas NAO desativam a deteccao (>8s).
    tensas = [_batida(i * 100, (i + 1) * 100, "mancha_crescendo",
                      espera_tensao="banana") for i in range(3)]
    assert ritmo_revelacao.detectar_estagnacao_plano(tensas)

    for valor in (123, {"x": 1}):
        batidas = [_batida(i * 100, (i + 1) * 100, "hero",
                           nova_informacao=valor) for i in range(3)]
        assert ritmo_revelacao.detectar_estagnacao_plano(batidas), valor

    # Formas validas continuam valendo: True estrito e texto nao-vazio.
    validas = [_batida(i * 100, (i + 1) * 100, "hero",
                       nova_informacao=True) for i in range(3)]
    assert ritmo_revelacao.detectar_estagnacao_plano(validas) == []


@pytest.mark.parametrize("fps_invalido", [0, -1])
def test_fps_invalido_levanta_value_error(fps_invalido):
    with pytest.raises(ValueError, match="fps deve ser positivo"):
        ritmo_revelacao.validar_janelas_pistas(
            [_pista(primeiro_instante_permitido=315, instante_percebido=270)],
            _batidas_pista(), total_frames=TOTAL, fps=fps_invalido)
    with pytest.raises(ValueError, match="fps deve ser positivo"):
        ritmo_revelacao.detectar_estagnacao_plano(
            [_batida(0, 300, "hero")], fps=fps_invalido)
    with pytest.raises(ValueError, match="fps deve ser positivo"):
        ritmo_revelacao.medir_estagnacao_quadros(
            [_quadro(0), _quadro(1)], fps_amostra=fps_invalido)


def _quadro(indice, *, mancha=False):
    img = Image.new("RGB", (200, 200), (220, 220, 220))
    d = ImageDraw.Draw(img)
    d.rectangle([20, 40, 180, 130], fill=(90, 80, 70))  # acao estatica
    if mancha:
        r = 4 + indice * 7
        d.ellipse([100 - r, 85 - r, 100 + r, 85 + r], fill=(5, 5, 5))
    # Legenda no rodape (fora da faixa da acao): muda todo quadro.
    d.rectangle([0, 170, 200, 200], fill=(indice * 20 % 256, 255, 10))
    return img


def test_medir_estagnacao_quadros_legenda_nao_conta():
    quadros = [_quadro(i) for i in range(11)]
    achados = ritmo_revelacao.medir_estagnacao_quadros(quadros, fps_amostra=1.0)
    assert achados and achados[0]["duracao_s"] > 8.0


def test_medir_estagnacao_quadros_mancha_crescendo_nao_acusa():
    quadros = [_quadro(i, mancha=True) for i in range(11)]
    assert ritmo_revelacao.medir_estagnacao_quadros(quadros, fps_amostra=1.0) == []


def _quadro_borda_esquerda(indice):
    img = Image.new("RGB", (200, 200), (220, 220, 220))
    d = ImageDraw.Draw(img)
    d.rectangle([20, 40, 180, 130], fill=(90, 80, 70))  # acao estatica
    # Mudanca real so na borda esquerda, dentro da faixa da acao
    # (faixa padrao y=30..144): barra 0..19 alterna preto/branco.
    cor = (0, 0, 0) if indice % 2 == 0 else (255, 255, 255)
    d.rectangle([0, 40, 19, 130], fill=cor)
    d.rectangle([0, 170, 200, 200], fill=(indice * 20 % 256, 255, 10))
    return img


def test_medir_estagnacao_quadros_borda_esquerda_nao_estagna():
    quadros = [_quadro_borda_esquerda(i) for i in range(11)]
    assert ritmo_revelacao.medir_estagnacao_quadros(quadros, fps_amostra=1.0) == []


def _escalar(objeto, fator=2):
    if isinstance(objeto, dict):
        return {k: (v * fator if k in ("inicio_frame", "fim_frame", "frame",
                                       "startFrame", "endFrame")
                    and isinstance(v, int) and not isinstance(v, bool)
                    else _escalar(v, fator))
                for k, v in objeto.items()}
    if isinstance(objeto, list):
        return [_escalar(v, fator) for v in objeto]
    return objeto


def _plano_longo(mesmo_recorte_frames, *, espera=False):
    """Plano E2-E4 valido com 90 frames/batida (3s) e bloco repetido no inicio."""
    plano = _escalar(copy.deepcopy(_plano()))
    captions = _escalar(copy.deepcopy(CAPTIONS))
    batidas = [b for ato in plano["atos"] for b in ato["batidas"]]
    for batida in batidas[:mesmo_recorte_frames]:
        batida["recorte"] = "narrador_menino"
        batida["apoio"] = []
        if espera:
            batida["espera_tensao"] = True
    return plano, captions


def test_integrado_pistas_e_revelacao_via_direcao_visual():
    plano = _plano()
    plano["direcao"]["pistas"] = [_pista()]
    plano["direcao"]["revelacao_frame"] = 225
    plano["direcao"]["conhece_ameaca_sem_regra"] = {
        "inicio_frame": 90, "fim_frame": 200}
    _valida(plano)  # janela valida + nao volta a apresentacao

    plano = _plano()
    plano["direcao"]["pistas"] = [
        _pista(primeiro_instante_permitido=315, instante_percebido=315)]
    with pytest.raises(RuntimeError, match="antecipacao involuntaria"):
        _valida(plano)

    plano = _plano()
    plano["direcao"]["revelacao_frame"] = 225
    plano["atos"][3]["batidas"][0]["papel_narrativo"] = "apresentacao"
    with pytest.raises(RuntimeError, match="apos `revelacao_frame`"):
        _valida(plano)


def test_integrado_estagnacao_rejeita_e_espera_tensao_aceita():
    plano, captions = _plano_longo(3)  # 3 batidas x 3s = 9s mesmo recorte
    with pytest.raises(RuntimeError, match="estagnacao.*espera_tensao"):
        direcao_visual.validar_direcao_visual(
            plano, captions=captions, total_frames=TOTAL * 2)

    plano, captions = _plano_longo(3, espera=True)
    direcao_visual.validar_direcao_visual(
        plano, captions=captions, total_frames=TOTAL * 2)


def test_sem_pistas_plano_legado_continua_valido_e_contrato_cita_e5():
    _valida(_plano())  # retrocompativel: sem pistas/revelacao, sem cobranca nova
    texto = direcao_visual.texto_contrato()
    for termo in ("pistas", "primeiro_instante_permitido", "instante_percebido",
                  "funcao_posterior", "revelacao_frame", "espera_tensao"):
        assert termo in texto
