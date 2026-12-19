"""Contrato de direcao visual por batida (E2-E4): offline, sem rede/gasto."""
from __future__ import annotations

import copy
import json

import pytest
from PIL import Image

from dramamuse import direcao_visual, remotion_m4

TOTAL = 360


def _batida(ini, fim, recorte, escala="hero", entrada="slam", comp="solo_close", sfx=None, **extra):
    b = {
        "inicio_frame": ini, "fim_frame": fim, "recorte": recorte, "apoio": [],
        "composicao": comp, "escala": escala, "entrada": entrada,
        "documento": None, "carimbo": None, "grafico": None,
        "sfx": sfx if sfx is not None else [{"arquivo": "boom.mp3", "frame": ini + 1}],
    }
    b.update(extra)
    return b


def _plano():
    recortes = [
        {"id": "narrador_menino", "prompt_sujeito": "young boy in a yellow shirt staring up",
         "prompt_suave": "young boy in a yellow shirt, calm", "ameaca": False, "pose": None,
         "aspect": "3:4", "entidade": "narrador", "fase": "base", "objetos": []},
        {"id": "primo_antes", "prompt_sujeito": "young man in a blue shirt waiting at the door",
         "prompt_suave": "young man in a blue shirt waiting", "ameaca": False, "pose": None,
         "aspect": "3:4", "entidade": "primo", "fase": "antes_da_entrega", "objetos": []},
        {"id": "primo_depois", "prompt_sujeito": "young man holding a rice cake and a phone",
         "prompt_suave": "young man holding a rice cake", "ameaca": False, "pose": None,
         "aspect": "3:4", "entidade": "primo", "fase": "apos_entrega",
         "objetos": [{"nome": "bolo", "mao": "direita"}, {"nome": "celular", "mao": "esquerda"}]},
        {"id": "vizinha_humana", "prompt_sujeito": "smiling neighbor holding a woven basket",
         "prompt_suave": "smiling neighbor holding a basket", "ameaca": True,
         "pose": "espreitando", "aspect": "3:4", "entidade": "vizinha", "fase": "humana",
         "objetos": [{"nome": "cesta", "mao": "ambas"}]},
        {"id": "vizinha_monstro", "prompt_sujeito": "tall gaunt creature lunging on a roof",
         "prompt_suave": "tall gaunt creature on a roof", "ameaca": True,
         "pose": "revelacao", "aspect": "3:4", "entidade": "vizinha", "fase": "monstro",
         "objetos": []},
        {"id": "ameaca_close", "prompt_sujeito": "gaunt face close view, hollow eyes",
         "prompt_suave": "gaunt face close view", "ameaca": True, "pose": "close_rosto",
         "aspect": "1:1", "entidade": "vizinha", "fase": "monstro", "objetos": []},
        {"id": "guardiao_preparo", "prompt_sujeito": "elderly guardian raising a whip, salt pouch",
         "prompt_suave": "elderly guardian holding a braided cord", "ameaca": False,
         "pose": None, "aspect": "3:4", "entidade": "guardiao", "fase": "base",
         "objetos": [{"nome": "chicote", "mao": "direita"}, {"nome": "sal", "mao": "esquerda"}]},
        {"id": "guardiao_contato", "prompt_sujeito": "guardian swinging the whip downward",
         "prompt_suave": "guardian swinging a cord", "ameaca": False, "pose": None,
         "aspect": "3:4", "entidade": "guardiao", "fase": "base",
         "objetos": [{"nome": "chicote", "mao": "direita"}, {"nome": "sal", "mao": "esquerda"}]},
        {"id": "cesta_objeto", "prompt_sujeito": "woven basket of rice cakes",
         "prompt_suave": "woven basket", "ameaca": False, "pose": None, "aspect": "1:1",
         "entidade": "cesta", "fase": "base", "objetos": []},
    ]
    atos = []
    layout = [
        (_batida(0, 45, "narrador_menino", comp="solo_close"),
         _batida(45, 90, "vizinha_humana", entrada="slide", comp="entrada_lateral")),
        (_batida(90, 135, "primo_antes", comp="solo_close",
                 grafico={"tipo": "contagem", "rotulos": ["UM"], "valor": 1}),
         _batida(135, 180, "guardiao_preparo", escala="apoio", entrada="drift",
                 comp="entrada_lateral")),
        (_batida(180, 225, "guardiao_contato", comp="solo_close",
                 sfx=[{"arquivo": "knock.mp3", "frame": 200}]),
         _batida(225, 270, "vizinha_monstro", entrada="slide", comp="entrada_lateral")),
        (_batida(270, 315, "ameaca_close", entrada="zoom", comp="solo_close"),
         _batida(315, 360, "vizinha_monstro", entrada="slam", comp="entrada_lateral")),
    ]
    paletas = ["noir", "paper", "crimson", "noir"]
    fundos_ato = ["telhado", "quarto", "telhado", "quarto"]
    for i, batidas in enumerate(layout):
        atos.append({
            "inicio_frame": batidas[0]["inicio_frame"], "fim_frame": batidas[-1]["fim_frame"],
            "paleta": paletas[i], "fundo_id": fundos_ato[i], "titulo": f"ATO {i + 1}",
            "batidas": list(batidas),
        })
    return {
        "ameaca_descricao": "tall gaunt neighbor creature with hollow eyes and a long tongue",
        "recortes": recortes,
        "fundos": [
            {"id": "telhado", "prompt_ambiente": "palm roof at dusk, open sky"},
            {"id": "quarto", "prompt_ambiente": "dark bedroom interior"},
        ],
        "atos": atos,
        "direcao": {
            "entidades": [
                {"id": "narrador", "papel": "narrador",
                 "ficha": "menino, pele morena, cabelo preto curto, marca na bochecha",
                 "roupa": "camiseta amarela e bermuda escura",
                 "acessorios_fixos": [], "acessorios_proibidos": ["mulher adulta", "cabelo longo"],
                 "fases": [{"nome": "base", "inicio_frame": 0, "fim_frame": TOTAL,
                            "recortes": ["narrador_menino"],
                            "objetos_permitidos": [], "objetos_proibidos": []}]},
                {"id": "primo", "papel": "coadjuvante",
                 "ficha": "rapaz de pele morena, cabelo cacheado, cicatriz na sobrancelha",
                 "roupa": "camiseta azul desbotada",
                 "acessorios_fixos": [], "acessorios_proibidos": [],
                 "fases": [
                     {"nome": "antes_da_entrega", "inicio_frame": 0, "fim_frame": 180,
                      "recortes": ["primo_antes"], "objetos_permitidos": [],
                      "objetos_proibidos": ["celular", "bolo", "dormindo"]},
                     {"nome": "apos_entrega", "inicio_frame": 180, "fim_frame": TOTAL,
                      "recortes": ["primo_depois"], "objetos_permitidos": ["bolo", "celular"],
                      "objetos_proibidos": []}]},
                {"id": "vizinha", "papel": "ameaca",
                 "ficha": "mulher vizinha de cabelo preto preso, rosto magro e olhos fundos",
                 "roupa": "blusa clara de dia; corpo alongado de noite",
                 "acessorios_fixos": [], "acessorios_proibidos": ["garra de dia"],
                 "fases": [
                     {"nome": "humana", "inicio_frame": 0, "fim_frame": 180,
                      "recortes": ["vizinha_humana"], "objetos_permitidos": ["cesta"],
                      "objetos_proibidos": ["garra", "lingua longa"]},
                     {"nome": "monstro", "inicio_frame": 180, "fim_frame": TOTAL,
                      "recortes": ["vizinha_monstro", "ameaca_close"],
                      "objetos_permitidos": [], "objetos_proibidos": ["cesta"]}]},
                {"id": "guardiao", "papel": "protagonista",
                 "ficha": "idosa de cabelo prateado em coque, sinal abaixo do olho esquerdo",
                 "roupa": "blusa creme e faixa vermelha tecida",
                 "acessorios_fixos": ["tranca de alho"], "acessorios_proibidos": [],
                 "fases": [{"nome": "base", "inicio_frame": 0, "fim_frame": TOTAL,
                            "recortes": ["guardiao_preparo", "guardiao_contato"],
                            "objetos_permitidos": ["chicote", "sal"],
                            "objetos_proibidos": []}]},
                {"id": "cesta", "papel": "objeto",
                 "ficha": "cesta tecida de bambu com bolos de arroz redondos",
                 "roupa": "", "acessorios_fixos": [], "acessorios_proibidos": [],
                 "fases": [{"nome": "base", "inicio_frame": 0, "fim_frame": TOTAL,
                            "recortes": ["cesta_objeto"],
                            "objetos_permitidos": [], "objetos_proibidos": []}]},
            ],
            "cenarios": [
                {"id": "telhado", "descricao": "telhado de palha ao entardecer",
                 "elementos_fixos": ["telhado de palha", "ceu aberto"],
                 "elementos_proibidos": ["quarto", "cama"]},
                {"id": "quarto", "descricao": "interior escuro do quarto",
                 "elementos_fixos": ["quarto", "cama"],
                 "elementos_proibidos": ["telhado de palha"]},
            ],
            "ancoras": [{
                "id": "a1", "entidade": "vizinha", "recorte": "vizinha_humana",
                "inicio_frame": 45, "fim_frame": 90,
                "trecho": "neighbor offered rice cakes",
            }],
            "gancho": {
                "id_pista": "reflexo", "entidade": "vizinha",
                "descricao": "reflexo invertido no olho, legivel no close",
                "recorte": "ameaca_close", "visibilidade": "detalhe",
                "inicio_frame": 270, "fim_frame": 315,
                "retorno": {"inicio_frame": 315, "fim_frame": 360,
                            "descricao": "o reflexo volta no plano final"},
            },
            "acoes_decisivas": [{
                "id": "chicote_sal", "verbo": "chicotear e espalhar sal",
                "entidade": "guardiao", "pose_status": "adequada",
                "preparo": {"inicio_frame": 135, "fim_frame": 180},
                "contato": {"frame": 200},
                "resultado": {"inicio_frame": 225, "fim_frame": 270},
                "sfx": {"arquivo": "knock", "frame": 200},
            }],
        },
    }


