"""Canal EN: tomadas do plano de render e dry-run ponta a ponta do perfil en_folclore."""
import copy
import glob
import json
import os
import subprocess
import sys

import pytest

from dramamuse import capa, pipeline, render, tts, tts_gemini
from dramamuse.contrato import EN_FOLCLORE
from dramamuse.verificar import verificar


def _queimar_falso(video_in, capa_jpg, video_out):
    """Render falso dos testes: copia o mp4 sem chamar ffmpeg."""
    with open(video_out, "wb") as f:
        f.write(open(video_in, "rb").read())
    return video_out


def _checar_tomadas(tomadas):
    """Invariantes do contrato en_folclore (as mesmas checagens do --verificar)."""
    durs = [t["duracao_s"] for t in tomadas]
    minimo, maximo = EN_FOLCLORE.limites_tomadas(sum(durs))
    assert minimo <= len(tomadas) <= maximo, len(tomadas)
    assert min(durs) >= 1.8 and max(durs) <= 6.0, (min(durs), max(durs))
    assert sum(durs) / len(durs) <= 4.5
    movs = [t["movimento"] for t in tomadas]
    assert len(set(movs)) >= 4, movs
    assert all(a != b for a, b in zip(movs, movs[1:])), movs
    assert len({(t["imagem"], t["movimento"]) for t in tomadas}) == len(tomadas)
    return durs


@pytest.mark.parametrize("duracoes", [
    [61 / 6] * 6,
    [75 / 7] * 7,
    [95 / 8] * 8,
    [8.0, 14.0, 9.0, 12.0, 10.0, 10.0, 7.0],  # cenas irregulares, 70 s
])
def test_planejar_tomadas_respeita_o_contrato(duracoes, tmp_path):
    imagens = []
    for i in range(len(duracoes) * 2):
        p = tmp_path / f"imagem-{i + 1:02d}.png"
        p.write_bytes(b"png")  # o plano nao le o conteudo das imagens
        imagens.append(str(p))
    tomadas = render.planejar_tomadas(duracoes, imagens)
    durs = _checar_tomadas(tomadas)
    total_frames = round(sum(duracoes) * render.FPS)
    assert abs(sum(durs) - total_frames / render.FPS) < 0.02
    assert len({t["imagem"] for t in tomadas}) == 2 * len(duracoes)


