"""Piloto do template T4 "atlas": roteiro, props, cenas e tsc — tudo offline.

Nada aqui usa rede nem chama geracao paga: o fluxo roda em `--dry-run` e para no
`--so-props` (o render pesado roda noutra maquina).
"""
import copy
import importlib.util
import json
import socket
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest
from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_atlas.py"
ROTEIRO = RAIZ / "piloto" / "atlas_exemplo.json"
KIT = RAIZ / "src" / "dramamuse" / "remotion_kit"
TSCONFIG = KIT / "tsconfig.atlas.json"
TSC = KIT / "node_modules" / ".bin" / "tsc"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_atlas", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


atlas = _carregar_modulo()


def _roteiro() -> dict:
    return atlas.carregar_roteiro(ROTEIRO)


@pytest.fixture()
def offline(monkeypatch):
    """Qualquer tentativa de rede ou de geracao real estoura o teste."""
    def sem_rede(*args, **kwargs):
        raise AssertionError("dry-run nao pode usar rede")

    monkeypatch.setattr(socket, "socket", sem_rede)
    monkeypatch.setattr(socket, "create_connection", sem_rede)
    monkeypatch.setattr(atlas, "_sintetizar_edge", sem_rede)
    monkeypatch.setattr(atlas, "_gerar_silhueta_real", sem_rede)
    return True


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    saida = tmp_path_factory.mktemp("atlas")
    resumo = atlas.executar(ROTEIRO, saida, dry_run=True, so_props=True)
    props = json.loads((saida / "props.json").read_text(encoding="utf-8"))
    return saida, props, resumo


# --------------------------------------------------------------------------
# roteiro
# --------------------------------------------------------------------------
def test_roteiro_exemplo_valido():
    roteiro = _roteiro()
    atlas.validar_roteiro(roteiro)
    assert 150 <= atlas.contar_palavras(roteiro) <= 220
    assert 2 <= len(roteiro["bandeira"]["faixas"]) <= 3
    assert roteiro["bandeira"]["orientacao"] in atlas.ORIENTACOES_VALIDAS
    tipos = [f["tipo"] for f in roteiro["falas"]]
    assert tipos[0] == "abertura" and tipos[-1] == "fecho"
    assert tipos.count("sinal") >= 1
    assert tipos.count("ordem") >= 1
    assert 3 <= tipos.count("lenda") <= 5
    assert roteiro["ordem"] == roteiro["ordem"].upper()
    # a lenda de dominio publico do piloto: som fraco = criatura ao lado
    assert "tik-tik" in roteiro["sinal"].lower()
    assert "faint" in " ".join(f["fala"] for f in roteiro["falas"]).lower()


def _mutar(caminho, valor):
    roteiro = _roteiro()
    alvo = roteiro
    for chave in caminho[:-1]:
        alvo = alvo[chave]
    alvo[caminho[-1]] = valor
    return roteiro


@pytest.mark.parametrize(
    ("caminho", "valor", "trecho"),
    [
        (("pais",), "", "pais"),
        (("sinal",), "   ", "sinal"),
        (("ordem",), "Run and never look back", "CAIXA ALTA"),
        (("ordem",), "WALK SLOWLY", "nao diz"),
        (("bandeira", "faixas"), ["#0038a8"], "2 ou 3"),
        (("bandeira", "faixas"), ["#0038a8", "#ce1126", "#ffffff", "#000000"], "2 ou 3"),
        (("bandeira", "faixas"), ["#0038a8", "azul"], "#rrggbb"),
        (("bandeira", "orientacao"), "diagonal", "orientacao"),
        (("falas", 0, "tipo"), "lenda", "abertura"),
        (("falas", -1, "tipo"), "lenda", "fecho"),
        (("falas", 2, "tipo"), "pausa", "tipo invalido"),
        (("falas", 1, "silhuetas"), ["fantasma"], "inexistente"),
        (("silhuetas", 1, "id"), "tiktik", "repetida"),
        (("silhuetas", 0, "sujeito"), "  ", "sujeito"),
        (("falas",), [], "sem `falas`"),
    ],
)
def test_roteiro_invalido_falha(caminho, valor, trecho):
    roteiro = _mutar(caminho, valor)
    with pytest.raises(ValueError, match=trecho):
        atlas.validar_roteiro(roteiro)


def test_lenda_com_menos_de_tres_beats_falha():
    roteiro = _roteiro()
    vistos = 0
    falas = []
    for fala in roteiro["falas"]:
        if fala["tipo"] == "lenda":
            vistos += 1
            if vistos > 2:
                continue
        falas.append(fala)
    roteiro["falas"] = falas
    with pytest.raises(ValueError, match="3 a 5 beats"):
        atlas.validar_roteiro(roteiro)


def test_narracao_curta_demais_falha():
    roteiro = _roteiro()
    for fala in roteiro["falas"]:
        fala["fala"] = "Curta."
    with pytest.raises(ValueError, match="palavras"):
        atlas.validar_roteiro(roteiro)


