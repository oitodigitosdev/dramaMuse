"""Acervo de imagens xilogravura: estilo, versões, consulta, CLI e Runware mockado."""
import io
import json
from pathlib import Path

import pytest
import requests
from PIL import Image

from dramamuse import acervo_imagens as acervo
from dramamuse import estilo_xilogravura as estilo

FIXTURE = Path(__file__).parent / "fixtures" / "roteiro_seu_naldo.json"


def resposta(corpo=None, content=b"", status=200):
    r = requests.Response()
    r.status_code = status
    r.url = "https://fixture.invalid"
    r.json = lambda: corpo
    r._content = content
    return r


def jpeg():
    out = io.BytesIO()
    Image.new("RGB", (3, 5)).save(out, format="JPEG")
    return out.getvalue()


def roteiro():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def arte(tmp_path, nome="arte.jpg", cor=(10, 10, 10)):
    destino = tmp_path / nome
    Image.new("RGB", (8, 8), cor).save(destino, format="JPEG")
    return destino


# --- estilo travado -------------------------------------------------------

def test_prompt_final_literal_idempotente_e_sem_ponto_duplicado():
    assert estilo.prompt_final("Seu Naldo no corredor") == (
        "Seu Naldo no corredor. Style: dark woodcut print, linocut engraving, "
        "high contrast black and off-white with deep red accent, carved line texture")
    primeira = estilo.prompt_final("a caixa empoeirada.")
    assert ". ." not in primeira and ".." not in primeira
    assert estilo.prompt_final(primeira) == primeira
    assert estilo.prompt_final("") == ""


def test_seed_por_versao_e_constantes():
    assert (estilo.MODELO, estilo.SEED_BASE, estilo.LARGURA, estilo.ALTURA) == (
        "runware:400@2", 4242, 768, 1344)
    assert (estilo.seed_para(1), estilo.seed_para(2)) == (4242, 4243)
    assert len({estilo.seed_para(v) for v in range(1, 6)}) == 5


# --- acervo ---------------------------------------------------------------

def necessidade(descricao="caixa 402 no balcao", **campos):
    return acervo.Necessidade(descricao=descricao, **campos)


def test_proposta_nunca_sobrescreve(tmp_path):
    pedido = necessidade()
    v1 = acervo.registrar_proposta(pedido, arte(tmp_path, "a.jpg"), raiz=tmp_path,
                                   prompt="p1", seed=4242, modelo="mock")
    v2 = acervo.registrar_proposta(pedido, arte(tmp_path, "b.jpg", (200, 0, 0)),
                                   raiz=tmp_path, prompt="p2", seed=4243, modelo="mock")
    assert (v1["versao"], v2["versao"], v1["arquivo"], v2["arquivo"]) == (
        1, 2, f"imagens/{pedido.chave}/v001.jpg", f"imagens/{pedido.chave}/v002.jpg")
    assert (tmp_path / v1["arquivo"]).read_bytes() != (tmp_path / v2["arquivo"]).read_bytes()
    with pytest.raises(RuntimeError, match="proxima"):
        acervo.registrar_proposta(pedido, arte(tmp_path, "c.jpg"), raiz=tmp_path,
                                  versao=1)
    assert len(acervo.carregar(tmp_path)) == 2


def test_sha256_divergente_recusado(tmp_path):
    entrada = acervo.registrar_proposta(necessidade(), arte(tmp_path), raiz=tmp_path)
    (tmp_path / entrada["arquivo"]).write_bytes(b"outra imagem")
    with pytest.raises(ValueError, match="sha256"):
        acervo.carregar(tmp_path)


def test_arquivo_fora_da_raiz_recusado(tmp_path):
    raiz = tmp_path / "acervo"
    raiz.mkdir()
    (raiz / "indice.json").write_text(json.dumps({"schema": 1, "assets": [{
        "id": "x", "versao": 1, "status": "aprovada", "arquivo": "../fora.jpg",
        "sha256": "0" * 64}]}))
    (tmp_path / "fora.jpg").write_bytes(b"x")
    with pytest.raises(ValueError, match="fora da raiz"):
        acervo.carregar(raiz)