def test_planejar_tomadas_recusa_cena_curta_demais(tmp_path):
    # cena de 1,5 s nao comporta nenhuma tomada de 1,8 s: falha clara, nada silencioso
    duracoes = [1.5] * 7
    imagens = []
    for i in range(len(duracoes) * 2):
        p = tmp_path / f"imagem-{i + 1:02d}.png"
        p.write_bytes(b"png")
        imagens.append(str(p))
    with pytest.raises(ValueError, match="nao divide"):
        render.planejar_tomadas(duracoes, imagens)


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_dry_run_en_ponta_a_ponta(tmp_path, monkeypatch, temporada_en):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    temas = tmp_path / "temas.txt"
    temas.write_text("the night bus on the river road\n", encoding="utf-8")
    out = tmp_path / "out"
    res = pipeline.rodar_lote(str(temas), str(out), dry_run=True)
    assert len(res) == 1
    pasta = res[0]["pasta"]

    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as f:
        roteiro = json.load(f)
    cenas = roteiro["cenas"]
    assert roteiro["avulso"] is True
    assert not os.path.exists(os.path.join(pasta, "temporada.json"))
    assert not os.path.exists(os.path.join(pasta, "continuidade.txt"))
    assert 6 <= len(cenas) <= 8
    assert all(len(c["imagens"]) == 2 for c in cenas)

    manifesto = pipeline.ler_manifesto(pasta)
    assert manifesto["perfil"] == "en_folclore"
    assert manifesto["pausas_cortadas_s"] == 0.0  # dry-run nao toca no audio
    assert len(manifesto["duracoes_cenas"]) == len(cenas)
    _checar_tomadas(manifesto["tomadas"])
    pngs = sorted(glob.glob(os.path.join(pasta, "imagem-*.png")))
    assert 12 <= len(pngs) <= 16
    assert not glob.glob(os.path.join(pasta, "cena-*.png"))

    rel = verificar(pasta)
    assert rel["perfil"] == "en_folclore"
    # Placeholders e audio mudo de dry-run nunca sao evidencia publicavel.
    # A trilha tambem pode reprovar se a faixa legada sorteada tiver trecho mudo.
    falhas = [c["nome"] for c in rel["checagens"] if not c["ok"]]
    assert {"imagens", "primeira_fala"} <= set(falhas), falhas
    # Texto e legibilidade ficam NOT_MEASURED e nao reprovam. Movimento pode falhar.
    # Essas falhas nao sao evidencia de episodio publicavel.
    texto = {c["nome"]: c for c in rel["checagens"]}
    for nome in ("texto_no_mp4", "legibilidade_amostrada"):
        assert texto[nome]["estado"] == "NOT_MEASURED"
        assert texto[nome]["obrigatoria"] is False
        assert texto[nome]["valor"] == "OCR removido por decisão do usuário"
    permitidas = {
        "imagens", "primeira_fala", "trilha",
        "movimento_no_mp4",
        "alinhamento_audio_legenda", "relacao_imagem_fala",
        "revisao_audiovisual_integral",
        # O roteiro modelo do dry-run (llm.py) nao segue as regras de abertura:
        # o --verificar mede e reprova, e isso e esperado fora de producao.
        "abertura",
        # Dry-run nao tem registro dos juizes cegos nem o gancho no frame 0:
        # as duas travas novas medem e reprovam, como esperado fora de producao.
        "recibo_jev", "modo_episodio", "titulo_fora_do_frame0",
    }
    assert set(falhas) <= permitidas, falhas
    assert manifesto["provedor_tts"] == "dry"
    primeira_fala = next(c for c in rel["checagens"] if c["nome"] == "primeira_fala")
    assert primeira_fala["ok"] is False
    assert primeira_fala["estado"] == "NOT_MEASURED"
    assert primeira_fala["obrigatoria"] is True
    assert primeira_fala["valor"] == "dry-run: audio mudo"
    assert rel["ok"] is False
    with open(os.path.join(pasta, "verificacao.json"), encoding="utf-8") as f:
        recibo = json.load(f)
    assert recibo["ok"] is False
    assert recibo["checagens"] == rel["checagens"]


def test_cli_en_real_chega_ao_llm_sem_o_guard_antigo(tmp_path, temporada_en):
    env = dict(os.environ, DRAMAMUSE_PERFIL='en_folclore', HOME=str(tmp_path))
    for k in ('META_API_KEY', 'MUSE', 'GEMINI_API_KEY', 'MINIMAX_API_KEY', 'RUNWARE_API_KEY'):
        env[k] = ''
    temas = tmp_path / "temas.txt"
    temas.write_text("the night bus on the river road\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "dramamuse.cli",
                        "--temas", str(temas), "--out", str(tmp_path / "out")],
                       capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 1
    assert "ausente" in r.stderr
    assert "ainda nao existe" not in r.stderr


# --- M5: narracao EN (Gemini com fallback edge) e fluxo de duracao ---

def _audio_falso(destino, dur=1.2):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"sine=f=220:d={dur}", destino], check=True)


def _edge_falso(chamadas):
    """Sintese edge sem rede: escreve um tom real e devolve sentencas karaoke."""
    def um_falso(texto, destino, voz, dry_run, ritmo=10, boundary=None, **kwargs):
        chamadas.append((voz, boundary))
        _audio_falso(destino, 1.0)
        return ([{"inicio": 0.0, "fim": 1.0,
                  "palavras": tts.distribuir_palavras(texto, 0, 1000)}], 1.0)
    return um_falso


