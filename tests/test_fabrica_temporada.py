"""Fabrica de roteiro: o roteiro como PASSO 1, aprovado por gates antes do render.

Tudo offline: nenhum teste aqui le o clone real do segundo cerebro, chama LLM,
imagem ou socket. A prova de verdade (14 episodios) roda no CLI com --dry-run.
"""
import json
import os
import socket
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

from dramamuse import (alerta_slack, capa, fabrica, juizes,
                       originalidade)
from dramamuse import temporada as temporada_mod

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHA_17 = {
    "n": 17, "id": "S01E17", "criatura": "iara", "estrutura": "found_diary",
    "local": "Rio Negro, near Novo Airão, Amazonas",
}
CENAS_VALIDAS = [
    "The footprints still face the vine, diary in hand. The song came while I "
    "parked. I broke the song's rule with the diary in my hand. The vine moved in the "
    "windless dark, and the radio stayed quiet all night.",
    "The song has another name here. I asked the boatman about the song and got "
    "nothing. Nobody would say the song's name twice in Rio Negro. The boatman wiped "
    "his hands and pointed at the water, then at my recorder.",
    "By the third night, a page that was dry when I found it was on the seat next "
    "to the diary. I wrote the song down, then crossed it out. The ink never touched "
    "the dry page, but the diary smelled of river mud.",
    "I counted the exits and forgot the song. There is a reason people leave Rio "
    "Negro alone. The road out was lit by one lamp, and it leaned toward the river.",
    "Whatever the song was, it learned my name. I could smell the song on the diary. "
    "It was not singing. It was practicing the way I said my own name.",
    "The song waited. I walked to the song and left the keys. The keys were cold. "
    "The cab light went out before I closed the door.",
    "I read it twice in the cab. Outside, the black river was flat and the recorder "
    "was already running. The wet page was written in my handwriting. The song waits "
    "in the diary in my hand.",
]


def roteiro_valido(**mudancas):
    """Roteiro minimo que passa em todos os juizes do episodio (E17)."""
    roteiro = {
        "id": "s01e17", "episodio": 17, "temporada": 1,
        "titulo": "The Song Under the Hull",
        "criatura": "iara", "estrutura": "found_diary",
        "local": "Rio Negro, near Novo Airão, Amazonas",
        "reviravolta": "The wet page was written in my handwriting.",
        "loop_fim_inicio": "the diary in my hand",
        "abre_do_anterior": "The footprints still face the vine.",
        "fio_que_avanca": "the song comes closer to the cab",
        "gancho_proximo": "The song waits in the diary in my hand.",
        "gancho_tela": {"texto": "IT WAS MY HANDWRITING"},
        "cenas": [{"fala": fala, "imagens": ["prompt a", "prompt b"]}
                  for fala in CENAS_VALIDAS],
        "metadados": {"titulo_post": "The Song Under the Hull | The Night Road Tapes S01E17"},
    }
    roteiro.update(mudancas)
    return roteiro


# --- juiz por episodio --------------------------------------------------------

def test_juiz_aprova_roteiro_minimo_valido():
    rel = juizes.julgar_episodio(roteiro_valido(), fabrica.SEMENTE_E16, FICHA_17)
    assert rel["ok"], rel["problemas"]
    nomes = {n["nome"] for n in rel["notas"]}
    assert {"gancho_3s", "reviravolta", "open_loop", "metricas_virais",
            "sensacao_humana", "narrativa"} <= nomes


def test_juiz_nao_reprova_por_frase_longa():
    cenas = list(CENAS_VALIDAS)
    cenas[0] = ("I stopped the truck beside the river and counted every window in "
                "the house tonight. " + " ".join(cenas[0].split(". ")[1:]))
    rel = juizes.julgar_episodio(roteiro_valido(cenas=[
        {"fala": f, "imagens": ["a", "b"]} for f in cenas]))
    assert not any("1a frase" in p and "palavras" in p for p in rel["problemas"])