def test_buscar_so_aprovada_maior_versao_e_campos_batem(tmp_path):
    pedido = necessidade("Dalva no corredor", personagem="dalva", emocao="medo")
    acervo.registrar_proposta(pedido, arte(tmp_path, "a.jpg"), raiz=tmp_path)
    assert acervo.buscar(pedido, tmp_path) is None
    acervo.aprovar(pedido.chave, 1, raiz=tmp_path)
    assert acervo.buscar(pedido, tmp_path)["versao"] == 1
    assert acervo.buscar(necessidade("Dalva no corredor", personagem="dalva",
                                     emocao="raiva"), tmp_path) is None
    acervo.registrar_proposta(pedido, arte(tmp_path, "b.jpg", (1, 2, 3)), raiz=tmp_path)
    assert acervo.buscar(pedido, tmp_path)["versao"] == 1  # v2 ainda e proposta
    acervo.aprovar(pedido.chave, 2, raiz=tmp_path)
    assert acervo.buscar(pedido, tmp_path)["versao"] == 2


def test_rejeitada_nunca_e_devolvida(tmp_path):
    pedido = necessidade("porta lacrada")
    acervo.registrar_proposta(pedido, arte(tmp_path), raiz=tmp_path)
    acervo.rejeitar(pedido.chave, 1, raiz=tmp_path)
    assert acervo.buscar(pedido, tmp_path) is None
    assert acervo.carregar(tmp_path)[0]["status"] == "rejeitada"


# --- roteiro -> pedidos ---------------------------------------------------

def test_pedidos_le_prompt_imagem_e_tomadas():
    pedidos = acervo.pedidos_do_roteiro(roteiro())
    assert len(pedidos) == 3
    assert pedidos[0].descricao.startswith("cinematic dark horror")
    assert pedidos[1].props == ["caixa de papelao", "fita adesiva"]
    assert pedidos[1].emocao == "tensao"
    assert (pedidos[2].personagem, pedidos[2].pose) == ("dalva", "de frente para a porta")


def test_pedidos_filtram_por_cena():
    pedidos = acervo.pedidos_do_roteiro(roteiro(), cena=1)
    assert len(pedidos) == 1
    with pytest.raises(ValueError, match="fora do roteiro"):
        acervo.pedidos_do_roteiro(roteiro(), cena=9)


def test_so_slot_sem_referencia_aguarda(tmp_path):
    pedidos = acervo.pedidos_do_roteiro(roteiro(), cena=2)
    assert [acervo.aguarda_referencia(p, tmp_path) for p in pedidos] == [False, True]
    plano = acervo.planejar(roteiro(), cena=2, raiz=tmp_path, gerar=True)
    assert [p["personagem"] for p in plano["aguarda_referencia"]] == ["dalva"]
    assert not (tmp_path / "imagens" / pedidos[1].chave).exists()
    assert acervo.REFERENCIAS["dalva"] is None


def test_personagem_fora_das_referencias_e_gerado(tmp_path):
    plano = acervo.planejar(roteiro(), cena=1, raiz=tmp_path, gerar=True)
    assert plano["gerado"][0]["chave"] == "seu-naldo"
    assert not plano["aguarda_referencia"]


# --- CLI ponta a ponta ----------------------------------------------------

def planejar(tmp_path, capsys, *extra):
    codigo = acervo.main(["planejar", str(FIXTURE), "--cena", "1",
                          "--acervo", str(tmp_path), *extra])
    assert codigo == 0
    return json.loads(capsys.readouterr().out)


def test_cli_mock_nao_paga_duas_vezes(tmp_path, capsys, monkeypatch):
    primeiro = planejar(tmp_path, capsys, "--gerar", "--gerador", "mock")
    assert primeiro["faltando"] and primeiro["gerado"]
    assert primeiro["gerado"][0]["custo_usd"] == 0.0
    segunda = planejar(tmp_path, capsys, "--gerar", "--gerador", "mock")
    assert segunda["proposta_pendente"] and not segunda["gerado"]
    chave = segunda["proposta_pendente"][0]["chave"]
    assert acervo.main(["aprovar", chave, "1", "--acervo", str(tmp_path)]) == 0
    capsys.readouterr()
    monkeypatch.setattr(acervo, "_gerar_arte", lambda *a, **k: pytest.fail("gerou de novo"))
    terceira = planejar(tmp_path, capsys, "--gerar", "--gerador", "mock")
    assert terceira["reaproveitado"][0]["arquivo"] == f"imagens/{chave}/v001.jpg"
    assert not terceira["gerado"]