def test_tts_en_gemini_grava_wav_por_cena_e_registra_provedor(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    chamadas = []

    def sintetizar(texto, destino, estilo=None):
        chamadas.append((texto, estilo))
        _audio_falso(destino)

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar)
    falas = ["one two three", "four five six"]
    estilos = ["hushed and close", "urgent and low"]

    audio, marcas, sentencas, durs, info = tts.sintetizar_cenas(
        falas, str(tmp_path), dry_run=False, estilos=estilos)

    assert info == {"provedor_tts": "gemini", "sinteses_tts": 1,
                    "pausas_cortadas_s": 0.0}
    assert chamadas == [(falas[0], estilos[0]), (falas[1], estilos[1])]
    assert glob.glob(str(tmp_path / "fala-*.wav"))
    assert not glob.glob(str(tmp_path / "fala-*.mp3"))
    assert os.path.exists(audio)
    assert durs == pytest.approx([1.2, 1.2], abs=0.05)
    assert [m["word"] for m in marcas] == "one two three four five six".split()
    assert marcas[0]["start_ms"] == 0
    assert abs(marcas[-1]["end_ms"] - sum(durs) * 1000) <= 40


def test_tts_en_erro_no_gemini_cai_edge_no_episodio_inteiro(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setattr(tts.time, "sleep", lambda s: None)  # retry sem espera no teste
    tentativas = []

    def sintetizar(texto, destino, estilo=None):
        tentativas.append(texto)
        if len(tentativas) > 1:  # a cena 2 falha na tentativa e no retry
            raise RuntimeError("boom-503")
        _audio_falso(destino)

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar)
    edge = []
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(edge))

    audio, marcas, sentencas, durs, info = tts.sintetizar_cenas(
        ["one two", "three four"], str(tmp_path), dry_run=False)

    assert info == {"provedor_tts": "edge", "sinteses_tts": 1,
                    "pausas_cortadas_s": 0.0}
    assert len(tentativas) == 3  # cena 1 ok; cena 2 falha + 1 retry
    assert edge == [(tts.VOZ_PADRAO_EN, "WordBoundary")] * 2
    assert not glob.glob(str(tmp_path / "fala-*.wav"))  # nada da voz Gemini fica
    assert len(glob.glob(str(tmp_path / "fala-*.mp3"))) == 2
    assert os.path.exists(audio)


def test_tts_en_sem_chave_usa_edge_direto(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    gemini = []
    monkeypatch.setattr(tts_gemini, "sintetizar", lambda *a, **k: gemini.append(a))
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso([]))

    _, _, _, _, info = tts.sintetizar_cenas(["one"], str(tmp_path), dry_run=False)

    assert info == {"provedor_tts": "edge", "sinteses_tts": 0,
                    "pausas_cortadas_s": 0.0}
    assert gemini == []