def test_juiz_reprova_primeira_frase_com_cenario():
    cenas = list(CENAS_VALIDAS)
    cenas[0] = ("On the old road I heard the song again. "
                + " ".join(cenas[0].split(". ")[1:]))
    rel = juizes.julgar_episodio(roteiro_valido(cenas=[
        {"fala": f, "imagens": ["a", "b"]} for f in cenas]))
    assert not rel["ok"]
    assert any("cenario/moldura" in p for p in rel["problemas"])


def test_juiz_semantico_avalia_reviravolta():
    cenas = list(CENAS_VALIDAS)
    cenas[0] = ("The wet page was written in my handwriting. "
                + " ".join(cenas[0].split(". ")[1:]))
    rel = juizes.julgar_episodio(roteiro_valido(cenas=[
        {"fala": f, "imagens": ["a", "b"]} for f in cenas]))
    assert not any("entrega cedo" in p for p in rel["problemas"])


@pytest.mark.parametrize("adverbio", ["still", "never", "keeps", "stays"])
def test_loop_nao_exige_coincidencia_de_palavras(adverbio):
    rel = juizes.julgar_episodio(roteiro_valido(loop_fim_inicio=adverbio))
    assert not any("loop_fim_inicio" in p for p in rel["problemas"])


def test_loop_com_substantivo_compartilhado_passa():
    rel = juizes.julgar_episodio(roteiro_valido(loop_fim_inicio="the diary"))
    assert rel["ok"], rel["problemas"]


def test_loop_nao_exige_substantivo_nas_duas_pontas():
    rel = juizes.julgar_episodio(roteiro_valido(loop_fim_inicio="the lantern"))
    assert not any("nao fecha o replay" in p for p in rel["problemas"])


def test_loop_com_barra_aceita_cada_lado_na_sua_ponta():
    rel = juizes.julgar_episodio(roteiro_valido(
        loop_fim_inicio="the vine / the song waits"))
    assert not any("loop_fim_inicio" in p for p in rel["problemas"]), rel["problemas"]


def test_loop_com_barra_aceita_os_lados_na_ordem_inversa():
    """`fechamento / abertura` tambem fecha: o campo nao fixa a ordem.

    O job 18:00 de 2026-11-01 reprovou tres reescritas do s01e21 porque a
    abertura declarada caia na ultima frase e o fechamento na primeira.
    """
    rel = juizes.julgar_episodio(roteiro_valido(
        loop_fim_inicio="the song waits / the vine"))
    assert not any("loop_fim_inicio" in p for p in rel["problemas"]), rel["problemas"]


def test_loop_nao_exige_ponte_literal_na_primeira_frase():
    rel = juizes.julgar_episodio(roteiro_valido(
        loop_fim_inicio="the lantern / the song waits"))
    assert not any("nao fecha o replay" in p for p in rel["problemas"])


def test_juiz_recusa_cenas_mas_nao_contagem_de_palavras():
    curto = roteiro_valido()
    curto["cenas"] = curto["cenas"][:2]
    rel = juizes.julgar_episodio(curto)
    assert not rel["ok"]
    assert not any("palavras faladas" in p for p in rel["problemas"])
    assert any("cenas:" in p for p in rel["problemas"])


# --- ligacao entre episodios --------------------------------------------------

def test_ligacao_reprova_quando_o_seguinte_ignora_o_gancho():
    anterior = {"id": "s01e17",
                "gancho_proximo": "The song waits in the diary in my hand."}
    seguinte = {"id": "s01e18",
                "abre_do_anterior": "The fire came from the mangrove.",
                "cenas": [{"fala": "The fire came from the mangrove and burned."}]}
    rel = juizes.julgar_ligacao(anterior, seguinte)
    assert not rel["ok"]
    assert len(rel["problemas"]) == 2


def test_ligacao_passa_quando_retoma_os_tokens_do_gancho():
    anterior = {"id": "s01e17",
                "gancho_proximo": "The song waits in the diary in my hand."}
    seguinte = {"id": "s01e18",
                "abre_do_anterior": "The song waits in the diary.",
                "cenas": [{"fala": "The song waits in the diary tonight, under the hull."}]}
    assert juizes.julgar_ligacao(anterior, seguinte)["ok"]


