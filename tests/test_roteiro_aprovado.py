"""Roteiro EN aprovado no segundo cerebro: o job narra literal, nao reescreve, e
para antes de LLM/Jev/TTS/imagem quando o aprovado nao cabe na duracao estimada.

Retrato fixo do S01E13 aprovado em 2026-10-05 (180 palavras), sem ler o clone vivo."""
import json

import pytest

from dramamuse import capa, imagens, llm, minimax, musica, pipeline, render, tts
from dramamuse.contrato import EN_FOLCLORE, PT_40S
from dramamuse.temporada import (
    Recusa,
    checar_aprovado_cabe,
    preparar_geracao,
    roteiro_aprovado,
)

E13_APROVADO = [
    "Never take anything from a dying woman. Not even a tape.",
    "Ferry queue. Engine off. Last night an unfamiliar cassette started itself: "
    "Before you reach the— Silence. I rewound and pressed play.",
    "An old fisherwoman from Soure, Marajó Island, Pará. Interview. She explains "
    "Matinta Perera: a thin whistle at night; whoever hears it promises tobacco or "
    "coffee for tomorrow; the next day someone comes to collect.",
    "Outside my cab, a thin whistle slid over the roof. The ferry line didn't move. "
    "When the old one dies, she said, someone inherits the whistle. That's why she "
    "never takes anything from a neighbor's dying hand.",
    "And if nobody took from her hand? Inheritance passes by voice. Whoever keeps the "
    "old woman's recording keeps her promise. I collect strangers' tapes. This one "
    "came unasked.",
    "She finishes last night's cut sentence: Before you reach the crossing, don't "
    "promise her anything. I stay silent. I promise nothing. The ferry crosses.",
    "Before dawn, something knocks on the cab glass. I never said a word. Alone, the "
    "recorder plays my voice, one breath early: Come back tomorrow.",
]
# so cortes do aprovado; mesmas 7 cenas
E13_ENXUTA = [
    "Never take anything from a dying woman. Not even a tape. The tape stayed in the glove "
    "box while the ferry engine cooled in the dark.",
    "Ferry queue. Last night an unfamiliar cassette started itself: Before you reach "
    "the— Silence. I pressed play. The rewind clicked twice before the hiss started and "
    "the dashboard light died slowly again.",
    "An old fisherwoman from Soure, Marajó. Matinta Perera: a thin whistle at night; "
    "whoever hears it promises tobacco for tomorrow; someone comes to collect. She kept "
    "her voice low so the line behind her would not hear the name.",
    "Outside my cab, a whistle slid over the roof. When the old one dies, someone "
    "inherits the whistle. She never takes from a dying hand. The queue moved one truck "
    "forward and stopped again under the old yellow dock lamps.",
    "If nobody took from her hand? Inheritance passes by voice. Whoever keeps the "
    "recording keeps her promise. I collect strangers' tapes. This one came unasked. I "
    "counted the tapes in the box and one more appeared at the dark bottom.",
    "She finishes: Before you reach the crossing, don't promise her anything. I promise "
    "nothing. The ferry crosses. She hung up before I could ask what the crossing takes "
    "from the listeners there.",
    "Before dawn, something knocks on the glass. I never said a word. The recorder "
    "plays my voice, one breath early: Come back tomorrow. The knock came three times "
    "and the glass stayed cold under my hand.",
]


def _tabela(fala):
    return f"| EN | PT |\n|---|---|\n| {fala} | (espelho PT) |\n"