def _fala_curta(abertura, palavras, recheio="river"):
    """Fala de exatamente `palavras`, com `abertura` na 1a frase e `recheio` no corpo."""
    inicio = abertura.split()
    corpo = recheio.split()
    faltam = palavras - len(inicio)
    corpo = (corpo * (faltam // len(corpo) + 1))[:faltam]
    return " ".join([*inicio, *corpo])


def _roteiro_en_json(palavras_por_cena=40, titulo="The Night Bus",
                     aberturas=("I saw it again tonight.", "The radio played it again."),
                     gancho_tela="IT CAME BACK TONIGHT"):
    # 7 x 40 = 280 palavras: cabe em 270-290 e no portao de abertura.
    # A 1a fala retoma `abre_do_anterior` e a ultima frase fecha com
    # `gancho_proximo`, como o portao de coesao exige.
    cenas = []
    for i in range(7):
        if i == 0:
            fala = _fala_curta(aberturas[i], palavras_por_cena,
                               recheio="shadow by the corral gate returned")
        elif i < 2:
            fala = _fala_curta(aberturas[i], palavras_por_cena)
        elif i == 6:
            fala = _fala_curta(f"Scene {i}", palavras_por_cena,
                               recheio="the river keeps this scene alive")
        else:
            fala = f"Scene {i} " + " ".join(["river"] * (palavras_por_cena - 2))
        primeira = (f"boiuna rising in fog over the river road, take one, scene {i}"
                    if i == 0
                    else f"fog over the river road, take one, scene {i}")
        cenas.append({
            "fala": fala,
            "estilo_voz": "hushed and close",
            "imagens": [
                {"ancora": 0.25, "descricao": primeira,
                 "personagens": "one 40-year-old driver", "enquadramento": "wide shot"},
                {"ancora": 0.65, "descricao": f"dented dashboard at night, take two, scene {i}",
                 "personagens": "none", "enquadramento": "close-up"},
            ]})
    dados = {
        "titulo": titulo, "estrutura": "found_diary", "criatura": "boiuna",
        "local": "the river road", "gancho": "hook", "tipo_twist": "twist",
        "desfecho": "ending", "continuidade": "tape 7", "cenas": cenas,
        "abre_do_anterior": "The shadow by the corral gate returned.",
        "fio_que_avanca": "The driver advances one thread.",
        "gancho_proximo": "The river keeps this scene alive.",
        "humor_bgm": "noturno_neutro",
        "metadados": {"titulo_post": titulo, "descricao": "desc",
                      "hashtags": ["#horror"], "comentario_fixado": "Would you drive it?",
                      "formato_titulo": "question", "folklore_note": "note"}}
    # E1: fixture da geracao nova EN com plano causal valido derivado das
    # falas (mesmas ancoras literais), para o portao local aprovar.
    falas = [c["fala"] for c in cenas]
    primeira_frase = falas[0].split(".")[0].strip()
    tokens0 = falas[0].split()
    dados["plano_causal"] = {
        "fato_central": "the night bus route that comes back",
        "ameaca": "boiuna rising over the river road",
        "regra": "never stop where the fog counts the bus",
        "virada": "the route sheet shows the same mark again",
        "preco": "the driver keeps driving the same road",
        "ganchos": [
            {"tipo": "consequencia", "texto": primeira_frase,
             "prova_visivel": "boiuna in the frame zero image",
             "notas": {"especificidade": 5, "prova_visivel": 5,
                       "viabilidade": 5, "vinculo_fecho": 5}},
            {"tipo": "contradicao", "texto": "The empty road kept counting the bus",
             "prova_visivel": "the bus absent from the empty road",
             "notas": {"especificidade": 3, "prova_visivel": 3,
                       "viabilidade": 3, "vinculo_fecho": 3}},
            {"tipo": "escolha_urgente", "texto": "Stop the bus or drive through fog",
             "prova_visivel": "the headlights inside the fog",
             "notas": {"especificidade": 3, "prova_visivel": 3,
                       "viabilidade": 4, "vinculo_fecho": 3}},
        ],
        "escolha": {"tipo": "consequencia", "texto": primeira_frase,
                    "justificativa": "strongest visible proof at the open"},
        "continuacao": {
            "prova_frase": " ".join(tokens0[len(primeira_frase.split()):][:4]),
            "preco_frase": " ".join(falas[1].split()[:4]),
        },
        "cenas": [{
            "agente": "the driver",
            "objetivo": f"finish night route beat {i + 1}",
            "informacao_conhecida": f"the driver knows mark {i} on the sheet",
            "informacao_oculta": f"who writes mark {i + 1} stays hidden",
            "acao": f"the driver advances beat {i} beside the river gate",
            "mudanca": f"the route sheet gains mark {i + 1}",
            "consequencia": f"the fog thickens after mark {i + 1}",
            "ancora_fala": " ".join(fala.split()[:3]),
        } for i, fala in enumerate(falas)],
        "promessas": [
            {"texto": "why did it come back tonight?",
             "ancora_fala": primeira_frase, "cena_pagamento": 7,
             "ancora_pagamento": " ".join(falas[6].split()[:3])},
            {"texto": "what does the second mark mean?",
             "ancora_fala": " ".join(falas[1].split()[:3]),
             "cena_pagamento": 4,
             "ancora_pagamento": " ".join(falas[3].split()[:3])},
        ],
    }
    if gancho_tela is not None:
        dados["gancho_tela"] = gancho_tela
    return json.dumps(dados)


def _narracao_falsa(narrativas, duracoes):
    """Duracao total configurada por chamado, com sentencas karaoke de verdade."""
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        narrativas.append(estilos)
        dur = duracoes[len(narrativas) - 1] / len(falas)
        sentencas, marcas, durs, t = [], [], [], 0.0
        for fala in falas:
            from dramamuse.custo import reservar
            reservar("tts_gemini")
            ini, fim = int(t * 1000), int((t + dur) * 1000)
            palavras = tts.distribuir_palavras(fala, ini, fim)
            sentencas.append({"inicio": t, "fim": t + dur, "palavras": palavras})
            marcas.extend(palavras)
            durs.append(dur)
            t += dur
        return ("narracao.mp3", marcas, sentencas, durs,
                {"provedor_tts": "gemini", "sinteses_tts": 1})
    return sintetizar


def test_en_duracao_de_85s_preserva_roteiro_e_uma_sintese(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    import io
    import requests
    from PIL import Image
    from dramamuse import llm, musica
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")  # classificador offline na fixture
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    narrativas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _narracao_falsa(narrativas, [85.0, 105.0]))
    pedidos = []

    def llm_falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return (_roteiro_en_json(titulo="The Night Bus") if len(pedidos) == 1
                else _roteiro_en_json(palavras_por_cena=35, titulo="The Night Bus II"))
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    imagem = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 10, 20)).save(imagem, format="JPEG")
    def resposta(corpo=None, conteudo=b""):
        r = requests.Response()
        r.status_code = 200
        r._content = conteudo
        r.json = lambda: corpo
        return r
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(
        {"data": [{"imageURL": "https://fixture.invalid/img", "cost": 0.0007}]}))
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(conteudo=imagem.getvalue()))
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: trilha_com_credito)
    monkeypatch.setattr(render, "montar_tomadas",
                        lambda pasta, tomadas, audio, ass, saida, bgm=None, cena_virada=None,
                        capa=None:
                        (open(saida, "wb").close(), saida)[1])
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)

    resultado = pipeline.rodar_tema("the night bus", str(tmp_path / "out"))
    assert resultado["dur"] == pytest.approx(85.0)

    assert len(narrativas) == 1
    assert all(item.startswith("hushed and close") for item in narrativas[0])
    assert len(pedidos) == 1