def test_ligacao_do_lote_de_17_a_30_encadeia(tmp_path):
    rel = fabrica.escrever_lote(de=17, ate=30, dry_run=True,
                               semente_anterior=fabrica.SEMENTE_E16,
                               diretorio_alertas=str(tmp_path))
    assert rel["ok"], [(e["id"], e["problemas"]) for e in rel["episodios"]]
    assert rel["revisor"] == "local"
    assert len(rel["episodios"]) == 14
    assert rel["continuidade_e16"] == "semente_do_plano"


# --- congelados, secao dos gates e status intacto -----------------------------

def test_fabrica_recusa_escrever_os_episodios_no_ar(tmp_path):
    rel = fabrica.escrever_lote(de=11, ate=15, dry_run=True,
                               semente_anterior=fabrica.SEMENTE_E16,
                               diretorio_alertas=str(tmp_path))
    assert not rel["ok"]
    assert all(e["pulado"] and not e["ok"] for e in rel["episodios"])
    assert all(e["roteiro"] is None for e in rel["episodios"])
    assert rel["alertas"] == []


@pytest.mark.parametrize("episodio_id", ["s01e11", "s01e12", "s01e13", "s01e14",
                                         "s01e15", "s01e16"])
def test_motivo_recusa_congelados(episodio_id):
    assert "congelado" in fabrica._motivo_recusa(episodio_id)


def test_classe_no_ar_ou_agendado_nao_e_reescrita():
    assert "no_ar" in fabrica._motivo_recusa("s01e20", {"s01e20": "no_ar"})
    assert "agendado" in fabrica._motivo_recusa("s01e21", {"s01e21": "agendado"})
    assert fabrica._motivo_recusa("s01e20", {"s01e20": "proximo"}) is None


def test_anexar_secao_nao_altera_a_linha_status():
    base = "Status: proximo\n\n# S01E17\n\nesboco\n"
    roteiro = roteiro_valido()
    novo = fabrica.anexar_secao_gates(base, roteiro)
    assert novo.startswith(base.rstrip("\n"))
    assert novo.splitlines()[0] == base.splitlines()[0]
    assert novo.count("Status:") == base.count("Status:")
    lido = fabrica.roteiro_dos_gates(novo)
    assert lido is not None and len(lido["cenas"]) == 7
    # Decisao do Jarvis (04/11/2026): o roteiro aprovado pelos gates E o que o app
    # narra, entao `## Roteiro dos gates` tambem e fonte do `roteiro_aprovado`; a
    # linha de Status continua sendo a unica que muda a classe do episodio.
    aprovado = temporada_mod.roteiro_aprovado(novo)
    assert aprovado is not None and len(aprovado.falas) == 7


def test_secao_dos_gates_ausente_devolve_none():
    assert fabrica.roteiro_dos_gates("# S01E17\n\n## Roteiro EN aprovado\n") is None
    assert fabrica.roteiro_dos_gates("## Roteiro dos gates\n\nsem json\n") is None


# --- originalidade ------------------------------------------------------------

def test_oito_grama_repetido_reprova_citando_os_ids():
    frase = ("the trucker counted every window of the old house before the "
             "engine died again")
    um = roteiro_valido(id="s01e17")
    dois = roteiro_valido(id="s01e18")
    um["cenas"][3]["fala"] = frase
    dois["cenas"][3]["fala"] = frase
    rel = originalidade.checar_lote([um, dois])
    assert not rel["ok"]
    assert "s01e17" in rel["problemas"][0] and "s01e18" in rel["problemas"][0]
    assert "ngrama_repetido" in rel["problemas"][0]


