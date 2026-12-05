"""Roteiro modelado (modo=modelado): N imagens por cena e ritmo pelas ancoras.

A transcricao/storyboard vem pronto de um viral; o pipeline nao reescreve o
texto. Aqui ficam os portoes estruturais que o modo muda: contrato, normalizacao,
plano de tomadas, abertura, Jev reprovado e o --verificar.
"""
import copy
import json
import os

import pytest

from dramamuse import abertura, contrato, pipeline, render, temas, verificar
from dramamuse.contrato import EN_FOLCLORE, EN_MODELADO, PT_40S, para_roteiro

FALA_VIRAL = "In the Philippines, if you hear ticking, never open the door."
REFERENCIA = {"id": "viral-001", "url": "https://example.invalid/v/1",
              "autor": "viral-author", "views": 1200}


def _imagem(ancora, descricao, personagens="a 40-year-old woman"):
    return {"ancora": ancora, "descricao": descricao, "personagens": personagens,
            "enquadramento": "close-up"}


def _cena(fala, ancoras, personagens="a 40-year-old woman"):
    return {"fala": fala, "estilo_voz": "hushed and close",
            "imagens": [_imagem(a, f"woodcut scene {i}", personagens)
                        for i, a in enumerate(ancoras)]}


def _modelado(cenas, **extra):
    dados = {"modo": "modelado", "referencia": dict(REFERENCIA),
             "titulo": "The Ticking Door",
             "gancho_tela": {"texto": "DON'T OPEN THE TICKING DOOR",
                             "imagem_frame0": "a ticking wooden door"},
             "cenas": cenas}
    dados.update(extra)
    return dados


def _pngs(tmp_path, quantidade):
    caminhos = []
    for i in range(quantidade):
        caminho = tmp_path / f"imagem-{i + 1:02d}.png"
        caminho.write_bytes(b"png")
        caminhos.append(str(caminho))
    return caminhos


# --- (a) normalizacao -------------------------------------------------------

@pytest.mark.parametrize("quantidade", [1, 2, 4])
def test_normalizacao_aceita_n_imagens_por_cena_no_modelado(quantidade):
    ancoras = [0.0] + [i / (quantidade + 1) for i in range(1, quantidade)]
    roteiro = _modelado([_cena(FALA_VIRAL, ancoras)])
    resultado = pipeline._normalizar_roteiro(roteiro, "modelado")
    assert resultado["modo"] == "modelado"
    assert resultado["referencia"] == REFERENCIA
    assert len(resultado["cenas"][0]["imagens"]) == quantidade
    assert [i["ancora"] for i in resultado["cenas"][0]["imagens"]] == ancoras


@pytest.mark.parametrize("ancoras", [
    [0.1, 0.5],          # a primeira ancora nao e 0.0
    [0.0, 0.5, 0.4],     # nao crescente
    [0.0, 0.5, 1.0],     # 1.0 fica fora de [0, 1)
    [0.0, -0.1],         # negativa
])
def test_normalizacao_recusa_ancora_invalida_no_modelado(ancoras):
    roteiro = _modelado([_cena(FALA_VIRAL, ancoras)])
    with pytest.raises(ValueError, match="ancora|primeira imagem|estritamente"):
        pipeline._normalizar_roteiro(roteiro, "modelado")


def _criar_referencia(raiz):
    pasta = raiz / "referencias" / REFERENCIA["id"]
    pasta.mkdir(parents=True)
    (pasta / "meta.json").write_text(json.dumps({"id": REFERENCIA["id"]}),
                                     encoding="utf-8")
    (pasta / "transcricao.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(
        [{"inicio_s": 0.0, "fim_s": 5.0, "texto": FALA_VIRAL}]), encoding="utf-8")
    (pasta / "storyboard.json").write_text("{}", encoding="utf-8")
    return pasta