def test_en_duracao_de_55s_libera_imagens_sem_reescrever(monkeypatch, tmp_path, temporada_en):
    from dramamuse import llm, minimax, recuperacao
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")  # classificador offline na fixture
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    narrativas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _narracao_falsa(narrativas, [55.0, 55.0]))
    pedidos = []

    def llm_falso(base, model, chave, mensagens, **k):
        pedidos.append(mensagens)
        return _roteiro_en_json()
    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    imagens = []
    def parar_na_imagem(*a, **k):
        imagens.append(a)
        raise recuperacao.Permanente("imagem liberada")
    monkeypatch.setattr(minimax, "gerar_imagem", parar_na_imagem)

    with pytest.raises(recuperacao.Permanente, match="imagem liberada"):
        pipeline.rodar_tema("the night bus", str(tmp_path / "out"))

    assert len(narrativas) == 1
    assert len(pedidos) == 1
    assert imagens


def test_en_duracao_flexivel_nao_gasta_segundo_julgamento(monkeypatch, tmp_path, temporada_en):
    """Roteiro aprovado segue com uma sintese e sem novo julgamento por tempo."""
    from dramamuse import llm, minimax, recuperacao
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fake")
    notas = [(9.0, "ok"), (6.5, "fraco")]

    def julgar(estado, dry_run=False, **kwargs):
        return notas.pop(0)

    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", julgar)
    narrativas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _narracao_falsa(narrativas, [55.0, 70.0]))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_en_json())
    imagens = []
    def parar_na_imagem(*a, **k):
        imagens.append(a)
        raise recuperacao.Permanente("imagem liberada")
    monkeypatch.setattr(minimax, "gerar_imagem", parar_na_imagem)

    with pytest.raises(recuperacao.Permanente, match="imagem liberada"):
        pipeline.rodar_tema("the night bus", str(tmp_path / "out"))

    assert len(narrativas) == 1
    assert notas == [(6.5, "fraco")]
    assert imagens


