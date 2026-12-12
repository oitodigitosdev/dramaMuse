"""--verificar contra midia real gerada com ffmpeg (nada de ffprobe mockado)."""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

from dramamuse import minimax, subs, temas
from dramamuse.contrato import EN_FOLCLORE
from dramamuse.verificar import (_checar_post_proprio,
                                 _checar_titulo_fora_do_frame0, verificar)

pytestmark = [pytest.mark.slow, pytest.mark.timeout(900)]  # render real

CENAS = 6
# Id do episodio EN sintetico.
ID_EN = "s01e02"
CREDITO = "Inner Sanctum — Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License\nhttps://incompetech.com/\nhttps://creativecommons.org/licenses/by/4.0/"


MOVIMENTOS = ["zoom_in", "pan_left", "zoom_out", "pan_up", "hold_drift"]


def _tomadas(n, imagens, dur):
    """Tomada i usa a imagem i % imagens e o movimento i % 5: imagem repetida volta
    com outro movimento e nenhum movimento se repete em seguida."""
    return [{"imagem": f"imagem-{i % imagens + 1:02d}.png", "duracao_s": round(dur / n, 2),
             "movimento": MOVIMENTOS[i % 5]} for i in range(n)]


def _episodio(pasta, dur=40.0, trilha=True, legenda=True, cenas=CENAS, palavras=18,
              tomadas=None, imagens=None):
    """Episodio sintetico: voz em rajadas com pausa de 0,9s no fim de cada cena,
    trilha como ruido baixo continuo, karaoke real via subs.escrever_ass.
    Com `tomadas`, e um episodio en_folclore: imagem-NN.png distintas e tomadas
    no manifesto."""
    CENAS = cenas
    os.makedirs(pasta, exist_ok=True)
    cena_s = dur / CENAS
    falas = [" ".join(["palavra"] * palavras) + "." for _ in range(CENAS)]
    if tomadas:  # en_folclore: abertura das 2 primeiras cenas dentro das regras (abertura.py)
        falas[0] = falas[1] = ("Palavra palavra palavra. "
                               + " ".join(["palavra"] * (palavras - 3)) + ".")
    roteiro = {"titulo": "t", "cenas": [{"fala": f, "prompt_imagem": "p"} for f in falas],
               "metadados": {"titulo_post": "O porteiro abriu a caixa (voce abriria?)"}}
    if tomadas:
        roteiro["id"] = ID_EN
        roteiro["jev"] = {"nota": 9.0, "corte": 8.0, "aprovado": True,
                          "vinculo": temas.vinculo_jev(roteiro, contrato=EN_FOLCLORE)}
    with open(os.path.join(pasta, "roteiro.json"), "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    frases = []
    for i in range(imagens or CENAS):
        png = os.path.join(pasta, f"{'imagem' if tomadas else 'cena'}-{i + 1:02d}.png")
        Image.new("RGB", (720, 1280), (20, 30, 40 + i)).save(png)
    for i in range(CENAS):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=f=220:d={cena_s:.3f}", os.path.join(pasta, f"fala-{i + 1:02d}.mp3")],
                       check=True)
        ini, fim = i * cena_s, (i + 1) * cena_s - (0.9 if i < CENAS - 1 else 0.05)
        passo = (fim - ini) / 18
        frases.append({"inicio": ini, "fim": fim, "palavras": [
            {"word": "palavra", "start_ms": int((ini + k * passo) * 1000),
             "end_ms": int((ini + (k + 1) * passo) * 1000)} for k in range(18)]})
    frases = subs.eventos_de_frases(frases)
    subs.escrever_srt(frases, os.path.join(pasta, "legendas.srt"))
    ass = subs.escrever_ass(frases, os.path.join(pasta, "legendas.ass"))

    voz = f"0.3*sin(2*PI*220*t)*lt(mod(t\\,{cena_s:.3f})\\,{cena_s - 0.9:.3f})"
    visual = (
        f"smptehdbars=size=180x320:rate=30:duration={dur},"
        "scroll=horizontal=0.02,"
        "drawbox=x=0:y=ih*0.60:w=iw:h=ih*0.40:color=0x0a0a14:t=fill,"
        "scale=1080:1920:flags=neighbor"
    ) if tomadas else f"color=c=0x0a0a14:s=1080x1920:r=30:d={dur}"
    entradas = ["-f", "lavfi", "-i", visual,
                "-f", "lavfi", "-i", f"aevalsrc={voz}:s=44100:d={dur}"]
    audio = "[1:a]"
    if trilha:
        entradas += ["-f", "lavfi", "-i", f"anoisesrc=a=0.02:d={dur}"]
        audio = "[1:a][2:a]amix=inputs=2:normalize=0,"
    video = f"[0:v]{subs.filtro_ass(ass)}[v]" if legenda else "[0:v]null[v]"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex",
                    f"{video};{audio}loudnorm=I=-14:TP=-1.5:LRA=11[a]",
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "35", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000",
                    "-movflags", "+faststart", "-t", str(dur),
                    os.path.join(pasta, "short.mp4")], check=True)
    from dramamuse.artifacts import record_render_rights
    record_render_rights(pasta, "fixture.mp3" if trilha else None)
    if trilha:
        with open(os.path.join(pasta, "credito.txt"), "w", encoding="utf-8") as f:
            f.write(CREDITO)
    with open(os.path.join(pasta, "post.md"), "w", encoding="utf-8") as f:
        f.write(f"# titulo\n\ndescricao\n\n🎵 {CREDITO}\n" if trilha else "# titulo\n")
    manifesto = {"perfil": "en_folclore" if tomadas else "pt_40s",
                 "imagens": ["minimax"] * (imagens or CENAS), "humor": "noturno_neutro",
                 "trilha": "inner-sanctum.mp3" if trilha else None,
                 "credito": CREDITO if trilha else None}
    if tomadas:
        manifesto["tomadas"] = _tomadas(tomadas, imagens, dur)
        manifesto["duracoes_cenas"] = [cena_s] * CENAS
    with open(os.path.join(pasta, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump(manifesto, f)
    return str(pasta)


def _episodio_t2(pasta, dur=40.0, perfil="en_folclore", legendas=True):
    """Episodio T2 sintetico: mp4 com ffmpeg, manifesto `remotion_t2`.

    Sem tomadas, imagens `imagem-NN.png` nem legendas ASS: esses artefatos sao
    do T1. Com `legendas=True`, grava `legendas.srt` e uma faixa amarela na
    zona da legenda, como o piloto queima a legenda.
    """
    from dramamuse.artifacts import record_render_rights

    pasta = os.path.abspath(str(pasta))
    os.makedirs(pasta, exist_ok=True)
    palavras = 18
    falas = [" ".join(["palavra"] * palavras) + "." for _ in range(CENAS)]
    falas[0] = falas[1] = ("Palavra palavra palavra. "
                           + " ".join(["palavra"] * (palavras - 3)) + ".")
    roteiro = {"titulo": "t", "cenas": [{"fala": f} for f in falas],
               "metadados": {"titulo_post": "O onibus da meia-noite"},
               "id": ID_EN}
    roteiro["jev"] = {"nota": 9.0, "corte": 8.0, "aprovado": True,
                      "vinculo": temas.vinculo_jev(roteiro, contrato=EN_FOLCLORE)}
    with open(os.path.join(pasta, "roteiro.json"), "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", f"color=c=0x2a2230:s=1080x1920:r=30:d={dur}",
         "-f", "lavfi", "-i", f"aevalsrc=0.3*sin(2*PI*220*t):s=44100:d={dur}",
         "-filter_complex",
         ("[0:v]noise=alls=12:allf=t,"
          "drawbox=x=420:y=245:w=240:h=50:color=0xffe08a@1:t=fill[v];"
          "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]" if legendas else
          "[0:v]noise=alls=12:allf=t[v];[1:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]"),
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
         "-crf", "35", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000",
         "-movflags", "+faststart", "-t", str(dur),
         os.path.join(pasta, "short.mp4")], check=True)
    record_render_rights(pasta, None)
    if legendas:
        with open(os.path.join(pasta, "legendas.srt"), "w", encoding="utf-8") as f:
            f.write("1\n00:00:00,500 --> 00:00:06,000\nPalavra palavra\n\n"
                    "2\n00:00:06,500 --> 00:00:12,000\nPalavra palavra\n\n"
                    f"3\n00:00:12,500 --> 00:00:{dur - 1:05.3f}\nPalavra palavra\n\n")
    with open(os.path.join(pasta, "post.md"), "w", encoding="utf-8") as f:
        f.write("# onibus\n\ndescricao\n")
    manifesto = {"perfil": perfil, "renderer": "remotion_t2",
                 "template": "animado", "trilha": None}
    with open(os.path.join(pasta, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump(manifesto, f)
    return pasta


@pytest.mark.parametrize(("centro", "cor", "visivel"), [
    (0.14, "#ffe08a", True),
    (0.86, "#ffe08a", True),
    (0.86, "#c6b16c", True),  # dourado próximo ao medido no MP4
    (0.86, "#ffff00", False),
    (0.14, "#cd913c", False),  # laranja do cenário da amostra Remotion
    (0.50, "#ffe08a", False),
    (0.86, "#202020", False),
])
def test_detector_legenda_t2_em_frames_sinteticos(centro, cor, visivel):
    from dramamuse.verificar import _checar_legenda_visivel_t2

    quadro = Image.new("RGB", (1080, 1920), "#202020")
    y = int(centro * quadro.height)
    ImageDraw.Draw(quadro).rectangle((450, y - 20, 630, y + 20), fill=cor)
    assert _checar_legenda_visivel_t2(quadro) is visivel


def test_episodio_t2_aprovado_sem_artefatos_do_t1(tmp_path):
    pasta = _episodio_t2(tmp_path / "ep")
    rel = verificar(pasta)
    assert rel["motivos"] == []
    assert rel["ok"] is True
    nomes = {c["nome"] for c in rel["checagens"]}
    # as checagens do T1 dependentes de tomadas/TSX/ASS ficam de fora
    for ausente in ("tomadas", "render_remotion", "assets_remotion",
                    "legendas_ass", "titulo_fora_do_frame0", "imagens"):
        assert ausente not in nomes
    # a midia geral continua medida
    for presente in ("duracao", "resolucao", "audio_hz", "loudness", "faststart"):
        assert presente in nomes


def test_episodio_t2_sem_legendas_srt_reprova(tmp_path):
    pasta = _episodio_t2(tmp_path / "ep", legendas=False)
    rel = verificar(pasta)
    assert rel["ok"] is False
    checagens = {c["nome"]: c for c in rel["checagens"]}
    assert checagens["legendas_srt"]["ok"] is False


def test_episodio_t2_com_duracao_fora_reprova(tmp_path):
    # O perfil EN e flexivel por desenho; o contrato estrito do pt_40s prova que
    # a checagem de duracao continua valendo no renderer T2.
    pasta = _episodio_t2(tmp_path / "ep", dur=33.0, perfil="pt_40s")
    rel = verificar(pasta)
    assert rel["ok"] is False
    falhas = [c["nome"] for c in rel["checagens"] if not c["ok"]]
    assert falhas == ["duracao"]


def test_episodio_t2_sem_legendas_ass_nao_reprova_gancho(tmp_path):
    # O T2 nao gera legendas.ass nem cartela de gancho: a checagem do T1 e pulada
    # com motivo claro, mesmo com `gancho_tela` no roteiro.
    pasta = _episodio_t2(tmp_path / "ep")
    caminho = os.path.join(pasta, "roteiro.json")
    with open(caminho, encoding="utf-8") as f:
        roteiro = json.load(f)
    roteiro["gancho_tela"] = {"texto": "O onibus da meia-noite"}
    roteiro["jev"]["vinculo"] = temas.vinculo_jev(roteiro, contrato=EN_FOLCLORE)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    assert not os.path.exists(os.path.join(pasta, "legendas.ass"))
    rel = verificar(pasta)
    check = next(c for c in rel["checagens"] if c["nome"] == "gancho_tela")
    assert check["ok"] is True and check["estado"] == "PASS"
    assert "T2" in check["valor"]
    assert rel["ok"] is True


def test_episodio_t2_sem_texto_de_gancho_nao_tem_checagem(tmp_path):
    # T2 sem `texto_gancho` no roteiro: nenhuma checagem `gancho_tela` entra,
    # igual ao T1 sem gancho (simetria com o ramo `elif texto_gancho`).
    pasta = _episodio_t2(tmp_path / "ep")
    rel = verificar(pasta)
    assert not any(c["nome"] == "gancho_tela" for c in rel["checagens"])
    assert rel["ok"] is True


def test_t1_sem_legendas_ass_continua_reprovando_gancho(tmp_path):
    from dramamuse.verificar import _checar_gancho

    check = _checar_gancho(str(tmp_path), "The wrong mouth drinks")
    assert check.ok is False and check.estado == "FAIL"
    assert "sem legendas.ass" in check.valor


@pytest.fixture(scope="module")
def episodio_bom(tmp_path_factory):
    return _episodio(tmp_path_factory.mktemp("bom") / "ep")


@pytest.fixture
def copia_boa(episodio_bom, tmp_path):
    return shutil.copytree(episodio_bom, tmp_path / "ep")


def test_episodio_bom_aprovado_com_prova(copia_boa, monkeypatch):
    real = subprocess.run

    def vigia(cmd, *args, **kwargs):
        argv = cmd if isinstance(cmd, (list, tuple)) else [cmd]
        if any("tesseract" in os.path.basename(str(parte)) for parte in argv):
            raise AssertionError(argv)
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", vigia)
    rel = verificar(copia_boa)
    assert rel["motivos"] == []
    assert rel["ok"] is True
    for nome in ("texto_no_mp4", "legibilidade_amostrada"):
        check = next(c for c in rel["checagens"] if c["nome"] == nome)
        assert check["estado"] == "NOT_MEASURED"
        assert check["obrigatoria"] is False
        assert check["valor"] == "OCR removido por decisão do usuário"
        assert check["estado"] != "PASS"
    with open(os.path.join(copia_boa, "verificacao.json"), encoding="utf-8") as f:
        assert json.load(f)["ok"] is True
    with Image.open(rel["prova"]) as prova:
        assert prova.size == (360 * CENAS, 70 + 640 + 230)


def test_duracao_fora_reprova_com_codigo_1(tmp_path):
    pasta = _episodio(tmp_path / "ep", dur=33.0)
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli", "--verificar", pasta],
                       capture_output=True, text=True)
    assert r.returncode == 1
    assert "FALHA duracao: 33.0s (esperado 38 a 42s)" in r.stdout
    with open(os.path.join(pasta, "verificacao.json"), encoding="utf-8") as f:
        rel = json.load(f)
    assert rel["ok"] is False
    assert [c["nome"] for c in rel["checagens"] if not c["ok"]] == ["duracao"]


def test_sem_trilha_reprova(tmp_path):
    rel = verificar(_episodio(tmp_path / "ep", trilha=False))
    assert rel["motivos"] == ["trilha: nenhuma; 5 pausas mudas (esperado trilha audivel nas pausas)"]


def test_imagem_placeholder_reprova(copia_boa):
    minimax._placeholder("x", os.path.join(copia_boa, "cena-03.png"))
    with open(os.path.join(copia_boa, "manifesto.json"), encoding="utf-8") as f:
        manifesto = json.load(f)
    manifesto["imagens"][2] = "placeholder"
    with open(os.path.join(copia_boa, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump(manifesto, f)
    rel = verificar(copia_boa)
    assert rel["motivos"] == ["imagens: cena-03 placeholder (esperado todas minimax)"]


def test_sem_legenda_queimada_reprova(tmp_path):
    rel = verificar(_episodio(tmp_path / "ep", legenda=False))
    checks = {c["nome"]: c for c in rel["checagens"]}
    assert checks["legendas_queimadas"]["estado"] == "FAIL"
    for nome in ("texto_no_mp4", "legibilidade_amostrada"):
        assert checks[nome]["estado"] == "NOT_MEASURED"
        assert checks[nome]["obrigatoria"] is False
        assert checks[nome]["valor"] == "OCR removido por decisão do usuário"


def test_episodio_sem_manifesto_recusa_e_revoga_recibo(copia_boa):
    verificar(copia_boa)
    os.remove(os.path.join(copia_boa, "manifesto.json"))
    with pytest.raises(FileNotFoundError, match="manifesto.json"):
        verificar(copia_boa)
    rel = json.loads(open(os.path.join(copia_boa, "verificacao.json")).read())
    assert rel["ok"] is False and rel["state"] == "in_progress"
    from dramamuse import artifacts
    with pytest.raises(RuntimeError, match="verification required"):
        artifacts.verified(copia_boa)


def _manifesto(pasta, **mudancas):
    caminho = os.path.join(pasta, "manifesto.json")
    with open(caminho, encoding="utf-8") as f:
        manifesto = json.load(f)
    manifesto.update(mudancas)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(manifesto, f)
    return manifesto


def test_episodio_pt_com_perfil_no_manifesto_ignora_o_perfil_ativo(copia_boa, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    rel = verificar(copia_boa)
    assert rel["ok"] is True and rel["perfil"] == "pt_40s"


def test_episodio_antigo_sem_perfil_usa_o_perfil_ativo(copia_boa, monkeypatch):
    manifesto = _manifesto(copia_boa)
    del manifesto["perfil"]
    with open(os.path.join(copia_boa, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump(manifesto, f)
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    rel = verificar(copia_boa)
    assert rel["perfil"] == "en_folclore"
    assert not any(c["nome"] == "duracao" and not c["ok"] for c in rel["checagens"])


@pytest.fixture(scope="module")
def episodio_en(tmp_path_factory):
    return _episodio(tmp_path_factory.mktemp("en") / "ep", dur=92.0, cenas=8, palavras=35,
                     tomadas=21, imagens=14)


@pytest.fixture
def copia_en(episodio_en, tmp_path):
    return shutil.copytree(episodio_en, tmp_path / "ep")


def test_episodio_en_de_92s_com_21_tomadas_e_14_imagens_aprovado(copia_en, monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    rel = verificar(copia_en)
    assert rel["motivos"] == []
    assert rel["perfil"] == "en_folclore"
    valores = {c["nome"]: c["valor"] for c in rel["checagens"]}
    assert (valores["tomadas"], valores["imagens_distintas"]) == ("21", "14")


def test_fala_com_chamada_do_criador_reprova_o_verificar(copia_en):
    caminho = os.path.join(copia_en, "roteiro.json")
    with open(caminho, encoding="utf-8") as f:
        roteiro = json.load(f)
    roteiro["cenas"][-1]["fala"] += (
        " Which country are you from? Comment your country name"
        " and I will make next video about your country.")
    roteiro["jev"] = {"nota": 9.0, "corte": 8.0, "aprovado": True,
                      "vinculo": temas.vinculo_jev(roteiro, contrato=EN_FOLCLORE)}
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(roteiro, f)

    rel = verificar(copia_en)
    check = next(c for c in rel["checagens"] if c["nome"] == "fala_sem_chamada")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert "cena 8" in check["valor"]
    assert "chamada do criador" in check["valor"]
    assert rel["ok"] is False


def test_tomada_marcada_estatica_que_se_move_reprova(copia_en):
    """A marca no manifesto nao isenta a cartela: os pixels do MP4 decidem."""
    tomadas = _manifesto(copia_en)["tomadas"]
    tomadas[0]["movimento"] = "estatico"
    _manifesto(copia_en, tomadas=tomadas)
    rel = verificar(copia_en)
    parada = next(c for c in rel["checagens"] if c["nome"] == "cartela_parada_no_mp4")
    assert parada["estado"] == "FAIL", parada
    assert parada["ok"] is False
    assert any("cartela_parada_no_mp4" in m for m in rel["motivos"]), rel["motivos"]
    amostra = rel["audiovisual"]["amostras_movimento"][0]
    assert amostra["estatico"] is True
    assert amostra["parada_observada"] is False


def test_episodio_en_sem_falas_usa_duracoes_do_manifesto(copia_en):
    for mp3 in glob.glob(os.path.join(copia_en, "fala-*.mp3")):
        os.remove(mp3)
    assert verificar(copia_en)["motivos"] == [
        "primeira_fala: nao medido; sem fala-01 nem narracao.mp3 (esperado ate 0.35s)"]
    _manifesto(copia_en, duracoes_cenas=[])
    assert verificar(copia_en)["motivos"] == [
        "arquivos: nao medido; 0 duracoes de cena, 8 cenas (esperado uma duracao de fala por cena)",
        "primeira_fala: nao medido; sem fala-01 nem narracao.mp3 (esperado ate 0.35s)"]


def test_episodio_en_de_58s_aprovado(tmp_path):
    rel = verificar(_episodio(tmp_path / "ep", dur=58.0, cenas=8, palavras=35,
                              tomadas=21, imagens=14))
    assert rel["motivos"] == []


def test_11_imagens_distintas_reprova_mesmo_com_14_arquivos(copia_en):
    for i in (12, 13, 14):  # mesmo conteudo das imagens 1-3: o hash conta 11
        shutil.copyfile(os.path.join(copia_en, f"imagem-{i - 11:02d}.png"),
                        os.path.join(copia_en, f"imagem-{i:02d}.png"))
    assert verificar(copia_en)["motivos"] == ["imagens_distintas: 11 (esperado 12 a 16)"]


def test_mesma_imagem_com_mesmo_movimento_reprova(copia_en):
    tomadas = _manifesto(copia_en)["tomadas"]
    tomadas[20]["movimento"] = tomadas[6]["movimento"]  # imagem-07 de novo, e ultima tomada
    _manifesto(copia_en, tomadas=tomadas)
    assert verificar(copia_en)["motivos"] == [
        "imagem_movimento: 1 tomadas repetem imagem e movimento "
        "(esperado mesma imagem so com outro movimento)"]


def test_46_tomadas_reprova(copia_en):
    _manifesto(copia_en, tomadas=_tomadas(46, 14, 92.0))
    # O teto vem de `contrato.limites_tomadas` (muda com o teto da tomada e o
    # gancho); o que importa é 46 ficar acima dele e reprovar só por isso.
    motivos = verificar(copia_en)["motivos"]
    assert len(motivos) == 1 and motivos[0].startswith("tomadas: 46 (esperado 12 a ")
    teto = int(motivos[0].rsplit(" ", 1)[1].rstrip(")"))
    assert teto < 46


def test_tomada_de_7s_reprova(copia_en):
    tomadas = _manifesto(copia_en)["tomadas"]
    tomadas[3]["duracao_s"], tomadas[4]["duracao_s"] = 7.0, 1.8  # media continua 4,4s
    _manifesto(copia_en, tomadas=tomadas)
    assert verificar(copia_en)["motivos"] == ["tomada_duracao: 1.8-7.0s (esperado 1.8 a 6s)"]


def test_media_alta_e_movimento_seguido_reprovam(copia_en):
    tomadas = _tomadas(20, 14, 92.0)
    tomadas[7]["movimento"] = tomadas[6]["movimento"]  # 2x seguidas, imagens distintas
    _manifesto(copia_en, tomadas=tomadas)
    assert verificar(copia_en)["motivos"] == [
        "tomada_media: 4.6s (esperado 0 a 4.5s)",
        "movimentos: 5 distintos, 1 repetidos em seguida (esperado >= 4 distintos, nunca 2x seguidas)"]


def test_imagem_da_tomada_ausente_reprova(copia_en):
    os.remove(os.path.join(copia_en, "imagem-05.png"))
    with pytest.raises(RuntimeError, match="manifest image missing or symlink refused: imagem-05.png"):
        verificar(copia_en)
    rel = json.loads(open(os.path.join(copia_en, "verificacao.json")).read())
    assert rel["ok"] is False and rel["state"] == "in_progress"


@pytest.mark.parametrize("movimento", ["", "  "])
def test_movimento_vazio_reprova(copia_en, movimento):
    tomadas = _manifesto(copia_en)["tomadas"]
    tomadas[0]["movimento"] = movimento
    _manifesto(copia_en, tomadas=tomadas)
    rel = verificar(copia_en)
    assert rel["ok"] is False
    assert any(c["nome"] == "movimentos" and c["ok"] is False for c in rel["checagens"])


@pytest.mark.parametrize("delta", [-0.5, 0.5])
def test_soma_das_tomadas_diverge_do_video_reprova(copia_en, delta):
    tomadas = _manifesto(copia_en)["tomadas"]
    tomadas[0]["duracao_s"] += delta
    _manifesto(copia_en, tomadas=tomadas)
    rel = verificar(copia_en)
    assert rel["ok"] is False
    assert any(c["nome"] == "tomadas_duracao_total" and c["ok"] is False
               for c in rel["checagens"])


def _remux(pasta, *args):
    mp4 = os.path.join(pasta, "short.mp4")
    tmp = mp4 + ".tmp.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp4, *args, tmp], check=True)
    os.replace(tmp, mp4)


def test_reprova_96k_ou_sem_faststart_e_aprova_48k(copia_boa):
    """96 kHz ou moov depois do mdat reprova; 48 kHz com faststart passa.
    O corte de silencio da trilha continua o mesmo."""
    assert verificar(copia_boa)["motivos"] == []

    _remux(copia_boa, "-c:v", "copy", "-c:a", "aac", "-ar", "96000", "-movflags", "+faststart")
    rel = verificar(copia_boa)
    assert rel["ok"] is False
    assert any(m.startswith("audio_hz:") and "96000" in m for m in rel["motivos"])
    assert not any(m.startswith("trilha:") for m in rel["motivos"])

    _remux(copia_boa, "-c:v", "copy", "-c:a", "aac", "-ar", "48000")
    rel = verificar(copia_boa)
    assert rel["ok"] is False
    assert any(m.startswith("faststart:") and "moov depois de mdat" in m for m in rel["motivos"])
    assert not any(m.startswith("audio_hz:") for m in rel["motivos"])
    assert not any(m.startswith("trilha:") for m in rel["motivos"])

    _remux(copia_boa, "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-movflags", "+faststart")
    assert verificar(copia_boa)["motivos"] == []


def test_args_do_render_saem_48k_faststart_e_o_loudnorm_sem_ar_sai_96k(tmp_path):
    from dramamuse.render import ARGS_MP4_FINAL
    from dramamuse.verificar import _moov_antes_de_mdat

    def gerar(destino, extra):
        subprocess.run(["ffmpeg", "-y", "-v", "error",
                        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=30:d=0.3",
                        "-f", "lavfi", "-i", "sine=f=440:d=0.3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest",
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                        *extra, str(destino)], check=True)

    def hz(caminho):
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                            "-show_entries", "stream=sample_rate,profile",
                            "-of", "json", str(caminho)],
                           capture_output=True, text=True, check=True)
        s = json.loads(r.stdout)["streams"][0]
        return int(s["sample_rate"]), s["profile"]

    bom = tmp_path / "bom.mp4"
    ruim = tmp_path / "ruim.mp4"
    gerar(bom, ARGS_MP4_FINAL)
    gerar(ruim, ["-c:a", "aac"])
    assert hz(bom) == (48000, "LC")
    assert _moov_antes_de_mdat(str(bom)) is True
    assert hz(ruim)[0] == 96000
    assert _moov_antes_de_mdat(str(ruim)) is False


def test_cli_reports_optional_unknown_and_required_alignment(copia_boa):
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli", "--verificar", copia_boa],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "NOT_MEASURED alinhamento_audio_legenda" in r.stdout
    assert "NOT_MEASURED relacao_imagem_fala" in r.stdout
    from dramamuse import artifacts
    artifacts.verified(copia_boa)
    _manifesto(copia_boa, politica_av={"alinhamento_obrigatorio": True})
    with pytest.raises(RuntimeError, match="verification required"):
        artifacts.verified(copia_boa)
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli", "--verificar", copia_boa],
                       capture_output=True, text=True)
    assert r.returncode == 1
    assert "NOT_MEASURED alinhamento_audio_legenda" in r.stdout
    rel = json.loads(open(os.path.join(copia_boa, "verificacao.json")).read())
    check = next(c for c in rel["checagens"] if c["nome"] == "alinhamento_audio_legenda")
    assert check["obrigatoria"] is True and check["ok"] is False


def test_cli_registra_ocr_removido_sem_reprovar(copia_boa):
    env = dict(os.environ, DRAMAMUSE_TESSERACT="/not-installed/tesseract")
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli", "--verificar", copia_boa],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "NOT_MEASURED texto_no_mp4: OCR removido por decisão do usuário" in r.stdout
    assert "NOT_MEASURED legibilidade_amostrada: OCR removido por decisão do usuário" in r.stdout


# --- titulo/capa so no frame 0 -----------------------------------------------

def test_ass_com_gancho_depois_do_frame0_reprova(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:01.00,0:00:02.00,Gancho,HOOK\n", encoding="utf-8")
    check = _checar_titulo_fora_do_frame0(str(tmp_path), "nao-usado.mp4", 30.0, 40.0, {})
    assert check.ok is False and check.estado == "FAIL"
    assert "comeca em 1.00s" in check.valor


def test_ass_com_gancho_que_dura_alem_do_frame0_reprova(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:00.00,0:00:02.00,Gancho,HOOK\n", encoding="utf-8")
    check = _checar_titulo_fora_do_frame0(str(tmp_path), "nao-usado.mp4", 30.0, 40.0, {})
    assert check.ok is False
    assert "dura ate 2.00s" in check.valor


def test_ass_com_gancho_no_frame0_passa(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:00.00,0:00:00.03,Gancho,HOOK\n", encoding="utf-8")
    check = _checar_titulo_fora_do_frame0(str(tmp_path), "nao-usado.mp4", 30.0, 40.0, {})
    assert check.ok is True
    assert "inspecao da fonte ASS" in check.esperado
    assert "OCR" not in check.valor


def _queimar_titulo(pasta, texto, inicio=1.0, fim=2.0):
    """Reencoda o short com `texto` no topo entre `inicio` e `fim` segundos."""
    mp4 = os.path.join(pasta, "short.mp4")
    tmp = mp4 + ".titulo.mp4"
    fonte = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    filtro = (f"drawtext=fontfile={fonte}:text='{texto}':fontsize=90:"
              f"fontcolor=white:borderw=5:bordercolor=black:"
              f"x=(w-text_w)/2:y=180:enable='between(t,{inicio},{fim})'")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp4, "-vf", filtro,
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
                    tmp], check=True)
    os.replace(tmp, mp4)


def test_titulo_queimado_no_mp4_nao_e_lido(copia_boa):
    texto = "NEVER TAKE THE TAPE"
    _queimar_titulo(copia_boa, texto)
    caminho = os.path.join(copia_boa, "roteiro.json")
    with open(caminho, encoding="utf-8") as f:
        roteiro = json.load(f)
    roteiro["gancho_tela"] = {"texto": texto}
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    rel = verificar(copia_boa)
    check = next(c for c in rel["checagens"] if c["nome"] == "titulo_fora_do_frame0")
    assert check["ok"] is True
    assert texto in check["valor"]
    assert "nao lido no MP4" in check["valor"]
    assert "ausente" not in check["valor"].casefold()
    assert "OCR" not in check["valor"]


def test_titulo_ass_com_estilo_generico_fora_do_frame0_reprova(tmp_path):
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 0,0:00:20.00,0:00:22.00,Default,,0,0,0,,NEVER TAKE THE TAPE\n",
        encoding="utf-8")
    check = _checar_titulo_fora_do_frame0(str(tmp_path), "falso.mp4", 30, 40,
                                         {"titulo": "NEVER TAKE THE TAPE"})
    assert check.ok is False
    assert check.estado == "FAIL"
    assert "20.00s" in check.valor
    assert "OCR" not in check.valor


def test_bord_solto_e_alpha_generico_reprovam_no_verificar(tmp_path):
    from dramamuse.verificar import _checar_ass, _checar_gancho

    # \bord5 solto na camada 0 nao e pop: reprova em _checar_ass, titulo e gancho.
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 0,0:00:01.00,0:00:03.00,TikTok,{\\bord5}The Whistling Man\n",
        encoding="utf-8")
    assert _checar_ass(str(tmp_path)).ok is False
    assert _checar_titulo_fora_do_frame0(
        str(tmp_path), "falso.mp4", 30, 40, {"titulo": "The Whistling Man"}).ok is False
    assert _checar_gancho(str(tmp_path), "The Whistling Man").ok is False

    # \alpha fora do formato ASS de 2 digitos hex reprova em _checar_ass.
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 1,0:00:01.00,0:00:01.10,TikTok,{\\alpha&H12345678&\\t(0,50,\\bord12)}Hi\n",
        encoding="utf-8")
    assert _checar_ass(str(tmp_path)).ok is False

    # Evento na camada 0 com \t(\bord) e \alpha nao conta como pop da camada 1.
    (tmp_path / "legendas.ass").write_text(
        "Dialogue: 0,0:00:01.00,0:00:03.00,TikTok,"
        "{\\alpha&H00&\\t(0,50,\\bord12)}The Whistling Man\n",
        encoding="utf-8")
    assert _checar_titulo_fora_do_frame0(
        str(tmp_path), "falso.mp4", 30, 40, {"titulo": "The Whistling Man"}).ok is False
    assert _checar_gancho(str(tmp_path), "The Whistling Man").ok is False


def test_pop_real_que_coincide_com_gancho_passa_em_titulo_e_gancho(tmp_path):
    from dramamuse import subs
    from dramamuse.verificar import _checar_ass, _checar_gancho

    frases = subs.agrupar_frases([
        {"word": "The", "start_ms": 1000, "end_ms": 1300},
        {"word": "Whistling", "start_ms": 1300, "end_ms": 1700},
        {"word": "Man", "start_ms": 1700, "end_ms": 2000},
    ])
    subs.escrever_ass(frases, str(tmp_path / "legendas.ass"))
    assert _checar_ass(str(tmp_path)).ok is True
    assert _checar_titulo_fora_do_frame0(
        str(tmp_path), "falso.mp4", 30, 40, {"titulo": "The Whistling Man"}).ok is True
    assert _checar_gancho(str(tmp_path), "The Whistling Man").ok is True


def test_pop_real_com_virgula_na_fala_e_titulo_passa_em_titulo_fora_do_frame0(tmp_path):
    from dramamuse import subs

    frases = subs.agrupar_frases([
        {"word": "No,", "start_ms": 1000, "end_ms": 1300},
        {"word": "Llorona", "start_ms": 1300, "end_ms": 2000},
    ])
    subs.escrever_ass(frases, str(tmp_path / "legendas.ass"))
    check = _checar_titulo_fora_do_frame0(
        str(tmp_path), "falso.mp4", 30.0, 40.0, {"titulo": "Llorona"})
    assert check.ok is True


# --- capa do post -----------------------------------------------------------

def _escrever_capa(pasta, **info):
    with open(os.path.join(pasta, "capa.jpg"), "wb") as f:
        f.write(b"capa jpeg")
    if info:
        with open(os.path.join(pasta, "capa.json"), "w", encoding="utf-8") as f:
            json.dump(info, f)


def _sha_do_short(pasta):
    with open(os.path.join(pasta, "short.mp4"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_capa_no_post_reprova_sem_capa_json(copia_boa):
    _escrever_capa(copia_boa)
    rel = verificar(copia_boa)
    check = next(c for c in rel["checagens"] if c["nome"] == "capa_no_post")
    assert check["ok"] is False and check["estado"] == "FAIL"
    assert "render.montar_tomadas" in check["valor"]
    assert "parametro capa" in check["valor"]
    assert rel["ok"] is False


def test_capa_no_post_passa_com_capa_json_offset_zero(copia_boa):
    _escrever_capa(copia_boa, offset_ms=0, short_sha256=_sha_do_short(copia_boa),
                   segundos=0)
    rel = verificar(copia_boa)
    check = next(c for c in rel["checagens"] if c["nome"] == "capa_no_post")
    assert check["ok"] is True and check["estado"] == "PASS"
    assert rel["ok"] is True


def test_capa_na_cartela_final_legada_nao_reprova(copia_boa):
    """Cartela final (S01, `capa --cartela`) grava offset no fim: legado, nao FAIL."""
    _escrever_capa(copia_boa, offset_ms=31200, short_sha256=_sha_do_short(copia_boa),
                   segundos=2.4)
    rel = verificar(copia_boa)
    check = next(c for c in rel["checagens"] if c["nome"] == "capa_no_post")
    assert check["estado"] == "NOT_MEASURED" and check["obrigatoria"] is False
    assert rel["ok"] is True


def test_sem_capa_jpg_registra_capa_no_post_nao_medida(copia_boa):
    rel = verificar(copia_boa)
    check = next(c for c in rel["checagens"] if c["nome"] == "capa_no_post")
    assert check["estado"] == "NOT_MEASURED" and check["obrigatoria"] is False
    assert rel["ok"] is True


def test_gancho_tela_em_string_nao_derruba_o_verificar(copia_boa):
    """`gancho_tela` em string é forma aceita (abertura/pipeline): verifica sem crash."""
    caminho = os.path.join(copia_boa, "roteiro.json")
    with open(caminho, encoding="utf-8") as f:
        roteiro = json.load(f)
    roteiro["gancho_tela"] = "NEVER TAKE THE TAPE"
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    rel = verificar(copia_boa)
    assert any(c["nome"] == "gancho_tela" for c in rel["checagens"])


# --- post proprio do episodio modelado --------------------------------------

DESCRICAO_VIRAL = ('El Charro Negro "New narrated version" '
                   '#folklore#horrorstory#scarystory#fyp#shortstory')


def _roteiro_modelado(titulo_post, descricao, hashtags):
    return {
        "modo": "modelado",
        "referencia": {"id": "7707951368941636877", "descricao": DESCRICAO_VIRAL},
        "metadados": {"titulo_post": titulo_post, "descricao": descricao,
                      "hashtags": hashtags},
    }


def test_post_proprio_reprova_modelado_com_titulo_copiado():
    check = _checar_post_proprio(_roteiro_modelado(
        'El Charro Negro "New narrated version" | Legends in Ink',
        "He offers gold to every traveler who passes.",
        ["#LegendsInInk", "#FolkloreHorror", "#ScaryStories"]))
    assert check.nome == "post_proprio"
    assert check.estado == "FAIL"
    assert "titulo_post repete a descricao do viral" in check.valor


def test_post_proprio_reprova_modelado_com_hashtag_do_viral():
    check = _checar_post_proprio(_roteiro_modelado(
        "The Rider Who Pays in Gold | Legends in Ink",
        "He offers gold to every traveler who passes.",
        ["#LegendsInInk", "#fyp"]))
    assert check.estado == "FAIL"
    assert "#fyp" in check.valor


def test_post_proprio_reprova_modelado_sem_a_marca_do_canal():
    check = _checar_post_proprio(_roteiro_modelado(
        "The Rider Who Pays in Gold",
        "He offers gold to every traveler who passes.",
        ["#LegendsInInk", "#FolkloreHorror", "#ScaryStories"]))
    assert check.estado == "FAIL"
    assert "sem a marca do canal" in check.valor


def test_post_proprio_aprova_o_post_corrigido():
    check = _checar_post_proprio(_roteiro_modelado(
        "The Rider Who Pays in Gold | Legends in Ink",
        "El Charro Negro rides the road at night. He offers gold to every traveler who passes.",
        ["#LegendsInInk", "#FolkloreHorror", "#ScaryStories", "#CharroNegro"]))
    assert check.nome == "post_proprio"
    assert check.ok is True and check.estado == "PASS"