def test_cli_runware_payload_e_custo(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.delenv("RUNWARE_MODEL", raising=False)
    monkeypatch.setattr(requests.sessions.Session, "request",
                        lambda *a, **k: pytest.fail("rede externa proibida"))
    pedidos = []

    def post(url, **kwargs):
        pedidos.append((url, kwargs))
        return resposta({"data": [{"imageURL": "https://fixture.invalid/arte.jpg",
                                   "cost": 0.03}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=jpeg()))
    plano = planejar(tmp_path, capsys, "--gerar", "--gerador", "runware",
                     "--confirmo-custo")
    assert plano["gerado"] and plano["custo_usd"] == 0.03
    assert len(pedidos) == 1 and not plano["teto_atingido"]
    payload = pedidos[0][1]["json"][0]
    assert payload["model"] == "runware:400@2"
    assert payload["seed"] == 4242
    assert (payload["width"], payload["height"]) == (768, 1344)
    assert payload["includeCost"] is True
    assert payload["positivePrompt"].endswith(f"Style: {estilo.ESTILO}")
    assert pedidos[0][1]["headers"]["Authorization"].startswith("Bearer ")
    entrada = acervo.carregar(tmp_path)[0]
    assert entrada["custo_usd"] == 0.03
    assert (entrada["estilo"], entrada["modelo"]) == ("xilogravura-sombria", "runware:400@2")
    assert entrada["seed"] == 4242


@pytest.mark.parametrize("teto,custo,chamadas", [
    ("0.0005", 0.03, 0),    # a estimativa da 1a imagem ja passa do teto: nao chama
    ("0.001", 0.0004, 1),   # a proxima chamada passaria do teto: para no acumulado
    ("0.00185", 0.001, 1),  # a proxima reserva acompanha o maior custo observado
])
def test_runware_respeita_teto_antes_da_chamada_paga(tmp_path, capsys, monkeypatch,
                                                     teto, custo, chamadas):
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    pedidos = []

    def post(*args, **kwargs):
        pedidos.append(kwargs)
        return resposta({"data": [{"imageURL": "https://fixture.invalid/arte.jpg",
                                    "cost": custo}]})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=jpeg()))
    assert acervo.main(["planejar", str(FIXTURE), "--acervo", str(tmp_path), "--gerar",
                        "--gerador", "runware", "--confirmo-custo",
                        "--teto-usd", teto]) == 0
    plano = json.loads(capsys.readouterr().out)
    assert len(acervo.carregar(tmp_path)) == chamadas == len(plano["gerado"])
    assert len(pedidos) == chamadas
    assert len(plano["teto_atingido"]) == 2 - chamadas


@pytest.mark.parametrize("teto", [float("nan"), float("inf"), -float("inf"), 0.0, -1.0])
def test_planejar_recusa_teto_invalido_antes_de_efeitos(tmp_path, monkeypatch, teto):
    raiz = tmp_path / "acervo"
    monkeypatch.setattr(acervo, "_trava", lambda *a: pytest.fail("abriu trava"))
    monkeypatch.setattr(acervo, "_gerar_arte", lambda *a, **k: pytest.fail("chamou gerador"))
    with pytest.raises(ValueError, match="finito e positivo"):
        acervo.planejar(roteiro(), raiz=raiz, gerar=True, gerador="runware", teto_usd=teto)
    assert not raiz.exists()


@pytest.mark.parametrize("teto", ["nan", "inf", "-inf", "0", "-1"])
def test_cli_recusa_teto_invalido_antes_de_ler_roteiro(tmp_path, capsys, monkeypatch, teto):
    raiz = tmp_path / "acervo"
    monkeypatch.setattr(acervo, "_gerar_arte", lambda *a, **k: pytest.fail("chamou gerador"))
    codigo = acervo.main(["planejar", str(tmp_path / "inexistente.json"),
                          "--acervo", str(raiz), "--gerar", "--gerador", "runware",
                          "--confirmo-custo", f"--teto-usd={teto}"])
    assert codigo == 1
    assert "finito e positivo" in capsys.readouterr().err
    assert not raiz.exists()