CAPTIONS = [{"startFrame": 45, "endFrame": 90, "text": "The neighbor offered rice cakes at the door"}]


def _valida(plano, **kw):
    return direcao_visual.validar_direcao_visual(
        plano, captions=CAPTIONS, total_frames=TOTAL, **kw)


def test_plano_valido_passa_nas_tres_validacoes_e_nao_muta():
    plano = _plano()
    antes = copy.deepcopy(plano)
    remotion_m4._validar_plano(plano, TOTAL)
    remotion_m4._validar_exigencias_de_historia(plano)
    _valida(plano)
    assert plano == antes  # sem chaves temporarias vazadas


def test_sem_direcao_eh_legado_mas_nova_autoria_exige():
    plano = _plano()
    del plano["direcao"]
    assert direcao_visual.eh_legado(plano)
    _valida(plano, obrigatoria=False)  # replay legado intacto
    with pytest.raises(RuntimeError, match="nova autoria sem `direcao`"):
        _valida(plano)


def test_ficha_curta_generica_e_acessorio_contraditorio():
    plano = _plano()
    e = plano["direcao"]["entidades"][0]
    e["ficha"] = "a generic figure"
    e["acessorios_fixos"] = ["bone"]
    e["acessorios_proibidos"] = ["bone"]
    with pytest.raises(RuntimeError, match="generica proibida"):
        _valida(plano)
    with pytest.raises(RuntimeError, match="ao mesmo tempo fixo e proibido"):
        _valida(plano)