def _md(falas, status="proximo. Roteiro EN+espelho PT **aprovado**.", continua=True,
        estado=True, extra="", narr_continua=None, narr_json=None):
    cenas = "".join(f"### Cena {i} — beat\n\n{_tabela(f)}\n" for i, f in enumerate(falas, 1))
    narr = " ".join(falas)
    corpo = (f"# S01E13 — Who Inherits the Whistle\n\nStatus: {status}\n\n"
             "Título do post (quando for): `Who Inherits the Whistle | The Night Road Tapes S01E13`.\n\n"
             f"## Roteiro EN + espelho PT (cena a cena)\n\n{cenas}")
    if continua:
        corpo += ("### Narração EN contínua (para TTS / app)\n\n```\n"
                  f"{narr_continua or narr}\n```\n\n")
    if estado:
        corpo += ("## Estado estruturado EN para o Jev (contrato)\n\n```json\n"
                  + json.dumps({"episode": "S01E13", "narration": narr_json or narr},
                               ensure_ascii=False, indent=2)
                  + "\n```\n\n")
    return corpo + extra


def _temporada(tmp_path, md13):
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e12.md").write_text("Status: no ar. Buffer enviou os três.\n\n# S01E12\n",
                                     encoding="utf-8")
    (pasta / "s01e13.md").write_text(md13, encoding="utf-8")
    return pasta


# --- parser -----------------------------------------------------------------

def test_le_o_roteiro_aprovado_das_tres_fontes():
    a = roteiro_aprovado(_md(E13_APROVADO), "s01e13")
    assert a.falas == tuple(E13_APROVADO)
    assert a.palavras == 180
    assert a.fontes == ("cenas", "narracao continua", "narration do JSON")
    assert a.titulo_post == "Who Inherits the Whistle | The Night Road Tapes S01E13"


def test_sem_roteiro_aprovado_devolve_none():
    assert roteiro_aprovado("# S01E14\n\nStatus: proximo.\n\n## Esboço\n\n1. batida\n") is None


def test_proposta_enxuta_nao_e_lida_como_aprovada():
    extra = ("## Narração EN enxuta (proposta, aguardando ok do Jarvis)\n\n"
             + "".join(f"### Cena {i}\n\n{_tabela(f)}\n" for i, f in enumerate(E13_ENXUTA, 1))
             + "### Narração EN contínua enxuta\n\n```\n" + " ".join(E13_ENXUTA) + "\n```\n")
    a = roteiro_aprovado(_md(E13_APROVADO, extra=extra), "s01e13")
    assert a.falas == tuple(E13_APROVADO)  # a enxuta nao troca a aprovada


def test_so_a_proposta_enxuta_nao_vira_roteiro():
    md = ("# S01E14\n\nStatus: proximo.\n\n## Narração EN enxuta (proposta, aguardando ok)\n\n"
          "### Cena 1\n\n" + _tabela("A line.") + "\n```\nA line.\n```\n")
    assert roteiro_aprovado(md) is None


def test_narracao_continua_diferente_das_cenas_recusa():
    md = _md(E13_APROVADO, narr_continua="Outra narracao qualquer.")
    with pytest.raises(Recusa, match="narracao continua nao bate"):
        roteiro_aprovado(md, "s01e13")


def test_json_diferente_das_cenas_recusa():
    md = _md(E13_APROVADO, narr_json="Never take anything. Different.")
    with pytest.raises(Recusa, match="narration do JSON nao bate"):
        roteiro_aprovado(md, "s01e13")


def test_narracao_sem_cenas_recusa_sem_dividir_sozinho():
    md = ("# S01E14\n\nStatus: proximo.\n\n### Narração EN contínua\n\n```\n"
          + " ".join(E13_APROVADO) + "\n```\n")
    with pytest.raises(Recusa, match="nao tem as cenas"):
        roteiro_aprovado(md, "s01e14")


# --- contrato: palavras x duracao pela taxa real da voz ---------------------