def test_ler_avulso_aceita_n_imagens_so_no_modelado(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    for quantidade in (1, 2, 4):
        ancoras = [0.0] + [i / (quantidade + 1) for i in range(1, quantidade)]
        dados = _modelado([_cena(FALA_VIRAL, ancoras)])
        caminho = tmp_path / f"modelado-{quantidade}.md"
        caminho.write_text("```json\n" + json.dumps(dados) + "\n```", encoding="utf-8")
        lido = pipeline.ler_avulso(str(caminho))
        assert len(lido["cenas"][0]["imagens"]) == quantidade


def test_ler_avulso_modelado_recusa_ancora_invalida(tmp_path):
    dados = _modelado([_cena(FALA_VIRAL, [0.0, 0.5, 0.4])])
    caminho = tmp_path / "modelado.md"
    caminho.write_text("```json\n" + json.dumps(dados) + "\n```", encoding="utf-8")
    with pytest.raises(ValueError, match="estritamente crescentes"):
        pipeline.ler_avulso(str(caminho))


# --- (b) EN normal continua com 2 imagens -----------------------------------

def test_en_normal_com_3_imagens_continua_recusado(tmp_path):
    dados = {"cenas": [{"fala": "A door opened.",
                        "imagens": [{"descricao": "a door"}, {"descricao": "a room"},
                                    {"descricao": "a shadow"}]}]}
    caminho = tmp_path / "normal.md"
    caminho.write_text("```json\n" + json.dumps(dados) + "\n```", encoding="utf-8")
    with pytest.raises(ValueError, match="exatamente 2 imagens"):
        pipeline.ler_avulso(str(caminho))


def test_en_normal_nao_ganha_o_contrato_modelado(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    assert para_roteiro({"cenas": []}) is EN_FOLCLORE
    assert contrato.eh_modelado({"cenas": []}) is False
    assert contrato.eh_modelado({"modo": "outro"}) is False


# --- (c) plano de tomadas ---------------------------------------------------

def test_planejar_tomadas_modelado_corta_nas_ancoras(tmp_path):
    imagens = _pngs(tmp_path, 9)
    duracoes = [10.0] * 3
    tomadas = render.planejar_tomadas(
        duracoes, imagens, ancoras=[[0.0, 0.3, 0.7]] * 3,
        imagens_por_cena=[3, 3, 3], tomadas_teto=30)
    por_cena = {}
    for tomada in tomadas:
        por_cena.setdefault(tomada["cena"], []).append(tomada)
    for indice, shots in por_cena.items():
        esperado = [f"imagem-{3 * (indice - 1) + n:02d}.png" for n in (1, 2, 3)]
        if indice == 1:
            # 90 quadros (3,0 s) na abertura = encaixe exato do 1o corte do gancho (60 + 30);
            # a troca para imagem-02 continua na ancora 0,3 (90 quadros).
            assert [s["imagem"] for s in shots] == [esperado[0], *esperado]
            assert [round(s["duracao_s"] * render.FPS) for s in shots] == [60, 30, 120, 90]
        else:
            assert [s["imagem"] for s in shots] == esperado
            assert [round(s["duracao_s"] * render.FPS) for s in shots] == [90, 120, 90]
        assert min(round(s["duracao_s"] * render.FPS) for s in shots) >= 30
    assert abs(sum(t["duracao_s"] for t in tomadas) - 30.0) < 0.02
    assert sum(round(t["duracao_s"] * render.FPS) for t in tomadas) == 900


def test_planejar_tomadas_modelado_intervalo_de_9s_vira_punch(tmp_path):
    imagens = _pngs(tmp_path, 1)
    tomadas = render.planejar_tomadas(
        [9.0], imagens, ancoras=[[0.0]], imagens_por_cena=[1], tomadas_teto=9)
    # 9 s numa imagem: o gancho abre em 2,0 s + 1,5 s e o resto fecha em ~2,8 s;
    # todo corte depois do primeiro e punch-in da mesma imagem
    assert [t["imagem"] for t in tomadas] == ["imagem-01.png"] * 4
    assert [round(t["duracao_s"] * render.FPS) for t in tomadas] == [60, 45, 83, 82]
    assert all(t["movimento"] in render.MOVIMENTOS_CONTINUACAO for t in tomadas[1:])
    assert abs(sum(t["duracao_s"] for t in tomadas) - 9.0) < 0.02


def test_planejar_tomadas_modelado_junta_intervalo_menor_que_1s(tmp_path):
    imagens = _pngs(tmp_path, 3)
    tomadas = render.planejar_tomadas(
        [4.0], imagens, ancoras=[[0.0, 0.1, 0.5]], imagens_por_cena=[3],
        tomadas_teto=4)
    # 0,1 * 120 = 12 frames: o plano curto nao vira corte e junta com o seguinte
    assert [t["imagem"] for t in tomadas] == ["imagem-02.png", "imagem-03.png"]
    assert [round(t["duracao_s"] * render.FPS) for t in tomadas] == [60, 60]
    assert all(round(t["duracao_s"] * render.FPS) >= 30 for t in tomadas)


# --- (d) abertura -----------------------------------------------------------

def test_abertura_modelado_nao_reprova_prefixo_aviso_ou_pergunta():
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5])])
    assert abertura.checar_abertura(roteiro, exigir_gancho_tela=True) == []
    assert abertura.checar_gancho_forte(roteiro) == []
    for fala in ("Never open the door when the ticking starts.",
                 "Why did the ticking stop at midnight?"):
        modelado = _modelado([_cena(fala, [0.0, 0.5])])
        assert abertura.checar_abertura(modelado, exigir_gancho_tela=True) == []
        assert abertura.checar_gancho_forte(modelado) == []