def test_vizinha_monstro_antes_da_fase_e_primo_antes_da_entrega():
    plano = _plano()
    plano["atos"][0]["batidas"][1]["recorte"] = "vizinha_monstro"  # diurna ja monstro
    with pytest.raises(RuntimeError, match="fora do intervalo da fase"):
        _valida(plano)

    plano = _plano()
    rec = next(r for r in plano["recortes"] if r["id"] == "primo_antes")
    rec["objetos"] = [{"nome": "bolo", "mao": "direita"}, {"nome": "celular", "mao": "esquerda"}]
    with pytest.raises(RuntimeError, match="objeto proibido"):
        _valida(plano)

    plano = _plano()  # pose de depois (dormindo/entrega) usada antes da fase
    plano["atos"][1]["batidas"][0]["recorte"] = "primo_depois"
    with pytest.raises(RuntimeError, match="fora do intervalo da fase"):
        _valida(plano)


def test_cesta_duplicada_na_mesma_batida_e_mao_ocupada():
    plano = _plano()
    cesta = next(r for r in plano["recortes"] if r["id"] == "cesta_objeto")
    cesta["objetos"] = [{"nome": "cesta", "mao": "nenhuma"}]
    plano["atos"][0]["batidas"][1]["apoio"] = ["cesta_objeto"]
    with pytest.raises(RuntimeError, match="objeto `cesta` duplicado"):
        _valida(plano)

    plano = _plano()
    rec = next(r for r in plano["recortes"] if r["id"] == "guardiao_preparo")
    rec["objetos"] = [{"nome": "chicote", "mao": "direita"}, {"nome": "sal", "mao": "direita"}]
    with pytest.raises(RuntimeError, match="mao direita ocupada"):
        _valida(plano)