def test_taxa_real_da_voz_gemini_alinha_palavras_e_duracao():
    # medido em 05/11/2026 com o E21 aprovado (251 palavras): sintese Gemini direta
    # 93,2 s (2,69 palavras/s) e pipeline completo 106,0 s (2,37 palavras/s, com as
    # pausas entre cenas). Os 1,66-1,73 de E12/E13 (set/2026) sao historia.
    assert EN_FOLCLORE.palavras_por_s == (2.30, 2.42)
    assert EN_FOLCLORE.palavras_que_cabem() == (218, 276)
    lo, hi = EN_FOLCLORE.duracao_s
    p_lo, p_hi = EN_FOLCLORE.palavras_que_cabem()
    assert p_hi / 2.30 <= hi + 1e-9 and p_lo / 2.42 >= lo - 1e-9
    assert p_lo <= EN_FOLCLORE.palavras_alvo <= p_hi
    # a faixa de palavras do contrato cabe inteira na faixa de duracao
    assert p_lo <= EN_FOLCLORE.palavras[0] and EN_FOLCLORE.palavras[1] <= p_hi
    # roteiro do contrato antigo (169 palavras, 61-95s) para antes do TTS; o
    # roteiro aprovado (E21: 251 palavras ~ 104-109s) passa
    assert not EN_FOLCLORE.checar_duracao_estimada(169).ok
    assert EN_FOLCLORE.checar_duracao_estimada(251).ok
    assert not EN_FOLCLORE.checar_duracao_estimada(300).ok  # acima do teto de 260
    assert PT_40S.checar_duracao_estimada(120) is None  # PT segue medindo e ajustando ritmo


def test_aprovado_de_180_palavras_nao_cabe():
    a = roteiro_aprovado(_md(E13_APROVADO), "s01e13")
    with pytest.raises(Recusa, match=r"nao cabe.*180 palavras ~ 74-78s.*Nao reescrevo"):
        checar_aprovado_cabe(a, EN_FOLCLORE, "s01e13")


def test_enxuta_cabe():
    a = roteiro_aprovado(_md(E13_ENXUTA), "s01e13")
    assert a.palavras == 245
    checar_aprovado_cabe(a, EN_FOLCLORE, "s01e13")


def _md_gates(falas):
    """Arquivo como o segundo cerebro grava: `## Roteiro dos gates` + cercas en/pt."""
    cenas = "".join(
        f"### Cena {i}\n\n```en\n{fala}\n```\n\n```pt\n(espelho PT)\n```\n\n"
        for i, fala in enumerate(falas, 1))
    return ("# S01E21\n\nStatus: nao-produzido. roteiro en+espelho pt **aprovado**. "
            "sem artefato.\n\n## Roteiro dos gates\n\n" + cenas)


def test_roteiro_dos_gates_e_lido_como_aprovado():
    """O formato do segundo cerebro (E21-E30) chega ao render sem reescrita do LLM.

    Antes, `## Roteiro dos gates` era ignorado pelo `roteiro_aprovado` e o app
    chamava o LLM para escrever outro roteiro: o roteiro aprovado nunca era o
    narrado. A cerca `en` de cada cena agora e a fonte.
    """
    falas = [f"Cena {i} do roteiro aprovado com a mesma prosa de sempre." for i in range(1, 9)]
    a = roteiro_aprovado(_md_gates(falas), "s01e21")
    assert a is not None and len(a.falas) == 8
    assert a.falas[0] == falas[0]
    assert a.fontes == ("cenas",)


def test_proposta_em_roteiro_en_continua_fora():
    """Proposta nao vira roteiro aprovado, e a secao dos gates nao muda isso."""
    md = _md_gates(["A cena aprovada."]) + (
        "## Roteiro EN (proposta do LLM)\n\n### Cena 1\n\n"
        "| EN | PT |\n|---|---|\n| Outra fala. | (espelho) |\n")
    a = roteiro_aprovado(md, "s01e21")
    assert a is not None and a.falas == ("A cena aprovada.",)