def test_abertura_en_normal_continua_reprovando():
    cenario = {"cenas": [{"fala": FALA_VIRAL}, {"fala": "The road was empty."}]}
    assert any("cenario" in p for p in abertura.checar_abertura(cenario))
    aviso = {"cenas": [{"fala": "Never open the door when the ticking starts."}]}
    assert any("aviso generico" in p for p in abertura.checar_gancho_forte(aviso))


def test_abertura_modelado_mantem_fala_e_gancho_de_tela():
    sem_fala = {"modo": "modelado", "cenas": [{"fala": ""}],
                "gancho_tela": {"texto": "X"}}
    assert abertura.checar_abertura(sem_fala, exigir_gancho_tela=True) == [
        "cena 1: roteiro sem fala na primeira cena"]
    sem_gancho = {"modo": "modelado", "cenas": [{"fala": FALA_VIRAL}]}
    assert abertura.checar_abertura(sem_gancho, exigir_gancho_tela=True) == [
        "gancho_tela ausente: falta o texto na tela (max 6 palavras)"]


def test_modelado_aceita_crianca_que_o_en_normal_ainda_bloqueia(monkeypatch):
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5],
                               personagens="a 9-year-old boy")])
    resultado = pipeline._normalizar_roteiro(roteiro, "modelado")
    assert resultado["cenas"][0]["imagens"][0]["personagens"] == "a 9-year-old boy"

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    from dramamuse import llm
    normal = {"cenas": [{
        "fala": "The hallway was empty.",
        "estilo_voz": "hushed",
        "imagens": [{"ancora": 0.0, "descricao": "a child in the hallway", "personagens": "",
                     "enquadramento": "wide"},
                    {"ancora": 0.5, "descricao": "a red door", "personagens": "",
                     "enquadramento": "wide"}]}]}
    with pytest.raises(ValueError, match="menor de idade"):
        llm._normalizar_en(normal, "tema", EN_FOLCLORE)


# --- (e) Jev reprovado recusa a referencia antes da midia -------------------

def test_jev_reprovado_no_modelado_recusa_antes_da_midia_e_grava_recibo(
        tmp_path, monkeypatch, tentativa):
    from dramamuse import tts

    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (5.0, "fraco"))
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("sentinela tts depois do Jev")))
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5]),
                         _cena("The ticking stopped at midnight.", [0.0, 0.4, 0.8])])
    with pytest.raises(pipeline.ReferenciaRecusada, match="5.0/10") as recusa:
        pipeline.rodar_tema("modelado jev", str(tmp_path / "out"), dry_run=True,
                            roteiro_avulso=roteiro)
    assert recusa.value.referencia_id == REFERENCIA["id"]
    dados = json.loads(tentativa["roteiro.json"].decode("utf-8"))
    assert dados["modo"] == "modelado"
    assert dados["referencia"] == REFERENCIA
    assert dados["jev"]["nota"] == 5.0
    assert dados["jev"]["aprovado"] is False
    assert "vinculo" in dados["jev"]
    pasta = tmp_path / "out" / "modelado-jev"
    assert not (pasta / "recuperacao.json").exists()
    assert not (pasta / "roteiro.json").exists()