def test_stopwords_sozinhas_nao_contam_como_assinatura():
    comum = "and the of it to the in the and"
    um = {"id": "s01e17", "cenas": [{"fala": "alpha bravo charlie delta echo " + comum}]}
    dois = {"id": "s01e18", "cenas": [{"fala": "india juliet kilo lima mike " + comum}]}
    assert originalidade.checar_lote([um, dois])["ok"]
    tres = {"id": "s01e19", "cenas": [{"fala": "alpha bravo charlie delta echo " + comum}]}
    quatro = {"id": "s01e20", "cenas": [{"fala": "alpha bravo charlie delta echo " + comum}]}
    assert not originalidade.checar_lote([tres, quatro])["ok"]


# --- juizes de lote: desfecho e esqueleto (anti molde) ------------------------

def _episodio_curto(numero, objeto, chave, falas, reviravolta):
    return {"id": f"s01e{numero:02d}", "episodio": numero,
            "criatura": "iara", "local": "Rio Negro, near Novo Airão",
            "objeto": objeto, "chave": chave,
            "reviravolta": reviravolta,
            "cenas": [{"fala": fala} for fala in falas]}


def test_esqueleto_repetido_reprova_o_molde_antigo():
    falas = [
        "The vine is still tied. The song waits in the dark for me.",
        "The rain is still falling. The song waits in the dark for me.",
        "The road is still empty. The song waits in the dark for me.",
    ]
    lote = [_episodio_curto(n, "scissors", "roof", falas,
                            "The hall light is out.") for n in (20, 21, 22)]
    rel = juizes.esqueleto_repetido(lote)
    assert not rel["ok"]
    assert "esqueleto_repetido" in rel["problemas"][0]
    assert "s01e20" in rel["problemas"][0] and "s01e22" in rel["problemas"][0]


def test_esqueleto_repetido_passa_quando_as_frases_sao_autoradas():
    lote = [
        _episodio_curto(20, "scissors", "roof",
                        ["The roof tiles click at three in the morning."],
                        "The hall light is out."),
        _episodio_curto(21, "notebook", "bite",
                        ["A pale neighbor has a cut on his left hand."],
                        "The chain is on the inside."),
        _episodio_curto(22, "oar", "ferry",
                        ["The ferryman will not cross after dark."],
                        "The passenger is already on the far bank."),
    ]
    assert juizes.esqueleto_repetido(lote)["ok"]


def test_desfecho_repetido_reprova_tres_reviravoltas_de_identidade():
    lote = [
        _episodio_curto(23, "glass", "hat", ["The river climbs one step."],
                        "The hat was mine from the first night."),
        _episodio_curto(24, "bottle", "cork", ["The cork breathes slowly."],
                        "The voice on the tape was my own."),
        _episodio_curto(25, "notebook", "hoof", ["The stones smoked all night."],
                        "The handwriting in the notebook was mine."),
    ]
    rel = juizes.desfecho_repetido(lote)
    assert not rel["ok"]
    assert "desfecho_repetido" in rel["problemas"][0]


def test_desfecho_repetido_deixa_o_e30_ter_a_voz_do_narrador():
    lote = [
        _episodio_curto(29, "vine", "footprints", ["The elder waits."],
                        "The rule I broke was looking for the end."),
        _episodio_curto(30, "recorder", "light", ["The radio is still open."],
                        "The last tape plays my own voice."),
    ]
    assert juizes.desfecho_repetido(lote)["ok"]


def test_desfecho_repetido_proibe_voz_fora_do_e30():
    lote = [_episodio_curto(27, "camera", "steps",
                            ["The recording plays my voice in the guide's language."],
                            "Someone was counting from inside the tent.")]
    rel = juizes.desfecho_repetido(lote)
    assert not rel["ok"]
    assert "fora do E30" in rel["problemas"][0]


def test_lote_autorado_passa_nos_dois_juizes_de_lote(tmp_path):
    rel = fabrica.escrever_lote(de=17, ate=30, dry_run=True,
                                semente_anterior=fabrica.SEMENTE_E16,
                                diretorio_alertas=str(tmp_path))
    assert rel["desfecho"]["ok"], rel["desfecho"]["problemas"]
    assert rel["esqueleto"]["ok"], rel["esqueleto"]["problemas"]
    assert all(e["tentativas"] == 1 for e in rel["episodios"])


