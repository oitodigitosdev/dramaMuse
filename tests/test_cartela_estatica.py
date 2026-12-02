"""Cartela do modelado: plano estatico e quadros iguais no ffmpeg de verdade."""
import os
import subprocess

import pytest
from PIL import Image, ImageChops, ImageDraw

from dramamuse import audiovisual, capa, minimax, musica, pipeline, recuperacao, render

LARGURA, ALTURA = 540, 960
QUADROS = 45
CAMERAS = ("neutra", "gancho", "tensao", "revelacao")


def _imagens(pasta, quantidade):
    caminhos = []
    for indice in range(1, quantidade + 1):
        caminho = pasta / f"imagem-{indice:02d}.png"
        Image.new("RGB", (72, 128), (20, 20, 24)).save(caminho)
        caminhos.append(str(caminho))
    return caminhos


def test_plano_modelado_marca_a_cartela_como_estatica(tmp_path):
    imagens = _imagens(tmp_path, 6)
    tomadas = render.planejar_tomadas(
        [10.0, 10.0], imagens,
        ancoras=[[0.0, 0.25, 0.55], [0.0, 0.25, 0.55]],
        imagens_por_cena=[3, 3], tomadas_teto=20,
        cartelas=[[False, True, False], [False, False, False]])
    cartelas = [t for t in tomadas if t["imagem"] == "imagem-02.png"]
    assert cartelas
    assert all(t["movimento"] == render.MOVIMENTO_ESTATICO for t in cartelas)
    outras = [t for t in tomadas if t["movimento"] != render.MOVIMENTO_ESTATICO]
    assert outras
    assert all(t["movimento"] in render.MOVIMENTOS + render.MOVIMENTOS_CONTINUACAO
               for t in outras)
    movs = [t["movimento"] for t in outras]
    assert len(set(movs)) >= 4
    assert all(a != b for a, b in zip(movs, movs[1:], strict=False))


def test_plano_le_a_cartela_do_roteiro_em_memoria(tmp_path):
    imagens = _imagens(tmp_path, 3)
    cenas = [{"imagens": [{"ancora": 0.0, "tipo": "ilustracao"},
                          {"ancora": 0.3, "tipo": "cartela"},
                          {"ancora": 0.6, "tipo": "ilustracao"}]}]
    tomadas = render.planejar_tomadas(
        [10.0], imagens, cenas=cenas, ancoras=[[0.0, 0.3, 0.6]],
        imagens_por_cena=[3], tomadas_teto=10)
    cartela = [t["movimento"] for t in tomadas if t["imagem"] == "imagem-02.png"]
    assert cartela == [render.MOVIMENTO_ESTATICO]


def test_cartela_longa_continua_estatica_em_cada_tomada(tmp_path):
    imagens = _imagens(tmp_path, 1)
    tomadas = render.planejar_tomadas(
        [9.0], imagens, ancoras=[[0.0]], imagens_por_cena=[1],
        tomadas_teto=9, cartelas=[[True]])
    # cartela na abertura nao recebe o corte do gancho: so a divisao pelo teto
    assert len(tomadas) == 3
    assert all(t["movimento"] == render.MOVIMENTO_ESTATICO for t in tomadas)
    assert abs(sum(t["duracao_s"] for t in tomadas) - 9.0) < 0.02


def test_cartela_na_abertura_segue_imagem_que_de_fato_abre_o_plano(tmp_path):
    """Quando a 1a ancora (< 1 s) funde na 2a imagem, a decisao do gancho olha a 2a."""
    imagens = _imagens(tmp_path, 2)
    # 9,0 s com ancora [0.0, 0.05]: 1a imagem (0,45 s < 1,0 s) e engolida pela 2a.
    # Caso 1: 1a ilustracao curta, 2a cartela -> cartela abre o video, sem gancho.
    com_cartela_efetiva = render.planejar_tomadas(
        [9.0], imagens, ancoras=[[0.0, 0.05]], imagens_por_cena=[2],
        tomadas_teto=9, cartelas=[[False, True]])
    assert all(t["imagem"] == "imagem-02.png" for t in com_cartela_efetiva)
    assert all(t["movimento"] == render.MOVIMENTO_ESTATICO for t in com_cartela_efetiva)
    assert [round(t["duracao_s"] * render.FPS) for t in com_cartela_efetiva] == [90, 90, 90]

    # Caso 2: 1a cartela curta, 2a ilustracao -> ilustracao abre o video, com gancho.
    com_ilustracao_efetiva = render.planejar_tomadas(
        [9.0], imagens, ancoras=[[0.0, 0.05]], imagens_por_cena=[2],
        tomadas_teto=9, cartelas=[[True, False]])
    assert all(t["imagem"] == "imagem-02.png" for t in com_ilustracao_efetiva)
    assert all(t["movimento"] != render.MOVIMENTO_ESTATICO for t in com_ilustracao_efetiva)
    frames = [round(t["duracao_s"] * render.FPS) for t in com_ilustracao_efetiva]
    assert frames[0] == render.GANCHO_PRIMEIRO_CORTE_FRAMES
    assert frames[0] + frames[1] == render.GANCHO_FIM_FRAMES