def test_exigir_jev_para_reaproveitar_recusa_modelado_abaixo_do_corte(tmp_path):
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5])])
    roteiro["jev"] = {"nota": 7.6, "motivo": "gancho fraco", "tentativa": 1,
                      "corte": 8, "aprovado": False,
                      "vinculo": temas.vinculo_jev(roteiro, True)}
    with pytest.raises(pipeline.ReferenciaRecusada, match="7.6/10") as recusa:
        pipeline._exigir_jev_para_reaproveitar(str(tmp_path), roteiro, dry_run=True)
    assert recusa.value.referencia_id == REFERENCIA["id"]


def test_exigir_jev_para_reaproveitar_sem_cache_recusa_modelado_antes_da_midia(
        tmp_path, monkeypatch):
    from dramamuse import tts

    monkeypatch.setattr(temas, "julgar_roteiro",
                        lambda *a, **k: (6.5, "gancho fraco"))
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("TTS depois da recusa"))
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5])])
    pasta = tmp_path / "out" / "modelado-reaproveitar"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")

    with pytest.raises(pipeline.ReferenciaRecusada, match="6.5/10") as recusa:
        pipeline.rodar_tema("modelado reaproveitar", str(tmp_path / "out"),
                            dry_run=True, reaproveitar=True)
    assert recusa.value.referencia_id == REFERENCIA["id"]
    assert recusa.value.motivo == "gancho fraco"


def test_retomada_modelado_abaixo_do_corte_recusa_antes_da_midia(
        tmp_path, monkeypatch):
    from dramamuse import recuperacao, tts

    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5])])
    roteiro["jev"] = {"nota": 7.6, "motivo": "gancho fraco", "tentativa": 1,
                      "corte": 8, "aprovado": False}
    pasta = tmp_path / "out" / "modelado"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("TTS depois da recusa"))

    with pytest.raises(pipeline.ReferenciaRecusada, match="7.6/10"):
        pipeline.rodar_tema("modelado", str(tmp_path / "out"), dry_run=True,
                            roteiro_avulso=roteiro)


def _jev_do_gancho(monkeypatch, qualidade, gancho):
    monkeypatch.delenv("DRAMAMUSE_EN_DRY", raising=False)
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.setenv("TYPESAFE_API_KEY", "teste")
    monkeypatch.setattr(temas, "consultar_jev", lambda *args, **kwargs: {
        "qualidade": {"type": "score", "score": qualidade},
        "gancho": gancho,
    })


def test_jev_reprova_gancho_fraco_no_modelado_com_qualidade_alta(monkeypatch):
    _jev_do_gancho(monkeypatch, 9, {"type": "score", "score": 2})
    nota, motivo = temas.julgar_roteiro(_modelado([_cena(FALA_VIRAL, [0.0, 0.5])]))
    assert nota < 8
    assert "hook" in motivo.lower()


@pytest.mark.parametrize("gancho,mensagem", [
    (None, "gancho sem nota"),
    ({"type": "noul", "score": 9}, "gancho exige score na escala 0-9"),
    ({"type": "score", "score": 9, "legend": {"0": "bad", "100": "excellent"}},
     "gancho exige score na escala 0-9"),
])
def test_jev_recusa_gancho_ausente_ou_fora_da_escala_no_modelado(
        monkeypatch, gancho, mensagem):
    _jev_do_gancho(monkeypatch, 9, gancho)
    with pytest.raises(RuntimeError, match="resposta Jev invalida") as falha:
        temas.julgar_roteiro(_modelado([_cena(FALA_VIRAL, [0.0, 0.5])]))
    assert mensagem in str(falha.value.__cause__)


def test_jev_aprova_modelado_com_qualidade_e_gancho_altos(monkeypatch):
    _jev_do_gancho(monkeypatch, 9, {"type": "score", "score": 9})
    nota, _ = temas.julgar_roteiro(_modelado([_cena(FALA_VIRAL, [0.0, 0.5])]))
    assert temas.passa_corte(nota)