def test_palavras_do_roteiro_sao_contadas():
    roteiro = _roteiro()
    esperado = sum(len(f["fala"].split()) for f in roteiro["falas"])
    assert atlas.contar_palavras(roteiro) == esperado


# --------------------------------------------------------------------------
# props do dry-run
# --------------------------------------------------------------------------
def test_dry_run_so_props_para_antes_do_kit(dry):
    saida, props, resumo = dry
    assert (saida / "props.json").is_file()
    assert (saida / "audio" / "narracao.mp3").is_file()
    assert resumo["renderizado"] is False
    assert not (saida / "kit").exists(), "--so-props nao pode montar o kit"
    assert props["narracao_mp3"] == "atlas/narracao.mp3"
    assert (props["largura"], props["altura"], props["fps"]) == (1080, 1920, 30)


def test_cenas_cobrem_a_narracao(dry):
    _saida, props, _resumo = dry
    cenas = props["cenas"]
    assert cenas[0]["inicio_s"] == 0
    assert cenas[-1]["fim_s"] == pytest.approx(props["duracao_s"], abs=1e-3)
    for cena in cenas:
        assert cena["fim_s"] > cena["inicio_s"]
    for anterior, seguinte in pairwise(cenas):
        assert seguinte["inicio_s"] == pytest.approx(anterior["fim_s"], abs=1e-3)
    palavras = props["palavras"]
    assert palavras and palavras[0]["inicio_s"] == 0
    for palavra in palavras:
        assert palavra["fim_s"] >= palavra["inicio_s"]
        assert any(
            cena["inicio_s"] <= palavra["inicio_s"] < cena["fim_s"]
            for cena in cenas
        ), palavra


def test_palavras_do_dry_run_em_ordem(dry):
    _saida, props, _resumo = dry
    inicios = [p["inicio_s"] for p in props["palavras"]]
    assert inicios == sorted(inicios)
    assert props["palavras"][-1]["fim_s"] <= props["duracao_s"] + 1e-6
    total = sum(len(f["fala"].split()) for f in _roteiro()["falas"])
    assert len(props["palavras"]) == total


def test_props_conforme_o_tipo_de_cena(dry):
    _saida, props, _resumo = dry
    roteiro = _roteiro()
    tipos = [c["tipo"] for c in props["cenas"]]
    assert tipos == [f["tipo"] for f in roteiro["falas"]]
    assert tipos[0] == "abertura" and tipos[-1] == "fecho"
    assert "sinal" in tipos and "ordem" in tipos

    # O indice da silhueta na cena aponta para a mesma id da fala do roteiro.
    ids = [s["id"] for s in roteiro["silhuetas"]]
    for fala, cena in zip(roteiro["falas"], props["cenas"], strict=True):
        esperado = [ids.index(sid) for sid in fala["silhuetas"]]
        assert cena["silhuetas"] == esperado
        for indice in cena["silhuetas"]:
            assert 0 <= indice < len(props["silhuetas"])
            assert props["silhuetas"][indice]["imagem"].startswith("atlas/img/")
            assert props["silhuetas"][indice]["imagem"].endswith(
                f"/{ids[indice]}.png")
            assert 0 < props["silhuetas"][indice]["x"] < 1
            assert 0.2 <= props["silhuetas"][indice]["altura"] <= 0.8


def test_bandeira_estilizada_e_ordem_nas_props(dry):
    _saida, props, _resumo = dry
    roteiro = _roteiro()
    assert props["bandeira"] == roteiro["bandeira"]
    assert 2 <= len(props["bandeira"]["faixas"]) <= 3
    assert props["ordem"] == roteiro["ordem"].upper()
    assert props["ordem"].isupper()
    assert props["pais"] == roteiro["pais"]
    assert props["sinal"] == roteiro["sinal"]


def _props_de(roteiro: dict) -> dict:
    narracao = {
        "duracao_s": 3.0 * len(roteiro["falas"]),
        "cenas": [
            {"inicio_s": 3.0 * i, "fim_s": 3.0 * (i + 1)}
            for i in range(len(roteiro["falas"]))
        ],
        "palavras": [],
    }
    silhuetas = [
        {"imagem": f"atlas/img/{s['id']}.png", "x": 0.5, "altura": 0.5}
        for s in roteiro["silhuetas"]
    ]
    return atlas.montar_props(roteiro, narracao, silhuetas)


def test_abertura_usa_pais_exibicao_nas_props():
    roteiro = _roteiro()
    assert roteiro.get("pais_exibicao") == "THE PHILIPPINES"
    props = _props_de(roteiro)
    assert props["pais_exibicao"] == "THE PHILIPPINES"
    # O campo base continua com o pais cru (o `pais_exibicao` e so da abertura).
    assert props["pais"] == roteiro["pais"]