def test_reflexo_invisivel_sem_retorno_e_gancho_fora_da_batida():
    plano = _plano()
    plano["direcao"]["gancho"]["visibilidade"] = "invisivel"
    del plano["direcao"]["gancho"]["retorno"]
    with pytest.raises(RuntimeError, match="visibilidade"):
        _valida(plano)
    with pytest.raises(RuntimeError, match="sem `retorno`"):
        _valida(plano)

    plano = _plano()
    plano["direcao"]["gancho"]["inicio_frame"] = 271
    with pytest.raises(RuntimeError, match="pista fora de intervalo real"):
        _valida(plano)


def test_telhado_virar_quarto_falta_cenario_do_fundo():
    plano = _plano()
    plano["direcao"]["cenarios"] = [
        c for c in plano["direcao"]["cenarios"] if c["id"] != "quarto"
    ]
    with pytest.raises(RuntimeError, match="sem cenario fixo"):
        _valida(plano)


def test_ancora_intervalo_irreal_e_trecho_fora_da_fala():
    plano = _plano()
    plano["direcao"]["ancoras"][0]["fim_frame"] = 91
    with pytest.raises(RuntimeError, match="nao e intervalo real de batida"):
        _valida(plano)

    plano = _plano()
    plano["direcao"]["ancoras"][0]["trecho"] = "something never said here"
    with pytest.raises(RuntimeError, match="trecho nao esta na fala"):
        _valida(plano)

    plano = _plano()
    plano["direcao"]["ancoras"][0]["trecho"] = "   "
    with pytest.raises(RuntimeError, match="vazio ou ausente"):
        _valida(plano)

    plano = _plano()
    plano["direcao"]["ancoras"][0]["entidade"] = "primo"
    with pytest.raises(RuntimeError, match="nao pertence a entidade"):
        _valida(plano)


def test_chicote_e_sal_so_pose_estatica_sem_evidencia_contato():
    plano = _plano()
    acao = plano["direcao"]["acoes_decisivas"][0]
    del acao["resultado"]
    acao["sfx"] = {"arquivo": "knock", "frame": 201}  # sfx fora do contato
    with pytest.raises(RuntimeError, match="resultado sem intervalo real"):
        _valida(plano)
    with pytest.raises(RuntimeError, match="SFX de contato sem o frame"):
        _valida(plano)

    plano = _plano()  # contato sem o SFX na batida
    plano["atos"][2]["batidas"][0]["sfx"] = []
    with pytest.raises(RuntimeError, match="batida do contato sem o SFX"):
        _valida(plano)


def test_sem_pose_adequada_exige_revisao_nunca_generico():
    plano = _plano()
    plano["direcao"]["acoes_decisivas"][0]["pose_status"] = "inadequada"
    with pytest.raises(RuntimeError, match="exige revisao.*nunca figura generica"):
        _valida(plano)


def test_texto_do_contrato_resume_e2_e4():
    texto = direcao_visual.texto_contrato()
    for termo in ("ficha", "fase", "objetos", "gancho", "preparo", "contato", "SFX"):
        assert termo in texto


def test_gerar_plano_valido_uma_chamada_e_invalido_cai_na_correcao(tmp_path, monkeypatch):
    capturado = {}

    def fake_ok(mensagens, key, **kw):
        capturado["system"] = mensagens[0]["content"]
        return json.dumps(_plano()), {"finish_reason": "stop"}

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_ok)
    remotion_m4.gerar_plano_visual({"titulo": "x", "cenas": []}, CAPTIONS, TOTAL, "k", pasta=tmp_path)
    assert "DIRECTION CONTRACT" in capturado["system"]
    assert "objetos" in capturado["system"]

    ruins = _plano()
    ruins["direcao"]["acoes_decisivas"][0]["pose_status"] = "inadequada"
    respostas = iter([
        (json.dumps(ruins), {"finish_reason": "stop"}),
        (json.dumps(_plano()), {"finish_reason": "stop"}),
    ])
    chamadas = []

    def fake_seq(mensagens, key, **kw):
        chamadas.append(mensagens)
        return next(respostas)

    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", fake_seq)
    _, usos = remotion_m4.gerar_plano_visual(
        {"titulo": "x", "cenas": []}, CAPTIONS, TOTAL, "k", pasta=tmp_path)
    assert len(chamadas) == 2  # mesma chamada + 1 correcao, limites existentes
    assert [u["etapa"] for u in usos] == ["plano_visual", "plano_visual_correcao"]
    assert "exige revisao" in chamadas[1][-1]["content"]