def test_verificar_recusa_recibo_modelado_abaixo_do_corte(tmp_path):
    roteiro = _modelado([_cena(FALA_VIRAL, [0.0, 0.5])])
    roteiro["avulso"] = True
    roteiro["id"] = "avulso-2026-11-19"
    roteiro["metadados"] = {"titulo_post": "The Ticking Door"}
    vinculo = temas.vinculo_jev(roteiro, False)
    roteiro["jev"] = {"nota": 7.2, "motivo": "fraco", "tentativa": 1, "corte": 8,
                      "aprovado": False, "vinculo": vinculo}
    assert not verificar._checar_recibo_jev(str(tmp_path), roteiro, EN_MODELADO).ok

    aprovado = copy.deepcopy(roteiro)
    aprovado["jev"] = {"nota": 8.0, "motivo": "pronto", "tentativa": 1, "corte": 8,
                       "aprovado": True, "vinculo": vinculo}
    assert verificar._checar_recibo_jev(str(tmp_path), aprovado, EN_MODELADO).ok

    mudado = copy.deepcopy(aprovado)
    mudado["cenas"][0]["fala"] = "Outra fala."
    assert not verificar._checar_recibo_jev(str(tmp_path), mudado, EN_MODELADO).ok
    sem_recibo = {k: v for k, v in aprovado.items() if k != "jev"}
    assert not verificar._checar_recibo_jev(str(tmp_path), sem_recibo,
                                            EN_MODELADO).ok


# --- (f) contrato -----------------------------------------------------------

