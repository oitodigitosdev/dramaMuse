"""Estilo 2D de suspense juvenil, defeitos concretos e fundo alfa no juiz."""
import base64
import io
import importlib.util
import json
from pathlib import Path

from PIL import Image

from dramamuse import qa_estilo

RAIZ = Path(__file__).resolve().parents[1]


def _piloto():
    spec = importlib.util.spec_from_file_location(
        "piloto_recortes_estilo", RAIZ / "scripts" / "piloto_recortes.py")
    modulo = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(modulo)
    return modulo


def test_prefixos_e_template_sem_termos_infantis_e_com_suspense():
    piloto = _piloto()
    config = piloto.carregar_template(RAIZ / "piloto" / "template_animado.json")
    prompts = {
        "recorte": piloto.PREFIXO_RECORTE,
        "monstro": piloto.PREFIXO_RECORTE_MONSTRO,
        "objeto": piloto.PREFIXO_RECORTE_OBJETO,
        "animal": piloto.PREFIXO_RECORTE_ANIMAL,
    }
    prompts.update({f"template_{k}": v for k, v in
                    config["prompt_estilo"].items()
                    if k in ("recorte", "recorte_monstro", "recorte_objeto")})
    for nome, texto in prompts.items():
        baixo = texto.lower()
        for proibido in ("children", "chibi", "cartoon", "soft shadow",
                         "one shade", "big head"):
            assert proibido not in baixo, (nome, proibido)
        for exigido in ("2d graphic", "thick uniform black outline",
                        "cel shading", "no shadows", "no base", "no ground"):
            assert exigido in baixo, (nome, exigido)
    assert "teen suspense" in piloto.PREFIXO_RECORTE.lower()
    assert "strict coherent anatomy" in piloto.PREFIXO_RECORTE.lower()
    assert "menacing" in piloto.PREFIXO_RECORTE_MONSTRO.lower()
    assert "no anthropomorphic" in piloto.PREFIXO_RECORTE_MONSTRO.lower()
    assert "not anthropomorphized" in piloto.PREFIXO_RECORTE_OBJETO.lower()
    assert all("no shadows" in piloto._reforco_estilo(
        {"papel": p}).lower() for p in ("personagem", "monstro", "objeto", "animal"))


def test_juiz_avalia_anatomia_bracos_sombra_sujeito_e_estilo():
    prompt = qa_estilo.montar_prompt("a tall shadow monster")
    baixo = prompt.lower()
    for termo in ("anatomia", "bracos", "sombra", "corresponde_ao_sujeito",
                  "estilo", "a tall shadow monster", "neutral gray"):
        assert termo in baixo
    for proibido in ("children", "chibi", "proporcao_cartoon"):
        assert proibido not in baixo
    assert "no cast shadow" in baixo and "no base" in baixo and "no ground" in baixo


def test_fundo_alfa_vira_cinza_neutro_e_nao_preto(tmp_path):
    caminho = tmp_path / "alfa.png"
    Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(caminho)
    dados = base64.b64decode(qa_estilo._imagem_b64(caminho))
    with Image.open(io.BytesIO(dados)) as imagem:
        r, g, b = imagem.convert("RGB").getpixel((5, 5))
    assert 110 <= r <= 145 and 110 <= g <= 145 and 110 <= b <= 145


def test_avaliar_devolve_campos_novos_e_compatibilidade_com_antigos(tmp_path,
                                                                   monkeypatch):
    img = tmp_path / "a.png"
    ref = tmp_path / "r.png"
    Image.new("RGB", (16, 16), (10, 20, 30)).save(img)
    Image.new("RGB", (16, 16), (10, 20, 30)).save(ref)
    monkeypatch.setattr(qa_estilo, "chave_gemini", lambda: "chave-teste")
    conteudo = json.dumps({
        "anatomia": True, "bracos": False, "sombra": False,
        "corresponde_ao_sujeito": True, "estilo": True, "nota": 8,
        "motivo": "braço extra e sombra no chão",
    })

    class Resposta:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": conteudo}]}}]}

    vistos = []

    def postar(url, **kwargs):
        vistos.append(kwargs["json"])
        return Resposta()

    resultado = qa_estilo.avaliar(img, ref, postar=postar, sujeito="monster")
    assert resultado["nota"] == 8.0
    assert resultado["anatomia"] is True
    assert resultado["bracos"] is False
    assert resultado["sombra"] is False
    assert resultado["sem_sombra"] is False
    assert resultado["corresponde_ao_sujeito"] is True
    assert resultado["estilo"] is True
    assert "monster" in vistos[0]["contents"][0]["parts"][-1]["text"]


