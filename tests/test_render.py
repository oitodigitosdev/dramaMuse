"""Render: corte por `ancora` (OIT-74), banco SFX CC0 (OIT-78) e paralelismo (OIT-79).

Os testes de unidade nao chamam ffmpeg; os dois de ponta a ponta geram midia de
verdade (5 tomadas de 0,4 s) para provar que o grafo de filtro e o fade
compilam e que o MP4 final sai com BT.709.
"""
import json
import os
import re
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


def test_eventos_sfx_sem_cena_5_nao_tem_boom():
    eventos = render.calcular_eventos_sfx([10.0] * 4)
    assert eventos and all(e["tipo"] == "whoosh" for e in eventos)


def test_eventos_sfx_usa_os_cortes_das_tomadas():
    tomadas = [{"duracao_s": 2.5} for _ in range(10)]
    eventos = render.calcular_eventos_sfx([5.0] * 5, tomadas=tomadas)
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
    # a narracao/base fica em [0:a]; os SFX comecam em [1:a], sem colisao
    assert "[0:a]aformat=fltp:48000:stereo[base]" in grafo
    assert "[1:a]aresample=48000" in grafo and "[2:a]aresample=48000" in grafo
    assert "[0:a]aresample" not in grafo
    assert "amix=inputs=3" in grafo
    assert grafo.endswith("[aout]") and proximo == 3
    # indice base deslocado nao muda nada alem dos rotulos das entradas
    entradas2, grafo2, proximo2 = render.filtro_sfx_audio(eventos, 3)
    assert entradas2 == entradas and proximo2 == 6
    assert "[3:a]aformat" in grafo2 and "[4:a]aresample" in grafo2 and "[5:a]aresample" in grafo2


def test_filtro_sfx_audio_sem_eventos_nao_gera_grafo():
    assert render.filtro_sfx_audio([], 0) == ([], "", 0)


def test_filtro_sfx_audio_sem_banco_nao_quebra(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "SFX_WHOOSH", str(tmp_path / "sumiu.wav"))
    eventos = [{"tipo": "whoosh", "tempo_s": 3.0, "volume_db": -18.0},
               {"tipo": "impact_boom", "tempo_s": 40.0, "volume_db": -14.0}]
    entradas, grafo, proximo = render.filtro_sfx_audio(eventos, 0)
    assert entradas == ["-i", render.SFX_BOOM]
    assert "[1:a]aresample=48000" in grafo and "[0:a]aformat" in grafo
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
        assert len(shots) == 2, (cena, shots)
        assert abs(shots[0]["duracao_s"] - 4.0) <= 0.05, (cena, shots)
        assert abs(shots[1]["duracao_s"] - 4.0) <= 0.05, (cena, shots)
        assert abs(sum(s["duracao_s"] for s in shots) - 8.0) <= 0.02
    assert abs(sum(t["duracao_s"] for t in tomadas) - 56.0) <= 0.02
    assert all(render.TOMADA_MIN_FRAMES / render.FPS <= t["duracao_s"] <= 6.0
               for t in tomadas)


def test_planejar_tomadas_sem_ancoras_mantem_o_plano_de_sempre(tmp_path):
    imagens = _imagens(tmp_path, 7)  # sem roteiro.json ao lado
    tomadas = render.planejar_tomadas([8.0] * 7, imagens)
    assert len(tomadas) == 14
    assert abs(sum(t["duracao_s"] for t in tomadas) - 56.0) <= 0.02
    assert render.planejar_tomadas([8.0] * 7, imagens) == tomadas  # determinista


def test_planejar_tomadas_nao_usa_ancora_que_estoura_os_6s(tmp_path):
    # cena de 8 s com ancora em 0,95: o 2o plano teria 0,4 s; a divisao equilibrada
    # (4/4) volta a valer e o contrato de 1,8-6 s continua respeitado.
    imagens = _imagens(tmp_path, 7)
    _roteiro(tmp_path, [[0.0, 0.95]] * 7)
    tomadas = render.planejar_tomadas([8.0] * 7, imagens)
    por_cena = {}
    for t in tomadas:
        por_cena.setdefault(t["cena"], []).append(t)
    assert all(abs(sum(s["duracao_s"] for s in shots) - 8.0) <= 0.02
               for shots in por_cena.values())
    assert all(render.TOMADA_MIN_FRAMES / render.FPS <= s["duracao_s"] <= 6.0
               for shots in por_cena.values() for s in shots)