def test_cli_runware_exige_confirmo_custo(tmp_path, capsys):
    codigo = acervo.main(["planejar", str(FIXTURE), "--cena", "1",
                          "--acervo", str(tmp_path), "--gerar", "--gerador", "runware"])
    assert codigo == 1
    assert "--confirmo-custo" in capsys.readouterr().err
    assert acervo.carregar(tmp_path) == []


def test_cli_runware_nao_cai_para_minimax(tmp_path, capsys, monkeypatch):
    from dramamuse import minimax
    monkeypatch.setenv("RUNWARE_API_KEY", "runware-fixture")
    monkeypatch.setattr(requests, "post", lambda *a, **k: resposta(status=503))
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda *a, **k: pytest.fail("fallback proibido"))
    codigo = acervo.main(["planejar", str(FIXTURE), "--cena", "1",
                          "--acervo", str(tmp_path), "--gerar", "--gerador", "runware",
                          "--confirmo-custo"])
    assert codigo == 1
    assert acervo.carregar(tmp_path) == []


def test_falha_no_indice_permite_nova_tentativa(tmp_path, monkeypatch):
    pedido = necessidade()
    origem = arte(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(acervo, "_gravar_indice", lambda *args: (_ for _ in ()).throw(OSError("disco")))
        with pytest.raises(OSError, match="disco"):
            acervo.registrar_proposta(pedido, origem, raiz=tmp_path)
    assert acervo.carregar(tmp_path) == []
    assert acervo.registrar_proposta(pedido, origem, raiz=tmp_path)["versao"] == 1


def test_reaproveita_variantes_de_acentos_e_maiusculas(tmp_path):
    pedido = necessidade(personagem="João", emocao="Tensão", pose="Em pé", cenario="Porão")
    acervo.registrar_proposta(pedido, arte(tmp_path), raiz=tmp_path)
    acervo.aprovar(pedido.chave, 1, raiz=tmp_path)
    variante = necessidade(personagem="joao", emocao="tensao", pose="em pe", cenario="porao")
    assert acervo.buscar(variante, tmp_path)["versao"] == 1


def test_planejamentos_concorrentes_geram_uma_unica_proposta(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    iniciou, liberar = Event(), Event()
    chamadas = []

    def gerar(pedido, versao, gerador, destino):
        chamadas.append(versao)
        iniciou.set()
        assert liberar.wait(5)
        Path(destino).write_bytes(b"arte simulada")
        return "simulado", 0.0

    monkeypatch.setattr(acervo, "_gerar_arte", gerar)
    roteiro_simples = {"cenas": [{"prompt_imagem": "corredor vazio"}]}
    with ThreadPoolExecutor(max_workers=2) as executor:
        primeiro = executor.submit(acervo.planejar, roteiro_simples, raiz=tmp_path, gerar=True)
        assert iniciou.wait(5)
        segundo = executor.submit(acervo.planejar, roteiro_simples, raiz=tmp_path, gerar=True)
        import time
        time.sleep(0.2)
        liberar.set()
        planos = [primeiro.result(), segundo.result()]
    assert chamadas == [1]
    assert sum(len(p["gerado"]) for p in planos) == 1
    assert sum(len(p["proposta_pendente"]) for p in planos) == 1


def test_roteiro_aceita_strings_e_objetos():
    pedidos = acervo.pedidos_do_roteiro({"cenas": [{"imagens": [
        "uma estrada", {"descricao": "uma porta"}]}]})
    assert [p.descricao for p in pedidos] == ["uma estrada", "uma porta"]


def test_referencia_canonica_aprovada_e_enviada_ao_runware(tmp_path, monkeypatch):
    import base64
    pedido = necessidade("retrato de Dalva", personagem="dalva")
    ref = acervo.registrar_proposta(pedido, arte(tmp_path), raiz=tmp_path)
    indice = json.loads((tmp_path / "indice.json").read_text())
    indice["assets"][0]["tipo"] = "referencia_canonica_rosto"
    (tmp_path / "indice.json").write_text(json.dumps(indice))
    acervo.aprovar(ref["id"], ref["versao"], raiz=tmp_path)
    imagem = (tmp_path / ref["arquivo"]).read_bytes()
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    payloads = []
    def post(url, **kwargs):
        payloads.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/a", "cost": 0.00078}]})
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=jpeg()))
    roteiro_dalva = {"cenas": [{"imagens": [{"descricao": "Dalva na porta", "personagens": ["dalva"], "pose": "porta"}]}]}
    plano = acervo.planejar(roteiro_dalva, raiz=tmp_path, gerar=True, gerador="runware")
    assert not plano["aguarda_referencia"]
    assert payloads[0]["inputs"]["referenceImages"] == ["data:image/jpeg;base64," + base64.b64encode(imagem).decode()]