def _estado():
    return {"chamadas": 0, "avisos": [], "indisponivel": False,
            "teto_avisado": False, "referencia_avisada": False}


def _mascote(tmp_path):
    pasta = tmp_path / "mascote"
    pasta.mkdir()
    (pasta / f"{_piloto().MASCOTE_REFERENCIA}.png").write_bytes(b"png")
    return pasta


def _imagem(destino, cor=(30, 60, 90)):
    Image.new("RGB", (32, 32), cor).save(destino, "PNG")


def test_regeneracao_com_defeito_concreto_nao_e_aprovada(tmp_path):
    piloto = _piloto()
    mascote = _mascote(tmp_path)
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    _imagem(caminho, (10, 10, 10))
    original = caminho.read_bytes()
    estado = _estado()
    asset = {"id": "avo", "tipo": "recorte", "papel": "personagem",
             "sujeito": "an old woman"}
    juiz_chamadas = []

    def gerar(prompt, destino, aspect):
        _imagem(destino, (200, 0, 0))
        return True

    def juiz(imagem, referencia):
        juiz_chamadas.append(1)
        if len(juiz_chamadas) == 1:
            return {"nota": 9, "anatomia": False, "bracos": True}
        return {"nota": 9, "bracos": False, "anatomia": True}

    veredito = piloto._qa_estilo_do_recorte(
        asset, caminho, raws, None, gerar, juiz, estado, mascote,
        orcamento={"teto_imagens": piloto.MAX_IMAGENS, "obrigatorias": 1,
                   "regeneradas": 0})
    assert len(juiz_chamadas) == 2
    assert veredito["nota"] == 9
    assert veredito["defeito"] is True
    assert caminho.read_bytes() == original, "primeira imagem restaurada"
    assert any("defeito concreto" in a for a in estado["avisos"])
    assert piloto._juiz_aprovou({"nota": 9, "bracos": False}) is False


def test_nota_baixa_na_regeneracao_restaura_a_primeira_imagem(tmp_path):
    piloto = _piloto()
    mascote = _mascote(tmp_path)
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    _imagem(caminho, (10, 10, 10))
    original = caminho.read_bytes()
    estado = _estado()
    notas = iter([4, 5])

    def gerar(prompt, destino, aspect):
        _imagem(destino, (200, 0, 0))
        return True

    veredito = piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "an old woman"}, caminho, raws, None, gerar,
        lambda *a, **k: {"nota": next(notas)}, estado, mascote,
        orcamento={"teto_imagens": piloto.MAX_IMAGENS, "obrigatorias": 1,
                   "regeneradas": 0})
    assert veredito["nota"] == 4
    assert veredito["regenerado"] is True
    assert caminho.read_bytes() == original
    assert any("abaixo do mínimo após reforço" in a for a in estado["avisos"])


def test_mock_antigo_so_com_nota_continua_aprovando(tmp_path):
    piloto = _piloto()
    mascote = _mascote(tmp_path)
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    _imagem(caminho)
    estado = _estado()
    veredito = piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "an old woman"}, caminho, raws, None,
        lambda *a: (_ for _ in ()).throw(AssertionError("gerou")),
        lambda imagem, referencia: {"nota": 9}, estado, mascote)
    assert veredito["nota"] == 9
    assert veredito["regenerado"] is False
    assert veredito["defeito"] is False


def test_objeto_negativo_nao_antropomorfiza_e_nao_mexe_em_fundo():
    piloto = _piloto()
    objeto = {"id": "saco", "tipo": "recorte", "papel": "objeto",
              "sujeito": "a burlap sack"}
    prompt = piloto.prompt_do_asset(objeto)
    assert "no face" in prompt and "no eyes" in prompt and "no arms" in prompt
    fundo = {"id": "plan", "tipo": "fundo", "papel": "fundo",
             "sujeito": "an empty field at night"}
    prompt_fundo = piloto.prompt_do_asset(fundo)
    assert "no ground" not in prompt_fundo and "no shadows" not in prompt_fundo