def test_planejar_tomadas_do_episodio_longo_respeita_o_contrato_v24(tmp_path):
    """Episodio de ~1:45: 24 tomadas de ~4,4 s, dentro da faixa do contrato (20-44).

    A faixa de 22 era o teto escrito para 75 s; com a media de 4,5 s do contrato,
    105 s pedem ~24 tomadas. Aqui o plano e medido: conta, media, faixa por tomada
    e a mesma imagem nunca repete o mesmo movimento.
    """
    from dramamuse.contrato import EN_FOLCLORE

    imagens = _imagens(tmp_path, 8)
    duracoes = [13.125] * 8  # 8 cenas, 105 s no total
    tomadas = render.planejar_tomadas(duracoes, imagens, tomadas_teto=EN_FOLCLORE.tomadas[1])
    total = sum(t["duracao_s"] for t in tomadas)

    assert EN_FOLCLORE.tomadas[0] <= len(tomadas) <= EN_FOLCLORE.tomadas[1], len(tomadas)
    assert abs(total - 105.0) <= 0.05, total
    assert abs(total / len(tomadas) - 4.45) <= 0.3, total / len(tomadas)
    assert all(render.TOMADA_MIN_FRAMES / render.FPS <= t["duracao_s"] <= 6.0
               for t in tomadas)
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


def test_montar_tomadas_aplica_fade_so_no_primeiro_plano_da_cena_5(monkeypatch, tmp_path):
    tomadas = []
    for cena in range(1, 6):
        for j in range(2):
            tomadas.append({"imagem": f"imagem-{2 * (cena - 1) + j + 1:02d}.png",
                            "duracao_s": 0.4, "movimento": "zoom_in", "cena": cena})
    vistos = {}  # as tomadas renderizam em paralelo: a ordem de termino nao e a ordem

    def falso_executar(cmd, check=False, capture_output=False, text=False):
        if "-frames:v" in cmd and "-vf" in cmd:
            indice = int(os.path.basename(cmd[-1]).split(".seg")[1].split(".")[0])
            vistos[indice] = (cmd[cmd.index("-frames:v") + 1],
                              cmd[cmd.index("-vf") + 1])
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso_executar)
    saida = str(tmp_path / "short.mp4")
    render.montar_tomadas(str(tmp_path), tomadas, "voz.mp3", "l.ass", saida)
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


# --- otimizacao: presets, capa no frame 0 e workers por ambiente ---

def _capturar_comandos(monkeypatch):
    comandos = []

    def falso_executar(cmd, check=False, capture_output=False, text=False):
        comandos.append(list(cmd))
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso_executar)
    return comandos


def _valor(cmd, chave):
    return cmd[cmd.index(chave) + 1]


def _conferir_indices_sfx_e_capa(final, capa_jpg, n_sfx):
    entradas = [final[i + 1] for i, arg in enumerate(final) if arg == "-i"]
    assert len(entradas) == 2 + n_sfx
    assert entradas[0].endswith(".av.mp4")
    assert entradas[1 + n_sfx] == capa_jpg
    idx_capa = 1 + n_sfx
    grafo = _valor(final, "-filter_complex")
    labels_audio = re.findall(r"\[(\d+):a\]", grafo)
    assert sorted(labels_audio, key=int) == [str(i) for i in range(n_sfx + 1)]
    for i in range(1, n_sfx + 1):
        assert f"[{i}:a]aresample=48000" in grafo
    assert "[0:a]aformat=fltp:48000:stereo[base]" in grafo
    labels_video = re.findall(r"\[(\d+):v\]", grafo)
    assert labels_video == ["0", str(idx_capa)]
    assert f"[{idx_capa}:v]scale=" in grafo
    assert "[0:v]ass=" in grafo
    assert f"amix=inputs={n_sfx + 1}:duration=first:normalize=0[aout]" in grafo


def test_montar_com_sfx_e_capa_nao_colide_indices(monkeypatch, tmp_path):
    comandos = _capturar_comandos(monkeypatch)
    imagens = [str(tmp_path / f"c{i}.png") for i in range(7)]
    capa_jpg = str(tmp_path / "capa.jpg")
    with open(capa_jpg, "wb"):
        pass
    saida = str(tmp_path / "short.mp4")
    render.montar(imagens, "voz.mp3", "l.ass", saida, durs=[10.0] * 7,
                  usar_sfx=True, capa_frame0=capa_jpg)
    n_sfx = len(render.calcular_eventos_sfx([10.0] * 7))
    assert n_sfx >= 2
    _conferir_indices_sfx_e_capa(comandos[-1], capa_jpg, n_sfx)


