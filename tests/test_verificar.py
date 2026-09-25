"""--verificar contra midia real gerada com ffmpeg (nada de ffprobe mockado)."""
import json
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from dramamuse import minimax, subs
from dramamuse.verificar import verificar

CENAS = 6
CREDITO = "Inner Sanctum — Kevin MacLeod (incompetech.com)"


def _episodio(pasta, dur=40.0, trilha=True, legenda=True):
    """Episodio sintetico: voz em rajadas com pausa de 0,9s no fim de cada cena,
    trilha como ruido baixo continuo, karaoke real via subs.escrever_ass."""
    os.makedirs(pasta, exist_ok=True)
    cena_s = dur / CENAS
    falas = [" ".join(["palavra"] * 18) + "." for _ in range(CENAS)]
    roteiro = {"titulo": "t", "cenas": [{"fala": f, "prompt_imagem": "p"} for f in falas],
               "metadados": {"titulo_post": "O porteiro abriu a caixa (voce abriria?)"}}
    with open(os.path.join(pasta, "roteiro.json"), "w", encoding="utf-8") as f:
        json.dump(roteiro, f)
    frases = []
    for i in range(CENAS):
        png = os.path.join(pasta, f"cena-{i + 1:02d}.png")
        Image.new("RGB", (720, 1280), (20, 30, 40)).save(png)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=f=220:d={cena_s:.3f}", os.path.join(pasta, f"fala-{i + 1:02d}.mp3")],
                       check=True)
        ini, fim = i * cena_s, (i + 1) * cena_s - (0.9 if i < CENAS - 1 else 0.05)
        passo = (fim - ini) / 18
        frases.append({"inicio": ini, "fim": fim, "palavras": [
            {"word": "palavra", "start_ms": int((ini + k * passo) * 1000),
             "end_ms": int((ini + (k + 1) * passo) * 1000)} for k in range(18)]})
    subs.escrever_srt(frases, os.path.join(pasta, "legendas.srt"))
    ass = subs.escrever_ass(frases, os.path.join(pasta, "legendas.ass"))

    voz = f"0.3*sin(2*PI*220*t)*lt(mod(t\\,{cena_s:.3f})\\,{cena_s - 0.9:.3f})"
    entradas = ["-f", "lavfi", "-i", f"color=c=0x0a0a14:s=1080x1920:r=30:d={dur}",
                "-f", "lavfi", "-i", f"aevalsrc={voz}:s=44100:d={dur}"]
    audio = "[1:a]"
    if trilha:
        entradas += ["-f", "lavfi", "-i", f"anoisesrc=a=0.02:d={dur}"]
        audio = "[1:a][2:a]amix=inputs=2:normalize=0,"
    video = f"[0:v]ass={os.path.abspath(ass)}[v]" if legenda else "[0:v]null[v]"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex",
                    f"{video};{audio}loudnorm=I=-14:TP=-1.5:LRA=11[a]",
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", str(dur),
                    os.path.join(pasta, "short.mp4")], check=True)
    with open(os.path.join(pasta, "post.md"), "w", encoding="utf-8") as f:
        f.write(f"# titulo\n\ndescricao\n\n🎵 {CREDITO}\n" if trilha else "# titulo\n")
    with open(os.path.join(pasta, "manifesto.json"), "w", encoding="utf-8") as f:
        json.dump({"imagens": ["minimax"] * CENAS, "humor": "noturno_neutro",
                   "trilha": "inner-sanctum.mp3" if trilha else None,
                   "credito": CREDITO if trilha else None}, f)
    return str(pasta)


@pytest.fixture(scope="module")
def episodio_bom(tmp_path_factory):
    return _episodio(tmp_path_factory.mktemp("bom") / "ep")


@pytest.fixture
def copia_boa(episodio_bom, tmp_path):
    return shutil.copytree(episodio_bom, tmp_path / "ep")


def test_episodio_bom_aprovado_com_prova(copia_boa):
    rel = verificar(copia_boa)
    assert rel["motivos"] == []
    assert rel["ok"] is True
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
    assert rel["motivos"] == [
        "legendas_queimadas: 0/6 quadros com legenda (esperado maioria com legenda)"]


def test_episodio_antigo_sem_manifesto_usa_pixels(copia_boa):
    os.remove(os.path.join(copia_boa, "manifesto.json"))
    minimax._placeholder("x", os.path.join(copia_boa, "cena-05.png"))
    rel = verificar(copia_boa)
    assert rel["motivos"] == ["imagens: cena-05 placeholder (esperado todas minimax)"]