def test_gerar_sem_direcao_na_nova_autoria_falha(tmp_path, monkeypatch):
    plano = _plano()
    del plano["direcao"]
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: (json.dumps(plano), {"finish_reason": "stop"}))
    with pytest.raises(RuntimeError, match="nova autoria sem `direcao`"):
        remotion_m4.gerar_plano_visual({"titulo": "x", "cenas": []}, [], TOTAL, "k", pasta=tmp_path)


def test_carregar_replay_legado_sem_chamar_e_com_direcao_invalida_recusa(tmp_path, monkeypatch):
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: pytest.fail("replay nao podia chamar o M4"))
    legado = _plano()
    del legado["direcao"]
    (tmp_path / "plano_visual.json").write_text(json.dumps(legado), encoding="utf-8")
    carregado, uso = remotion_m4._carregar_ou_gerar_plano(
        tmp_path, {"titulo": "x", "cenas": []}, [], TOTAL, "k")
    assert uso is None and "direcao" not in carregado

    ruim = _plano()
    ruim["direcao"]["gancho"]["visibilidade"] = "invisivel"
    (tmp_path / "plano_visual.json").write_text(json.dumps(ruim), encoding="utf-8")
    with pytest.raises(RuntimeError, match="visibilidade"):
        remotion_m4._carregar_ou_gerar_plano(
            tmp_path, {"titulo": "x", "cenas": []}, CAPTIONS, TOTAL, "k")


def test_preparar_checa_antes_do_gasto_e_persiste_sem_residuos(tmp_path, monkeypatch):
    chamadas = []

    def fake_gerar(prompt, destino, aspect, **kw):
        chamadas.append(destino.name)
        return False

    monkeypatch.setattr(remotion_m4, "_tentar_gerar_imagem", fake_gerar)
    ruim = _plano()
    ruim["atos"][0]["batidas"][1]["recorte"] = "vizinha_monstro"
    with pytest.raises(RuntimeError, match="fora do intervalo da fase"):
        remotion_m4.preparar_assets_plano_visual(tmp_path / "ep", ruim, tmp_path / "pub")
    assert chamadas == []  # nenhuma imagem pedida: checagem antes do gasto

    def gerar_ok(prompt, destino, aspect, **kw):
        destino = remotion_m4.Path(destino)
        if destino.name.startswith("recorte-"):
            im = Image.new("RGB", (64, 64), (255, 255, 255))
            for x in range(16, 48):
                for y in range(16, 48):
                    im.putpixel((x, y), (30, 18, 12))
            im.save(destino)
        else:
            Image.new("RGB", (72, 128), (12, 10, 8)).save(destino)
        return True

    monkeypatch.setattr(remotion_m4, "_tentar_gerar_imagem", gerar_ok)
    monkeypatch.setattr(remotion_m4, "_recorte_fundo_modo", lambda: "local")
    pasta = tmp_path / "ep2"
    manifest, _ = remotion_m4.preparar_assets_plano_visual(
        pasta, _plano(), tmp_path / "pub2")
    assert manifest
    salvo = json.loads((pasta / "plano_visual.json").read_text(encoding="utf-8"))
    assert "_permitidos_norm" not in json.dumps(salvo)
    _valida(salvo)


def test_plano_efetivo_apos_substituicao_e_revalidado(tmp_path):
    plano = _plano()
    # Substituicao hipotetica pos-descarte: monstro assume batida diurna.
    plano["atos"][0]["batidas"][1]["recorte"] = "vizinha_monstro"
    with pytest.raises(RuntimeError, match="fora do intervalo da fase"):
        direcao_visual.validar_direcao_visual(
            plano, total_frames=TOTAL, obrigatoria=False, apos_descarte=True)


def test_modo_modelado_sem_e1_usa_o_mesmo_contrato(tmp_path, monkeypatch):
    # O contrato vive no caminho M4 (Dossie incl. modelado), nao no E1:
    # basta o plano valido do M4, roteiro marcado como modelado.
    monkeypatch.setattr(
        remotion_m4, "_chamar_m4_api",
        lambda *a, **k: (json.dumps(_plano()), {"finish_reason": "stop"}))
    roteiro = {"titulo": "x", "modo": "modelado", "cenas": []}
    plano, _ = remotion_m4.gerar_plano_visual(roteiro, CAPTIONS, TOTAL, "k", pasta=tmp_path)
    assert plano["direcao"]["gancho"]["id_pista"] == "reflexo"


def test_dry_run_continua_bloqueado():
    with pytest.raises(RuntimeError, match="desabilitado em dry_run"):
        remotion_m4.montar_remotion_m4(
            "pasta", {}, [], "a.mp3", "l.srt", "saida.mp4", dry_run=True)