def test_montar_tomadas_com_sfx_e_capa_nao_colide_indices(monkeypatch, tmp_path):
    comandos = _capturar_comandos(monkeypatch)
    monkeypatch.setattr(render, "_loudnorm_medido", lambda caminho: "loudnorm=I=-14")
    capa_jpg = str(tmp_path / "capa.jpg")
    with open(capa_jpg, "wb"):
        pass
    tomadas = [{"imagem": f"imagem-{i:02d}.png", "duracao_s": 2.5,
                "movimento": "zoom_in", "cena": 1 + i // 2} for i in range(10)]
    saida = str(tmp_path / "short.mp4")
    render.montar_tomadas(str(tmp_path), tomadas, "voz.mp3", "l.ass", saida,
                          usar_sfx=True, capa_frame0=capa_jpg)
    eventos = render.calcular_eventos_sfx(
        render._duracoes_por_cena(tomadas), tomadas=tomadas)
    n_sfx = len(eventos)
    assert n_sfx >= 2
    _conferir_indices_sfx_e_capa(comandos[-1], capa_jpg, n_sfx)


def test_escapar_caminho_ass_para_filtro_ffmpeg():
    caminho = r"/pasta/a,b[1];c'd:e\f.ass"
    esperado = r"/pasta/a\,b\[1\]\;c\\\'d\\:e\\\\f.ass"
    assert render._escapar_caminho_filtro(caminho) == esperado
    assert render._escapar_caminho_filtro("/pasta/simples.ass") == "/pasta/simples.ass"
    filtro = render._filtro_final(2, caminho)
    assert "[0:v]ass=" + esperado + "[leg];" in filtro
    assert "[2:v]scale=" in filtro


@pytest.mark.parametrize("nome", ["a:b.ass", "d'agua.ass", "virgula,ebarra;a[1].ass"])
def test_ffmpeg_real_abre_ass_com_caminho_escapado(tmp_path, nome):
    ass = tmp_path / nome
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    saida = tmp_path / "saida.png"
    filtro = f"ass={render._escapar_caminho_filtro(str(ass))}"
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "color=c=black:s=64x64:d=0.2", "-vf", filtro,
         "-frames:v", "1", str(saida)],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    assert saida.exists() and saida.stat().st_size > 0


def test_montar_usa_presets_e_funde_capa_na_passada_final(monkeypatch, tmp_path):
    comandos = _capturar_comandos(monkeypatch)
    imagens = [str(tmp_path / f"c{i}.png") for i in range(3)]
    capa_jpg = str(tmp_path / "capa.jpg")
    with open(capa_jpg, "wb"):
        pass
    saida = str(tmp_path / "short.mp4")

    render.montar(imagens, "voz.mp3", "l.ass", saida, durs=[0.4] * 3,
                  capa_frame0=capa_jpg)

    segmentos = [c for c in comandos if ".seg" in c[-1]]
    assert len(segmentos) == 3
    for cmd in segmentos:
        assert _valor(cmd, "-c:v") == "libx264"
        assert _valor(cmd, "-preset") == "ultrafast"
        assert _valor(cmd, "-crf") == "18"
        assert _valor(cmd, "-pix_fmt") == "yuv420p"

    final = comandos[-1]
    assert final[-1] == saida
    assert _valor(final, "-c:v") == "libx264"
    assert _valor(final, "-preset") == "veryfast"
    assert _valor(final, "-crf") == "20"
    assert _valor(final, "-pix_fmt") == "yuv420p"
    for chave, valor in (("-colorspace", "bt709"), ("-color_primaries", "bt709"),
                         ("-color_trc", "bt709"), ("-ar", "48000"),
                         ("-movflags", "+faststart")):
        assert _valor(final, chave) == valor

    # a capa entra como segunda entrada e e aplicada POR CIMA do ass no frame 0
    assert capa_jpg in final
    grafo = _valor(final, "-filter_complex")
    assert "overlay=enable='eq(n,0)'" in grafo
    assert grafo.index("ass=") < grafo.index("overlay=")
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in grafo
    assert "pad=1080:1920:(ow-iw)/2:(oh-ih)/2" in grafo
    assert _valor(final, "-map") == "[v]"
    assert final[final.index("-map", final.index("-map") + 1) + 1] == "[a]"


def test_montar_tomadas_usa_presets_e_funde_capa_na_passada_final(monkeypatch, tmp_path):
    comandos = _capturar_comandos(monkeypatch)
    monkeypatch.setattr(render, "_loudnorm_medido", lambda caminho: "loudnorm=I=-14")
    capa_jpg = str(tmp_path / "capa.jpg")
    with open(capa_jpg, "wb"):
        pass
    saida = str(tmp_path / "short.mp4")
    tomadas = [{"imagem": f"imagem-{i:02d}.png", "duracao_s": 0.4,
                "movimento": "zoom_in", "cena": 1} for i in range(1, 3)]

    render.montar_tomadas(str(tmp_path), tomadas, "voz.mp3", "l.ass", saida,
                          capa_frame0=capa_jpg)

    segmentos = [c for c in comandos if ".seg" in c[-1]]
    assert len(segmentos) == 2
    for cmd in segmentos:
        assert _valor(cmd, "-preset") == "ultrafast"
        assert _valor(cmd, "-crf") == "18"
    final = comandos[-1]
    assert _valor(final, "-preset") == "veryfast"
    assert _valor(final, "-crf") == "20"
    assert _valor(final, "-c:v") == "libx264"
    assert _valor(final, "-pix_fmt") == "yuv420p"
    assert _valor(final, "-colorspace") == "bt709"
    assert capa_jpg in final
    grafo = _valor(final, "-filter_complex")
    assert "overlay=enable='eq(n,0)'" in grafo
    assert grafo.index("ass=") < grafo.index("overlay=")


def test_montar_sem_capa_mantem_comando_sem_overlay(monkeypatch, tmp_path):
    comandos = _capturar_comandos(monkeypatch)
    imagens = [str(tmp_path / "c0.png")]
    saida = str(tmp_path / "short.mp4")
    render.montar(imagens, "voz.mp3", "l.ass", saida, durs=[0.4])
    final = comandos[-1]
    assert "overlay" not in " ".join(final)
    assert _valor(final, "-vf").startswith("ass=")
    assert _valor(final, "-preset") == "veryfast"


def test_workers_de_render_vem_de_dramamuse_render_workers(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_RENDER_WORKERS", raising=False)
    assert render._workers_render() == render.MAX_WORKERS_RENDER
    monkeypatch.setenv("DRAMAMUSE_RENDER_WORKERS", "1")
    assert render._workers_render() == 1
    monkeypatch.setenv("DRAMAMUSE_RENDER_WORKERS", "6")
    assert render._workers_render() == 6
    for invalido in ("0", "-2", "abc", ""):
        monkeypatch.setenv("DRAMAMUSE_RENDER_WORKERS", invalido)
        assert render._workers_render() == render.MAX_WORKERS_RENDER


def test_render_paralelo_respeita_workers_do_ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_RENDER_WORKERS", "1")
    imagens = [str(tmp_path / f"c{i}.png") for i in range(4)]
    estado = {"agora": 0, "pico": 0}
    trava = threading.Lock()

    def falso_executar(cmd, check=False, capture_output=False, text=False):
        if ".seg" in cmd[-1]:
            with trava:
                estado["agora"] += 1
                estado["pico"] = max(estado["pico"], estado["agora"])
            time.sleep(0.04)
            with trava:
                estado["agora"] -= 1
        if cmd[-1] != "-" and not os.path.exists(cmd[-1]):
            with open(cmd[-1], "wb"):
                pass
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(render, "_executar", falso_executar)
    render.montar(imagens, "voz.mp3", "l.ass", str(tmp_path / "short.mp4"),
                  durs=[0.4] * 4)
    assert estado["pico"] == 1


def test_montar_funde_capa_real_no_frame0_e_limpa_do_frame1(tmp_path):
    from PIL import Image

    imagens = []
    for i in range(2):
        p = tmp_path / f"c{i}.png"
        Image.new("RGB", (540, 960), (18, 16, 30)).save(p)
        imagens.append(str(p))
    audio = tmp_path / "voz.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=220:d=0.8", "-ar", "44100", str(audio)], check=True)
    ass = tmp_path / "legendas.ass"
    ass.write_text(ASS_MINIMO, encoding="utf-8")
    capa_jpg = tmp_path / "capa.jpg"
    Image.new("RGB", (1080, 1920), (250, 10, 10)).save(capa_jpg, "JPEG", quality=95)
    saida = tmp_path / "short.mp4"

    render.montar(imagens, str(audio), str(ass), str(saida), durs=[0.2, 0.2],
                  capa_frame0=str(capa_jpg))

    assert saida.exists() and saida.stat().st_size > 1000
    frames = {}
    for n in (0, 1):
        png = tmp_path / f"f{n}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(saida),
                        "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", str(png)],
                       check=True)
        frames[n] = Image.open(png).convert("RGB")
    r0, _, b0 = frames[0].resize((1, 1)).getpixel((0, 0))
    r1, _, b1 = frames[1].resize((1, 1)).getpixel((0, 0))
    assert r0 > 180 and b0 < 80       # frame 0 e a capa
    assert r1 < 120 and b1 < 120      # frame 1 e a cena limpa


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