def test_contrato_para_roteiro_e_limites_modelados(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    assert para_roteiro({"cenas": []}) is EN_FOLCLORE
    assert para_roteiro(_modelado([])) is EN_MODELADO
    assert para_roteiro(None) is EN_FOLCLORE
    monkeypatch.delenv("DRAMAMUSE_PERFIL")
    assert para_roteiro({}) is PT_40S

    assert EN_MODELADO.cenas == (1, 40)
    assert EN_MODELADO.tomada_s == (1.0, 6.0)
    assert EN_MODELADO.limites_tomadas(9.0) == (1, 9)
    assert EN_MODELADO.limites_tomadas(61.0) == (1, 61)
    assert EN_MODELADO.checar_duracao(12.3).ok
    assert "sem meta" in EN_MODELADO.checar_duracao(12.3).esperado


def test_contrato_modelado_nao_reprova_palavras_nem_duracao():
    cena = _cena(" ".join(["word"] * 200), [0.0])
    roteiro = _modelado([cena] * 30)
    roteiro["metadados"] = {"titulo_post": "The Ticking Door"}
    problemas = EN_MODELADO.erros_roteiro(roteiro)
    assert problemas == []


def test_verificar_estrutura_modelado(tmp_path):
    from PIL import Image

    contagens = [2, 3, 4, 2, 3]
    ancoras = [[0.0, 0.5], [0.0, 0.3, 0.65], [0.0, 0.25, 0.55, 0.8],
               [0.0, 0.5], [0.0, 0.3, 0.65]]
    cenas = [_cena(f"Scene {i} ticking.", a) for i, a in enumerate(ancoras)]
    roteiro = _modelado(cenas)
    roteiro["metadados"] = {"titulo_post": "The Ticking Door"}
    imagens = []
    for i in range(sum(contagens)):
        caminho = tmp_path / f"imagem-{i + 1:02d}.png"
        Image.new("RGB", (4, 4), (i * 9, 20, 40)).save(caminho)
        imagens.append(str(caminho))
    duracoes = [4.0] * len(cenas)
    tomadas = render.planejar_tomadas(
        duracoes, imagens, cenas=cenas, ancoras=ancoras,
        imagens_por_cena=contagens,
        tomadas_teto=EN_MODELADO.limites_tomadas(sum(duracoes))[1])
    checks = verificar._checar_tomadas(EN_MODELADO, str(tmp_path),
                                       {"tomadas": tomadas})
    assert all(c.ok for c in checks), [(c.nome, c.motivo) for c in checks if not c.ok]
    assert "imagens_distintas" not in {c.nome for c in checks}
    assert verificar._checar_imagens_do_roteiro(imagens, roteiro).ok
    assert not verificar._checar_imagens_do_roteiro(imagens[:-1], roteiro).ok
    assert all(c.ok for c in EN_MODELADO.checar_roteiro(roteiro))
    assert EN_MODELADO.checar_duracao(sum(duracoes)).ok


def test_verificar_aceita_cartela_estatica_nas_regras_de_movimento(tmp_path):
    from PIL import Image

    for i in range(1, 5):
        Image.new("RGB", (4, 4), (i * 9, 20, 40)).save(tmp_path / f"imagem-{i:02d}.png")
    tomadas = [
        {"imagem": "imagem-01.png", "duracao_s": 2.0, "movimento": "zoom_in", "cena": 1},
        {"imagem": "imagem-02.png", "duracao_s": 2.0, "movimento": "estatico", "cena": 2},
        {"imagem": "imagem-02.png", "duracao_s": 2.0, "movimento": "estatico", "cena": 2},
        {"imagem": "imagem-03.png", "duracao_s": 2.0, "movimento": "zoom_out", "cena": 3},
        {"imagem": "imagem-04.png", "duracao_s": 2.0, "movimento": "pan_left", "cena": 4},
    ]
    checks = {c.nome: c for c in verificar._checar_tomadas(
        EN_MODELADO, str(tmp_path), {"tomadas": tomadas})}
    assert checks["imagem_movimento"].ok, checks["imagem_movimento"].motivo
    assert checks["movimentos"].ok, checks["movimentos"].motivo


# --- ponta a ponta (midia real; roda em pytest -m slow) ---------------------

def _roteiro_longo():
    cenas = [
        _cena(FALA_VIRAL, [0.0, 0.5]),
        _cena("The ticking moved from the wall to the floor beneath her feet.",
              [0.0, 0.3, 0.65]),
        _cena("She called her brother, but the voice on the phone was ticking too.",
              [0.0, 0.25, 0.55, 0.8]),
        _cena("The door opened by itself and the ticking stopped.", [0.0, 0.5]),
        _cena("A 9-year-old boy stood in the hallway, ticking with every step.",
              [0.0, 0.3, 0.65], personagens="a 9-year-old boy"),
    ]
    return _modelado(cenas, metadados={
        "titulo_post": "The Ticking Door | Legends in Ink",
        "descricao": "A door that ticks.",
        "hashtags": ["#horror"], "comentario_fixado": "Would you open it?"})


@pytest.mark.slow
@pytest.mark.timeout(900)
def test_dry_run_modelado_ponta_a_ponta(tmp_path, monkeypatch):
    """5 cenas, 2-4 imagens: short.mp4 real, roteiro.json com modo/referencia e
    as checagens estruturais do --verificar aprovadas (midia de dry-run reprova)."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    resultado = pipeline.rodar_tema("modelado teste", str(tmp_path / "out"),
                                    dry_run=True, roteiro_avulso=_roteiro_longo())
    pasta = resultado["pasta"]
    assert os.path.isfile(os.path.join(pasta, "short.mp4"))
    assert os.path.getsize(os.path.join(pasta, "short.mp4")) > 1000

    with open(os.path.join(pasta, "roteiro.json"), encoding="utf-8") as arquivo:
        roteiro = json.load(arquivo)
    assert roteiro["modo"] == "modelado"
    assert roteiro["referencia"] == REFERENCIA
    assert [len(c["imagens"]) for c in roteiro["cenas"]] == [2, 3, 4, 2, 3]

    with open(os.path.join(pasta, "manifesto.json"), encoding="utf-8") as arquivo:
        manifesto = json.load(arquivo)
    assert manifesto["perfil"] == "en_modelado"
    assert len(manifesto["imagens"]) == 14
    assert len(manifesto["tomadas"]) <= EN_MODELADO.limites_tomadas(resultado["dur"])[1]
    assert all(
        1.0 - 1e-6 <= t["duracao_s"] <= 6.0 + 1e-6 for t in manifesto["tomadas"])
    pngs = sorted(n for n in os.listdir(pasta) if n.startswith("imagem-"))
    assert pngs == [f"imagem-{i:02d}.png" for i in range(1, 15)]

    rel = verificar.verificar(pasta)
    assert rel["perfil"] == "en_modelado"
    checks = {c["nome"]: c for c in rel["checagens"]}
    estruturais = {"cenas", "titulo_post", "post_proprio", "abertura", "arquivos",
                   "tomadas", "tomadas_imagens", "imagem_movimento",
                   "tomada_duracao", "tomada_media", "movimentos",
                   "imagens_cenas", "duracao", "tomadas_duracao_total"}
    assert estruturais <= set(checks)
    falhas = {nome: checks[nome]["motivo"] for nome in estruturais
              if not checks[nome]["ok"]}
    assert falhas == {}, falhas