def test_aprovado_longo_de_251_palavras_com_8_cenas_cabe(tmp_path, monkeypatch):
    """Caso real do E21 (segundo cerebro): 8 cenas, 251 palavras, ~145-151 s.

    Era exatamente esse roteiro que o contrato v2.3 barrava antes do TTS
    (106-157 palavras); com o v2.4 ele passa a caber e vai literal para o TTS.
    """
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    falas = [" ".join(["river"] * n) for n in (31, 31, 31, 31, 31, 31, 32, 33)]
    a = roteiro_aprovado(_md(falas), "s01e21")
    assert a.palavras == 251 and len(a.falas) == 8
    checar_aprovado_cabe(a, EN_FOLCLORE, "s01e21")  # nao levanta
    assert EN_FOLCLORE.checar_duracao_estimada(a.palavras).ok
    prep = preparar_geracao(str(_temporada(tmp_path, _md(falas))))
    assert prep.recibo()["roteiro_aprovado"]["palavras"] == 251


def test_preparar_geracao_recusa_cedo_o_aprovado_que_nao_cabe(tmp_path, monkeypatch):
    """O seletor do job (DRAMAMUSE_EN_DRY=1 inclusive) ja para aqui: sem LLM nem TTS."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    pasta = _temporada(tmp_path, _md(E13_APROVADO))
    with pytest.raises(Recusa, match="s01e13: roteiro aprovado nao cabe"):
        preparar_geracao(str(pasta))


def test_preparar_geracao_leva_o_aprovado_que_cabe(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    prep = preparar_geracao(str(_temporada(tmp_path, _md(E13_ENXUTA))))
    assert prep.aprovado.falas == tuple(E13_ENXUTA)
    assert prep.recibo()["roteiro_aprovado"]["palavras"] == 245


# --- pipeline ---------------------------------------------------------------

def _roteiro_llm(falas, titulo="LLM title", gancho_tela=None):
    cenas = [{"fala": f, "estilo_voz": "hushed",
              "imagens": [{"ancora": 0.0, "descricao": f"night ferry queue, shot a {i}",
                           "personagens": "one 46-year-old trucker", "enquadramento": "wide"},
                          {"ancora": 0.5, "descricao": f"night ferry queue, shot b {i}",
                           "personagens": "none", "enquadramento": "close-up"}]}
             for i, f in enumerate(falas)]
    dados = {"titulo": "Who Inherits the Whistle", "estrutura": "interview",
             "criatura": "matinta_perera", "local": "Soure", "gancho": "g",
             "tipo_twist": "t", "desfecho": "d", "continuidade": "c",
             "abre_do_anterior": "The shadow at the corral gate moved.",
             "fio_que_avanca": "The driver advances one thread.",
             "gancho_proximo": "The paraphrased scene returns before dawn.",
             "cenas": cenas,
             "metadados": {"titulo_post": titulo, "descricao": "desc",
                           "hashtags": ["#horror"], "comentario_fixado": "?"}}
    if gancho_tela is not None:
        dados["gancho_tela"] = gancho_tela
    return json.dumps(dados)


def _fala_llm(i, n):
    abertura = ("I saw it again tonight.", "The radio played it again.")[i] if i < 2 else ""

    def encher(inicio, recheio):
        palavras = inicio.split()
        corpo = recheio.split()
        faltam = n - len(palavras)
        return " ".join([*palavras, *((corpo * (faltam // len(corpo) + 1))[:faltam])])

    if i == 0:
        # a primeira fala retoma os tokens de abre_do_anterior
        return encher(abertura, "the shadow by the corral gate")
    if i == 6:
        # a ultima frase fecha com gancho_proximo (sem pontuacao, e a fala toda)
        return encher(f"Paraphrased scene {i}",
                      "the paraphrased scene returns before dawn")
    if abertura:
        return abertura + " " + " ".join(["night"] * (n - len(abertura.split())))
    return f"Paraphrased scene {i} " + " ".join(["night"] * (n - 3))


class _Gastos:
    @property
    def img(self):
        return [self._img[k] for k in sorted(self._img)]

    def __init__(self, monkeypatch, duracao=105.0, respostas=None, notas=None):
        self.llm, self.tts, self.jev = [], [], []
        # as imagens saem em paralelo (ThreadPoolExecutor no pipeline): guarda por destino
        # e expoe na ordem dos arquivos, nao na ordem em que as threads terminam
        self._img = {}
        self.respostas = list(respostas or [])
        self.notas = list(notas or [])
        monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
        monkeypatch.setenv("COMMANDCODE_API_KEY", "fake")
        monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
        monkeypatch.delenv("DRAMAMUSE_EN_DRY", raising=False)

        def chamar(base, model, chave, mensagens, **k):
            self.llm.append(mensagens)
            return self.respostas.pop(0)

        def julgar(dados, dry_run=False):
            self.jev.append([c["fala"] for c in dados["cenas"]])
            return self.notas.pop(0) if self.notas else (9.0, "ok")

        def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
            self.tts.append(list(falas))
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
            self._img[str(destino).rsplit("/", 1)[-1]] = prompt
            from PIL import Image
            Image.new("RGB", (32, 32), (10, 10, 20)).save(destino)
            return "minimax"

        monkeypatch.setattr(llm, "_chamar_llm", chamar)
        monkeypatch.setattr("dramamuse.temas.julgar_roteiro", julgar)
        monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
        monkeypatch.setattr(minimax, "gerar_imagem", imagem)
        monkeypatch.setattr(musica, "garantir", lambda *a, **k: 0)
        monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
        monkeypatch.setattr(render, "montar_tomadas",
                            lambda pasta, tomadas, audio, ass, saida, bgm=None:
                            (open(saida, "wb").close(), saida)[1])
        monkeypatch.setattr(capa, "queimar_no_frame0",
                            lambda video_in, capa_jpg, video_out:
                            (open(video_out, "wb").write(open(video_in, "rb").read()),
                             video_out)[1])


def test_aprovado_que_nao_cabe_para_antes_de_llm_jev_tts_e_imagem(tmp_path, monkeypatch):
    """Caso de 2026-10-05: o aprovado de 180 palavras nao gasta nada e nao e reescrito."""
    g = _Gastos(monkeypatch, respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)])])
    pasta = _temporada(tmp_path, _md(E13_APROVADO))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    temas = tmp_path / "temas.txt"
    temas.write_text("nao usar\n", encoding="utf-8")
    with pytest.raises(Recusa, match="roteiro aprovado nao cabe"):
        pipeline.rodar_lote(str(temas), str(tmp_path / "out"))
    assert (g.llm, g.jev, g.tts, g.img) == ([], [], [], [])
    assert not (tmp_path / "out").exists()


def test_aprovado_que_nao_cabe_tambem_para_no_dry_run(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch)
    pasta = _temporada(tmp_path, _md(E13_APROVADO))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    monkeypatch.setenv("DRAMAMUSE_EN_DRY", "1")
    with pytest.raises(Recusa, match="roteiro aprovado nao cabe"):
        pipeline.rodar_lote("nao-usar.txt", str(tmp_path / "out"), dry_run=True)
    assert (g.llm, g.tts, g.img) == ([], [], [])


def test_aprovado_que_cabe_vai_literal_para_o_tts(tmp_path, monkeypatch):
    # o LLM parafraseia as falas; o job ignora e narra o aprovado palavra por palavra
    g = _Gastos(monkeypatch, duracao=105.0,
                respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)])])
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)

    assert g.tts == [E13_ENXUTA]  # uma sintese, falas literais
    assert len(g.llm) == 1  # nenhum pedido de roteiro novo nem de reescrita
    pedido = g.llm[0][1]["content"]
    assert "APPROVED NARRATION (locked" in pedido
    assert f"Scene 7: {E13_ENXUTA[6]}" in pedido
    assert g.jev == [E13_ENXUTA]
    assert len(g.img) == 14
    roteiro = json.load(open(f"{res['pasta']}/roteiro.json", encoding="utf-8"))
    assert roteiro["narracao"] == " ".join(E13_ENXUTA)
    assert roteiro["roteiro_aprovado"]["literal"] is True
    assert roteiro["metadados"]["titulo_post"] == (
        "Who Inherits the Whistle | The Night Road Tapes S01E13")
    recibo = json.load(open(f"{res['pasta']}/temporada.json", encoding="utf-8"))
    assert recibo["roteiro_aprovado"]["palavras"] == 245


def test_aprovado_com_cenas_erradas_do_llm_pede_de_novo_sem_tocar_nas_falas(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch, respostas=[
        _roteiro_llm([_fala_llm(i, 41) for i in range(6)]),   # 246 palavras, 6 cenas
        _roteiro_llm([_fala_llm(i, 35) for i in range(7)])])  # 245 palavras, 7 cenas
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)
    assert len(g.llm) == 2
    assert "return EXACTLY 7 scenes" in g.llm[1][-1]["content"]
    assert g.tts == [E13_ENXUTA]


def test_aprovado_abaixo_de_8_para_sem_reescrever(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch, notas=[(7.2, "fraco")],
                respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)])])
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    with pytest.raises(RuntimeError, match="roteiro aprovado nao e reescrito"):
        pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)
    assert len(g.llm) == 1 and g.tts == [] and g.img == []


def test_aprovado_narrado_fora_da_faixa_nao_e_reescrito(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch, duracao=130.0,
                respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)])])
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    with pytest.raises(RuntimeError, match="nao reescrevo o aprovado"):
        pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)
    assert len(g.llm) == 1 and len(g.tts) == 1 and g.img == []


def test_dry_run_com_aprovado_narra_o_aprovado(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch)
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), dry_run=True, prep=prep)
    roteiro = json.load(open(f"{res['pasta']}/roteiro.json", encoding="utf-8"))
    assert [c["fala"] for c in roteiro["cenas"]] == E13_ENXUTA
    assert g.llm == []


def test_sem_aprovado_roteiro_fora_do_contrato_para_antes_do_jev_e_do_tts(
        tmp_path, monkeypatch, temporada_en):
    """Contrato v2.4: 315 palavras nao chegam ao Jev, ao TTS nem a imagem.

    A faixa de palavras (230-260) agora cabe inteira na duracao (230-273 palavras),
    entao nao existe mais "passou nas palavras e falhou na estimativa": quem sai da
    faixa para na validacao do contrato, sem reescrita e sem gastar nada.
    """
    g = _Gastos(monkeypatch, duracao=105.0, respostas=[
        _roteiro_llm([_fala_llm(i, 45) for i in range(7)],       # 315 palavras
                     gancho_tela="COUNT THE GRAVES")])
    with pytest.raises(RuntimeError, match="fora do contrato: palavras: 315"):
        pipeline.rodar_tema("x", str(tmp_path / "out"))
    assert (g.jev, g.tts, g.img) == ([], [], [])


def test_cli_recusa_do_aprovado_sai_limpo_sem_traceback(tmp_path, monkeypatch, capsys):
    from dramamuse import cli
    g = _Gastos(monkeypatch)
    pasta = _temporada(tmp_path, _md(E13_APROVADO))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    monkeypatch.setattr("sys.argv", ["dramamuse", "--temas", "nao-usar.txt",
                                     "--out", str(tmp_path / "out"), "--limite", "1"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert str(exc.value).startswith("FALHA recusa: s01e13: roteiro aprovado nao cabe")
    assert (g.llm, g.jev, g.tts, g.img) == ([], [], [], [])
    # a recusa vira alerta local (nada de episodio gerado nem publicacao)
    alertas = list((tmp_path / "out" / "alertas").glob("*-recusa.json"))
    assert len(alertas) == 1
    assert not (tmp_path / "out" / "s01e13").exists()
    assert not list((tmp_path / "out").rglob("publicacao*.json"))


# --- gancho na tela e imagem do frame 0 (gancho A do E13, 2026-10-06) -------------

E13_GANCHO_A = [
    "Never take a tape from a dying woman. Not even one handed out through the old "
    "open cab window at night on the old ferry ramp.",
] + E13_ENXUTA[1:]
TEXTO_TELA = "NEVER TAKE A DYING WOMAN'S TAPE"
FRAME0 = ("cinematic dark horror, photorealistic, night, 9:16 vertical. Inside a truck cab "
          "lit by warm amber dashboard light, an elderly weathered hand (face out of frame) "
          "holds out a black cassette tape with a handwritten label 'SOURE' toward the camera")


def _com_paleta(prompt: str) -> str:
    """Prompt de imagem como o pipeline envia: ficha do elenco + paleta (OIT-80)."""
    return imagens.prompt_com_paleta(prompt, EN_FOLCLORE.nome)


def _md_gancho(falas=E13_GANCHO_A, extra=""):
    md = _md(falas, extra=extra)
    cena1 = f"### Cena 1 — beat\n\n{_tabela(falas[0])}\n"
    assert cena1 in md
    return md.replace(cena1, cena1 + f"\nTexto na tela: `{TEXTO_TELA}`\n\n"
                      f"Imagem do frame 0: `{FRAME0}`\n\n", 1)


def test_gancho_a_le_texto_na_tela_e_imagem_do_frame0_da_cena_1():
    a = roteiro_aprovado(_md_gancho(), "s01e13")
    assert a.palavras == 245 and len(a.falas) == 7
    assert a.falas[0] == E13_GANCHO_A[0]  # linhas fora da tabela
    assert a.texto_tela == TEXTO_TELA
    assert a.imagem_frame0 == FRAME0


def test_sem_linhas_de_gancho_campos_ficam_none():
    a = roteiro_aprovado(_md(E13_ENXUTA), "s01e13")
    assert a.texto_tela is None and a.imagem_frame0 is None


def test_texto_na_tela_de_secao_de_registro_nao_conta():
    extra = ("## Opções de gancho (proposta, aguardando ok do Jarvis)\n\n### Cena 1\n\n"
             "Texto na tela: `OUTRO`\n\nImagem do frame 0: `outro prompt`\n")
    a = roteiro_aprovado(_md(E13_ENXUTA, extra=extra), "s01e13")
    assert a.texto_tela is None and a.imagem_frame0 is None


def test_gancho_vai_para_a_capa_e_o_prompt_para_o_frame0(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch, duracao=105.0,
                respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)])])
    queimas = []
    queimar = capa.queimar_no_frame0

    def registrar_queima(video_in, capa_jpg, video_out):
        queimas.append((video_in, capa_jpg, video_out))
        return queimar(video_in, capa_jpg, video_out)

    def cartela_proibida(*args, **kwargs):
        pytest.fail("o pipeline nao deve acrescentar cartela final")

    monkeypatch.setattr(capa, "queimar_no_frame0", registrar_queima)
    monkeypatch.setattr(capa, "cartela_final", cartela_proibida)
    monkeypatch.setenv("DRAMAMUSE_CAPA", "1")
    pasta = _temporada(tmp_path, _md_gancho())
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)

    assert g.tts == [E13_GANCHO_A]
    assert g.img[0] == _com_paleta(FRAME0)  # imagem-01 = 1a imagem da cena 1 = frame 0
    # a 2a imagem da cena 1 nao muda; a ordem das imagens em paralelo pode variar
    assert _com_paleta("night ferry queue, shot b 0") in g.img[1:]
    roteiro = json.load(open(f"{res['pasta']}/roteiro.json", encoding="utf-8"))
    assert roteiro["gancho_tela"] == {"texto": TEXTO_TELA, "imagem_frame0": FRAME0}
    assert roteiro["cenas"][0]["imagens"][0]["descricao"] == FRAME0
    manifesto = json.load(open(f"{res['pasta']}/manifesto.json", encoding="utf-8"))
    assert manifesto["tomadas"][0]["imagem"] == "imagem-01.png"
    assert len(queimas) == 1  # render final de producao, sem depender do CLI
    assert queimas[0][0].endswith("/short.mp4")
    assert queimas[0][1].endswith("/capa.jpg")
    assert "cartela_final_s" not in manifesto
    ass = open(f"{res['pasta']}/legendas.ass", encoding="utf-8").read()
    assert "Gancho" not in ass  # o titulo nao entra na cena 1
    assert open(f"{res['pasta']}/capa.jpg", "rb").read(2) == b"\xff\xd8"  # capa JPEG com titulo


def test_sem_gancho_no_arquivo_o_ass_e_o_de_antes(tmp_path, monkeypatch):
    """O aprovado manda na tela: sem `Texto na tela`, nem um gancho do LLM entra."""
    g = _Gastos(monkeypatch, duracao=105.0,
                respostas=[_roteiro_llm([_fala_llm(i, 35) for i in range(7)],
                                        gancho_tela="LLM INVENTED HOOK")])
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)
    assert g.img[0] == _com_paleta("night ferry queue, shot a 0")
    roteiro = json.load(open(f"{res['pasta']}/roteiro.json", encoding="utf-8"))
    assert "gancho_tela" not in roteiro
    ass = open(f"{res['pasta']}/legendas.ass", encoding="utf-8").read()
    assert "Gancho" not in ass


def test_dry_run_com_gancho_poe_o_texto_so_na_capa(tmp_path, monkeypatch):
    g = _Gastos(monkeypatch)
    pasta = _temporada(tmp_path, _md_gancho())
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), dry_run=True, prep=prep)
    assert g.img[0] == _com_paleta(FRAME0)
    ass = open(f"{res['pasta']}/legendas.ass", encoding="utf-8").read()
    assert "Gancho" not in ass
    assert open(f"{res['pasta']}/capa.jpg", "rb").read(2) == b"\xff\xd8"


import pytest

@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request):
    from dramamuse import musica
    for nome in ("META_API_KEY", "COMMANDCODE_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")
    if not request.node.name.startswith("test_offline_"):
        monkeypatch.setattr(musica, "classificar_humor", lambda *a, **k: "noturno_neutro")


def test_legenda_com_prefixo_de_estilo_sai_limpa_e_o_recibo_jev_vale(tmp_path, monkeypatch):
    """Caso S01E15 (17/10/2026): o LLM poe o prefixo de estilo da imagem na legenda do post."""
    from dramamuse import temas as temas_mod
    from dramamuse.legenda import termos_de_prompt
    resposta = json.loads(_roteiro_llm([_fala_llm(i, 35) for i in range(7)]))
    resposta["metadados"]["descricao"] = (
        "cinematic dark horror, photorealistic, night, fog, 9:16 vertical — a trucker's "
        "confession, recorded at the ferry queue in Soure.\nWould you wait for the whistle?")
    _Gastos(monkeypatch, duracao=105.0, respostas=[json.dumps(resposta)])
    pasta = _temporada(tmp_path, _md(E13_ENXUTA))
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    prep = preparar_geracao(str(pasta))
    res = pipeline.rodar_tema(prep.tema, str(tmp_path / "out"), prep=prep)
    roteiro = json.load(open(f"{res['pasta']}/roteiro.json", encoding="utf-8"))
    descricao = roteiro["metadados"]["descricao"]
    assert descricao.startswith("A trucker's confession, recorded at the ferry queue")
    assert termos_de_prompt(descricao) == []
    post = open(f"{res['pasta']}/post.md", encoding="utf-8").read()
    assert "photorealistic" not in post and "9:16" not in post
    assert temas_mod.recibo_jev_valido(roteiro["jev"], roteiro)