@pytest.fixture(scope="module")
def origem(tmp_path_factory):
    caminho = tmp_path_factory.mktemp("cartela") / "texto.png"
    imagem = Image.new("RGB", (768, 1344), (12, 12, 16))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle((92, 161, 676, 604), fill=(90, 80, 70))
    desenho.rectangle((92, 161, 676, 220), fill=(247, 242, 232))
    imagem.save(caminho)
    return caminho


def test_filtro_estatico_sai_no_tamanho_do_video(origem):
    filtro = render._filtro_tomada(render.MOVIMENTO_ESTATICO, 1)
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", filtro, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True).stdout
    assert len(bruto) == render.W * render.H


@pytest.mark.parametrize("camera", CAMERAS)
def test_quadros_da_cartela_sao_iguais_do_inicio_ao_fim(origem, camera):
    filtro = render._filtro_tomada(render.MOVIMENTO_ESTATICO, QUADROS, camera=camera)
    bruto = subprocess.run(
        ["ffmpeg", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", f"{filtro},scale={LARGURA}:{ALTURA}",
         "-frames:v", str(QUADROS), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True).stdout
    tamanho = LARGURA * ALTURA
    assert len(bruto) == tamanho * QUADROS
    primeiro = Image.frombytes("L", (LARGURA, ALTURA), bruto[:tamanho])
    for indice in range(1, QUADROS):
        quadro = Image.frombytes(
            "L", (LARGURA, ALTURA), bruto[indice * tamanho:(indice + 1) * tamanho])
        assert ImageChops.difference(primeiro, quadro).getbbox() is None, (
            f"camera={camera}: quadro {indice} mudou; cartela tem de ficar parada")


def _renderizar(origem, pasta, movimento, duracao=1.8):
    frames = round(duracao * render.FPS)
    saida = pasta / "short.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(origem),
         "-vf", render._filtro_tomada(movimento, frames),
         "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(saida)], check=True)
    return {"tomadas": [{"duracao_s": duracao,
                         "movimento": render.MOVIMENTO_ESTATICO}]}


@pytest.mark.slow
def test_cartela_renderizada_fica_parada_no_mp4(origem, tmp_path):
    manifesto = _renderizar(origem, tmp_path, render.MOVIMENTO_ESTATICO)
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "PASS", parada.motivo
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["parada_observada"] is True
    assert max(amostra["mudanca_pixel_media"]) <= audiovisual.MUDANCA_PIXEL_ESTATICO_MAX


@pytest.mark.slow
def test_cartela_com_movimento_forcado_reprova_no_mp4(origem, tmp_path):
    """Simula a regressao: o filtro aplica zoompan, mas o manifesto diz estatico."""
    manifesto = _renderizar(origem, tmp_path, "zoom_in")
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "FAIL", parada.motivo
    assert parada.ok is False
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["estatico"] is True
    assert amostra["parada_observada"] is False
    assert max(amostra["mudanca_pixel_media"]) > audiovisual.MUDANCA_PIXEL_ESTATICO_MAX


def _renderizar_com_capa(origem, pasta, planos):
    """Renderiza `planos` [(movimento, duracao)] e cobre o inicio com a capa.

    A capa e um still claro no lugar do `capa.jpg` real: o que importa e que os
    primeiros `capa.CAPA_INICIO_S` s do MP4 sejam outros pixels, como no
    overlay `capa=` da passada final do render.
    """
    segmentos = []
    for indice, (movimento, duracao) in enumerate(planos):
        frames = round(duracao * render.FPS)
        segmento = pasta / f"tomada-{indice}.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(origem),
             "-vf", render._filtro_tomada(movimento, frames),
             "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p",
             str(segmento)], check=True)
        segmentos.append(segmento)
    lista = pasta / "tomadas.txt"
    lista.write_text("".join(f"file '{s}'\n" for s in segmentos), encoding="utf-8")
    sem_capa = pasta / "sem-capa.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(lista), "-c", "copy", str(sem_capa)], check=True)
    capa_png = pasta / "capa.png"
    Image.new("RGB", (capa.LARGURA, capa.ALTURA), (247, 242, 232)).save(capa_png)
    capa.queimar_no_frame0(str(sem_capa), str(capa_png), str(pasta / "short.mp4"))
    return {"tomadas": [{"duracao_s": duracao, "movimento": movimento}
                        for movimento, duracao in planos]}