def test_runware_sem_custo_falha_antes_de_nova_chamada(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    chamadas = []
    def post(url, **kwargs):
        chamadas.append(kwargs)
        return resposta({"data": [{"imageURL": "https://fixture.invalid/a"}]})
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=jpeg()))
    with pytest.raises(RuntimeError, match="custo"):
        acervo.planejar({"cenas": [{"imagens": ["um", "dois"]}]}, raiz=tmp_path, gerar=True, gerador="runware")
    assert len(chamadas) == 1
    entradas = acervo.carregar(tmp_path)
    assert len(entradas) == 1 and entradas[0]["custo_usd"] is None
    assert (tmp_path / entradas[0]["arquivo"]).read_bytes() == jpeg()
    plano = acervo.planejar({"cenas": [{"imagens": ["um"]}]}, raiz=tmp_path,
                            gerar=True, gerador="runware")
    assert len(plano["proposta_pendente"]) == 1
    assert len(chamadas) == 1


def test_retrato_nao_e_cena_e_cenas_sem_pose_nao_colidem(tmp_path, monkeypatch):
    import base64
    pedido = necessidade("retrato", personagem="dalva")
    acervo.registrar_proposta(pedido, arte(tmp_path, "v1.jpg"), raiz=tmp_path)
    acervo.rejeitar("dalva", 1, raiz=tmp_path)
    ref = acervo.registrar_proposta(pedido, arte(tmp_path, "v2.jpg"), raiz=tmp_path)
    indice = json.loads((tmp_path / "indice.json").read_text())
    indice["assets"][1]["tipo"] = "referencia_canonica_rosto"
    (tmp_path / "indice.json").write_text(json.dumps(indice))
    acervo.aprovar("dalva", 2, raiz=tmp_path)
    cena = {"descricao": "Dalva abre a porta", "personagens": ["dalva"]}
    outra = {"descricao": "Dalva fecha a janela", "personagens": ["dalva"]}
    roteiro_dalva = {"cenas": [{"imagens": [cena, outra]}]}
    pedido_cena = acervo.pedidos_do_roteiro(roteiro_dalva)[0]
    assert acervo.buscar(pedido_cena, tmp_path) is None
    plano = acervo.planejar(roteiro_dalva, raiz=tmp_path)
    assert len(plano["faltando"]) == 2
    assert all(item["referencia"] == "imagens/dalva/v002.jpg" for item in plano["faltando"])
    payloads = []
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture")
    def post(url, **kwargs):
        payloads.append(kwargs["json"][0])
        return resposta({"data": [{"imageURL": "https://fixture.invalid/a", "cost": 0.00078}]})
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta(content=jpeg()))
    plano = acervo.planejar(roteiro_dalva, raiz=tmp_path, gerar=True, gerador="runware")
    assert len(plano["gerado"]) == 2
    imagem = (tmp_path / ref["arquivo"]).read_bytes()
    assert all(p["inputs"]["referenceImages"] == ["data:image/jpeg;base64," + base64.b64encode(imagem).decode()] for p in payloads)


def test_referencia_canonica_pendente_nao_bloqueia_cena(tmp_path):
    pedido = necessidade("cena", personagem="dalva")
    acervo.registrar_proposta(pedido, arte(tmp_path), raiz=tmp_path)
    indice = json.loads((tmp_path / "indice.json").read_text())
    indice["assets"][0]["tipo"] = "referencia_canonica_corpo"
    (tmp_path / "indice.json").write_text(json.dumps(indice))
    assert acervo.propostas_pendentes(pedido, tmp_path) == []
