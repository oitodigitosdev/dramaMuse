"""Render: corte por `ancora` (OIT-74), banco SFX CC0 (OIT-78) e paralelismo (OIT-79).

Os testes de unidade nao chamam ffmpeg; os dois de ponta a ponta geram midia de
verdade (5 tomadas de 0,4 s) para provar que o grafo de filtro e o fade
compilam e que o MP4 final sai com BT.709.
"""
import json
import os
import subprocess
import threading
import time
import wave
from types import SimpleNamespace

import pytest

from dramamuse import render

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASS_MINIMO = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TikTok,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:02.00,TikTok,,0,0,0,,teste
"""


def _imagens(pasta, n_cenas, prefixo="imagem"):
    """2 imagens por cena com o nome que o pipeline grava (`imagem-NN.png`)."""
    caminhos = []
    for i in range(2 * n_cenas):
        p = pasta / f"{prefixo}-{i + 1:02d}.png"
        p.write_bytes(b"png")  # o plano nao le o conteudo
        caminhos.append(str(p))
    return caminhos


def _roteiro(pasta, ancoras_por_cena):
    dados = {"cenas": [{"imagens": [{"ancora": a} for a in ancoras]}
                       for ancoras in ancoras_por_cena]}
    (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")


def _executar_falso(cmd, check=False, capture_output=False, text=False):
    return subprocess.CompletedProcess(cmd, 0, "", "")


# --- OIT-78: banco de SFX CC0 versionado ---

@pytest.mark.parametrize("caminho,duracao", [
    (lambda: render.SFX_WHOOSH, 0.22),
    (lambda: render.SFX_BOOM, 0.45),
])
def test_wavs_sfx_existem_no_formato_cc0(caminho, duracao):
    arquivo = caminho()
    assert os.path.isfile(arquivo), arquivo
    assert os.path.getsize(arquivo) < 50 * 1024, "SFX tem de ser pequeno (< 50 KB)"
    with open(arquivo, "rb") as f:
        cabecalho = f.read(12)
    assert cabecalho[:4] == b"RIFF" and cabecalho[8:12] == b"WAVE"
    with wave.open(arquivo, "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 44100)
        assert w.getcomptype() == "NONE"
        assert abs(w.getnframes() / 44100 - duracao) <= 0.01


def test_banco_sfx_fica_na_raiz_do_checkout():
    assert render.PASTA_SFX == os.path.join(RAIZ, "assets", "sfx")
    assert render.SFX_WHOOSH.endswith("whoosh_curto.wav")
    assert render.SFX_BOOM.endswith("impact_boom.wav")


# --- OIT-78: cues deterministas ---

def test_eventos_sfx_whoosh_nos_cortes_e_boom_na_reviravolta():
    cenas = [10.0] * 7
    eventos = render.calcular_eventos_sfx(cenas)
    whooshes = [e for e in eventos if e["tipo"] == "whoosh"]
    booms = [e for e in eventos if e["tipo"] == "impact_boom"]
    assert 1 <= len(whooshes) <= render.SFX_WHOOSH_MAX
    assert all(e["volume_db"] == -18.0 for e in whooshes)
    assert all(e["tempo_s"] > render.SFX_CORTE_MIN_S for e in whooshes)
    tempos = [e["tempo_s"] for e in whooshes]
    assert all(b - a >= render.SFX_WHOOSH_GAP_S for a, b in zip(tempos, tempos[1:], strict=False))
    # o boom entra na cena 5 (soma das 4 primeiras cenas), sozinho
    assert [(b["tempo_s"], b["volume_db"]) for b in booms] == [(40.0, -14.0)]
    assert all(abs(t - 40.0) > render.SFX_CONFLITO_S for t in tempos)
    assert eventos == render.calcular_eventos_sfx(cenas)  # determinista


def test_eventos_sfx_de_4_cenas_usa_o_padrao_de_70_por_cento():
    # sem cena 5 o boom nao desaparecia: o padrao (round(0,7 * 4) = 3) vale para
    # roteiro antigo sem `cena_virada`.
    eventos = render.calcular_eventos_sfx([10.0] * 4)
    assert [e["tempo_s"] for e in eventos if e["tipo"] == "impact_boom"] == [20.0]
    assert any(e["tipo"] == "whoosh" for e in eventos)


def test_eventos_sfx_usa_os_cortes_das_tomadas():
    tomadas = [{"duracao_s": 2.5} for _ in range(10)]
    eventos = render.calcular_eventos_sfx([5.0] * 5, tomadas=tomadas, cena_virada=5)
    whooshes = [e for e in eventos if e["tipo"] == "whoosh"]
    assert whooshes[0]["tempo_s"] == 2.5  # corte de tomada, nao de cena
    assert all(b["tempo_s"] - a["tempo_s"] >= render.SFX_WHOOSH_GAP_S
               for a, b in zip(whooshes, whooshes[1:], strict=False))
    assert [e["tempo_s"] for e in eventos if e["tipo"] == "impact_boom"] == [20.0]


def test_filtro_sfx_audio_adelay_volume_e_indices():
    eventos = [{"tipo": "whoosh", "tempo_s": 10.0, "volume_db": -18.0},
               {"tipo": "impact_boom", "tempo_s": 40.0, "volume_db": -14.0}]
    entradas, grafo, proximo = render.filtro_sfx_audio(eventos, 0)
    assert entradas == ["-i", render.SFX_WHOOSH, "-i", render.SFX_BOOM]
    assert "adelay=10000|10000" in grafo and "volume=-18dB" in grafo
    assert "adelay=40000|40000" in grafo and "volume=-14dB" in grafo
    assert "[0:a]aformat" in grafo and "amix=inputs=3" in grafo
    # o base e [0:a]; os SFX vem depois dele, sem reusar a entrada do audio
    assert "[1:a]aresample" in grafo and "[2:a]aresample" in grafo
    assert grafo.endswith("[aout]") and proximo == 3
    # indice base deslocado nao muda nada alem dos rotulos das entradas
    entradas2, grafo2, proximo2 = render.filtro_sfx_audio(eventos, 3)
    assert entradas2 == entradas and proximo2 == 6
    assert "[3:a]aformat" in grafo2 and "[4:a]aresample" in grafo2


def test_filtro_sfx_audio_sem_eventos_nao_gera_grafo():
    assert render.filtro_sfx_audio([], 0) == ([], "", 0)


def test_filtro_sfx_audio_sem_banco_nao_quebra(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "SFX_WHOOSH", str(tmp_path / "sumiu.wav"))
    eventos = [{"tipo": "whoosh", "tempo_s": 3.0, "volume_db": -18.0},
               {"tipo": "impact_boom", "tempo_s": 40.0, "volume_db": -14.0}]
    entradas, grafo, proximo = render.filtro_sfx_audio(eventos, 0)
    assert entradas == ["-i", render.SFX_BOOM]
    assert "adelay=40000" in grafo and proximo == 2


# --- OIT-74: corte na ancora do roteiro ---

def test_distribuir_ancoras_corta_onde_o_roteiro_pos():
    tomadas = [SimpleNamespace(ancora=a) for a in (0.0, 0.35, 0.75)]
    quadros = render._distribuir_ancoras(300, tomadas)
    assert quadros == [105, 120, 75]  # 0,35*300 e 0,75*300
    assert sum(quadros) == 300
    assert min(quadros) >= render.MIN_TOMADA_FRAMES
    assert render.MIN_TOMADA_FRAMES == 54 and render.TOMADA_MIN_FRAMES == 54


def test_distribuir_ancoras_com_uma_tomada_fica_com_a_cena_inteira():
    assert render._distribuir_ancoras(240, [SimpleNamespace(ancora=0.0)]) == [240]


@pytest.mark.parametrize("ancoras", [
    (0.6, 0.2),          # fora de ordem
    (0.0, 0.0),          # ancora repetida
    (0.0, 1.0),          # 1.0 nao e "dentro" da cena (tem de ser < 1.0)
    (0.5, 0.5),          # duas imagens no mesmo ponto
])
def test_distribuir_ancoras_invalida_cai_na_divisao_equilibrada(ancoras):
    tomadas = [SimpleNamespace(ancora=a) for a in ancoras]
    quadros = render._distribuir_ancoras(300, tomadas)
    assert quadros == render._distribuir(300, len(ancoras))
    assert sum(quadros) == 300


def test_distribuir_ancoras_no_fim_da_cena_equilibra_pelo_piso():
    # ancora em 0,9 deixa o 2o plano com 30 frames (1 s); o piso puxa para 54
    quadros = render._distribuir_ancoras(300, [SimpleNamespace(ancora=0.0),
                                               SimpleNamespace(ancora=0.9)])
    assert quadros == [246, 54]
    assert sum(quadros) == 300


def test_distribuir_ancoras_sem_atributo_cai_na_divisao_equilibrada():
    tomadas = [SimpleNamespace(), SimpleNamespace()]
    assert render._distribuir_ancoras(240, tomadas) == [120, 120]


def test_distribuir_ancoras_respeita_o_piso_de_1_8s():
    tomadas = [SimpleNamespace(ancora=a) for a in (0.0, 0.02)]
    quadros = render._distribuir_ancoras(210, tomadas)
    assert sum(quadros) == 210
    assert min(quadros) >= render.MIN_TOMADA_FRAMES
    assert quadros == [54, 156]


def test_distribuir_ancoras_cena_menor_que_o_piso_cai_na_divisao():
    # 100 frames nao cabem duas tomadas de 54: devolve a divisao simples, que o
    # planejador recusa com mensagem clara (nada silencioso).
    quadros = render._distribuir_ancoras(100, [SimpleNamespace(ancora=0.0),
                                               SimpleNamespace(ancora=0.1)])
    assert quadros == [50, 50]


def test_distribuir_ancoras_encaixa_o_corte_na_fronteira_de_palavra():
    tomadas = [SimpleNamespace(ancora=0.0), SimpleNamespace(ancora=0.35)]
    # cena de 10 s = 300 frames; corte em 105. Fronteira de palavra em 3,6 s = 108
    marcas = [{"word": "noite", "start_ms": 3600, "end_ms": 3800}]
    assert render._distribuir_ancoras(300, tomadas, marcas_cena=marcas,
                                      dur_cena_s=10.0) == [108, 192]
    # 4,4 s = 132 frames: longe demais (> 12 frames), o corte fica em 105
    longe = [{"word": "longe", "start_ms": 4400, "end_ms": 4600}]
    assert render._distribuir_ancoras(300, tomadas, marcas_cena=longe,
                                      dur_cena_s=10.0) == [105, 195]


def test_ancoras_do_roteiro_le_o_arquivo_do_episodio(tmp_path):
    imagens = _imagens(tmp_path, 7)
    _roteiro(tmp_path, [[0.0, 0.5]] * 7)
    assert render._ancoras_do_roteiro(imagens, 7) == [[0.0, 0.5]] * 7
    assert render._ancoras_do_roteiro(imagens, 6) is None  # contagem nao bate


def test_ancoras_do_roteiro_ignora_nome_fora_do_padrao(tmp_path):
    # o pipeline grava imagem-NN.png; qualquer outro nome desliga o recurso
    imagens = _imagens(tmp_path, 7, prefixo="cena")
    _roteiro(tmp_path, [[0.0, 0.5]] * 7)
    assert render._ancoras_do_roteiro(imagens, 7) is None


def test_ancoras_do_roteiro_recusa_ancora_invalida(tmp_path):
    imagens = _imagens(tmp_path, 7)
    _roteiro(tmp_path, [[0.0, 1.5]] + [[0.0, 0.5]] * 6)
    assert render._ancoras_do_roteiro(imagens, 7) is None
    _roteiro(tmp_path, [[0.0]] + [[0.0, 0.5]] * 6)  # cena sem a 2a ancora
    assert render._ancoras_do_roteiro(imagens, 7) is None


def test_planejar_tomadas_corta_pelas_ancoras_do_roteiro(tmp_path):
    imagens = _imagens(tmp_path, 7)
    _roteiro(tmp_path, [[0.0, 0.5]] * 7)
    tomadas = render.planejar_tomadas([8.0] * 7, imagens)
    por_cena = {}
    for t in tomadas:
        por_cena.setdefault(t["cena"], []).append(t)
    assert set(por_cena) == set(range(1, 8))
    for cena, shots in por_cena.items():
        # a troca de imagem continua no corte do roteiro; o gancho so divide a
        # 1a imagem em punch-in, nunca antecipa a troca
        assert len(shots) >= 2, (cena, shots)
        troca, _primeira = _troca_de_imagem(shots)
        assert abs(troca - 4.0) <= 1 / render.FPS, (cena, shots)
        assert abs(sum(s["duracao_s"] for s in shots) - 8.0) <= 0.02
    assert abs(sum(t["duracao_s"] for t in tomadas) - 56.0) <= 0.02
    assert all(render.TOMADA_MIN_FRAMES / render.FPS
               <= t["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
               for t in tomadas)


def test_planejar_tomadas_sem_ancoras_mantem_o_plano_de_sempre(tmp_path):
    imagens = _imagens(tmp_path, 7)  # sem roteiro.json ao lado
    tomadas = render.planejar_tomadas([8.0] * 7, imagens)
    # 56 s no alvo de 3,5 s: 16 tomadas (as 2 primeiras cenas abrem em 3 planos
    # de ~2,7 s; as outras ficam com 2 de 4 s)
    assert len(tomadas) == 16
    assert abs(sum(t["duracao_s"] for t in tomadas) - 56.0) <= 0.02
    assert render.planejar_tomadas([8.0] * 7, imagens) == tomadas  # determinista


def test_gancho_corta_a_imagem_de_abertura_sem_trocar_de_imagem(tmp_path):
    """Do fim da capa aos ~3,5 s: dois punch-in na imagem que abre o video.

    7 cenas de 9 s; na cena 1 a ancora troca de imagem em 0,7 e a 1a imagem
    segura 6,3 s. O gancho corta em 2,0 s e 3,8 s (o piso de 1,8 s empurra o
    segundo corte) nela mesma, entao a troca para `imagem-02.png` continua no
    corte do roteiro.
    """
    imagens = _imagens(tmp_path, 7)
    tomadas = render.planejar_tomadas(
        [9.0] * 7, imagens, ancoras=[[0.0, 0.7]] + [[0.0, 0.5]] * 6)
    primeiras = [t for t in tomadas if t["cena"] == 1]
    frames = [round(t["duracao_s"] * render.FPS) for t in primeiras]
    assert frames[0] == render.GANCHO_PRIMEIRO_CORTE_FRAMES
    # entre os dois primeiros cortes, exatamente o piso de 1,8 s do EN: o 2o
    # corte cai em 3,8 s
    assert frames[1] == render.TOMADA_MIN_FRAMES
    assert [t["imagem"] for t in primeiras[:3]] == ["imagem-01.png"] * 3
    assert all(t["movimento"] in render.MOVIMENTOS_CONTINUACAO
               for t in primeiras[1:3])
    assert primeiras[3]["imagem"] == "imagem-02.png"


@pytest.mark.parametrize("ancora", [0.2, 0.3, 0.41])
def test_planejar_tomadas_com_ancora_curta_mantem_a_rotacao_de_movimentos(
        tmp_path, ancora):
    """Ancora < 0,5 em cenas de 9-12 s: a 1a imagem segura o comeco da cena e a
    2a vira dois planos com punch. No HEAD a rotacao voltava ao inicio do
    catalogo de punch a cada continuacao, entao o plano inteiro saia com 3
    movimentos e o proprio planejador estourava 'menos de 4 movimentos
    distintos'. Com o teto de 4 s o caso ja nao reproduz em toda a faixa; a
    ancora 0,3 continua pegando o modulo antigo.
    """
    duracoes = [9.0, 10.0, 11.0, 9.5, 10.5, 9.0]
    imagens = _imagens(tmp_path, len(duracoes))
    tomadas = render.planejar_tomadas(duracoes, imagens,
                                      ancoras=[[0.0, ancora]] * len(duracoes))
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4, movs
    assert all(a != b for a, b in zip(movs, movs[1:], strict=False)), movs


def test_planejar_tomadas_recusa_ancora_que_nao_cabe_em_1_8s(tmp_path):
    # 8 s com a 2a imagem em 0,95 deixa 0,4 s. Mover o corte para 1,8 s trocaria
    # a fala pedida. O plano recusa, em vez de cair na alternancia.
    imagens = _imagens(tmp_path, 7)
    ancoras = [[0.0, 0.95]] * 7
    with pytest.raises(ValueError, match="abaixo de 1.8"):
        render.planejar_tomadas([8.0] * 7, imagens, ancoras=ancoras)


# Duracoes de manifesto.json e ancoras de roteiro.json do S01E21 gravado.
# Copiadas aqui: o teste nao le o episodio e nao chama geracao.
DURACOES_E21 = [18.82, 15.89, 12.571, 12.064, 11.645, 12.717, 22.238, 11.633]
ANCORAS_E21 = [
    [0.0, 0.58],
    [0.04, 0.56],
    [0.03, 0.52],
    [0.0, 0.53],
    [0.03, 0.57],
    [0.02, 0.56],
    [0.01, 0.56],
    [0.02, 0.55],
]


def _troca_de_imagem(shots):
    """Instante, na cena, em que a imagem deixa de ser a primeira."""
    t = 0.0
    primeira = shots[0]["imagem"]
    for shot in shots:
        if shot["imagem"] != primeira:
            return t, primeira
        t += shot["duracao_s"]
    return None, primeira


def test_planejar_tomadas_do_e21_segura_cada_imagem_ate_a_ancora(tmp_path):
    from dramamuse.contrato import EN_FOLCLORE

    imagens = _imagens(tmp_path, 8)
    limites = EN_FOLCLORE.limites_tomadas(sum(DURACOES_E21))
    tomadas = render.planejar_tomadas(
        DURACOES_E21, imagens, ancoras=ANCORAS_E21, tomadas_teto=limites[1])
    por_cena = {}
    for tomada in tomadas:
        por_cena.setdefault(tomada["cena"], []).append(tomada)
    assert set(por_cena) == set(range(1, 9))
    for indice, duracao in enumerate(DURACOES_E21):
        shots = por_cena[indice + 1]
        corte = ANCORAS_E21[indice][1] * duracao
        troca, primeira = _troca_de_imagem(shots)
        assert troca is not None, shots
        assert abs(troca - corte) <= 1 / render.FPS, (indice + 1, troca, corte, shots)
        t = 0.0
        for shot in shots:
            if t + shot["duracao_s"] <= troca + 1e-6:
                assert shot["imagem"] == primeira
            else:
                assert shot["imagem"] != primeira
            t += shot["duracao_s"]
        assert abs(sum(s["duracao_s"] for s in shots) - duracao) <= 1 / render.FPS
    durs = [t["duracao_s"] for t in tomadas]
    assert all(render.TOMADA_MIN_FRAMES / render.FPS
               <= d <= render.TOMADA_MAX_FRAMES / render.FPS for d in durs), (
        min(durs), max(durs))
    total_frames = round(sum(DURACOES_E21) * render.FPS)
    assert abs(sum(durs) - total_frames / render.FPS) < 0.02
    assert sum(durs) / len(durs) <= EN_FOLCLORE.tomada_media_max_s
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4
    assert all(a != b for a, b in zip(movs, movs[1:], strict=False))
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas)
    assert limites[0] <= len(tomadas) <= limites[1]


def test_planejar_tomadas_parte_o_intervalo_logo_acima_do_teto(tmp_path):
    # 6 cenas de 10 s = 300 frames. A 2a imagem em 121/300 pede 121 frames
    # (4,033 s): um frame alem do teto por tomada. As tomadas da 1a imagem somam
    # esse corte; a 2a imagem so comeca ali.
    imagens = _imagens(tmp_path, 6)
    ancora = (render.TOMADA_MAX_FRAMES + 1) / 300
    tomadas = render.planejar_tomadas([10.0] * 6, imagens,
                                      ancoras=[[0.0, ancora]] * 6)
    por_cena = {}
    for tomada in tomadas:
        por_cena.setdefault(tomada["cena"], []).append(tomada)
    for shots in por_cena.values():
        troca, primeira = _troca_de_imagem(shots)
        assert troca is not None
        assert abs(troca - ancora * 10.0) <= 1 / render.FPS
        da_primeira = [s for s in shots if s["imagem"] == primeira]
        assert len(da_primeira) >= 2
        assert all(render.TOMADA_MIN_FRAMES / render.FPS
                   <= s["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
                   for s in shots)
        assert abs(sum(s["duracao_s"] for s in da_primeira) - troca) <= 1e-6


def test_planejar_tomadas_intervalo_no_teto_exato_troca_no_corte(tmp_path):
    # 120 frames = 4,0 s, o teto exato. O gancho divide a 1a imagem em dois
    # punch-in, mas a troca de imagem continua no corte do roteiro.
    imagens = _imagens(tmp_path, 6)
    ancora = render.TOMADA_MAX_FRAMES / 300
    tomadas = render.planejar_tomadas([10.0] * 6, imagens,
                                      ancoras=[[0.0, ancora]] * 6)
    por_cena = {}
    for tomada in tomadas:
        por_cena.setdefault(tomada["cena"], []).append(tomada)
    for shots in por_cena.values():
        troca, primeira = _troca_de_imagem(shots)
        assert troca is not None
        assert abs(troca - ancora * 10.0) <= 1 / render.FPS
        t = 0.0
        for shot in shots:
            if t + 1e-6 < troca:
                assert shot["imagem"] == primeira
            if t >= troca - 1e-6:
                assert shot["imagem"] != primeira
            t += shot["duracao_s"]
        assert all(render.TOMADA_MIN_FRAMES / render.FPS
                   <= s["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
                   for s in shots)


def test_planejar_tomadas_aceita_intervalo_de_1_8s_exatos(tmp_path):
    # 54 frames = 1,8 s na 2a imagem. O corte fica, e a tomada existe.
    imagens = _imagens(tmp_path, 6)
    ancora = (300 - 54) / 300
    tomadas = render.planejar_tomadas([10.0] * 6, imagens,
                                      ancoras=[[0.0, ancora]] * 6)
    por_cena = {}
    for tomada in tomadas:
        por_cena.setdefault(tomada["cena"], []).append(tomada)
    for shots in por_cena.values():
        troca, primeira = _troca_de_imagem(shots)
        assert abs(troca - (10.0 - 1.8)) <= 1 / render.FPS
        ultima = shots[-1]
        assert ultima["imagem"] != primeira
        assert abs(ultima["duracao_s"] - 1.8) <= 1 / render.FPS
        assert all(render.TOMADA_MIN_FRAMES / render.FPS
                   <= s["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
                   for s in shots)


def test_planejar_tomadas_recusa_intervalo_um_frame_abaixo_de_1_8s(tmp_path):
    # 53 frames na 2a imagem. Completar 1,8 s roubaria um frame da 1a imagem.
    imagens = _imagens(tmp_path, 6)
    ancora = (300 - 53) / 300
    with pytest.raises(ValueError, match="abaixo de 1.8"):
        render.planejar_tomadas([10.0] * 6, imagens,
                                ancoras=[[0.0, ancora]] * 6)


def test_planejar_tomadas_do_episodio_longo_respeita_o_contrato_v24(tmp_path):
    """Episodio de ~1:45: ~32 tomadas de ~3,3 s, dentro da faixa do contrato.

    A faixa fixa (12-30) era o teto escrito para a media de 4,5 s; com o ritmo de
    short (alvo de 3,5 s e teto de 4 s por tomada), 105 s pedem ~30 tomadas e o
    teto que vale vem de `limites_tomadas` (o mesmo que o pipeline passa). Aqui o
    plano e medido: conta, media, faixa por tomada e a mesma imagem nunca repete
    o mesmo movimento.
    """
    from dramamuse.contrato import EN_FOLCLORE

    imagens = _imagens(tmp_path, 8)
    duracoes = [13.125] * 8  # 8 cenas, 105 s no total
    limites = EN_FOLCLORE.limites_tomadas(sum(duracoes))
    tomadas = render.planejar_tomadas(duracoes, imagens, tomadas_teto=limites[1])
    total = sum(t["duracao_s"] for t in tomadas)

    assert limites[0] <= len(tomadas) <= limites[1], len(tomadas)
    assert abs(total - 105.0) <= 0.05, total
    assert abs(total / len(tomadas) - render.TOMADA_ALVO_FRAMES / render.FPS) <= 0.3, (
        total / len(tomadas))
    assert all(render.TOMADA_MIN_FRAMES / render.FPS
               <= t["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
               for t in tomadas)
    assert total / len(tomadas) <= EN_FOLCLORE.tomada_media_max_s
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas)
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4 and all(a != b for a, b in zip(movs, movs[1:], strict=False))


def test_planejar_tomadas_aceita_ancoras_explicitas(tmp_path):
    imagens = _imagens(tmp_path, 7)
    tomadas = render.planejar_tomadas([8.0] * 7, imagens,
                                      ancoras=[[0.0, 0.5]] * 7, semente=2)
    assert tomadas[0]["cena"] == 1 and tomadas[-1]["cena"] == 7
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4
    assert all(a != b for a, b in zip(movs, movs[1:], strict=False))
    outra_pasta = tmp_path / "b"
    outra_pasta.mkdir()
    outro = render.planejar_tomadas([8.0] * 7, _imagens(outra_pasta, 7),
                                    ancoras=[[0.0, 0.5]] * 7, semente=2)
    assert [t["movimento"] for t in outro] == movs


# --- OIT-78: fade da reviravolta ---

def test_fade_da_reviravolta_e_opt_in_no_filtro_da_tomada():
    com = render._filtro_tomada("zoom_in", 90, com_fade=True)
    sem = render._filtro_tomada("zoom_in", 90)
    assert f"fade=t=in:st=0:d={render.FADEOUT_REVIRAVOLTA_S:g}" in com
    assert "fade=" not in sem
    assert render.FADEOUT_REVIRAVOLTA_S == 0.18


@pytest.mark.parametrize("sem_perda", ["0", "1"])
def test_montar_tomadas_aplica_fade_so_no_primeiro_plano_da_cena_5(monkeypatch, tmp_path, sem_perda):
    monkeypatch.setenv("DRAMAMUSE_SEGMENTOS_SEM_PERDA", sem_perda)
    tomadas = []
    for cena in range(1, 6):
        for j in range(2):
            tomadas.append({"imagem": f"imagem-{2 * (cena - 1) + j + 1:02d}.png",
                            "duracao_s": 0.4, "movimento": "zoom_in", "cena": cena})
    vistos = {}  # as tomadas renderizam em paralelo: a ordem de termino nao e a ordem

    def falso_executar(cmd, check=False, capture_output=False, text=False):
        if cmd[-1] == str(tmp_path / "short.mp4"):
            assert "ultrafast" not in cmd
        if "-frames:v" in cmd and "-vf" in cmd:
            assert ("ultrafast" in cmd) == (sem_perda == "1")
            if sem_perda == "1":
                assert cmd[cmd.index("-crf") + 1] == "0"
            indice = int(os.path.basename(cmd[-1]).split(".seg")[1].split(".")[0])
            vistos[indice] = (cmd[cmd.index("-frames:v") + 1],
                              cmd[cmd.index("-vf") + 1])
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso_executar)
    saida = str(tmp_path / "short.mp4")
    render.montar_tomadas(str(tmp_path), tomadas, "voz.mp3", "l.ass", saida,
                          cena_virada=5)
    assert sorted(vistos) == list(range(10))
    assert [frames for frames, _ in (vistos[i] for i in range(10))] == ["12"] * 10
    com_fade = [i for i in range(10) if "fade=t=in" in vistos[i][1]]
    assert com_fade == [8]  # primeiro plano da cena 5 (cena 5 = tomadas 8 e 9)


# --- OIT-79: render paralelo + BT.709 ---

def test_args_finais_carregam_bt709_alem_de_48k_e_faststart():
    assert render.ARGS_COR_BT709 == ["-colorspace", "bt709", "-color_primaries",
                                     "bt709", "-color_trc", "bt709"]
    for chave, valor in (("-colorspace", "bt709"), ("-color_primaries", "bt709"),
                         ("-color_trc", "bt709"), ("-ar", "48000"),
                         ("-movflags", "+faststart")):
        assert valor in render.ARGS_MP4_FINAL
        assert render.ARGS_MP4_FINAL[render.ARGS_MP4_FINAL.index(chave) + 1] == valor


def test_cadeia_de_video_marca_bt709_nos_quadros():
    """No ffmpeg 9 os `-color_*` de saida nao chegam ao VUI; o setparams marca o quadro."""
    assert render.FILTRO_COR_BT709 == (
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709")
    assert render.marcar_bt709("null") == f"null,{render.FILTRO_COR_BT709}"
    # caminho do T1 sem capa: a legenda queimada termina com a marcacao
    filtro = render.marcar_bt709("ass=f=l.ass")
    assert filtro.endswith("," + render.FILTRO_COR_BT709)
    # caminho do T1 com capa: a marcacao vem depois do overlay
    com_capa = render._filtro_final_com_capa("l.ass", 1)
    assert (f"overlay=enable='lt(n,15)':format=auto,{render.FILTRO_COR_BT709}[v]"
            in com_capa)


def _cor_media(png):
    from PIL import Image, ImageStat

    with Image.open(png) as imagem:
        return ImageStat.Stat(imagem.convert("RGB")).mean


def test_montar_tomadas_com_capa_usa_um_unico_encode_e_cobre_so_o_inicio(
        tmp_path, monkeypatch):
    """A capa entra na passada final (com SFX e legenda): um encode, frame 0..14.

    O que era uma segunda passada de `capa.queimar_no_frame0` vira overlay no
    mesmo ffmpeg que queima o ASS: a contagem de encodes do caminho final e 1.
    """
    from PIL import Image

    cena1 = tmp_path / "imagem-01.png"
    cena2 = tmp_path / "imagem-02.png"
    # A gradacao leva o episodio para a paleta do canal (vermelho preservado):
    # a cena sai vermelha e a capa (ambar) nao passa pela gradacao.
    Image.new("RGB", (540, 960), (200, 30, 30)).save(cena1)
    Image.new("RGB", (540, 960), (200, 30, 30)).save(cena2)
    capa_jpg = tmp_path / "capa.jpg"
    Image.new("RGB", (1080, 1920), (230, 200, 40)).save(capa_jpg)
    audio = tmp_path / "voz.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=220:d=1.5", "-ar", "44100", str(audio)], check=True)
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    saida = tmp_path / "short.mp4"
    tomadas = [
        {"imagem": "imagem-01.png", "duracao_s": 0.6, "movimento": "zoom_in", "cena": 1},
        {"imagem": "imagem-02.png", "duracao_s": 0.6, "movimento": "pan_left", "cena": 2},
    ]

    chamadas = []
    real = render._executar

    def espiao(cmd, check=False, capture_output=False, text=False):
        chamadas.append(list(cmd))
        return real(cmd, check=check, capture_output=capture_output, text=text)

    monkeypatch.setattr(render, "_executar", espiao)
    render.montar_tomadas(str(tmp_path), tomadas, str(audio), str(ass), str(saida),
                          usar_sfx=True, capa=str(capa_jpg))

    finais = [c for c in chamadas if c[-1] == str(saida)]
    assert len(finais) == 1, finais
    assert any("overlay=enable='lt(n,15)'" in arg for arg in finais[0])
    assert str(capa_jpg) in finais[0]
    assert not [c for c in chamadas if c[-1].endswith((".capa.mp4", ".burn.mp4"))]

    cores = {}
    for nome, quadro in (("q0", 0), ("q14", 14), ("q15", 15), ("q25", 25)):
        destino = tmp_path / f"{nome}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(saida), "-vf",
                        f"select=eq(n\\,{quadro})", "-fps_mode", "passthrough", "-frames:v", "1",
                        str(destino)], check=True)
        cores[nome] = _cor_media(destino)
    for nome in ("q0", "q14"):  # capa ambar nos quadros n < 15
        assert cores[nome][0] > 180 and cores[nome][1] > 150, (nome, cores[nome])
        assert cores[nome][2] < 90, (nome, cores[nome])
    for nome in ("q15", "q25"):  # do quadro 15 em diante, a cena do episodio
        assert cores[nome][0] > 150 and cores[nome][1] < 90, (nome, cores[nome])


def test_render_paralelo_preserva_ordem_e_limita_a_tres_workers(monkeypatch, tmp_path):
    assert render.MAX_WORKERS_RENDER == 3
    imagens = [str(tmp_path / f"c{i}.png") for i in range(6)]
    durs = [0.4] * 6
    trava = threading.Lock()
    estado = {"agora": 0, "pico": 0, "threads": set()}
    linhas_concat = {}

    def falso_executar(cmd, check=False, capture_output=False, text=False):
        if cmd[0] == "ffmpeg" and cmd[-1].endswith(".mp4") and ".seg" in cmd[-1]:
            with trava:
                estado["agora"] += 1
                estado["pico"] = max(estado["pico"], estado["agora"])
                estado["threads"].add(threading.current_thread().name)
            time.sleep(0.06)
            with trava:
                estado["agora"] -= 1
        if "-f" in cmd and "concat" in cmd:
            lista = cmd[cmd.index("-i") + 1]
            with open(lista, encoding="utf-8") as f:
                linhas_concat["valor"] = [linha.strip() for linha in f]
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso_executar)
    saida = str(tmp_path / "short.mp4")
    render.montar(imagens, "voz.mp3", "l.ass", saida, durs=durs)
    assert 2 <= estado["pico"] <= render.MAX_WORKERS_RENDER, estado
    assert len(estado["threads"]) >= 2, estado
    esperado = [f"file '{os.path.abspath(f'{saida}.seg{i}.mp4')}'" for i in range(6)]
    assert linhas_concat["valor"] == esperado  # concat na ordem 0..5
    assert os.path.exists(saida)


def test_excecao_num_segmento_aborta_e_limpa(monkeypatch, tmp_path):
    imagens = [str(tmp_path / f"c{i}.png") for i in range(6)]

    def falso(cmd, check=False, capture_output=False, text=False):
        if "seg2.mp4" in cmd[-1]:
            raise RuntimeError("ffmpeg caiu no segmento 2")
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso)
    with pytest.raises(RuntimeError, match="segmento 2"):
        render.montar(imagens, "voz.mp3", "l.ass", str(tmp_path / "short.mp4"),
                      durs=[0.4] * 6)
    assert not list(tmp_path.glob("short.mp4*"))


@pytest.mark.parametrize("funcao", ["montar", "montar_tomadas"])
def test_bgm_apagada_depois_da_escolha_faz_o_render_falhar(
        monkeypatch, tmp_path, funcao):
    """Faixa que sumiu nao pode cair no ramo sem trilha: o render recusa."""
    monkeypatch.setattr(render, "_executar", _executar_falso)
    monkeypatch.setattr(render, "_rodar", lambda *a, **k: None)
    monkeypatch.setattr(render, "_rodar_segmentos", lambda *a, **k: None)
    faixa = tmp_path / "trilha.mp3"
    faixa.write_bytes(b"x")
    faixa.unlink()
    saida = str(tmp_path / "short.mp4")

    with pytest.raises(RuntimeError, match="trilha trilha.mp3: arquivo ausente no render"):
        if funcao == "montar":
            render.montar([str(tmp_path / "imagem-01.png")], "voz.mp3", "l.ass",
                          saida, durs=[1.0], bgm=str(faixa))
        else:
            render.montar_tomadas(
                str(tmp_path),
                [{"imagem": "imagem-01.png", "duracao_s": 1.0,
                  "movimento": "zoom_in", "cena": 1}],
                "voz.mp3", "l.ass", saida, bgm=str(faixa))


@pytest.mark.parametrize("funcao", ["montar", "montar_tomadas"])
def test_capa_ausente_faz_o_render_falhar_antes_do_ffmpeg(
        monkeypatch, tmp_path, funcao):
    """Capa inexistente falha no topo do render, antes de qualquer ffmpeg."""
    chamadas = []

    def proibido(*args, **kwargs):
        chamadas.append((args, kwargs))
        raise AssertionError("ffmpeg nao deveria ser chamado sem capa")

    monkeypatch.setattr(render, "_executar", proibido)
    monkeypatch.setattr(render, "_rodar", proibido)
    monkeypatch.setattr(render, "_rodar_segmentos", proibido)
    capa_ausente = tmp_path / "capa.jpg"
    saida = str(tmp_path / "short.mp4")

    with pytest.raises(RuntimeError, match="capa capa.jpg: arquivo ausente no render"):
        if funcao == "montar":
            render.montar([str(tmp_path / "imagem-01.png")], "voz.mp3", "l.ass",
                          saida, durs=[1.0], capa=str(capa_ausente))
        else:
            render.montar_tomadas(
                str(tmp_path),
                [{"imagem": "imagem-01.png", "duracao_s": 1.0,
                  "movimento": "zoom_in", "cena": 1}],
                "voz.mp3", "l.ass", saida, capa=str(capa_ausente))
    assert not chamadas


# --- ponta a ponta com ffmpeg de verdade ---

def test_montar_com_sfx_e_bt709_gera_mp4_valido(tmp_path):
    from PIL import Image

    imagens = []
    for i in range(5):
        p = tmp_path / f"c{i}.png"
        Image.new("RGB", (540, 960), (18, 16, 30)).save(p)
        imagens.append(str(p))
    audio = tmp_path / "voz.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=220:d=2.0", "-ar", "44100", str(audio)], check=True)
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    saida = tmp_path / "short.mp4"

    render.montar(imagens, str(audio), str(ass), str(saida),
                  durs=[0.4] * 5, usar_sfx=True)

    assert saida.exists() and saida.stat().st_size > 1000
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,color_space,color_primaries,color_transfer,"
                        "sample_rate", "-of", "json", str(saida)],
                       capture_output=True, text=True, check=True)
    streams = json.loads(r.stdout)["streams"]
    video = [s for s in streams if s["codec_type"] == "video"][0]
    som = [s for s in streams if s["codec_type"] == "audio"][0]
    assert (video.get("color_space"), video.get("color_primaries"),
            video.get("color_transfer")) == ("bt709", "bt709", "bt709")
    assert som["sample_rate"] == "48000"


@pytest.mark.parametrize("ancora", [0.001, 0.9999])
def test_planejar_tomadas_recusa_corte_arredondado_no_extremo(tmp_path, ancora):
    imagens = _imagens(tmp_path, 6)
    with pytest.raises(ValueError, match="abaixo de 1.8"):
        render.planejar_tomadas([10.0] * 6, imagens,
                               ancoras=[[0.0, ancora]] * 6)


def test_loudnorm_invalido_usa_passada_unica(monkeypatch):
    import json
    from types import SimpleNamespace
    from dramamuse import render
    base = {'input_i': '-14', 'input_tp': '-1', 'input_lra': '5',
            'input_thresh': '-24', 'target_offset': '0'}
    for campo, valor in [('input_i', '-inf'), ('input_tp', 'nan'),
                         ('input_lra', '-1'), ('input_thresh', '-100'),
                         ('target_offset', 'inf')]:
        dados = {**base, campo: valor}
        monkeypatch.setattr(render, '_executar', lambda *a, dados=dados, **k: SimpleNamespace(stderr=json.dumps(dados)))
        assert render._loudnorm_medido('mudo.mp4') == 'loudnorm=I=-14:TP=-1.5:LRA=11'


@pytest.mark.parametrize("segundos", [63.0, 104.467, 140.0, 175.0])
def test_tomadas_acompanham_voz_flexivel(tmp_path, segundos):
    from dramamuse.contrato import EN_FOLCLORE
    from dramamuse.verificar import _checar_tomadas

    imagens = _imagens(tmp_path, 7)
    from PIL import Image
    for i, imagem in enumerate(imagens):
        Image.new("RGB", (8, 8), (i * 17, i, 0)).save(imagem)
    limites = EN_FOLCLORE.limites_tomadas(segundos)
    tomadas = render.planejar_tomadas(
        [segundos / 7] * 7, imagens, tomadas_teto=limites[1])
    medidas = _checar_tomadas(EN_FOLCLORE, str(tmp_path), {"tomadas": tomadas})
    relevantes = {c.nome: c for c in medidas if c.nome in
                  {"tomadas", "tomada_media", "tomada_duracao", "imagem_movimento"}}
    assert all(c.ok for c in relevantes.values()), relevantes
    assert abs(sum(t["duracao_s"] for t in tomadas) - segundos) < 0.05


def test_limites_tomadas_comporta_pior_caso_4s_com_ancoras(tmp_path):
    """8 cenas de 8,125 s com ancora 0,5 exigem 4 tomadas por cena (32 no total)."""
    from dramamuse.contrato import EN_FOLCLORE

    duracoes = [8.125] * 8
    imagens = _imagens(tmp_path, len(duracoes))
    minimo, maximo = EN_FOLCLORE.limites_tomadas(sum(duracoes))
    tomadas = render.planejar_tomadas(
        duracoes, imagens, ancoras=[[0.0, 0.5]] * 8, tomadas_teto=maximo)
    assert minimo <= len(tomadas) <= maximo
    assert all(render.TOMADA_MIN_FRAMES / render.FPS
               <= t["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
               for t in tomadas)


@pytest.mark.parametrize("duracoes,teto", [
    ([7.8] * 6, 12),
    ([19.5] * 8, 44),
])
def test_gancho_respeita_folga_ate_tomadas_teto(tmp_path, duracoes, teto):
    """Sem folga restante ate `tomadas_teto`, o gancho nao estoura o teto."""
    imagens = _imagens(tmp_path, len(duracoes))
    tomadas = render.planejar_tomadas(duracoes, imagens, tomadas_teto=teto)
    assert len(tomadas) <= teto
    assert all(render.TOMADA_MIN_FRAMES / render.FPS
               <= t["duracao_s"] <= render.TOMADA_MAX_FRAMES / render.FPS
               for t in tomadas)


def test_com_gancho_limita_acrescimo_a_folga_parcial():
    """Com folga=1 onde 2 cortes somariam +2, `_com_gancho` fica no 1o corte."""
    # 240 quadros = 2 tomadas de 120; sem limite de folga, o gancho faria 4 (+2):
    # [60, 54, 63, 63]. Com folga=1, cai para 1 corte = 3 (+1): [60, 90, 90].
    partes = [(0, 120), (0, 120), (1, 100)]
    com_folga_livre = render._com_gancho(partes, render.TOMADA_MIN_FRAMES)
    assert [q for _, q in com_folga_livre[:4]] == [60, 54, 63, 63]
    com_folga_1 = render._com_gancho(partes, render.TOMADA_MIN_FRAMES, folga=1)
    assert len(com_folga_1) == len(partes) + 1
    assert [q for _, q in com_folga_1[:3]] == [60, 90, 90]
    com_folga_0 = render._com_gancho(partes, render.TOMADA_MIN_FRAMES, folga=0)
    assert com_folga_0 == partes


@pytest.mark.parametrize("quadro,piso,esperado", [
    # EN (piso=54): encaixe exato para 1 corte (60 + 54 = 114) e 2 cortes (114 + 54 = 168)
    (114, render.TOMADA_MIN_FRAMES, [60, 54]),
    (168, render.TOMADA_MIN_FRAMES, [60, 54, 54]),
    # Modelado (piso=30): encaixe exato para 1 corte (60 + 30 = 90) e 2 cortes (105 + 30 = 135)
    (90, render.MIN_TOMADA_MODELADO_FRAMES, [60, 30]),
    (135, render.MIN_TOMADA_MODELADO_FRAMES, [60, 45, 30]),
])
def test_fatias_do_gancho_aceita_encaixe_exato(quadro, piso, esperado):
    """`c == quadro - piso` deixa exatamente `piso` no resto e cabe no gancho."""
    assert render._fatias_do_gancho(quadro, piso, render.TOMADA_MAX_FRAMES) == esperado