@pytest.mark.slow
def test_cartela_inicial_depois_da_capa_fica_parada_no_mp4(origem, tmp_path):
    """A capa queimada nos primeiros 0,5 s nao pode contaminar a 1a tomada.

    Antes da correcao as amostras de 0,5 s duma cartela de 1,4 s caem em
    0,28/0,70/1,12 s: a primeira ve a troca capa -> cartela e reprova uma
    cartela que esta parada.
    """
    manifesto = _renderizar_com_capa(
        origem, tmp_path, [(render.MOVIMENTO_ESTATICO, 1.4), ("zoom_in", 1.2)])
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "PASS", parada.motivo
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["parada_observada"] is True
    assert max(amostra["mudanca_pixel_media"]) <= audiovisual.MUDANCA_PIXEL_ESTATICO_MAX
    assert min(amostra["tempos_s"]) > capa.CAPA_INICIO_S
    assert max(amostra["tempos_s"]) < 1.4


@pytest.mark.slow
def test_cartela_inicial_com_zoom_depois_da_capa_reprova_no_mp4(origem, tmp_path):
    """Mesma cartela inicial, mas o trecho depois da capa recebe zoom: reprova."""
    manifesto = _renderizar_com_capa(
        origem, tmp_path, [("zoom_in", 1.4), ("pan_left", 1.2)])
    manifesto["tomadas"][0]["movimento"] = render.MOVIMENTO_ESTATICO
    checks, detalhes = audiovisual.medir(
        str(tmp_path), {}, manifesto, [],
        audiovisual.PoliticaAV(movimento_obrigatorio=True))
    parada = next(c for c in checks if c.nome == "cartela_parada_no_mp4")
    assert parada.estado == "FAIL", parada.motivo
    assert parada.ok is False
    amostra = detalhes["amostras_movimento"][0]
    assert amostra["estatico"] is True
    assert amostra["parada_observada"] is False
    assert max(amostra["mudanca_pixel_media"]) > audiovisual.MUDANCA_PIXEL_ESTATICO_MAX
    assert min(amostra["tempos_s"]) > capa.CAPA_INICIO_S


# --- retomada de roteiro antigo: cartela fora da regra vira ilustracao -------

CARD_ANTIGO = (
    "Follow for part 2 before this broadcast disappears. The remastered "
    "edition was uploaded tonight and the original recording was never "
    "recovered again, so save this unavailable clip immediately because the "
    "complete documentary footage exists nowhere else and the investigation "
    "stopped.")
DESCRICAO_CARD = "a masked horseman offering gold on a moonlit road"


def _roteiro_com_cartelas_antigas():
    """Forma gravada antes da regra: cartela de ~40 palavras e marca do viral."""
    return {
        "modo": "modelado",
        "referencia": {"id": "viral-001", "url": "https://example.invalid/v/1",
                       "autor": "viral-author", "views": 1200},
        "titulo": "The Old Card",
        "gancho_tela": {"texto": "DON'T OPEN THE TICKING DOOR",
                        "imagem_frame0": "a ticking wooden door"},
        "cenas": [
            {"fala": "In the Philippines, if you hear ticking, never open the door.",
             "estilo_voz": "hushed and close",
             "imagens": [
                 {"ancora": 0.0, "descricao": "a dark road at night",
                  "personagens": "", "enquadramento": "wide"},
                 {"ancora": 0.35, "tipo": "cartela", "texto": CARD_ANTIGO,
                  "descricao": DESCRICAO_CARD, "personagens": "",
                  "enquadramento": "close-up"},
             ]},
            {"fala": "The ticking stopped at midnight.",
             "estilo_voz": "hushed and close",
             "imagens": [
                 {"ancora": 0.0, "tipo": "cartela", "texto": "TURN BACK",
                  "descricao": "a title card", "personagens": "",
                  "enquadramento": "close-up"},
             ]},
        ],
    }