def test_abertura_cai_no_pais_quando_sem_pais_exibicao():
    roteiro = _roteiro()
    roteiro.pop("pais_exibicao", None)
    props = _props_de(roteiro)
    assert props["pais_exibicao"] == roteiro["pais"].upper()


def test_duracao_de_short(dry):
    _saida, props, _resumo = dry
    assert 60 <= props["duracao_s"] <= 90


def test_dry_run_offline_gera_silhuetas_pretas(tmp_path, offline):
    saida = tmp_path / "atlas"
    resumo = atlas.executar(ROTEIRO, saida, dry_run=True, so_props=True)
    assert resumo["renderizado"] is False
    props = json.loads((saida / "props.json").read_text(encoding="utf-8"))
    for silhueta in props["silhuetas"]:
        caminho = saida / "img" / Path(silhueta["imagem"]).name
        assert caminho.is_file()
        with Image.open(caminho) as imagem:
            assert imagem.mode == "RGBA"
            assert imagem.getpixel((0, 0))[3] == 0
            alfa = imagem.getchannel("A").tobytes()
            rgb = imagem.convert("RGB").tobytes()
        opacos = [i for i, a in enumerate(alfa) if a > 200]
        assert opacos, "placeholder sem forma"
        assert all(rgb[i * 3:i * 3 + 3] == b"\x00\x00\x00" for i in opacos), \
            "silhueta precisa ser preta"


def test_roteiro_nao_e_alterado_pelo_executar(tmp_path, offline):
    antes = copy.deepcopy(_roteiro())
    atlas.executar(ROTEIRO, tmp_path / "saida", dry_run=True, so_props=True)
    assert _roteiro() == antes


# --------------------------------------------------------------------------
# kit do Remotion
# --------------------------------------------------------------------------
def test_montar_kit_publica_audio_e_silhuetas(dry):
    saida, props, _resumo = dry
    kit = atlas.montar_kit(saida)
    assert atlas._composicao_existe(kit)
    assert (kit / "public" / "atlas" / "narracao.mp3").is_file()
    for silhueta in props["silhuetas"]:
        nome = Path(silhueta["imagem"]).name
        assert (kit / "public" / "atlas" / "img" / nome).is_file()
    comando = atlas.comando_render(saida, saida / "props.json")
    assert "src/templates/atlas/index.ts" in comando
    assert atlas.COMPOSICAO in comando
    assert str(saida / "atlas.mp4") in comando


def test_composicao_ausente_nao_tenta_render(tmp_path):
    assert atlas.renderizar(tmp_path, tmp_path, tmp_path / "props.json") is False


def test_saida_relativa_vira_absoluta_antes_do_render(tmp_path, monkeypatch, offline):
    """`--saida` relativa nao pode gravar o mp4 dentro do kit (cwd do render)."""
    monkeypatch.chdir(tmp_path)
    chamadas = {}

    def montar_kit_falso(saida):
        return tmp_path / "kit-falso"

    def renderizar_falso(kit, saida, props, concorrencia=2, browser_executable=None):
        chamadas["saida"] = Path(saida)
        chamadas["comando"] = atlas.comando_render(saida, props)
        return True

    monkeypatch.setattr(atlas, "montar_kit", montar_kit_falso)
    monkeypatch.setattr(atlas, "renderizar", renderizar_falso)

    resumo = atlas.executar(ROTEIRO, "saida-relativa", dry_run=True)

    alvo = (tmp_path / "saida-relativa").resolve()
    assert chamadas["saida"].is_absolute()
    assert chamadas["saida"] == alvo
    mp4 = Path(chamadas["comando"][5])
    assert mp4.is_absolute()
    assert mp4 == alvo / "atlas.mp4"
    assert Path(resumo["props"]).is_absolute()
    assert Path(resumo["props"]).parent == alvo
    assert resumo["renderizado"] is True


def test_tsconfig_do_atlas_compila_sem_erro():
    if not TSC.is_file():
        pytest.skip("tsc nao instalado no remotion_kit (rode npm ci)")
    proc = subprocess.run(
        [str(TSC), "-p", "tsconfig.atlas.json", "--noEmit"],
        cwd=KIT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"tsc falhou:\n{proc.stdout}\n{proc.stderr}"


def test_composicao_do_atlas_tem_1080x1920():
    root = (KIT / "src" / "templates" / "atlas" / "Root.tsx").read_text(encoding="utf-8")
    assert 'id="AtlasT4"' in root
    assert "1080" in root and "1920" in root
    assert TSCONFIG.is_file()
    assert "src/templates/atlas" in TSCONFIG.read_text(encoding="utf-8")


def test_abertura_troca_the_legend_of_por_a_legend_from():
    fonte = (KIT / "src" / "templates" / "atlas" / "Atlas.tsx").read_text(encoding="utf-8")
    assert "A LEGEND FROM" in fonte
    assert "THE LEGEND OF" not in fonte