import pytest

@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request):
    for nome in ("META_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")



ABERTURA_RUIM = "I dig graves on the old cemetery road outside Ouro Preto."
ABERTURA_BOA = "The shovel was already waiting at the graves."


def _gastos_abertura(monkeypatch, respostas, duracao=63.0, trilha=None):
    from PIL import Image
    from dramamuse import llm, minimax, musica
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
    eventos = {"ordem": [], "llm": [], "jev": [], "tts": [], "img": [], "render": []}

    def llm_falso(base, model, chave, mensagens, **k):
        eventos["ordem"].append("llm")
        eventos["llm"].append(mensagens)
        return respostas.pop(0)

    def julgar(dados, dry_run=False, **kwargs):
        eventos["ordem"].append("jev")
        eventos["jev"].append([c["fala"] for c in dados["cenas"]])
        return (9.0, "ok")

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        eventos["ordem"].append("tts")
        eventos["tts"].append(list(falas))
        dur = duracao / len(falas)
        sentencas, marcas, durs, t = [], [], [], 0.0
        for fala in falas:
            p = tts.distribuir_palavras(fala, int(t * 1000), int((t + dur) * 1000))
            sentencas.append({"inicio": t, "fim": t + dur, "palavras": p})
            marcas.extend(p)
            durs.append(dur)
            t += dur
        return ("narracao.mp3", marcas, sentencas, durs,
                {"provedor_tts": "gemini", "sinteses_tts": 1})

    def imagem(prompt, destino, dry_run=False, **kwargs):
        eventos["ordem"].append("img")
        eventos["img"].append(prompt)
        Image.new("RGB", (32, 32), (10, 10, 20)).save(destino)
        return "minimax"

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", julgar)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem", imagem)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: trilha)
    planejar = render.planejar_tomadas

    def planejar_observando(*args, **kwargs):
        eventos["render"].append(("planejar", kwargs.get("cena_virada")))
        return planejar(*args, **kwargs)

    def montar_observando(pasta, tomadas, audio, ass, saida, bgm=None, cena_virada=None, capa=None):
        eventos["render"].append(("montar", cena_virada))
        with open(saida, "wb"):
            pass
        return saida

    monkeypatch.setattr(render, "planejar_tomadas", planejar_observando)
    monkeypatch.setattr(render, "montar_tomadas", montar_observando)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    return eventos