# --- reescrita limitada + alerta ---------------------------------------------

def test_reescrita_estoura_em_tres_e_alerta_sem_socket(tmp_path, monkeypatch):
    chamadas = []

    def socket_proibido(*args, **kwargs):
        chamadas.append(args)
        raise AssertionError("dry-run nao pode abrir socket")

    monkeypatch.setattr(socket, "socket", socket_proibido)

    def gates_ruins(roteiro, ficha, anterior_roteiro, anterior_texto, aceitos):
        episodio = {"ok": False, "notas": [{"nome": "gancho_3s", "ok": False,
                                            "detalhe": "falha forcada"}],
                    "problemas": ["falha forcada no gate"]}
        ligacao = {"ok": True, "notas": [], "problemas": []}
        orig = {"ok": True, "notas": [], "problemas": []}
        return episodio, ligacao, orig, ["falha forcada no gate"]

    monkeypatch.setattr(fabrica, "_gates", gates_ruins)
    rel = fabrica.escrever_lote(de=17, ate=17, dry_run=True,
                               semente_anterior=fabrica.SEMENTE_E16,
                               diretorio_alertas=str(tmp_path))
    episodio = rel["episodios"][0]
    assert episodio["tentativas"] == 3
    assert episodio["ok"] is False
    assert rel["ok"] is False
    assert len(rel["alertas"]) == 1
    assert chamadas == []
    alerta = json.loads(open(rel["alertas"][0], encoding="utf-8").read())
    assert alerta["mencao"] == "@Jarvis"
    assert alerta["texto"].startswith("<@Jarvis>")
    assert alerta["enviado"] is False and alerta["dry_run"] is True
    assert "falha forcada" in alerta["texto"]


def test_alerta_slack_dry_run_prova_que_nao_usa_socket(tmp_path, monkeypatch):
    def socket_proibido(*args, **kwargs):
        raise AssertionError("nao pode abrir socket")

    monkeypatch.setattr(socket, "socket", socket_proibido)
    caminho = alerta_slack.registrar("s01e30", "gates reprovaram", dry_run=True,
                                     diretorio=str(tmp_path))
    assert os.path.basename(caminho) == "slack-s01e30.json"
    dado = json.loads(open(caminho, encoding="utf-8").read())
    assert dado["texto"].startswith("<@Jarvis>") and dado["enviado"] is False


def test_alerta_slack_enviar_nao_e_chamado_no_dry_run(tmp_path, monkeypatch):
    def enviar_proibido(*args, **kwargs):
        raise AssertionError("dry-run nao chama enviar()")

    monkeypatch.setattr(alerta_slack, "enviar", enviar_proibido)
    alerta_slack.registrar("s01e29", "x", dry_run=True, diretorio=str(tmp_path))


def test_alerta_slack_default_nao_envia_nem_fora_do_dry_run(tmp_path, monkeypatch):
    # a env existe (valor falso de teste), mas `permitir_envio` nao: nada sai.
    monkeypatch.setenv(alerta_slack.VARIAVEL_WEBHOOK, "http://127.0.0.1:9/webhook-falso")
    chamadas = []

    def enviar_proibido(*args, **kwargs):
        chamadas.append(args)
        raise AssertionError("registrar default nao pode chamar enviar()")

    monkeypatch.setattr(alerta_slack, "enviar", enviar_proibido)
    caminho = alerta_slack.registrar("s01e30", "gate reprovado", dry_run=False,
                                     diretorio=str(tmp_path))
    dado = json.loads(open(caminho, encoding="utf-8").read())
    assert chamadas == []
    assert dado["enviado"] is False
    assert dado["motivo_sem_envio"] == "permitir_envio=False"