def test_cartela_antiga_longa_vira_ilustracao_sem_quebrar(tmp_path, monkeypatch):
    """Retomada de roteiro gravado antes da regra: a cartela de 40 palavras com
    a marca do viral nao pode levantar ValueError no `desenhar_cartela`; ela segue
    o caminho da ilustracao (Runware pela `descricao`) e o render nao a marca
    `estatico`. A cartela curta continua desenhada localmente."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    def tts_falso(falas, pasta, *a, **k):
        destino = os.path.join(pasta, "narracao.mp3")
        with open(destino, "wb") as arquivo:
            arquivo.write(b"RIFF")
        durs = [8.0] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": 8.0, "palavras": [], "ritmo": 10}
                     for _ in falas]
        return destino, [], sentencas, durs, {"provedor_tts": "edge",
                                              "sinteses_tts": 1}

    monkeypatch.setattr("dramamuse.tts.sintetizar_cenas", tts_falso)
    monkeypatch.setattr("dramamuse.subs.escrever_srt",
                        lambda frases, dest: _texto(dest, "1\n"))
    monkeypatch.setattr("dramamuse.subs.escrever_ass",
                        lambda frases, dest: _texto(dest, "Dialogue:\n"))
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)

    chamadas = []

    def gerar(prompt, destino, dry_run=False, **kwargs):
        chamadas.append((os.path.basename(destino), prompt))
        Image.new("RGB", (8, 8), (30, 30, 30)).save(destino, "PNG")
        return "runware"

    monkeypatch.setattr(minimax, "gerar_imagem", gerar)
    capturado = {}

    def planejar(duracoes, imagens, **kwargs):
        capturado.update(kwargs)
        capturado["imagens"] = [os.path.basename(p) for p in imagens]
        raise recuperacao.Permanente("sentinela render")

    monkeypatch.setattr(render, "planejar_tomadas", planejar)

    tema = "cartela antiga"
    destino = tmp_path / "out" / pipeline.slugify(tema)
    with pytest.raises(recuperacao.Permanente, match="sentinela render"):
        pipeline.rodar_tema(tema, str(tmp_path / "out"), dry_run=True,
                            roteiro_avulso=_roteiro_com_cartelas_antigas())

    # A longa nao foi desenhada: gerou pela Runware com a descricao do roteiro.
    prompts = dict(chamadas)
    assert set(prompts) == {"imagem-01.png", "imagem-02.png"}, chamadas
    assert DESCRICAO_CARD in prompts["imagem-02.png"]
    # A curta continua cartela local, sem passar pela Runware.
    with Image.open(destino / "imagem-02.png") as imagem:
        assert imagem.size == (8, 8)
    with Image.open(destino / "imagem-03.png") as imagem:
        assert imagem.size == (capa.CARTELA_LARGURA, capa.CARTELA_ALTURA)
    # Render: a rejeitada perdeu `tipo` em memoria e recebe movimento normal.
    assert capturado["cartelas"] == [[False, False], [True]]
    assert capturado["cenas"][0]["imagens"][1].get("tipo") is None
    assert "texto" not in capturado["cenas"][0]["imagens"][1]
    assert capturado["cenas"][1]["imagens"][0]["tipo"] == "cartela"
    # Recuperacao preservada: numeracao, origem por imagem e custo/teto.
    estado = recuperacao.carregar(str(destino))
    parciais = estado["imagens_parciais"]
    assert parciais["imagem-01.png"]["origem"] == "runware"
    assert parciais["imagem-02.png"]["origem"] == "runware"
    assert parciais["imagem-03.png"]["origem"] == "cartela"
    assert "custo_runware" in estado


def _texto(destino, conteudo):
    with open(destino, "w", encoding="utf-8") as arquivo:
        arquivo.write(conteudo)
    return destino