def test_render_recebe_a_cena_da_virada_do_roteiro(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    dados = json.loads(_roteiro_en_json(titulo="The Night Bus"))
    dados["cena_virada"] = 3
    eventos = _gastos_abertura(monkeypatch, [json.dumps(dados)],
                               trilha=trilha_com_credito)

    pipeline.rodar_tema("the night bus", str(tmp_path / "out"))

    assert eventos["render"] == [("planejar", 3), ("montar", 3)]


def test_abertura_reescreve_antes_do_jev_e_do_tts(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    v1 = json.loads(_roteiro_en_json(
        titulo="The Graves", gancho_tela=None,
        aberturas=("Never take a tape from a dying woman.", ABERTURA_RUIM)))
    v2 = json.loads(_roteiro_en_json(
        titulo="The Graves", gancho_tela="THE GRAVES WERE ALREADY OPEN",
        aberturas=("A dead woman's tape started in my cab.", ABERTURA_BOA)))
    eventos = _gastos_abertura(monkeypatch, [json.dumps(v1), json.dumps(v2)],
                               trilha=trilha_com_credito)

    res = pipeline.rodar_tema("the graves", str(tmp_path / "out"))

    assert len(eventos["llm"]) == 2
    pedido = eventos["llm"][1][-1]["content"]
    assert "gancho_tela ausente" in pedido
    assert "gancho_tela ausente" in pedido
    assert "HOOK RULES (first 5 seconds):" in pedido
    assert "self-contained compelling rule" in pedido
    assert "complete JSON only" in pedido
    assert eventos["ordem"][:4] == ["llm", "llm", "jev", "tts"]
    assert len(eventos["jev"]) == 1
    assert eventos["tts"] == [[c["fala"] for c in v2["cenas"]]]
    roteiro = json.load(open(os.path.join(res["pasta"], "roteiro.json"), encoding="utf-8"))
    assert [c["fala"] for c in roteiro["cenas"]] == [c["fala"] for c in v2["cenas"]]
    assert roteiro["gancho_tela"]["texto"] == "THE GRAVES WERE ALREADY OPEN"


def test_imagem_do_frame0_sem_ameaca_reescreve_antes_do_jev(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    bom = json.loads(_roteiro_en_json(
        titulo="The Graves", gancho_tela="THE GRAVES WERE ALREADY OPEN",
        aberturas=("The first grave was open before I dug.", ABERTURA_BOA)))
    ruim = copy.deepcopy(bom)
    ruim["gancho_tela"] = {"texto": "THE GRAVES WERE ALREADY OPEN",
                           "imagem_frame0": "fog over the river road"}
    ruim["cenas"][0]["imagens"][0]["descricao"] = "fog over the river road"
    eventos = _gastos_abertura(monkeypatch, [json.dumps(ruim), json.dumps(bom)],
                               trilha=trilha_com_credito)

    res = pipeline.rodar_tema("the graves", str(tmp_path / "out"))

    assert len(eventos["llm"]) == 2
    pedido = eventos["llm"][1][-1]["content"]
    assert "frame 0 nao mostra a criatura/ameaca" in pedido
    assert "1a imagem da cena 1 nao mostra a criatura/ameaca" in pedido
    assert "HOOK RULES (first 5 seconds):" in pedido
    assert eventos["ordem"][:4] == ["llm", "llm", "jev", "tts"]
    roteiro = json.load(open(os.path.join(res["pasta"], "roteiro.json"), encoding="utf-8"))
    assert [c["fala"] for c in roteiro["cenas"]] == [c["fala"] for c in bom["cenas"]]


def test_abertura_reprovada_3x_para_antes_de_tts_e_imagem(
        monkeypatch, tmp_path, temporada_en, capsys, trilha_com_credito):
    from dramamuse import recuperacao as rec
    ruim = _roteiro_en_json(
        titulo="The Graves", gancho_tela=None,
        aberturas=("Never take a tape from a dying woman.", ABERTURA_RUIM))
    eventos = _gastos_abertura(monkeypatch, [ruim, ruim, ruim],
                               trilha=trilha_com_credito)

    with pytest.raises(RuntimeError, match="apos 2 correcoes") as exc:
        pipeline.rodar_tema("the graves", str(tmp_path / "out"))

    assert isinstance(exc.value, rec.Permanente)
    assert "gancho_tela ausente" in str(exc.value)
    assert len(eventos["llm"]) == 3
    assert (eventos["jev"], eventos["tts"], eventos["img"]) == ([], [], [])
    saida = capsys.readouterr().out
    assert "ROTEIRO correcao 1/2" in saida
    assert "gancho_tela ausente" in saida


def test_gancho_tela_string_do_llm_vira_dict_no_roteiro(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    eventos = _gastos_abertura(monkeypatch, [
        _roteiro_en_json(titulo="The Ferry", gancho_tela="NEVER TAKE A TAPE")],
        trilha=trilha_com_credito)

    res = pipeline.rodar_tema("the ferry", str(tmp_path / "out"))

    roteiro = json.load(open(os.path.join(res["pasta"], "roteiro.json"), encoding="utf-8"))
    assert roteiro["gancho_tela"] == {
        "texto": "NEVER TAKE A TAPE",
        "imagem_frame0": "boiuna rising in fog over the river road, take one, scene 0",
        "politica_capa": 1}
    ass = open(os.path.join(res["pasta"], "legendas.ass"), encoding="utf-8").read()
    assert "Gancho" not in ass
    assert "NEVER TAKE A TAPE" not in ass
    assert all(l.split(",", 4)[3] == "TikTok" for l in ass.splitlines()
               if l.startswith("Dialogue:"))
    assert os.path.isfile(os.path.join(res["pasta"], "capa.jpg"))


def test_prompt_avulso_pede_gancho_tela_completo_sem_funcional():
    from dramamuse import llm_prompt
    from dramamuse.contrato import EN_FOLCLORE

    prompt = llm_prompt._prompt_avulso("avulso-2026-11-23", EN_FOLCLORE)
    assert "complete, self-contained phrase or clause" in prompt
    assert "up to six words" in prompt
    assert "never ending on a function word" in prompt


def test_avulso_gancho_cortado_reescreve_antes_do_jev_e_tts(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    ruim = _roteiro_en_json(titulo="The Ferry", gancho_tela="THE CURSE OF")
    bom = _roteiro_en_json(titulo="The Ferry", gancho_tela="NEVER LET IT IN")
    eventos = _gastos_abertura(monkeypatch, [ruim, bom], trilha=trilha_com_credito)

    res = pipeline.rodar_tema("the ferry", str(tmp_path / "out"))

    assert len(eventos["llm"]) == 2
    pedido = eventos["llm"][1][-1]["content"]
    assert "gancho_tela" in pedido and "'of'" in pedido
    assert eventos["ordem"][:4] == ["llm", "llm", "jev", "tts"]
    assert len(eventos["jev"]) == 1
    roteiro = json.load(open(os.path.join(res["pasta"], "roteiro.json"), encoding="utf-8"))
    assert roteiro["gancho_tela"]["texto"] == "NEVER LET IT IN"
    assert roteiro["gancho_tela"]["politica_capa"] == 1


def test_avulso_gancho_cortado_3x_para_antes_de_jev_tts_e_imagem(
        monkeypatch, tmp_path, temporada_en, trilha_com_credito):
    from dramamuse import recuperacao as rec

    ruim = _roteiro_en_json(titulo="The Ferry", gancho_tela="DID YOU KNOW THAT IN THE")
    eventos = _gastos_abertura(monkeypatch, [ruim, ruim, ruim], trilha=trilha_com_credito)

    with pytest.raises(rec.Permanente, match="apos 2 correcoes") as exc:
        pipeline.rodar_tema("the ferry", str(tmp_path / "out"))

    assert "'the'" in str(exc.value)
    assert len(eventos["llm"]) == 3
    assert (eventos["jev"], eventos["tts"], eventos["img"]) == ([], [], [])


def test_normalizar_gancho_tela_string_usa_a_1a_imagem_da_cena_1():
    dados = {"gancho_tela": "  NEVER TAKE A TAPE  ",
             "cenas": [{"imagens": [{"descricao": " first frame "},
                                    {"descricao": "second"}]},
                       {"imagens": [{"descricao": "third"}]}]}
    pipeline._normalizar_gancho_tela(dados)
    assert dados["gancho_tela"] == {"texto": "NEVER TAKE A TAPE",
                                    "imagem_frame0": "first frame"}


def test_normalizar_gancho_tela_dict_fica_como_veio():
    dados = {"gancho_tela": {"texto": "X", "imagem_frame0": "y"},
             "cenas": [{"imagens": [{"descricao": "first frame"}]}]}
    pipeline._normalizar_gancho_tela(dados)
    assert dados["gancho_tela"] == {"texto": "X", "imagem_frame0": "y"}