def test_alerta_slack_so_envia_com_permitir_envio_explicito(tmp_path, monkeypatch):
    monkeypatch.setenv(alerta_slack.VARIAVEL_WEBHOOK, "http://127.0.0.1:9/webhook-falso")
    chamadas = []

    def enviar_falso(texto, url=None):
        chamadas.append((texto, url))
        return True

    monkeypatch.setattr(alerta_slack, "enviar", enviar_falso)
    caminho = alerta_slack.registrar("s01e30", "gate reprovado", dry_run=False,
                                     diretorio=str(tmp_path), permitir_envio=True)
    dado = json.loads(open(caminho, encoding="utf-8").read())
    assert len(chamadas) == 1 and dado["enviado"] is True


# --- QA de imagem -------------------------------------------------------------

def test_qa_imagem_reprova_png_chapado_e_registra_maos_nao_medidas(tmp_path):
    chapado = tmp_path / "chato.png"
    Image.new("RGB", (1080, 1920), (30, 30, 30)).save(chapado)
    rel = originalidade.qa_imagem(str(chapado), "THE FIRE KNOWS ME")
    assert not rel["ok"]
    por = {c["nome"]: c for c in rel["checagens"]}
    assert por["luminancia"]["ok"] is False
    assert por["maos_rostos"]["estado"] == "NOT_MEASURED"
    assert por["maos_rostos"]["obrigatoria"] is False
    assert por["maos_rostos"]["ok"] is True  # nao medido nao e PASS silencioso
    assert "sem modelo de visao" in por["maos_rostos"]["valor"]
    assert por["ocr"]["estado"] == "NOT_MEASURED"
    assert por["ocr"]["obrigatoria"] is False
    assert por["ocr"]["valor"] == "OCR removido por decisão do usuário"
    assert por["ocr"]["estado"] != "PASS"


def test_qa_imagem_aceita_imagem_com_textura(tmp_path):
    alvo = tmp_path / "textura.png"
    im = Image.effect_noise((540, 960), 48).resize((1080, 1920)).convert("RGB")
    im.save(alvo)
    rel = originalidade.qa_imagem(str(alvo), "THE FIRE KNOWS ME")
    por = {c["nome"]: c for c in rel["checagens"]}
    assert por["luminancia"]["ok"] is True
    assert por["modo"]["ok"] is True
    assert por["ocr"]["estado"] == "NOT_MEASURED"
    assert por["ocr"]["obrigatoria"] is False
    assert "gancho_tela informado" in por["ocr"]["esperado"]
    assert "tesseract" not in por["ocr"]["valor"].casefold()


# --- capa no frame 0 ----------------------------------------------------------

def _videoclip(caminho, segundos=1.0):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"color=c=0x101014:s=1080x1920:d={segundos}:r=30",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t",
                    str(segundos), "-shortest", "-c:v", "libx264", "-preset",
                    "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", caminho],
                   check=True, timeout=600)
    return caminho


def test_queimar_no_frame0_cobre_o_inicio_e_preserva_duracao_e_audio(tmp_path):
    video = _videoclip(str(tmp_path / "clip.mp4"))
    capa_png = tmp_path / "capa.png"
    im = Image.new("RGB", (1080, 1920), (25, 25, 35))
    ImageDraw.Draw(im).rectangle((460, 900, 740, 1120), fill=(230, 180, 40))
    im.save(capa_png)
    saida = str(tmp_path / "queimado.mp4")
    capa.queimar_no_frame0(video, str(capa_png), saida)
    frame = capa.extrair_frame0(saida, str(tmp_path / "frame0.png"))
    with Image.open(frame) as f0:
        pixel = f0.convert("RGB").getpixel((600, 1000))
    assert abs(pixel[0] - 230) < 40 and abs(pixel[1] - 180) < 40
    # No quadro 15 (0,5 s a 30 fps) a cena ja esta limpa, sem o retangulo da capa.
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", saida, "-vf",
                    r"select=eq(n\,15)", "-frames:v", "1", "-vsync", "0",
                    str(tmp_path / "frame15.png")], check=True)
    with Image.open(tmp_path / "frame15.png") as f15:
        tarde = f15.convert("RGB").getpixel((600, 1000))
    assert max(tarde) < 60
    duracao = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", saida], capture_output=True, text=True,
        check=True).stdout.strip())
    assert duracao == pytest.approx(1.0, abs=0.15)
    trilhas = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
         "-of", "default=nw=1:nk=1", saida], capture_output=True, text=True,
        check=True).stdout.split()
    assert "audio" in trilhas


# --- job das 18:00 ------------------------------------------------------------

def _temporada_teste(tmp_path):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e12.md").write_text("Status: no ar\n\n# S01E12\n", encoding="utf-8")
    (pasta / "s01e16.md").write_text("Status: proximo\n\n# S01E16\n", encoding="utf-8")
    base = "Status: proximo\n\n# S01E17\n\nesboco\n"
    (pasta / "s01e17.md").write_text(
        fabrica.anexar_secao_gates(base, roteiro_valido()), encoding="utf-8")
    return pasta


def test_buscar_e_planejar_grava_plano_e_nao_publica(tmp_path):
    pasta = _temporada_teste(tmp_path)
    destino = tmp_path / "destino"
    rel = fabrica.buscar_e_planejar(str(pasta), str(destino))
    assert rel["id"] == "s01e17" and rel["ok"]
    assert not os.path.exists(os.path.join(destino, "publicacao.json"))
    assert rel["publicou"] is False and rel["chamou_imagem"] is False
    roteiro = json.loads(open(rel["roteiro"], encoding="utf-8").read())
    assert roteiro["fonte"] == "roteiro_dos_gates"
    assert roteiro["aprovado_jarvis"] is False
    assert roteiro["aprovado_pelos_gates"] is True
    plano = json.loads(open(rel["plano_imagens"], encoding="utf-8").read())
    assert len(plano["cenas"]) == 7
    assert all(len(c["imagens"]) == 2 for c in plano["cenas"])
    with Image.open(rel["capa"]) as capa_gerada:
        assert capa_gerada.size == (1080, 1920)


def test_buscar_e_planejar_recusa_episodio_no_ar(tmp_path):
    pasta = _temporada_teste(tmp_path)
    with pytest.raises(fabrica.RecusaFabrica, match="no_ar|congelado"):
        fabrica.buscar_e_planejar(str(pasta), str(tmp_path / "d2"), episodio_id="s01e12")


def test_buscar_e_planejar_recusa_sem_secao_aprovada(tmp_path):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e17.md").write_text("Status: proximo\n\n# S01E17\n", encoding="utf-8")
    with pytest.raises(fabrica.RecusaFabrica):
        fabrica.buscar_e_planejar(str(pasta), str(tmp_path / "d3"))


def test_job_1800_nao_agenda_nao_publica_e_busca_o_roteiro():
    caminho = os.path.join(RAIZ, "scripts", "dramamuse-job-1800-en.sh")
    texto = open(caminho, encoding="utf-8").read()
    for proibido in ("crontab", "systemctl", "--publicar", "curl"):
        assert proibido not in texto, f"{proibido} apareceu no job das 18:00"
    assert "buscar_e_planejar" in texto
    assert "NAO e cron" in texto


# --- CLI ----------------------------------------------------------------------

def test_cli_escrever_temporada_sem_dry_run_recusa(tmp_path, monkeypatch):
    from dramamuse import cli

    monkeypatch.setattr(cli, "carregar_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--escrever-temporada",
                                      "--saida", str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert "rede nao esta liberada" in str(exc.value)
    assert not (tmp_path / "roteiros").exists()


def test_cli_amostra_frame0_grava_clip_e_frame(tmp_path, monkeypatch):
    from dramamuse import cli

    monkeypatch.setattr(cli, "carregar_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--amostra-frame0", str(tmp_path)])
    cli.main()
    assert (tmp_path / "amostra.mp4").exists()
    assert (tmp_path / "frame0.png").exists()
    assert (tmp_path / "capa.jpg").exists()
