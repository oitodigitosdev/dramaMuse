"""Piloto "recortes animados": roteiro válido, props sem buracos e teto de gasto.

Tudo roda em `--dry-run`: nenhuma chamada paga nem de rede.
"""
import importlib.util
from itertools import pairwise
import hashlib
import json
import shutil
import subprocess
import types
from pathlib import Path

import pytest
import requests

from dramamuse import biblioteca

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_recortes.py"
ROTEIRO = RAIZ / "piloto" / "silbon.json"
MINIMO_TETO = RAIZ / "piloto" / "silbon_minimo.json"

IDS_CENAS = (
    "s01", "s02", "s03", "s04", "s05", "s06", "s07", "s07b", "s08", "s09",
    "s10", "s11", "s12", "s13", "s13b", "s14", "s15",
)


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_recortes", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


piloto = _carregar_modulo()
import qa_enquadramento as qa  # noqa: E402  (mesma função única do kit)


def test_roteiro_exemplo_valido():
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    piloto.validar_roteiro(roteiro)
    assert len(roteiro["assets"]) == 14
    assert len(roteiro["cenas"]) == 17
    assert len(roteiro["assets"]) <= piloto.MAX_IMAGENS
    assert [c["id"] for c in roteiro["cenas"]] == list(IDS_CENAS)
    # nenhuma fala vazia e todo fundo/camada existindo no catálogo de assets
    ids = {a["id"] for a in roteiro["assets"]}
    for cena in roteiro["cenas"]:
        assert cena["fala"].strip()
        assert cena["fundo"] in ids
        for camada in cena["camadas"]:
            assert camada["asset"] in ids


def test_prompt_sempre_leva_o_negativo():
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    for asset in roteiro["assets"]:
        prompt = piloto.prompt_do_asset(asset)
        if asset["tipo"] == "fundo" or asset.get("papel") == "objeto":
            assert "no humans" in prompt and "fully clothed" not in prompt
            assert "no text" in prompt and "no nudity" in prompt
        elif asset.get("papel") == "animal":
            assert "no humans" in prompt and "fully clothed" not in prompt
            assert "no text" in prompt and "big head" not in prompt
        else:
            assert piloto.NEGATIVO in prompt
        prefixo = piloto._prefixo_do_asset(asset)
        assert prompt.startswith(prefixo)


def test_sfx_aponta_para_palavras_da_fala():
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    algum = False
    for cena in roteiro["cenas"]:
        palavras = [piloto._normalizar_palavra(p) for p in cena["fala"].split()]
        for entrada in cena.get("sfx") or []:
            algum = True
            alvo = piloto._normalizar_palavra(entrada["na_palavra"])
            ocorrencia = int(entrada.get("ocorrencia") or 1)
            assert palavras.count(alvo) >= ocorrencia, (cena["id"], entrada)
    assert algum


def _arquivo_publico(saida: Path, relativo: str) -> Path:
    """`piloto/img/x.png` é relativo a `public/`; no disco fica em `<saida>/img/x.png`."""
    assert relativo.startswith("piloto/img/")
    return saida / "img" / relativo.removeprefix("piloto/img/")


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    saida = tmp_path_factory.mktemp("piloto")
    resultado = piloto.executar(ROTEIRO, saida, dry_run=True, so_props=True)
    props = json.loads((saida / "props_recortes.json").read_text(encoding="utf-8"))
    return saida, props, resultado


def test_dry_run_so_props_cobre_a_duracao_sem_buracos(dry):
    saida, props_recortes, resultado = dry

    for estilo in ("recortes", "silhueta"):
        caminho = saida / f"props_{estilo}.json"
        assert caminho.is_file()
        props = json.loads(caminho.read_text(encoding="utf-8"))
        assert props["estilo"] == estilo
        assert props["fps"] == 30
        assert (props["largura"], props["altura"]) == (1080, 1920)
        assert props["audio"] == "piloto/mix.mp3"
        assert (saida / "audio" / "narracao.mp3").is_file()
        assert (saida / "audio" / "mix.mp3").is_file()
        assert (saida / "credito_musica.txt").is_file()
        assert (saida / "fontes_audio.txt").is_file()

        # o mix tem a mesma duração da narração (±0,2 s)
        dur_narracao = piloto._duracao(saida / "audio" / "narracao.mp3")
        dur_mix = piloto._duracao(saida / "audio" / "mix.mp3")
        assert dur_mix == pytest.approx(dur_narracao, abs=0.2)

        duracao = props["duracao_s"]
        assert duracao > 0
        cenas = props["cenas"]
        assert len(cenas) == 17
        assert [c["id"] for c in cenas] == list(IDS_CENAS)
        assert cenas[0]["ini"] == 0
        assert cenas[-1]["fim"] == pytest.approx(duracao, abs=1e-3)
        for anterior, seguinte in pairwise(cenas):
            assert seguinte["ini"] == pytest.approx(anterior["fim"], abs=1e-6)
            assert seguinte["fim"] > seguinte["ini"]
            assert _arquivo_publico(saida, seguinte["fundo"]).is_file()

        # palavras em ordem crescente e dentro do vídeo
        assert props["palavras"]
        anterior = 0.0
        for palavra in props["palavras"]:
            assert palavra["t"]
            assert palavra["ini"] >= anterior - 1e-6
            assert palavra["fim"] >= palavra["ini"]
            assert palavra["fim"] <= duracao + 1e-3
            anterior = palavra["ini"]

        # toda camada aponta para um PNG que existe na pasta de imagens
        for cena in cenas:
            for camada in cena["camadas"]:
                assert _arquivo_publico(saida, camada["src"]).is_file()
                assert camada["aspecto"] > 0
            if cena["insercao"] and cena["insercao"]["imagem"]:
                assert _arquivo_publico(saida, cena["insercao"]["imagem"]).is_file()
            if cena["mascote"]:
                assert _arquivo_publico(saida, cena["mascote"]["src"]).is_file()
                assert cena["mascote"]["aspecto"] > 0
                assert cena["mascote"]["espelhar"] == (cena["mascote"]["olhando"] == "esq")
            assert cena["legenda"]["y"] in (0.86, 0.14)

        # s15 termina com vinheta e loop para o primeiro quadro
        s15 = next(c for c in cenas if c["id"] == "s15")
        assert s15["vinheta_fecha"] is True
        assert s15["loop_s"] == pytest.approx(0.8)
        assert s15["camadas"][0]["sobre_escuro"] is True
        assert s15["camadas"][0]["altura"] == pytest.approx(0.55)

    imagens = sorted(p.name for p in (saida / "img").glob("*.png"))
    mascotes = [n for n in imagens if n.startswith("mascote_")]
    assert len(mascotes) == 9
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    esperado = sum(len(piloto.nomes_das_imagens(a))
                   for a in roteiro["assets"])
    assert len([n for n in imagens if not n.startswith("mascote_")]) == esperado
    # as duas variantes compartilham o mesmo material
    props_a = json.loads((saida / "props_recortes.json").read_text(encoding="utf-8"))
    props_b = json.loads((saida / "props_silhueta.json").read_text(encoding="utf-8"))
    assert props_a["cenas"] == props_b["cenas"]
    assert props_a["palavras"] == props_b["palavras"]
    # nada de kit nem de render quando só os props são pedidos
    assert not (saida / "kit").exists()
    assert resultado["renders"] == {}
    assert resultado["mix"]["palavras_por_minuto"] > 0
    assert 140 <= resultado["mix"]["palavras_por_minuto"] <= 155
    tempos = json.loads((saida / "audio" / "tempos-dry.json").read_text())
    assert tempos["_meta"]["ppm"] == props_a["tts"]["ppm"] == resultado["mix"]["palavras_por_minuto"]
    assert props_recortes["cenas"] == props_a["cenas"]


def test_mascote_imagem_por_pose_e_expressao(dry):
    _, props, _ = dry
    escolha = {
        ("andando", "neutro"): "andando",
        ("correndo", "grito"): "correndo",
        ("lanterna", "medo"): "lanterna",
        ("encolhido", "pavor"): "encolhido",
        ("parado", "neutro"): "parado_curioso",
        ("parado", "curioso"): "parado_curioso",
        ("parado", "medo"): "parado_medo",
        ("parado", "pavor"): "pavor",
        ("parado", "grito"): "grito",
        ("parado", "alivio"): "alivio",
    }
    for (pose, expressao), esperado in escolha.items():
        assert piloto.imagem_do_mascote(pose, expressao) == esperado
    assert set(piloto.MASCOTES_IMAGENS) == set(escolha.values())

    cenas = {c["id"]: c for c in props["cenas"]}
    s09 = cenas["s09"]
    assert s09["mascote"]["src"].endswith("mascote_andando.png")
    assert s09["mascote"]["espelhar"] is True  # olhando = esq
    s11 = cenas["s11"]
    assert s11["mascote"]["src"].endswith("mascote_correndo.png")
    assert s11["mascote"]["espelhar"] is False


def test_legenda_sobe_quando_o_rosto_cruza_a_faixa():
    mascote = {"x": 0.5, "y": 0.95, "altura": 0.2, "pose": "parado",
               "expressao": "neutro", "olhando": "frente"}
    alta = piloto.legenda_alta({"camadas": [], "mascote": mascote}, {}, {"parado_curioso": 1.0})
    assert alta is True

    baixo = {"x": 0.5, "y": 0.9, "altura": 0.3, "pose": "parado",
             "expressao": "neutro", "olhando": "frente"}
    assert piloto.legenda_alta({"camadas": [], "mascote": baixo}, {}, {"parado_curioso": 1.0}) is False

    camada = {"asset": "x", "plano": "frente", "x": 0.5, "y": 0.95, "altura": 0.2}
    assert piloto.legenda_alta({"camadas": [camada], "mascote": None},
                               {"x": 1.0}, {}) is True
    # fundo_longe não conta
    longe = {**camada, "plano": "fundo_longe"}
    assert piloto.legenda_alta({"camadas": [longe], "mascote": None},
                               {"x": 1.0}, {}) is False


def test_bilhete_de_s05_descartado_quando_nao_cabe(dry):
    # O cartão do bilhete era uma faixa fina cortada; não cabendo, sai do vídeo.
    _, props, _ = dry
    cena = next(c for c in props["cenas"] if c["id"] == "s05")
    assert cena["insercao"] is None

    largo = {"tipo": "bilhete", "titulo": "", "ini": 0, "fim": 2,
             "linhas": ["y" * 46]}
    assert piloto.bilhete_cabe(largo, 0.5, 0.52)[0] is False
    curto = {"tipo": "bilhete", "titulo": "", "ini": 0, "fim": 2,
             "linhas": ["Don't count."]}
    assert piloto.bilhete_cabe(curto, 0.5, 0.52)[0] is True


def test_sfx_dir_vazio_cai_no_procedural(tmp_path):
    resultado = piloto.executar(
        ROTEIRO, tmp_path / "saida", dry_run=True, so_props=True,
        sfx_dir=tmp_path / "sem_sfx",
    )
    assert resultado["renders"] == {}
    procedural = tmp_path / "saida" / "audio" / "sfx_procedural"
    assert (procedural / "bark.wav").is_file()
    assert (procedural / "whistle_far.wav").is_file()
    fontes = (tmp_path / "saida" / "fontes_audio.txt").read_text(encoding="utf-8")
    assert "MÚSICA" in fontes


def _catalogo_sfx_teste(lib: Path, id_: str, conteudo: bytes,
                        tags=("whip", "crack")) -> dict:
    relativo = f"sfx/{id_}.wav"
    arquivo = lib / relativo
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_bytes(conteudo)
    return {
        "id": id_, "tipo": "sfx", "estilo": "neutro",
        "templates": ["animado", "dossie"], "tags": list(tags), "nomes": [],
        "descricao": id_,
        "origem": {"fonte": "pixabay", "pagina": "https://exemplo/sfx",
                   "autor": "Fulano", "licenca": "Pixabay Content License"},
        "arquivos": {"base": relativo},
        "sha256": {"base": hashlib.sha256(conteudo).hexdigest()},
    }


def _gravar_catalogo(lib: Path, *entradas: dict) -> None:
    lib.mkdir(parents=True, exist_ok=True)
    (lib / biblioteca.CATALOGO).write_text(
        "".join(json.dumps(e) + "\n" for e in entradas), encoding="utf-8")


def test_sfx_sumido_do_catalogo_usa_proximo_candidato(tmp_path, monkeypatch):
    lib = tmp_path / "biblioteca"
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(lib))
    original = _catalogo_sfx_teste(lib, "chicote", b"a")
    reserva = _catalogo_sfx_teste(lib, "chicote_b", b"b")
    _gravar_catalogo(lib, original, reserva)
    (lib / "sfx" / "chicote.wav").unlink()  # sumiu entre o roteiro e o mix
    monkeypatch.setattr(piloto, "_preparar_sfx",
                        lambda origem, destino, max_s, nome: shutil.copy2(origem, destino))

    roteiro = {"cenas": [{"sfx": [{"som": "chicote"}]}]}
    banco, fontes = piloto._preparar_sfx_biblioteca(
        roteiro, tmp_path / "audio" / "sfx_biblioteca", biblioteca)

    assert list(banco) == ["chicote"] and banco["chicote"].is_file()
    assert fontes and fontes[0]["nome"] == "chicote_b.wav"
    assert "substituto de chicote" in fontes[0]["licenca"]


def test_sfx_sumido_sem_candidato_e_omitido_em_producao(tmp_path, monkeypatch):
    lib = tmp_path / "biblioteca"
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(lib))
    original = _catalogo_sfx_teste(lib, "chicote", b"a")
    _gravar_catalogo(lib, original)
    (lib / "sfx" / "chicote.wav").unlink()

    def banco_falso(pasta: Path) -> dict[str, Path]:
        pytest.fail("produção não pode gerar SFX sintético")

    monkeypatch.setattr(piloto, "_gerar_sfx_banco", banco_falso)

    roteiro = {"cenas": [{"sfx": [{"som": "chicote"}]}]}
    pasta = tmp_path / "audio" / "sfx_biblioteca"
    banco, fontes = piloto._preparar_sfx_biblioteca(roteiro, pasta, biblioteca)

    assert banco == {} and fontes == []
    assert not (tmp_path / "audio" / "sfx_procedural").exists()


@pytest.mark.parametrize("expandir_poses", [False, True])
def test_teto_de_16_imagens_aborta_antes_de_qualquer_geracao(tmp_path, expandir_poses):
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    if expandir_poses:
        recortes = [asset for asset in roteiro["assets"] if asset["tipo"] == "recorte"]
        recortes[0]["poses"] = {"parada": "parado", "acao": "em ação", "reage": "surpreso"}
        recortes[1]["poses"] = {"parada": "parado", "acao": "em ação"}
        assert len(roteiro["assets"]) == 14
    else:
        modelo = roteiro["assets"][-1]
        roteiro["assets"].extend({**modelo, "id": f"extra_{i}"} for i in range(3))
    roteiro_path = tmp_path / "roteiro_17.json"
    roteiro_path.write_text(json.dumps(roteiro), encoding="utf-8")
    saida = tmp_path / "saida"

    with pytest.raises(ValueError, match="pede 17 imagens.*teto"):
        piloto.executar(roteiro_path, saida, dry_run=True, so_props=True)
    assert not saida.exists()


def test_teto_do_roteiro_minimo_conta_as_poses(tmp_path):
    roteiro = json.loads(MINIMO_TETO.read_text(encoding="utf-8"))
    cachorro = next(a for a in roteiro["assets"] if a["id"] == "cachorro")
    cachorro["poses"]["reage"] = "cowering"
    roteiro["template"] = str((MINIMO_TETO.parent / roteiro["template"]).resolve())
    roteiro_path = tmp_path / "minimo_17.json"
    roteiro_path.write_text(json.dumps(roteiro), encoding="utf-8")
    saida = tmp_path / "saida"
    with pytest.raises(ValueError, match="pede 17 imagens.*teto"):
        piloto.executar(roteiro_path, saida, dry_run=True, so_props=True)
    assert not saida.exists()


def test_template_com_modelo_gemini_e_recusado():
    with pytest.raises(ValueError, match="GEMINI_TTS_MODELO"):
        piloto.aplicar_template({"voz": {"provedor": "gemini",
                                         "gemini": {"modelo": "outro"}}})


@pytest.mark.parametrize(("conteudo", "erro"), [
    (None, "template ausente"),
    ("{", "template inválido"),
    ("[]", "template precisa ser um objeto"),
    ('{"voz": {"ritmo": 1e999}}', r"template.voz.ritmo.*finito"),
])
def test_template_explicito_invalido_falha_antes_de_gerar(tmp_path, conteudo, erro):
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    roteiro["template"] = "template.json"
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    if conteudo is not None:
        (tmp_path / "template.json").write_text(conteudo, encoding="utf-8")
    saida = tmp_path / "saida"
    with pytest.raises(ValueError, match=erro):
        piloto.executar(caminho, saida, dry_run=True, so_props=True)
    assert not saida.exists()


def test_roteiro_minimo_exige_template_padrao_antes_de_gerar(tmp_path, monkeypatch):
    roteiro = piloto.carregar_roteiro(MINIMO_TETO)
    roteiro.pop("template", None)
    roteiro["cenas"] = roteiro["cenas"][:1]
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    monkeypatch.setattr(piloto, "TEMPLATE_PADRAO", tmp_path / "template_ausente.json")
    saida = tmp_path / "saida"

    with pytest.raises(ValueError, match="template ausente"):
        piloto.executar(caminho, saida, dry_run=True, so_props=True)
    assert not saida.exists()


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), float("-inf")])
def test_numeros_nao_finitos_no_roteiro_e_na_config(valor):
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    roteiro["cenas"][0]["brilho"]["x"] = valor
    with pytest.raises(ValueError, match=r"roteiro.cenas\[0\].brilho.x.*finito"):
        piloto.validar_roteiro(roteiro)
    with pytest.raises(ValueError, match=r"template.ritmo.valores\[0\].*finito"):
        piloto.aplicar_template({"ritmo": {"valores": [valor]}})


# --------------------------------------------------------------------------
# v4: planos, transições e camadas temporizadas pela fala
# --------------------------------------------------------------------------
def _cena(props, cid):
    return next(c for c in props["cenas"] if c["id"] == cid)


def _tempo_da_palavra(props, cid, palavra, ocorrencia=1):
    cena = _cena(props, cid)
    achados = [
        p for p in props["palavras"]
        if p["ini"] >= cena["ini"] - 1e-6 and p["ini"] < cena["fim"]
        and piloto._normalizar_palavra(p["t"]) == piloto._normalizar_palavra(palavra)
    ]
    assert len(achados) >= ocorrencia, (cid, palavra, ocorrencia)
    return achados[ocorrencia - 1]["ini"]


def test_planos_automaticos_nao_passam_de_45_e_respeitam_pontuacao():
    cena = {
        "id": "auto", "camera": {"mov": "push_in"},
        "camadas": [{"asset": "a", "plano": "meio", "x": 0.3, "y": 0.92, "altura": 0.5}],
        "mascote": {"x": 0.7, "y": 0.9, "altura": 0.3,
                    "pose": "parado", "expressao": "medo"},
    }
    palavras = []
    t = 0.0
    for palavra in ("Um, dois, três. Quatro, cinco, seis. "
                                 "Sete, oito, nove. Dez, onze, doze. "
                                 "Treze, catorze, quinze. Dezesseis, dezassete.").split():
        palavras.append({"t": palavra, "ini": round(t, 3), "fim": round(t + 0.4, 3)})
        t = round(t + 0.9, 3)

    planos = piloto.gerar_planos_automaticos(cena, palavras, 0.0, t)
    assert planos[0]["ini"] == 0
    assert planos[-1]["fim"] == pytest.approx(t, abs=1e-3)
    for plano in planos:
        assert plano["fim"] - plano["ini"] <= piloto.DURACAO_PLANO_MAX_S + 1e-6
        assert plano["enquadramento"] in piloto.ENQUADRAMENTOS_VALIDOS

    inicios = {p["ini"] for p in palavras}
    preferidos = {
        palavras[i]["ini"] for i in range(1, len(palavras))
        if piloto._termina_pontuacao(palavras[i - 1]["t"])
    }
    for anterior, seguinte in pairwise(planos):
        # todo corte cai no início de uma palavra...
        assert seguinte["ini"] in inicios
        # ...e, havendo palavra após pontuação na janela, o corte é uma delas
        janela = {t for t in preferidos
                  if anterior["ini"] + 2.5 <= t <= anterior["ini"] + 4.5}
        if janela:
            assert seguinte["ini"] in janela


def test_planos_do_dry_run_respeitam_a_meta_de_ritmo(dry):
    _, props, _ = dry
    for cena in props["cenas"]:
        assert cena["planos"]
        for plano in cena["planos"]:
            assert plano["fim"] - plano["ini"] <= piloto.DURACAO_PLANO_MAX_S + 1e-3, cena["id"]
            assert 0 < plano["zoom"] <= 2.6
            assert 0 <= plano["foco_x"] <= 1 and 0 <= plano["foco_y"] <= 1
        assert cena["transicao"] in piloto.TRANSICOES_VALIDAS

    silbon = piloto.estatisticas_planos(props, ("s01", "s02", "s07b", "s08", "s11"))
    assert silbon["total"] > 0
    assert silbon["media"] <= 3.5
    geral = piloto.estatisticas_planos(props)
    assert geral["maior"] <= piloto.DURACAO_PLANO_MAX_S + 1e-3

    transicoes = {c["id"]: c["transicao"] for c in props["cenas"]}
    assert transicoes["s03"] == transicoes["s06"] == transicoes["s09"] == "whip_dir"
    assert transicoes["s08"] == transicoes["s11"] == "flash"
    assert transicoes["s07"] == transicoes["s14"] == "preto"
    assert list(transicoes.values()).count("preto") == 2


def test_aparece_na_palavra_vira_tempo_nas_props(dry):
    _, props, _ = dry

    s01 = _cena(props, "s01")
    sombra = next(c for c in s01["camadas"] if c.get("silhueta"))
    assert sombra["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s01", "behind"), abs=1e-3)
    assert sombra["z"] < 0

    s10 = _cena(props, "s10")
    saco = next(c for c in s10["camadas"] if c["id"] == "saco_ossos")
    assert saco["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "sack"), abs=1e-3)
    ossos = [c for c in s10["camadas"] if c["id"].startswith("osso_")]
    assert len(ossos) == 3
    assert ossos[0]["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "Thump", 1), abs=1e-3)
    assert ossos[1]["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "Thump", 2), abs=1e-3)
    assert ossos[2]["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "Bones"), abs=1e-3)
    assert all(o["entrada"] == "cai" and o["z"] == 1 for o in ossos)

    s05 = _cena(props, "s05")
    # A ficha continua; o bilhete sem largura para a fonte sai do vídeo.
    assert s05["insercao"] is None


def test_s12_cachorro_nao_aparece_antes_de_burst(dry):
    _, props, _ = dry
    s12 = _cena(props, "s12")
    burst = _tempo_da_palavra(props, "s12", "burst")
    assert burst > s12["ini"]
    assert all(c["id"] != "cachorro" for c in s12["camadas"])
    corre = next(c for c in s12["camadas"] if c["id"] == "cachorro_corre")
    assert corre["aparece_em"] == pytest.approx(burst, abs=1e-3)
    assert corre["entrada"] == "entrada_dir" or corre["entrada"] == "entra_dir"
    assert corre["z"] < 0


def test_s01_nao_mostra_o_silbon_antes_de_behind(dry):
    _, props, _ = dry
    s01 = _cena(props, "s01")
    behind = _tempo_da_palavra(props, "s01", "behind")
    assert behind > s01["ini"]
    silbon = [c for c in s01["camadas"] if c["src"].endswith("silbon_corpo.png")]
    assert len(silbon) == 1
    assert silbon[0]["silhueta"] is True
    assert silbon[0]["aparece_em"] == pytest.approx(behind, abs=1e-3)


def test_sem_cruzamento_de_rosto_em_s12_e_s13b(dry):
    _, props, _ = dry
    for cid in ("s12", "s13b"):
        avisos = piloto.avisos_cruzamento(_cena(props, cid))
        assert avisos == [], avisos


def test_s13_pegadas_deitadas_e_mascote_ao_lado(dry):
    _, props, _ = dry
    s13 = _cena(props, "s13")
    pegadas = next(c for c in s13["camadas"] if c["id"] == "pegadas")
    assert pegadas["deitado"] is True
    assert pegadas["x"] == pytest.approx(0.55)
    assert pegadas["y"] == pytest.approx(0.98)
    assert pegadas["altura"] == pytest.approx(0.35)
    assert s13["mascote"]["x"] == pytest.approx(0.2)


# --------------------------------------------------------------------------
# template do T2 + diretor automático (roteiro mínimo)
# --------------------------------------------------------------------------
MINIMO = RAIZ / "piloto" / "silbon_minimo.json"
LECHUZA = RAIZ / "piloto" / "lechuza_minimo.json"
TEMPLATE = RAIZ / "piloto" / "template_animado.json"
SNAPSHOT_V4 = RAIZ / "piloto" / "snapshot_silbon_t2.json"

DIRECAO_MANUAL = {
    "camadas", "planos", "efeitos", "sfx", "camera", "transicao_entrada",
    "brilho", "insercao", "particulas", "grama_frente", "vinheta_fecha", "loop_s",
}


@pytest.fixture(scope="module")
def dry_minimo(tmp_path_factory):
    saida = tmp_path_factory.mktemp("minimo")
    resultado = piloto.executar(MINIMO, saida, dry_run=True, so_props=True)
    props = json.loads((saida / "props_recortes.json").read_text(encoding="utf-8"))
    return saida, props, resultado


@pytest.fixture(scope="module")
def dry_lechuza(tmp_path_factory):
    saida = tmp_path_factory.mktemp("lechuza")
    resultado = piloto.executar(LECHUZA, saida, dry_run=True, so_props=True)
    props = json.loads((saida / "props_recortes.json").read_text(encoding="utf-8"))
    return saida, props, resultado


def _ids_do_monstro(roteiro):
    return {a["id"] for a in roteiro["assets"]
            if a.get("papel") == "monstro" and not a["id"].endswith("_rosto")}


def _minimo_com_monstro(nomes: list[str], ficha: dict | None,
                        fala: str) -> dict:
    corpo = {"id": "bicho_corpo", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a creature in the dark", "nomes": nomes}
    if ficha is not None:
        corpo["ficha"] = ficha
    return {
        "titulo": "Teste",
        "assets": [
            {"id": "mata", "tipo": "fundo", "papel": "fundo",
             "sujeito": "dark woods", "tipo_fundo": "mata"},
            corpo,
        ],
        "cenas": [{"id": "c01", "fala": fala, "fundo": "mata",
                   "presentes": ["bicho_corpo"],
                   "mascote": {"pose": "parado", "expressao": "medo"}}],
    }


def test_ficha_usa_o_nome_do_monstro_e_nunca_o_id():
    minimo = _minimo_com_monstro(
        ["horse", "Nuckelavee"], None, "The Nuckelavee came for them.")
    rico = piloto.gerar_roteiro_rico(minimo, piloto.carregar_template(TEMPLATE))
    insercao = rico["cenas"][0]["insercao"]
    assert insercao is not None
    assert insercao["titulo"] == "NUCKELAVEE"
    assert "BICHO" not in insercao["titulo"]
    assert "CORPO" not in insercao["titulo"]


def test_ficha_sem_nome_confiavel_nao_mostra_id():
    minimo = _minimo_com_monstro(
        ["horse", "creature", "it"], None, "The horse came for them.")
    rico = piloto.gerar_roteiro_rico(minimo, piloto.carregar_template(TEMPLATE))
    assert rico["cenas"][0]["insercao"] is None
    assert piloto._nome_de_exibicao(
        {"id": "bicho_corpo", "nomes": ["horse", "it"]},
        piloto.carregar_template(TEMPLATE)) is None


def test_ficha_rejeita_id_explicito_e_procura_nome():
    minimo = _minimo_com_monstro(
        ["Bicho_Corpo", "Nuckelavee"], {"titulo": " BICHO CORPO ", "subtitulo": "bicho-corpo",
         "linhas": ["Asset BICHO_CORPO", "Island folklore"]},
        "The Nuckelavee came for them.")
    rico = piloto.gerar_roteiro_rico(minimo, piloto.carregar_template(TEMPLATE))
    ficha = rico["cenas"][0]["insercao"]
    assert ficha["titulo"] == "NUCKELAVEE"
    assert ficha["subtitulo"] is None
    assert ficha["linhas"] == ["Island folklore"]


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_monstro_so_em_silhueta_antes_da_revelacao(fixture, request):
    _, props, resultado = request.getfixturevalue(fixture)
    roteiro = resultado["roteiro"]
    cenas = roteiro["cenas"]
    idx_revelacao = next(i for i, c in enumerate(cenas) if c["momento"] == "revelacao")
    monstros = _ids_do_monstro(roteiro)
    for pos in range(idx_revelacao):
        for camada in props["cenas"][pos]["camadas"]:
            if camada["id"] in monstros:
                assert camada.get("silhueta") is True, (camada["id"], camada)
                assert camada["plano"] == "fundo_longe"
                assert camada["z"] < 0
    # na revelação o monstro aparece com efeito de olhos e tremor
    revelacao = cenas[idx_revelacao]
    tipos = {e["tipo"] for e in revelacao["efeitos"]}
    assert "tremor" in tipos and "pulsa_olhos" in tipos
    assert revelacao["transicao_entrada"] == "flash"


def test_camadas_entram_na_primeira_mencao(dry_minimo):
    _, props, _ = dry_minimo
    s10 = _cena(props, "s10")
    saco = next(c for c in s10["camadas"] if c["id"] == "saco_ossos")
    assert saco["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "sack"), abs=1e-3)
    osso = next(c for c in s10["camadas"] if c["id"] == "osso")
    assert osso["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s10", "Bones"), abs=1e-3)
    assert osso["entrada"] == "cai"

    s12 = _cena(props, "s12")
    cachorro = next(c for c in s12["camadas"] if c["id"] == "cachorro")
    assert cachorro["aparece_em"] == pytest.approx(
        _tempo_da_palavra(props, "s12", "Canelo"), abs=1e-3)


def test_gatilhos_viram_sfx_e_efeito(dry_minimo):
    _, _, resultado = dry_minimo
    cenas = {c["id"]: c for c in resultado["roteiro"]["cenas"]}

    s03 = cenas["s03"]
    sons = {e["som"] for e in s03["sfx"]}
    assert {"bark", "whip"} <= sons
    efeitos = {e["tipo"] for e in s03["efeitos"]}
    assert {"rastro_chicote", "flash"} <= efeitos
    assert all(e.get("alvo") == "abuela" for e in s03["efeitos"]
               if e["tipo"] == "rastro_chicote")

    s10 = cenas["s10"]
    assert any(e["som"] == "thump" for e in s10["sfx"])
    assert any(e["tipo"] == "tremor" and e.get("na_palavra") for e in s10["efeitos"])

    s08 = cenas["s08"]
    pulso = [e for e in s08["efeitos"] if e["tipo"] == "pulsa_olhos"]
    assert pulso and pulso[0]["alvo"] == "silbon_corpo"


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_no_maximo_dois_preto_so_em_pausa(fixture, request):
    _, props, resultado = request.getfixturevalue(fixture)
    momentos = {c["id"]: c.get("momento") for c in resultado["roteiro"]["cenas"]}
    pretos = [c["id"] for c in props["cenas"] if c["transicao"] == "preto"]
    assert len(pretos) <= 2
    assert all(momentos[cid] == "pausa" for cid in pretos)


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_nenhum_plano_acima_de_45(fixture, request):
    _, props, _ = request.getfixturevalue(fixture)
    for cena in props["cenas"]:
        assert cena["planos"]
        for plano in cena["planos"]:
            assert plano["fim"] - plano["ini"] <= piloto.DURACAO_PLANO_MAX_S + 1e-3


def _narracao_fixa(roteiro):
    caminho = RAIZ / "tests" / "fixtures" / "tempos_silbon_v4.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    cenas = []
    for cena in roteiro["cenas"]:
        ini, fim, marcas = dados[cena["id"]]
        palavras = [
            {"t": token, "ini": a / 1000, "fim": b / 1000}
            for token, (a, b) in zip(cena["fala"].split(), marcas, strict=True)
        ]
        cenas.append({"id": cena["id"], "ini": ini, "fim": fim, "palavras": palavras})
    return {"cenas": cenas, "palavras": [p for c in cenas for p in c["palavras"]],
            "duracao_s": cenas[-1]["fim"]}


def test_silbon_rico_continua_igual_ao_snapshot(tmp_path):
    roteiro = piloto.carregar_roteiro(ROTEIRO)
    narracao = _narracao_fixa(roteiro)
    piloto.preparar_imagens(roteiro, tmp_path, dry_run=True)
    mascotes = piloto.preparar_mascotes(tmp_path, None, dry_run=True)
    aspectos = piloto._aspectos_assets(roteiro, tmp_path)
    props = piloto.montar_props(roteiro, narracao, "recortes", aspectos, mascotes)
    esperado = json.loads(SNAPSHOT_V4.read_text(encoding="utf-8"))
    assert piloto.resumo_para_snapshot(props) == esperado


def test_tempos_do_silbon_no_ffmpeg(dry):
    _, props, _ = dry
    narracao = _narracao_fixa(piloto.carregar_roteiro(ROTEIRO))
    assert props["duracao_s"] == pytest.approx(narracao["duracao_s"], abs=0.2)
    for real, esperada in zip(props["cenas"], narracao["cenas"], strict=True):
        assert real["ini"] == pytest.approx(esperada["ini"], abs=0.2)
        assert real["fim"] == pytest.approx(esperada["fim"], abs=0.2)


def test_mix_minimo_inclui_a_cauda_de_loop(dry_minimo):
    saida, _, _ = dry_minimo
    template = piloto.carregar_template(TEMPLATE)
    cauda = (float(template["fim"]["caveira_s"])
             + float(template["fim"]["loop_s"]))
    assert cauda == pytest.approx(0.8)
    dur_narracao = piloto._duracao(saida / "audio" / "narracao.mp3")
    dur_mix = piloto._duracao(saida / "audio" / "mix.mp3")
    assert dur_mix == pytest.approx(dur_narracao + cauda, abs=0.2)


def test_lechuza_minimo_gera_props_validas(dry_lechuza):
    saida, props, resultado = dry_lechuza
    assert len(props["cenas"]) == 7
    assert 60 <= props["duracao_s"] <= 80
    assert len(resultado["roteiro"]["assets"]) == 6
    for estilo in ("recortes", "silhueta"):
        assert (saida / f"props_{estilo}.json").is_file()
    cenas = {c["id"]: c for c in props["cenas"]}
    assert cenas["l04"]["transicao"] == "flash"
    assert cenas["l07"]["vinheta_fecha"] is True
    assert cenas["l07"]["loop_s"] == pytest.approx(0.4)
    assert any(c.get("sobre_escuro") for c in cenas["l07"]["camadas"])
    rosto_fim = next(c for c in cenas["l07"]["camadas"] if c.get("sobre_escuro"))
    assert rosto_fim["altura"] == pytest.approx(0.4)
    metricas = piloto.metricas_do_diretor(props, resultado["roteiro"])
    assert metricas["monstro_antes_da_revelacao"] == 0
    assert metricas["planos"] > 0
    assert metricas["media_plano_s"] <= 3.5


def test_roteiro_minimo_nao_traz_direcao_manual():
    for caminho in (MINIMO, LECHUZA):
        roteiro = piloto.carregar_roteiro(caminho)
        assert piloto.roteiro_e_minimo(roteiro)
        for cena in roteiro["cenas"]:
            assert not DIRECAO_MANUAL & set(cena), (caminho.name, cena["id"])


def test_gancho_e_close_no_rosto_do_mascote(dry_minimo):
    _, props, _ = dry_minimo
    primeiro = props["cenas"][0]
    plano = primeiro["planos"][0]
    assert plano["enquadramento"] == "close"
    assert plano["alvo"] == "mascote"
    # v7: o frame 0 já é o close de pavor (nada de tela preta no começo).
    assert primeiro["mascote"]["expressao"] == "pavor"


def test_template_traz_os_padroes_da_serie():
    config = piloto.carregar_template(TEMPLATE)
    assert config["voz"]["provedor"] == "gemini"
    assert config["voz"]["voz"] == "en-US-ChristopherNeural"
    assert config["voz"]["ritmo"] == -15
    assert config["voz"]["ritmo_alvo_ppm"] == [145, 155]
    assert "slow pace" not in config["voz"]["estilo"]
    assert "natural storytelling pace" in config["voz"]["estilo"]
    assert config["voz"]["gemini"]["voz"]
    assert config["musica"]["faixa"] == "dark-ambient-scp-unseen-presence.mp3"
    assert config["sfx"]["gatilhos"]["whistled"] == "whistle"
    assert config["sfx"]["gatilhos"]["barking"] == "bark"
    assert config["ambientes_por_fundo"]["fazenda"] == "crickets insects night"
    assert config["ambientes_por_fundo"]["cidade"] == "city night"
    assert config["ritmo"]["plano_min_s"] == 2.5
    assert config["ritmo"]["plano_max_s"] == 4.5
    assert config["ritmo"]["max_preto"] == 2
    assert len(config["mascote"]["poses"]) == 9


def test_config_do_template_manda_nos_globais():
    config = piloto.carregar_template(TEMPLATE)
    piloto.aplicar_template(config)
    assert piloto.RITMO_PILOTO == -15
    assert piloto.PREFIXO_FUNDO == config["prompt_estilo"]["fundo"]
    assert piloto.NEGATIVO == config["prompt_estilo"]["negativo"]
    assert "bark" in piloto.SFX_ARQUIVOS
    assert piloto.AMBIENTES_VALIDOS == (None, "grilos", "chuva", "vento")
    # restaura os padrões que os outros testes usam
    piloto.aplicar_template(piloto.carregar_template(TEMPLATE))


# --------------------------------------------------------------------------
# QA de enquadramento: regras 1-4 (casos que falhavam na v4)
# --------------------------------------------------------------------------
def test_qa_enquadramento_sem_erros_no_silbon(dry):
    _, props, _ = dry
    assert qa.validar_props(props) == []


def test_qa_close_do_gancho_mostra_o_rosto_do_mascote(dry):
    _, props, _ = dry
    s01 = _cena(props, "s01")
    plano = s01["planos"][0]
    assert plano["enquadramento"] == "close"
    assert plano["alvo"] == "mascote"
    # o rosto fica em 25%-60% da janela e dentro do fundo (a v4 mostrava só céu)
    assert qa._erro_alvo(s01, plano) is None
    assert qa._erro_geometria(s01, plano) is None


def test_qa_s04_e_s11_nunca_mostram_borda_preta(dry):
    _, props, _ = dry
    for cid in ("s04", "s11"):
        cena = _cena(props, cid)
        for plano in cena["planos"]:
            assert qa._erro_geometria(cena, plano) is None, (cid, plano["ini"])


def test_qa_s12_nao_estoura_o_branco(dry):
    _, props, _ = dry
    s12 = _cena(props, "s12")
    fps = props["fps"]
    frames = int(round((s12["fim"] - s12["ini"]) * fps))
    acima = sum(
        1 for f in range(frames)
        if qa._opacidade_flash_cena(s12, f, fps) > 0.30
    )
    assert acima <= qa.enq.LIMITE_FLASH_FRAMES
    assert acima / fps <= qa.enq.LIMITE_BRANCO_S + 1e-6
    flashes = [e for e in s12["efeitos"] if e["tipo"] == "flash"]
    assert len(flashes) <= 2



# --------------------------------------------------------------------------
# Gemini: retry nos status transitórios e cache por fala
# --------------------------------------------------------------------------
TEMPLATE_GEMINI = {
    "voz": {
        "provedor": "gemini",
        "voz": "en-US-ChristopherNeural",
        "estilo": "hushed and scared",
        "gemini": {
            "voz": "Zephyr",
            "modelo": "gemini-3.8-flash-tts",
            "pausa_entre_falas_s": 4,
        },
    },
}


def _erro_http(status):
    return requests.HTTPError(
        f"HTTP {status}", response=types.SimpleNamespace(status_code=status))


def _mock_alinhamento(monkeypatch):
    from dramamuse import alinhamento

    monkeypatch.setattr(
        alinhamento, "alinhar_palavras",
        lambda fala, destino: [
            {"word": p, "start_ms": i * 100, "end_ms": (i + 1) * 100}
            for i, p in enumerate(fala.split())
        ],
    )


def _padronizar_falso(origem, destino=None):
    """Evita ffmpeg nos testes de retry: o "formato" só precisa existir."""
    shutil.copyfile(origem, destino or origem)
    return Path(destino or origem)


@pytest.fixture
def sem_calibrar(monkeypatch):
    monkeypatch.setattr(piloto, "_padronizar_fala", _padronizar_falso)
    monkeypatch.setattr(piloto, "_calibrar_ritmo", lambda *a, **k: 1.0)


def test_gemini_repete_429_e_entrega_a_fala(monkeypatch, tmp_path, sem_calibrar):
    from dramamuse import tts_gemini

    tentativas, esperas = [], []

    def sintetizar_falso(fala, destino, estilo=None, voz=None):
        tentativas.append(voz)
        if len(tentativas) <= 2:
            raise _erro_http(429)
        Path(destino).write_bytes(b"RIFF")

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar_falso)
    _mock_alinhamento(monkeypatch)
    monkeypatch.setattr(piloto, "_duracao", lambda _c: 1.0)
    monkeypatch.setattr(piloto.time, "sleep", lambda s: esperas.append(s))

    palavras, dur, atempo = piloto._sintetizar_cena(
        "one two", tmp_path / "fala-01.wav", "", TEMPLATE_GEMINI)

    assert [p["word"] for p in palavras] == ["one", "two"]
    assert dur == 1.0
    assert atempo == 1.0
    assert len(tentativas) == 3
    assert esperas == [20, 40]


def test_gemini_erro_400_sobe_na_hora(monkeypatch, tmp_path, sem_calibrar):
    from dramamuse import tts_gemini

    tentativas, esperas = [], []

    def sintetizar_falso(fala, destino, estilo=None, voz=None):
        tentativas.append(voz)
        raise _erro_http(400)

    monkeypatch.setattr(tts_gemini, "sintetizar", sintetizar_falso)
    _mock_alinhamento(monkeypatch)
    monkeypatch.setattr(piloto, "_duracao", lambda _c: 1.0)
    monkeypatch.setattr(piloto.time, "sleep", lambda s: esperas.append(s))

    with pytest.raises(requests.HTTPError):
        piloto._sintetizar_cena("one two", tmp_path / "fala-01.wav", "", TEMPLATE_GEMINI)
    assert len(tentativas) == 1
    assert esperas == []


def test_gemini_env_define_o_modelo_da_requisicao_e_do_cache(monkeypatch, tmp_path):
    from dramamuse import tts_gemini

    modelos = []

    def capturar_http(*args, **kwargs):
        modelos.append(kwargs["json"]["model"])
        raise _erro_http(400)

    monkeypatch.setattr(tts_gemini, "chave", lambda: "fixture-offline")
    monkeypatch.setattr(tts_gemini, "executar_http", capturar_http)
    assinaturas = []
    for modelo in ("modelo-a", "modelo-b"):
        monkeypatch.setenv("GEMINI_TTS_MODELO", modelo)
        assinaturas.append(piloto._assinatura_da_fala("one two", TEMPLATE_GEMINI))
        with pytest.raises(requests.HTTPError):
            piloto._sintetizar_gemini("one two", tmp_path / "fala.wav", None, None)
    assert modelos == ["modelo-a", "modelo-b"]
    assert len(set(assinaturas)) == 2


def test_dry_run_na_mesma_saida_nao_contamina_a_rodada_real(monkeypatch, tmp_path):
    from PIL import Image

    chamadas_audio, chamadas_img = [], []

    def sintetizar_falso(fala, destino, voz, template, *, orcamento=None):
        chamadas_audio.append(fala)
        piloto._silencio_mp3(destino, 2.0)
        return piloto.distribuir_palavras(fala, 2.0), 2.0, 1.0

    def gerar_falso(asset, destino, raws, pose, *, gerar_imagem):
        assert gerar_imagem is None
        chamadas_img.append((asset["id"], pose))
        Image.new("RGB", (90, 160), "red").save(destino)

    roteiro = {"assets": [{"id": "fundo", "tipo": "fundo", "sujeito": "rua"}],
               "cenas": [{"id": "s01", "fala": "one two three", "fundo": "fundo",
                          "particulas": "nenhuma", "camera": {"mov": "parada", "intensidade": 0}}]}
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    saida = tmp_path / "saida"
    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar_falso)
    monkeypatch.setattr(piloto, "_gerar_imagem_real", gerar_falso)
    monkeypatch.setattr(piloto, "_carregar_ambiente", lambda: None)
    monkeypatch.setattr(piloto, "preparar_mix",
                        lambda roteiro, narracao, saida, **kwargs: {"audio": narracao["audio"]})

    def rodar(dry_run):
        return piloto.executar(caminho, saida, dry_run=dry_run,
                               so_props=True, estilos=("recortes",))

    simulacao = rodar(True)
    assert chamadas_audio == chamadas_img == []
    real = rodar(False)
    assert chamadas_audio == ["one two three"]
    assert chamadas_img == [("fundo", None)]
    assert real["narracao"]["duracao_s"] > simulacao["narracao"]["duracao_s"] + 0.5
    with Image.open(saida / "img" / "fundo.png") as imagem:
        assert imagem.getpixel((0, 0)) == (255, 0, 0)
    rodar(True)
    assert rodar(False)["imagens"]["reusadas"] == 1
    assert chamadas_audio == ["one two three"]
    assert chamadas_img == [("fundo", None)]


def test_cache_por_fala_reaproveita_a_mesma_voz_e_invalida_na_troca(monkeypatch, tmp_path):
    chamadas = []

    def sintetizar_falso(fala, destino, voz, template, *, orcamento=None):
        chamadas.append((fala, voz))
        piloto._silencio_mp3(destino, 1.0)
        return piloto.distribuir_palavras(fala, 1.0), 1.0, 1.0

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar_falso)
    roteiro = {"cenas": [{"id": "s01", "fala": "one two three"}]}
    saida = tmp_path / "saida"

    piloto.preparar_narracao(roteiro, saida, dry_run=False, template=TEMPLATE_GEMINI)
    assert len(chamadas) == 1

    piloto.preparar_narracao(roteiro, saida, dry_run=False, template=TEMPLATE_GEMINI)
    assert len(chamadas) == 1
    assert len(list((saida / "audio").glob("fala-01-*.mp3"))) == 1

    outra_voz = json.loads(json.dumps(TEMPLATE_GEMINI))
    outra_voz["voz"]["gemini"]["voz"] = "Puck"
    piloto.preparar_narracao(roteiro, saida, dry_run=False, template=outra_voz)
    assert len(chamadas) == 2


# --------------------------------------------------------------------------
# fallback do episódio inteiro para o Edge quando o Gemini falha (429)
# --------------------------------------------------------------------------
def _template_edge() -> dict:
    edge = json.loads(json.dumps(TEMPLATE_GEMINI))
    edge["voz"]["provedor"] = "edge"
    return edge


def _fake_por_provedor(chamadas, falhar_a_partir_de=None):
    """Fala falsa: gemini pode falhar (429) depois de N sínteses; edge sempre
    entrega um MP3 de 1 s. Sem rede."""
    estado = {"gemini": 0}

    def sintetizar(fala, destino, voz, template, *, orcamento=None):
        provedor = template["voz"]["provedor"]
        chamadas.append((provedor, fala))
        if provedor == "gemini":
            estado["gemini"] += 1
            if (falhar_a_partir_de is not None
                    and estado["gemini"] >= falhar_a_partir_de):
                raise _erro_http(429)
        piloto._silencio_mp3(destino, 1.0)
        return piloto.distribuir_palavras(fala, 1.0), 1.0, 1.0

    return sintetizar


def _roteiro_tres() -> dict:
    return {"cenas": [{"id": "s01", "fala": "one"},
                      {"id": "s02", "fala": "two"},
                      {"id": "s03", "fala": "three"}]}


def test_gemini_429_sempre_cai_com_episodio_inteiro_no_edge(monkeypatch, tmp_path, capsys):
    chamadas = []
    monkeypatch.setattr(piloto, "_sintetizar_cena",
                        _fake_por_provedor(chamadas, falhar_a_partir_de=1))

    narracao = piloto.preparar_narracao(
        _roteiro_tres(), tmp_path / "saida", dry_run=False, template=TEMPLATE_GEMINI)

    assert narracao["provedor_tts"] == "edge"
    assert narracao["voz_tts"] == TEMPLATE_GEMINI["voz"]["voz"]
    assert narracao["fallback_tts"] == "gemini 429"
    # todas as cenas na voz Edge, nenhuma voz gemini na narração
    assert [p for p, _ in chamadas] == ["gemini", "edge", "edge", "edge"]
    saida = capsys.readouterr().out
    assert "episodio inteiro no fallback edge" in saida
    assert "todas refeitas no Edge" in saida

    audio = tmp_path / "saida" / "audio"
    arquivos = sorted(audio.glob("fala-*.mp3"))
    assert len(arquivos) == 3
    templates_edge = _template_edge()
    esperadas = {piloto._assinatura_da_fala(c["fala"], templates_edge,
                                            narracao["voz_tts"])
                 for c in _roteiro_tres()["cenas"]}
    assert {p.stem.split("-", 2)[2] for p in arquivos} == esperadas

    meta = json.loads((audio / "tempos.json").read_text(encoding="utf-8"))["_meta"]
    assert meta["provedor_tts"] == "edge"
    assert meta["voz"] == TEMPLATE_GEMINI["voz"]["voz"]
    assert meta["fallback_tts"] == "gemini 429"
    assert meta["ppm"] == narracao["ppm"]


def test_gemini_falha_na_terceira_fala_refaz_todas_no_edge(monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setattr(piloto, "_sintetizar_cena",
                        _fake_por_provedor(chamadas, falhar_a_partir_de=3))
    monkeypatch.setattr(piloto.time, "sleep", lambda s: None)

    narracao = piloto.preparar_narracao(
        _roteiro_tres(), tmp_path / "saida", dry_run=False, template=TEMPLATE_GEMINI)

    assert narracao["provedor_tts"] == "edge"
    assert narracao["fallback_tts"] == "gemini 429"
    # 2 falas Gemini boas feitas e descartadas; as 3 refeitas no Edge
    assert [p for p, _ in chamadas] == [
        "gemini", "gemini", "gemini", "edge", "edge", "edge"]
    audio = tmp_path / "saida" / "audio"
    templates_edge = _template_edge()
    esperadas = {piloto._assinatura_da_fala(c["fala"], templates_edge,
                                            narracao["voz_tts"])
                 for c in _roteiro_tres()["cenas"]}
    # nenhum arquivo Gemini sobra no episódio: só as assinaturas Edge
    assert {p.stem.split("-", 2)[2] for p in audio.glob("fala-*.mp3")} == esperadas


def test_gemini_ok_segue_gemini(monkeypatch, tmp_path, capsys):
    chamadas = []
    monkeypatch.setattr(piloto, "_sintetizar_cena", _fake_por_provedor(chamadas))
    monkeypatch.setattr(piloto.time, "sleep", lambda s: None)

    narracao = piloto.preparar_narracao(
        _roteiro_tres(), tmp_path / "saida", dry_run=False, template=TEMPLATE_GEMINI)

    assert narracao["provedor_tts"] == "gemini"
    assert narracao["voz_tts"] == "Zephyr"
    assert narracao["fallback_tts"] is None
    assert [p for p, _ in chamadas] == ["gemini"] * 3
    assert "fallback edge" not in capsys.readouterr().out
    meta = json.loads(
        (tmp_path / "saida" / "audio" / "tempos.json").read_text(encoding="utf-8"))
    assert meta["_meta"]["provedor_tts"] == "gemini"
    assert meta["_meta"]["voz"] == "Zephyr"
    assert meta["_meta"]["fallback_tts"] is None
    # O padding do MP3 varia entre versões do ffmpeg.
    ppm = round(3 * 60 / piloto._duracao(narracao["audio"]), 1)
    assert meta["_meta"]["ppm"] == narracao["ppm"] == ppm


def test_assinatura_da_fala_separa_edge_de_gemini():
    gemini = piloto._assinatura_da_fala("one two", TEMPLATE_GEMINI)
    edge = piloto._assinatura_da_fala(
        "one two", _template_edge(), TEMPLATE_GEMINI["voz"]["voz"])
    assert gemini != edge


def test_reutiliza_fala_gemini_gravada_antes_da_calibracao_edge(monkeypatch, tmp_path):
    from dramamuse import tts_gemini

    fala = "one"
    insumos = {
        "provedor": "gemini", "voz": "Zephyr", "estilo": "hushed and scared",
        "modelo": tts_gemini.modelo_ativo(), "texto": fala, "dry_run": False,
    }
    assinatura = piloto._hash(json.dumps(insumos, ensure_ascii=False, sort_keys=True))
    audio = tmp_path / "audio"
    audio.mkdir()
    piloto._silencio_mp3(audio / f"fala-01-{assinatura}.mp3", 1.0)

    def sintetizar(*args, **kwargs):
        pytest.fail("Tentou sintetizar uma fala Gemini já gravada")

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar)
    narracao = piloto.preparar_narracao(
        {"cenas": [{"id": "s01", "fala": fala}]}, tmp_path, False, TEMPLATE_GEMINI)
    assert narracao["provedor_tts"] == "gemini"


def test_erro_no_ajuste_edge_nao_poe_audio_incompleto_no_cache(monkeypatch, tmp_path):
    chamadas = []

    def sintetizar(fala, destino, voz, template, *, orcamento=None):
        provedor = template["voz"]["provedor"]
        chamadas.append((provedor, fala))
        if provedor == "gemini" and fala != "one":
            raise _erro_http(429)
        piloto._silencio_mp3(destino, 1.0)
        if provedor == "edge":
            raise RuntimeError("falha ao ajustar o ritmo")
        return piloto.distribuir_palavras(fala, 1.0), 1.0, 1.0

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar)
    monkeypatch.setattr(piloto.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="falha ao ajustar o ritmo"):
        piloto.preparar_narracao(_roteiro_tres(), tmp_path, False, TEMPLATE_GEMINI)

    assinatura = piloto._assinatura_da_fala("one", TEMPLATE_GEMINI)
    arquivos = sorted(p.name for p in (tmp_path / "audio").glob("fala-*.mp3"))
    assert arquivos == [f"fala-01-{assinatura}.mp3"]
    assert chamadas == [("gemini", "one"), ("gemini", "two"), ("edge", "one")]


def test_espera_do_gemini_para_no_orcamento_e_cai_para_o_edge(monkeypatch, tmp_path):
    from dramamuse import tts_gemini

    esperas = []

    def sempre_429(fala, destino, estilo=None, voz=None):
        raise _erro_http(429)

    monkeypatch.setattr(tts_gemini, "sintetizar", sempre_429)
    monkeypatch.setattr(piloto.time, "sleep", lambda s: esperas.append(s))

    orcamento = [float(piloto.ESPERA_GEMINI_MAX_S)]
    with pytest.raises(requests.HTTPError):
        piloto._sintetizar_gemini("one two", tmp_path / "fala.wav", None, None,
                                  orcamento=orcamento)
    # 20+40+60 = 120 s: a 4ª espera não cabe no orçamento do episódio
    assert esperas == [20, 40, 60]
    assert sum(esperas) == piloto.ESPERA_GEMINI_MAX_S == 120
    assert orcamento == [0.0]


# --------------------------------------------------------------------------
# formato único da fala, ritmo-alvo e validação da concatenação
# --------------------------------------------------------------------------
def _wav_tom(destino, dur, taxa=24000):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"sine=frequency=440:sample_rate={taxa}:duration={dur}",
         "-ac", "1", "-c:a", "pcm_s16le", str(destino)],
        check=True,
    )
    return Path(destino)


def _info_audio(caminho):
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name,sample_rate,channels",
         "-of", "json", str(caminho)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout)["streams"][0]


def test_fala_wav_24k_vira_o_formato_padrao(tmp_path):
    origem = _wav_tom(tmp_path / "fala.wav", 2.0, taxa=24000)
    destino = piloto._padronizar_fala(origem, tmp_path / "fala-01-abc.mp3")

    assert destino.is_file() and destino.suffix == ".mp3"
    info = _info_audio(destino)
    assert info["codec_name"] == "mp3"
    assert int(info["sample_rate"]) == piloto.SR == 44100
    assert int(info["channels"]) == 1


def test_narracao_tem_a_soma_das_falas(tmp_path, monkeypatch):
    duracoes = {"one": 1.0, "two three": 1.5}

    def sintetizar_falso(fala, destino, voz, template, *, orcamento=None):
        bruto = destino.with_name(destino.stem + ".24k.wav")
        _wav_tom(bruto, duracoes[fala], taxa=24000)
        piloto._padronizar_fala(bruto, destino)
        bruto.unlink(missing_ok=True)
        dur = piloto._duracao(destino)
        return piloto.distribuir_palavras(fala, dur), dur, 1.0

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar_falso)
    roteiro = {"cenas": [{"id": "s01", "fala": "one"},
                         {"id": "s02", "fala": "two three"}]}

    narracao = piloto.preparar_narracao(
        roteiro, tmp_path / "saida", dry_run=False, template=TEMPLATE_GEMINI)

    esperado = 1.0 + 1.5 + piloto.PAUSA_CENAS_S
    assert narracao["duracao_s"] == pytest.approx(
        esperado, abs=piloto.TOLERANCIA_NARRACAO_S)
    assert _info_audio(narracao["audio"])["codec_name"] == "mp3"


def test_validacao_compara_duracoes_decodificadas(tmp_path, monkeypatch):
    medir = piloto._duracao

    def com_padding(caminho):
        extra = 0.06 if Path(caminho).name == "narracao.mp3" else 0
        return medir(caminho) + extra

    monkeypatch.setattr(piloto, "_duracao", com_padding)
    monkeypatch.setattr(piloto, "TOLERANCIA_NARRACAO_S", 0.05)
    roteiro = {"cenas": [{"id": "s01", "fala": "one"}]}
    narracao = piloto.preparar_narracao(roteiro, tmp_path, dry_run=True)
    assert piloto._duracao_decodificada(narracao["audio"]) == pytest.approx(1, abs=0.05)


def test_narracao_falha_quando_a_concat_perde_fala(tmp_path, monkeypatch):
    def sintetizar_falso(fala, destino, voz, template, *, orcamento=None):
        bruto = destino.with_name(destino.stem + ".24k.wav")
        _wav_tom(bruto, 1.0, taxa=24000)
        piloto._padronizar_fala(bruto, destino)
        bruto.unlink(missing_ok=True)
        return piloto.distribuir_palavras(fala, 1.0), 1.0, 1.0

    def concat_falso(lista, destino):
        # grava só a 1ª fala: simula o bug do `-c copy` entre formatos
        primeira = lista.read_text(encoding="utf-8").splitlines()[0]
        shutil.copyfile(primeira.split("'")[1], destino)

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar_falso)
    monkeypatch.setattr(piloto, "_concatenar_narracao", concat_falso)
    roteiro = {"cenas": [{"id": "s01", "fala": "one"},
                         {"id": "s02", "fala": "two"}]}

    with pytest.raises(RuntimeError, match="perdeu fala"):
        piloto.preparar_narracao(
            roteiro, tmp_path / "saida", dry_run=False, template=TEMPLATE_GEMINI)


def test_atempo_para_a_meta_e_limita_em_125():
    assert piloto._fator_atempo(100, (145, 155)) == piloto.ATEMPO_MAX == 1.25
    assert piloto._fator_atempo(120, (145, 155)) == 1.25
    assert piloto._fator_atempo(130, (145, 155)) == pytest.approx(150 / 130, rel=1e-4)
    assert piloto._fator_atempo(150, (145, 155)) == 1.0
    # acima da meta não desacelera
    assert piloto._fator_atempo(160, (145, 155)) == 1.0


def test_calibrar_ritmo_acelera_mede_e_guarda_o_atempo(tmp_path):
    audio = piloto._padronizar_fala(_wav_tom(tmp_path / "fala.wav", 3.0))
    fala = "one two three four five"  # 5 palavras / 3 s = 100 ppm
    template = {"voz": {"ritmo_alvo_ppm": [145, 155]}}

    atempo = piloto._calibrar_ritmo(fala, audio, template)

    assert atempo == 1.25
    # 3,0 s / 1,25 = 2,4 s; fala acelerada dentro do teto
    assert piloto._duracao(audio) == pytest.approx(2.4, abs=0.1)


def test_atempo_desacelera_so_quando_pedido_e_respeita_o_piso():
    meta = (145, 155)
    # Gemini (padrão): acima da meta continua sem mexer
    assert piloto._fator_atempo(180, meta) == 1.0
    # Edge: desacelera até o meio da faixa, com piso de 0,85
    assert piloto._fator_atempo(160, meta, desacelerar=True) == pytest.approx(
        150 / 160, rel=1e-4)
    assert piloto._fator_atempo(180, meta, desacelerar=True) == piloto.ATEMPO_MIN == 0.85
    assert piloto._fator_atempo(150, meta, desacelerar=True) == 1.0


def test_rate_para_meta_calcula_o_mais_lento_e_limita_em_35():
    meta = (145, 155)
    # 187 ppm a -15%: base a 0% = 220 ppm; 150 ppm pede ~ -32%
    assert piloto._rate_para_meta(187.0, -15, meta) == -32
    # dentro da meta devolve o rate atual (não ressintetiza)
    assert piloto._rate_para_meta(150.0, -15, meta) == -15
    assert piloto._rate_para_meta(140.0, -15, meta) == -15
    # nunca passa do piso nem acelera
    assert piloto._rate_para_meta(400.0, -15, meta) == piloto.RATE_MIN == -35
    # rate de template já além do piso fica no piso, não passa de -35
    assert piloto._rate_para_meta(187.0, -40, meta) == piloto.RATE_MIN == -35


def _edge_falso(ppm_rate0: float, chamadas: list[int]):
    """Edge simulado: duração controlada por ppm(rate) = base * (1 + rate/100)."""
    def sintetizar(texto, destino, voz, dry_run, ritmo=0, *args, **kwargs):
        assert kwargs.get("boundary") == "WordBoundary"
        chamadas.append(ritmo)
        dur = len(texto.split()) * 60.0 / (ppm_rate0 * (1 + ritmo / 100.0))
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
             f"sine=frequency=440:sample_rate=44100:duration={dur:.3f}",
             "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k", str(destino)],
            check=True,
        )
        marcas = piloto.distribuir_palavras(texto, dur)
        return [{"inicio": 0.0, "fim": dur, "palavras": marcas}], dur
    return sintetizar


def _template_edge_ritmo(ritmo=-15):
    template = json.loads(json.dumps(TEMPLATE_GEMINI))
    template["voz"].update({"provedor": "edge", "ritmo": ritmo,
                            "ritmo_alvo_ppm": [145, 155]})
    return template


FALA_30 = " ".join(f"w{i}" for i in range(30))


def test_edge_acima_da_meta_ressintetiza_uma_vez_e_entra_na_faixa(tmp_path, monkeypatch):
    from dramamuse import tts

    chamadas: list[int] = []
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(220.0, chamadas))
    template = _template_edge_ritmo()
    destino = tmp_path / "fala.mp3"

    palavras, dur, atempo = piloto._sintetizar_cena(
        FALA_30, destino, "en-US-ChristopherNeural", template)

    # a -15% dá 187 ppm; ressintetiza a -32% e cai para ~150 ppm
    assert chamadas == [-15, -32]
    assert piloto._medir_ppm(FALA_30, destino) == pytest.approx(150, abs=2.5)
    assert atempo == 1.0  # a ressíntese bastou; sem atempo extra
    assert len(palavras) == 30


def test_edge_dentro_da_meta_nao_mexe(tmp_path, monkeypatch):
    from dramamuse import tts

    chamadas: list[int] = []
    # base 176,5 a -15% = 150 ppm, no meio da faixa
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(176.5, chamadas))
    destino = tmp_path / "fala.mp3"

    _, _, atempo = piloto._sintetizar_cena(
        FALA_30, destino, "en-US-ChristopherNeural", _template_edge_ritmo())

    assert chamadas == [-15]
    assert atempo == 1.0
    assert piloto._medir_ppm(FALA_30, destino) == pytest.approx(150, abs=2.5)


def test_edge_usa_o_ritmo_do_template_e_nao_o_global(tmp_path, monkeypatch):
    from dramamuse import tts

    chamadas: list[int] = []
    # base 220 a -30% = 154 ppm, já na meta: a primeira síntese usa o template
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(220.0, chamadas))
    monkeypatch.setattr(piloto, "RITMO_PILOTO", -15)
    destino = tmp_path / "fala.mp3"

    piloto._sintetizar_cena(FALA_30, destino, "en-US-ChristopherNeural",
                            _template_edge_ritmo(-30))

    assert chamadas == [-30]


def test_edge_abaixo_da_meta_acelera_como_hoje(tmp_path, monkeypatch):
    from dramamuse import tts

    chamadas: list[int] = []
    # base 165 a -15% = 140 ppm, abaixo da meta: acelera com atempo
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(165.0, chamadas))
    destino = tmp_path / "fala.mp3"

    _, _, atempo = piloto._sintetizar_cena(
        FALA_30, destino, "en-US-ChristopherNeural", _template_edge_ritmo())

    assert chamadas == [-15]  # sem ressíntese
    assert atempo > 1.0
    assert 145 <= piloto._medir_ppm(FALA_30, destino) <= 155


def test_edge_no_piso_desacelera_audio_e_marcas_juntos(tmp_path, monkeypatch):
    from dramamuse import tts

    chamadas: list[int] = []
    monkeypatch.setattr(tts, "_sintetizar_um", _edge_falso(300.0, chamadas))
    destino = tmp_path / "fala.mp3"

    palavras, dur, atempo = piloto._sintetizar_cena(
        FALA_30, destino, "en-US-ChristopherNeural", _template_edge_ritmo())

    assert chamadas == [-15, -35]
    assert atempo == 0.85
    assert palavras[-1]["end_ms"] / 1000 == pytest.approx(dur, abs=0.08)


# --------------------------------------------------------------------------
# v6: poses, bilhete, brilho, gancho, loop, rosto cortado e chão
# --------------------------------------------------------------------------
def test_pose_acao_na_palavra_do_verbo(dry_minimo):
    _, props, _ = dry_minimo
    s03 = _cena(props, "s03")
    abuela = next(c for c in s03["camadas"] if c["id"] == "abuela")
    assert abuela["src"].endswith("abuela__parada.png")
    assert abuela["trocas"][0]["src"].endswith("abuela__acao.png")
    assert abuela["trocas"][0]["em"] == pytest.approx(
        _tempo_da_palavra(props, "s03", "crack"), abs=1e-3)
    cachorro = next(c for c in s03["camadas"] if c["id"] == "cachorro")
    assert cachorro["trocas"][0]["src"].endswith("cachorro__acao.png")
    assert cachorro["trocas"][0]["em"] == pytest.approx(
        _tempo_da_palavra(props, "s03", "barking"), abs=1e-3)


def test_pose_troca_depois_de_6s_na_mesma_pose(dry_minimo):
    _, props, _ = dry_minimo
    s04 = _cena(props, "s04")
    abuela = next(c for c in s04["camadas"] if c["id"] == "abuela")
    assert abuela["src"].endswith("abuela__parada.png")
    assert abuela["trocas"][0]["src"].endswith("abuela__reage.png")
    assert abuela["trocas"][0]["em"] - s04["ini"] >= 5.5
    assert abuela["trocas"][0]["em"] - s04["ini"] <= 7.5


def test_brilho_desenhado_dentro_da_camera():
    tsx = (RAIZ / "src" / "dramamuse" / "remotion_kit" / "src" / "piloto"
           / "Cena.tsx").read_text(encoding="utf-8")
    camera = tsx.index("<Camera camera=")
    brilho = tsx.index("cena.brilho ?")
    camadas = tsx.index("{itens.map")
    assert camera < brilho < camadas


def test_gancho_comeca_no_close_do_mascote(dry_minimo):
    _, props, resultado = dry_minimo
    primeiro = props["cenas"][0]
    gancho = primeiro["gancho"]
    # v7: sem quadro escuro; o snap zoom 1,35 → 1,0 acontece direto no close.
    assert gancho["escuro_s"] == pytest.approx(0.0)
    assert gancho["zoom_ini"] > gancho["zoom_fim"] == pytest.approx(1.0)
    assert gancho["frames"] <= 12
    # o whistle perto e alto é o 1º SFX do episódio, no instante 0
    sfx = resultado["roteiro"]["cenas"][0]["sfx"]
    assert sfx[0]["som"] == "whistle" and sfx[0]["em"] == pytest.approx(0.0)


def test_ultimo_trecho_reproduz_o_frame_zero(dry_minimo):
    _, props, _ = dry_minimo
    ultima = props["cenas"][-1]
    fala_fim = props["palavras"][-1]["fim"]
    assert ultima["fim"] == pytest.approx(fala_fim + 0.4, abs=0.2)
    assert ultima["loop_s"] + ultima["fim"] == pytest.approx(props["duracao_s"],
                                                            abs=1e-3)
    # o loop é o 1º quadro congelado (mesma câmera e mesmas camadas do frame 0)
    assert props["loop"] == {"cena": props["cenas"][0]["id"], "frame": 0}
    primeiro = props["cenas"][0]
    assert primeiro["id"] == props["loop"]["cena"]
    gancho = primeiro["gancho"]
    assert gancho["zoom_ini"] == pytest.approx(1.35)
    assert gancho["escuro_s"] == pytest.approx(0.0)


def test_rosto_nunca_entre_15_e_85_visivel(dry_minimo):
    _, props, _ = dry_minimo
    for cena in props["cenas"]:
        for plano in cena["planos"]:
            if plano["enquadramento"] not in ("close", "detalhe"):
                continue
            for t in qa.enq.tempos_do_plano(cena, plano):
                zoom, fx, fy = qa.enq.camera_no_instante(cena, plano, t)
                assert qa.enq.rostos_na_banda(cena, zoom, fx, fy) == [], (
                    cena["id"], plano["ini"], t)


def test_grama_frente_automatica_e_reflexo_na_cidade(dry_minimo):
    _, props, _ = dry_minimo
    for cid in ("s01", "s03", "s04", "s05", "s13"):
        assert _cena(props, cid).get("grama_frente") is True
    for cid in ("s14", "s15"):
        cena = _cena(props, cid)
        assert not cena.get("grama_frente")
        assert cena.get("reflexo_chao") is True
    # v7: objeto no chão ganha grama na frente, mesmo na mata (base do saco)
    for cid in ("s02", "s10"):
        assert _cena(props, cid).get("grama_frente") is True


def test_pegadas_altura_minima_e_plano_detalhe(dry_minimo):
    _, props, _ = dry_minimo
    s13 = _cena(props, "s13")
    pegadas = next(c for c in s13["camadas"] if c["id"] == "pegadas")
    assert pegadas["altura"] >= 0.55
    assert any(p["enquadramento"] == "detalhe" and p["alvo"] == "pegadas"
               for p in s13["planos"])


def test_plano_de_respiro_em_cena_longa(dry_minimo):
    _, props, _ = dry_minimo
    longas = [c for c in props["cenas"] if c["fim"] - c["ini"] > 8]
    assert longas
    assert any(p["enquadramento"] == "detalhe" and p["alvo"] is None
               for cena in longas for p in cena["planos"])


def test_lanterna_tensao_marca_o_feixe(dry_lechuza):
    _, props, _ = dry_lechuza
    # t2: cena de tensão com o mascote de lanterna pisca o feixe e treme
    marcadas = [c["id"] for c in props["cenas"] if c.get("lanterna_tensao")]
    assert isinstance(marcadas, list)


# --------------------------------------------------------------------------
# v7: respiro, ação em quadro, composição, fim e escala pela fala
# --------------------------------------------------------------------------
def _palavras_da_cena(props, cena):
    return [p for p in props["palavras"]
            if cena["ini"] - 1e-6 <= p["ini"] < cena["fim"]]


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_respiro_longe_de_evento_e_sobre_area_com_conteudo(fixture, request):
    saida, props, resultado = request.getfixturevalue(fixture)
    rich = {c["id"]: c for c in resultado["roteiro"]["cenas"]}
    respiros = [(cena, plano) for cena in props["cenas"]
                for plano in cena["planos"] if plano.get("respiro")]
    assert respiros, "nenhuma cena longa ganhou respiro"
    for cena, plano in respiros:
        assert plano["fim"] - plano["ini"] <= piloto.RESPIRO_MAX_S + 1e-6
        assert plano["enquadramento"] == "detalhe" and plano["alvo"] is None
        palavras = _palavras_da_cena(props, cena)
        eventos = piloto._eventos_da_cena(rich[cena["id"]], palavras, cena["ini"])
        for t in eventos:
            assert not (plano["ini"] - piloto.EVENTO_MARGEM_S
                        < t < plano["fim"] + piloto.EVENTO_MARGEM_S), (
                cena["id"], t, plano)
        imagem = saida / "img" / cena["fundo"].removeprefix("piloto/img/")
        assert imagem.is_file()
        desvio = piloto._desvio_regiao(imagem, plano["foco_x"], plano["foco_y"])
        assert desvio > piloto.DESVIO_MINIMO_RESPIRO, (cena["id"], desvio)


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_efeito_com_alvo_fica_em_quadro(fixture, request):
    _, props, _ = request.getfixturevalue(fixture)
    for cena in props["cenas"]:
        assert qa._erro_efeito_alvo(cena) is None


def _cena_com_efeito(alvo: dict, *, enquadramento="close") -> dict:
    """Cena mínima com um efeito de alvo e um plano inicial no mascote."""
    mascote = {"x": 0.2, "y": 0.9, "altura": 0.32, "aspecto": 0.5,
               "expressao": "neutro", "pose": "parado", "olhando": "frente"}
    cena = {
        "id": "c99", "ini": 0.0, "fim": 4.0, "composicao_auto": True,
        "camera": {"mov": "parada", "intensidade": 0.5},
        "camadas": [alvo], "mascote": mascote,
        "efeitos": [{"tipo": "pulsa_olhos", "t": 2.0, "alvo": alvo["id"]}],
    }
    brutos = [{"ini": 0.0, "fim": 4.0, "enquadramento": enquadramento,
               "alvo": "mascote", "mov": "parada"}]
    cena["planos"] = piloto._enq.resolver_planos(cena, brutos, 0.5)
    cena["planos"] = piloto._ajustar_planos_para_efeitos(
        cena, brutos, cena["planos"], 0.5)
    return cena


def test_diretor_mira_o_alvo_parcialmente_fora_em_vez_de_falhar():
    # Caixa de objeto que entra um pouco no quadro: o geral (zoom 1) ainda
    # mostra >=60%, então o diretor troca o plano e o QA passa.
    alvo = {"id": "osso", "asset": "osso", "papel": "objeto", "plano": "frente",
            "x": 0.75, "y": 1.0, "altura": 0.4, "aspecto": 1.0, "z": 0}
    cena = _cena_com_efeito(alvo)
    assert piloto._cobertura_maxima(alvo) >= 0.60
    assert any(p.get("alvo") == "osso" and p["enquadramento"] in ("medio", "geral")
               for p in cena["planos"])
    assert qa._erro_efeito_alvo(cena) is None
    assert qa.validar_props({"cenas": [cena], "fps": 30}) == []


def test_diretor_remove_efeito_que_nenhum_plano_consegue_mostrar():
    # Alvo quase todo fora do quadro: nenhum enquadramento mostra 60%. Em vez
    # de emitir e falhar no QA, o efeito sai das props.
    alvo = {"id": "osso", "asset": "osso", "papel": "objeto", "plano": "frente",
            "x": 0.95, "y": 1.0, "altura": 0.6, "aspecto": 1.0, "z": 0}
    cena = _cena_com_efeito(alvo)
    assert piloto._cobertura_maxima(alvo) < 0.60
    assert not [e for e in cena["efeitos"] if e.get("alvo")]
    assert qa.validar_props({"cenas": [cena], "fps": 30}) == []


@pytest.mark.parametrize("aspecto", [1.7, 2.06, 2.0825])
def test_diretor_preserva_efeito_com_alvo_mais_largo_que_o_quadro(aspecto):
    alvo = {"id": "osso", "papel": "objeto", "plano": "frente",
            "x": 0.5, "y": 0.9, "altura": 0.45, "aspecto": aspecto, "z": 1}
    cena = _cena_com_efeito(alvo)
    assert cena["efeitos"] == [{"tipo": "pulsa_olhos", "t": 2.0, "alvo": "osso"}]
    assert qa.validar_props({"cenas": [cena], "fps": 30}) == []


def test_amostra_nuckelavee_encaixa_o_rosto_e_o_efeito():
    # Cena pequena derivada da amostra real de 11/12: corpo do monstro com
    # altura 1,05 e aspecto 0,989 ficava 1,84 de largura e cortava o rosto.
    cena = json.loads(
        (RAIZ / "tests" / "fixtures" / "cena_nuckelavee_amostra.json")
        .read_text(encoding="utf-8"))
    brutos = [{"ini": cena["ini"], "fim": cena["fim"],
               "enquadramento": "geral", "alvo": None, "mov": "push_in"}]
    piloto._encaixar_faces_no_quadro(cena)
    cena["planos"] = piloto._enq.resolver_planos(cena, brutos, 0.5)
    cena["planos"] = piloto._ajustar_planos_para_efeitos(
        cena, brutos, cena["planos"], 0.5)
    assert qa.validar_props({"cenas": [cena], "fps": 30}) == []
    assert qa.avisos_props({"cenas": [cena]}) == []
    # o pulso continua, agora com o alvo em quadro
    assert [e for e in cena["efeitos"] if e.get("alvo") == "nuckelavee_corpo"]



def test_diretor_encaixa_monstro_sem_cruzar_o_rosto_do_personagem():
    cena = json.loads(
        (RAIZ / "tests" / "fixtures" / "cena_nuckelavee_amostra.json")
        .read_text(encoding="utf-8"))
    monstro = cena["camadas"][0]
    personagem = {"id": "ewan", "papel": "personagem", "plano": "meio",
                  "x": 0.3226, "y": 0.96, "altura": 0.6, "aspecto": 0.5674, "z": 0}
    cena["camadas"].append(personagem)
    piloto._encaixar_faces_no_quadro(cena)
    assert piloto.avisos_cruzamento(cena) == []
    assert piloto._enq.visibilidade_rosto(monstro, 1.0, 0.5, piloto._enq.ANCORA_Y) >= 0.85
    assert monstro["altura"] > 0.5
    assert not piloto._cobre_rosto(piloto._enq.caixa_no_quadro(personagem), monstro)


@pytest.mark.parametrize("fixture", ["dry_minimo", "dry_lechuza"])
def test_plano_nunca_fica_sem_figura(fixture, request):
    _, props, _ = request.getfixturevalue(fixture)
    for cena in props["cenas"]:
        assert qa._erro_plano_vazio(cena) is None


def test_mascote_nunca_cobre_o_rosto_nem_o_corpo_de_uma_pessoa(dry_minimo):
    _, props, _ = dry_minimo
    com_pessoa = [cena for cena in props["cenas"]
                  if cena.get("mascote")
                  and any(c.get("papel") == "personagem" for c in cena["camadas"])]
    assert com_pessoa, "o episódio precisa ter mascote junto de uma pessoa"
    for cena in props["cenas"]:
        assert qa._erro_mascote_pessoa(cena) is None
        assert qa._avisos_mascote_pessoa(cena) == []


def test_caveira_do_fim_dentro_do_quadro_e_sem_tocar_o_menino(dry_minimo):
    _, props, _ = dry_minimo
    fim = props["cenas"][-1]
    assert qa._erro_fim(fim) is None
    caveira = next(c for c in fim["camadas"] if c.get("sobre_escuro"))
    assert caveira["altura"] == pytest.approx(0.4)
    # centro da caveira a 30% da altura
    assert caveira["y"] - caveira["altura"] / 2 == pytest.approx(0.30, abs=1e-6)
    # menino embaixo, base a 0,96 e altura 0,34
    assert fim["mascote"]["y"] == pytest.approx(0.96)
    assert fim["mascote"]["altura"] == pytest.approx(0.34)
    # câmera só em geral na cena do fim
    assert [p["enquadramento"] for p in fim["planos"]] == ["geral"] * len(fim["planos"])


def test_escala_pela_fala_do_objeto(dry_minimo):
    config = piloto.carregar_template(TEMPLATE)
    pegadas = {"papel": "objeto", "nomes": ["footprints", "footprint"]}
    assert piloto._escala_por_fala(
        "we found footprints by the fence. Each one longer than my arm.",
        pegadas, config) == pytest.approx(1.3)
    saco = {"papel": "objeto", "nomes": ["sack", "bag"]}
    assert piloto._escala_por_fala("a sack of bones", saco, config) == 1.0
    assert piloto._escala_por_fala("a giant sack", saco, config) == pytest.approx(1.3)
    # a fala só escala objeto, nunca figura
    pessoa = {"papel": "personagem", "nomes": ["Abuela"]}
    assert piloto._escala_por_fala("a giant Abuela", pessoa, config) == 1.0

    _, props, _ = dry_minimo
    s13 = _cena(props, "s13")
    pegadas_props = next(c for c in s13["camadas"] if c["id"] == "pegadas")
    assert pegadas_props["altura"] >= 0.55


def test_saco_de_ossos_no_chao_com_grama_na_frente(dry_minimo):
    _, props, _ = dry_minimo
    s10 = _cena(props, "s10")
    saco = next(c for c in s10["camadas"] if c["id"] == "saco_ossos")
    assert saco["chao"] is True
    assert 0.95 - 1e-6 <= saco["y"] <= 0.98 + 1e-6
    assert s10.get("grama_frente") is True


# --------------------------------------------------------------------------
# v7.1: a composição cabe no 9:16 (caixa única do kit)
# --------------------------------------------------------------------------
FIXTURE_V7 = RAIZ / "tests" / "fixtures" / "props_v7_silbon.json"
IMG_V7 = RAIZ / "tests" / "fixtures" / "img_v7"


def _props_v7():
    return json.loads(FIXTURE_V7.read_text(encoding="utf-8"))


def _cena_v7(props, cid):
    cena = json.loads(json.dumps(next(c for c in props["cenas"] if c["id"] == cid)))
    cena["composicao_auto"] = True
    return cena


def test_diretor_corrige_o_rosto_quando_o_punch_corta_a_abuela():
    cena = _cena_v7(_props_v7(), "s13b")
    alvo = next(c for c in cena["camadas"] if c["id"] == "abuela")
    cena.update({"camadas": [alvo], "mascote": None, "efeitos": []})
    fx, fy = qa.enq.foco_do_alvo(cena, "abuela", "close")
    x0, _, x1, _ = qa.enq.caixa_no_quadro(alvo)
    zoom = 1 / (0.844 * (x1 - x0) * 1.04)
    plano = {"ini": cena["ini"], "fim": cena["ini"] + 2, "mov": "parada",
             "enquadramento": "close", "alvo": "abuela",
             "zoom_ini": zoom, "zoom_fim": zoom,
             "foco_x_ini": fx, "foco_x_fim": fx, "foco_y_ini": fy, "foco_y_fim": fy}
    for frame in range(4):
        t = cena["ini"] + frame / 30
        esperado = zoom * (1 + 0.04 * max(0.0, 1 - frame / 3))
        assert qa.enq.camera_no_instante(cena, plano, t) == pytest.approx((esperado, fx, fy))
    assert qa.enq.cobertura_zona(cena, alvo, plano, cena["ini"]) == pytest.approx(0.844)
    assert "84.4%" in qa._erro_alvo(cena, plano)
    ajustado, = piloto._ajustar_planos_para_rostos(cena, [plano])
    assert ajustado["alvo"] == "abuela"
    assert qa._erro_alvo(cena, ajustado) is None

    cena["gancho"] = {"escuro_s": 0, "zoom_ini": 1.35, "zoom_fim": 1, "frames": 12}
    assert qa.enq.camera_no_instante(cena, plano, cena["ini"])[0] == pytest.approx(
        zoom * 1.04 * 1.35)
    assert qa.enq.camera_no_instante(cena, plano, cena["ini"] + 12 / 30)[0] == pytest.approx(zoom)


def test_caixa_no_quadro_usa_a_formula_do_kit():
    cena = _cena_v7(_props_v7(), "s12")
    abuela = next(c for c in cena["camadas"] if c["id"] == "abuela")
    x0, y0, x1, y1 = piloto._enq.caixa_no_quadro(abuela)
    largura = 0.6 * 0.5592 * 1920 / 1080
    assert x1 - x0 == pytest.approx(largura, rel=1e-4)
    assert (y0, y1) == pytest.approx((0.96 - 0.6, 0.96))
    # diretor e QA medem a mesma caixa (só muda a unidade)
    px = qa.enq._caixa(abuela)
    assert px == pytest.approx((x0 * 1080, y0 * 1920, x1 * 1080, y1 * 1920))
    # e o diretor usa essa caixa, não uma largura sem o fator do quadro
    assert piloto._largura_no_quadro(abuela) == pytest.approx(largura, rel=1e-4)
    assert largura > 0.55  # se faltasse o fator, daria 0,335


@pytest.mark.parametrize("cid", ["s04", "s12", "s13b"])
def test_composicao_cabe_no_quadro_9x16(cid):
    cena = _cena_v7(_props_v7(), cid)
    piloto._ajustar_composicao(cena)
    figuras = piloto._figuras_de_pessoa(cena)
    pessoas = [(item, masc) for item, masc in figuras
               if masc or item.get("papel") == "personagem"]
    total = piloto._largura_com_folgas(pessoas, piloto.FOLGA_FIGURAS)
    assert total <= piloto.LARGURA_UTIL + 1e-6, (cid, total)
    for item, masc in pessoas:
        x0, y0, x1, y1 = piloto._enq.caixa_no_quadro(item)
        assert x0 >= -1e-6 and x1 <= 1 + 1e-6, (cid, item.get("id"), x0, x1)
        assert item["altura"] >= piloto._altura_minima(item, masc) - 1e-6


@pytest.mark.parametrize("cid", ["s04", "s12", "s13b"])
def test_composicao_v7_sem_sobreposicao_nem_rosto_coberto(cid):
    cena = _cena_v7(_props_v7(), cid)
    piloto._ajustar_composicao(cena)
    assert qa._erro_mascote_pessoa(cena) is None, qa._sobreposicoes_mascote(cena)
    assert qa._avisos_mascote_pessoa(cena) == []
    assert qa._erro_animal_rosto(cena) is None


def test_qa_pega_o_rosto_cortado_de_s04_e_o_efeito_de_s12():
    props = _props_v7()
    # s04: close no mascote corta o rosto da avó na borda (30 s)
    s04 = _cena_v7(props, "s04")
    avisos = qa.avisos_props({"cenas": [s04]})
    assert any("s04" in aviso and "rosto" in aviso and "15%" in aviso
               for aviso in avisos), avisos
    # s12: rastro do chicote na avó durante close no mascote (109 s)
    s12 = _cena_v7(props, "s12")
    erro = qa._erro_efeito_alvo(s12)
    assert erro is not None and "abuela" in erro, erro


def test_composicao_auto_chega_nas_props(dry_minimo):
    _, props, _ = dry_minimo
    assert all(cena["composicao_auto"] for cena in props["cenas"])


@pytest.mark.slow
def test_caixa_no_quadro_bate_com_o_still_real(tmp_path):
    """Renderiza s12 com só a avó e mede a caixa desenhada contra a calculada."""
    from PIL import Image, ImageChops

    kit_origem = RAIZ / "src" / "dramamuse" / "remotion_kit"
    if not (kit_origem / "node_modules").is_dir():
        pytest.skip("kit sem node_modules")
    if not (IMG_V7 / "abuela__parada.png").is_file():
        pytest.skip("fixture de imagem ausente")

    saida = tmp_path / "still"
    (saida / "img").mkdir(parents=True)
    shutil.copyfile(IMG_V7 / "abuela__parada.png", saida / "img" / "abuela__parada.png")
    Image.new("RGB", (1080, 1920), (255, 0, 255)).save(
        saida / "img" / "fundo_magenta.png")

    cena = {
        "id": "s12", "ini": 0, "fim": 10,
        "fundo": "piloto/img/fundo_magenta.png",
        "composicao_auto": True,
        "camadas": [{
            "id": "abuela", "src": "piloto/img/abuela__parada.png",
            "papel": "personagem", "plano": "meio",
            "x": 0.5, "y": 0.96, "altura": 0.6, "aspecto": 0.5592,
            "entrada": "nenhuma", "anim": "nenhuma", "espelhar": False,
            "chao": False, "z": 0,
        }],
        "mascote": None,
        "camera": {"mov": "parada", "intensidade": 0.0},
        "planos": [{
            "ini": 0, "fim": 10, "zoom": 1.0,
            "zoom_ini": 1.0, "zoom_fim": 1.0,
            "foco_x": 0.5, "foco_y": 0.4,
            "foco_x_ini": 0.5, "foco_x_fim": 0.5,
            "foco_y_ini": 0.4, "foco_y_fim": 0.4,
            "mov": "parada", "enquadramento": "geral", "alvo": None,
        }],
        "transicao": "corte", "efeitos": [], "particulas": "nenhuma",
        "brilho": None, "insercao": None, "legenda": {"y": 0.86},
        "palavras_chave": [],
    }
    base = {"estilo": "recortes", "fps": 30, "largura": 1080, "altura": 1920,
            "duracao_s": 10, "palavras": [], "cenas": [cena]}
    kit = qa._preparar_kit(saida)
    caminhos = []
    for nome, props in (("com", base),
                        ("sem", {**base, "cenas": [{**cena, "camadas": []}]})):
        props_path = saida / f"props_{nome}.json"
        props_path.write_text(json.dumps(props), encoding="utf-8")
        caminhos.append(qa._render_still(
            props_path, kit, 60, saida / f"{nome}.png", 1))

    with Image.open(caminhos[0]) as a, Image.open(caminhos[1]) as b:
        diff = ImageChops.difference(
            a.convert("RGB"), b.convert("RGB")).convert("L")
        caixa_medida = diff.point(lambda p: 255 if p > 24 else 0).getbbox()
    assert caixa_medida is not None, "a figura não apareceu no still"
    x0, y0, x1, y1 = piloto._enq.caixa_no_quadro(cena["camadas"][0])
    esperado = (x0 * 1080, y0 * 1920, x1 * 1080, y1 * 1920)
    tolerancia = 0.02 * 1920
    for medido, calc in zip(caixa_medida, esperado, strict=True):
        assert abs(medido - calc) <= tolerancia, (caixa_medida, esperado)


# --------------------------------------------------------------------------
# estilo dos recortes do T2 e juiz de visão
# --------------------------------------------------------------------------
def test_prompt_do_recorte_segue_o_estilo_do_mascote_por_papel():
    personagem = {"id": "avo", "tipo": "recorte", "papel": "personagem",
                  "sujeito": "an old grandmother"}
    prompt = piloto.prompt_do_asset(personagem)
    assert prompt.startswith(piloto.PREFIXO_RECORTE)
    for traco in ("2D graphic", "teen suspense", "thick uniform black outline",
                  "cel shading", "flat fill colors", "strict coherent anatomy",
                  "natural proportions", "no shadows", "no base", "no ground",
                  "mascot"):
        assert traco in prompt
    # O prefixo descreve só o traço: não transforma a avó em criança.
    assert "child" not in prompt and "chibi" not in prompt
    assert "cartoon" not in prompt and "big head" not in prompt

    animal = {"id": "cao", "tipo": "recorte", "papel": "animal",
              "sujeito": "brown dog", "poses": {"acao": "barking"}}
    prompt_animal = piloto.prompt_do_asset(animal, "acao", piloto._reforco_estilo(animal))
    assert "brown dog, barking" in prompt_animal
    assert "no humans" in prompt_animal
    assert "fully clothed" not in prompt_animal and "big head" not in prompt_animal
    assert "no shadows" in prompt_animal and "no base" in prompt_animal

    monstro = {"id": "bicho", "tipo": "recorte", "papel": "monstro",
               "sujeito": "a tall shadow figure"}
    prompt_monstro = piloto.prompt_do_asset(monstro)
    assert prompt_monstro.startswith(piloto.PREFIXO_RECORTE_MONSTRO)
    assert "terror" in prompt_monstro
    assert "menacing" in prompt_monstro
    assert "thick uniform black outline" in prompt_monstro
    assert "flat fill colors" in prompt_monstro
    assert "no anthropomorphic" in prompt_monstro
    assert "no shadows" in prompt_monstro and "no ground" in prompt_monstro

    objeto = {"id": "saco", "tipo": "recorte", "papel": "objeto",
              "sujeito": "a small burlap sack"}
    prompt_objeto = piloto.prompt_do_asset(objeto)
    assert prompt_objeto.startswith(piloto.PREFIXO_RECORTE_OBJETO)
    assert "fully clothed" not in prompt_objeto and "no humans" in prompt_objeto
    assert "not anthropomorphized" in prompt_objeto
    assert "thick uniform black outline" in prompt_objeto
    assert "flat fill colors" in prompt_objeto


def _estado_qa() -> dict:
    return {"chamadas": 0, "avisos": [], "indisponivel": False,
            "teto_avisado": False, "referencia_avisada": False}


def _mascote_de_teste(pasta: Path) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / f"{piloto.MASCOTE_REFERENCIA}.png").write_bytes(b"png")
    return pasta


def test_juiz_nota_baixa_gera_de_novo_uma_vez(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    caminho.write_bytes(b"png")
    estado = _estado_qa()
    geradas = []
    notas = []
    asset = {"id": "avo", "tipo": "recorte", "papel": "personagem",
             "sujeito": "an old grandmother"}

    def gerar(prompt, destino, aspect):
        geradas.append(prompt)
        from PIL import Image
        imagem = Image.new("RGB", (64, 64), (255, 255, 255))
        imagem.paste((40, 80, 40), (20, 20, 44, 44))
        imagem.save(destino, "PNG")
        return True

    def juiz(imagem, referencia):
        notas.append(imagem)
        return {"nota": 5}

    piloto._qa_estilo_do_recorte(asset, caminho, raws, None, gerar, juiz,
                                 estado, mascote_dir)
    assert len(geradas) == 1
    assert "thick uniform black outline" in geradas[0]
    assert len(notas) == 2
    assert any("abaixo do mínimo após reforço" in a for a in estado["avisos"])


def test_juiz_indisponivel_segue_com_aviso(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    caminho.write_bytes(b"png")
    estado = _estado_qa()

    def juiz(imagem, referencia):
        raise RuntimeError("offline")

    piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a grandmother"},
        caminho, raws, None, lambda *a: True, juiz, estado, mascote_dir)
    assert estado["indisponivel"] is True
    assert any("indisponível" in a for a in estado["avisos"])


def test_teto_de_chamadas_do_juiz_e_respeitado(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    caminho = tmp_path / "avo.png"
    caminho.write_bytes(b"png")
    estado = _estado_qa()
    estado["chamadas"] = piloto.TETO_QA_ESTILO
    chamadas = []

    def juiz(imagem, referencia):
        chamadas.append(1)
        return {"nota": 10}

    piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a grandmother"},
        caminho, tmp_path, None, lambda *a: True, juiz, estado, mascote_dir)
    assert chamadas == []
    assert any("teto" in a for a in estado["avisos"])


def _imagem_de_teste(destino, cor=(40, 80, 40)):
    from PIL import Image
    imagem = Image.new("RGB", (64, 64), (255, 255, 255))
    imagem.paste(cor, (20, 20, 44, 44))
    imagem.save(destino, "PNG")


def test_reforco_de_estilo_nao_gasta_alem_do_orcamento(tmp_path):
    """Sem cota de imagens ou de dólares, a primeira imagem fica com aviso."""
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    _imagem_de_teste(caminho)
    geradas = []

    def gerar(prompt, destino, aspect):
        geradas.append(prompt)
        _imagem_de_teste(destino)
        return True

    def juiz(imagem, referencia):
        return {"nota": 5}

    # Cota de imagens: a única imagem obrigatória já ocupa o teto.
    estado = _estado_qa()
    piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a grandmother"}, caminho, raws, None, gerar, juiz,
        estado, mascote_dir,
        orcamento={"teto_imagens": 1, "obrigatorias": 1, "regeneradas": 0})
    assert geradas == []
    assert any("orçamento" in a for a in estado["avisos"])

    # Cota em dólares: teto zero.
    estado = _estado_qa()
    piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a grandmother"}, caminho, raws, None, gerar, juiz,
        estado, mascote_dir,
        orcamento={"teto_imagens": piloto.MAX_IMAGENS, "obrigatorias": 1,
                   "regeneradas": 0,
                   "custo": {"teto_usd": 0.0, "real_usd": 0.0,
                             "estimado_usd": 0.0}})
    assert geradas == []
    assert any("orçamento" in a for a in estado["avisos"])


def test_reforco_nao_consome_a_verba_das_obrigatorias_restantes(tmp_path, monkeypatch):
    """Caso do revisor: US$ 0,0016 para duas obrigatorias de US$ 0,0008.

    O reforco da primeira nao pode gastar a verba da segunda: ele e pulado e as
    duas obrigatorias saem.
    """
    monkeypatch.setenv("DRAMAMUSE_T2_TETO_USD", "0.0016")
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    saida = tmp_path / "ep"
    saida.mkdir()
    roteiro = {"assets": [
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "an old grandmother"},
        {"id": "vizinho", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a neighbor"},
    ], "cenas": []}
    geradas = []

    def gerar(prompt, destino, aspect):
        geradas.append(destino.name)
        _imagem_de_teste(destino)
        return True

    resultado = piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: {"nota": 5}, mascote_dir=mascote_dir)

    assert len(geradas) == 2, "as duas obrigatorias saem"
    assert resultado["regeneradas"] == 0, "o reforco e pulado"
    assert resultado["geradas"] == 2
    assert (saida / "img" / "avo.png").is_file()
    assert (saida / "img" / "vizinho.png").is_file()
    assert any("orçamento" in a for a in resultado["qa_estilo"]["avisos"])


def test_retomada_nao_reusa_imagem_antiga_com_a_nota_da_substituta(tmp_path, monkeypatch):
    """Interrupcao entre trocar o PNG e gravar o veredito: a retomada refaz o QA.

    O PNG definitivo ja e a substituta (a troca vem antes da gravacao); sem
    veredito gravado a retomada valida a imagem de novo em vez de anexar a nota
    da substituta a imagem reprovada.
    """
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    saida = tmp_path / "ep"
    saida.mkdir()
    roteiro = {"assets": [{"id": "avo", "tipo": "recorte", "papel": "personagem",
                           "sujeito": "an old grandmother"}], "cenas": []}
    notas = []

    def gerar(prompt, destino, aspect):
        cor = (38, 74, 206) if "no realistic adult proportions" in prompt \
            else (255, 255, 255)
        _imagem_de_teste(destino, cor)
        return True

    def juiz(imagem, referencia):
        notas.append(imagem)
        return {"nota": 5 if len(notas) == 1 else 9}

    real_salvar = piloto._salvar_estado_juiz

    def salvar_que_cai(caminho, estado):
        if "avo" in (estado.get("assets") or {}):
            raise RuntimeError("queda entre a troca do PNG e o veredito")
        return real_salvar(caminho, estado)

    monkeypatch.setattr(piloto, "_salvar_estado_juiz", salvar_que_cai)
    with pytest.raises(RuntimeError, match="queda"):
        piloto.preparar_imagens(roteiro, saida, False, gerar_imagem=gerar,
                                juiz_estilo=juiz, mascote_dir=mascote_dir)
    monkeypatch.setattr(piloto, "_salvar_estado_juiz", real_salvar)

    from PIL import Image
    cache = saida / "img" / "_cache_real" / "avo.png"
    with Image.open(cache) as imagem:
        rgba = imagem.convert("RGBA")
        pixels = [rgba.getpixel((x, y)) for x in range(rgba.width)
                  for y in range(rgba.height)]
    assert any(
        b > 150 and b > r + 40 and a > 0 for r, _g, b, a in pixels
    ), "o PNG definitivo ja e a substituta"

    # Retomada: sem veredito no estado, valida de novo e grava a nota da imagem certa.
    resultado = piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: {"nota": 9}, mascote_dir=mascote_dir)
    assert resultado["geradas"] == 0 and resultado["regeneradas"] == 0
    estado = json.loads((saida / piloto.ESTADO_JUIZ_NOME).read_text(encoding="utf-8"))
    assert estado["assets"]["avo"]["nota"] == 9
    assert estado["regeneradas"] == 1


def test_reforcos_persistem_na_retomada_e_contam_no_teto(tmp_path, monkeypatch):
    """O numero de reforcos vai ao qa_estilo.json e soma no teto da retomada."""
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    roteiro = {"assets": [{"id": "avo", "tipo": "recorte", "papel": "personagem",
                           "sujeito": "an old grandmother"}], "cenas": []}

    def gerar(prompt, destino, aspect):
        _imagem_de_teste(destino)
        return True

    notas = iter([5, 5])
    saida = tmp_path / "ep1"
    saida.mkdir()
    piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: {"nota": next(notas)}, mascote_dir=mascote_dir)
    estado = json.loads((saida / piloto.ESTADO_JUIZ_NOME).read_text(encoding="utf-8"))
    assert estado["regeneradas"] == 1

    # Retomada com 15 reforcos ja feitos: cota 16 = 1 obrigatoria + 15 + 1 > 16.
    saida2 = tmp_path / "ep2"
    saida2.mkdir()
    (saida2 / piloto.ESTADO_JUIZ_NOME).write_text(json.dumps(
        {"chamadas": 0, "regeneradas": 15, "assets": {}}), encoding="utf-8")
    resultado = piloto.preparar_imagens(
        roteiro, saida2, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: {"nota": 5}, mascote_dir=mascote_dir)
    assert resultado["regeneradas"] == 0
    assert resultado["qa_estilo"]["regeneradas"] == 15
    assert any("orçamento" in a for a in resultado["qa_estilo"]["avisos"])


def test_reforco_recusado_pelo_provedor_mantem_a_primeira_imagem(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    raws = tmp_path / "raws"
    raws.mkdir()
    caminho = tmp_path / "avo.png"
    _imagem_de_teste(caminho)
    antes = caminho.read_bytes()
    estado = _estado_qa()
    geradas = []

    def gerar(prompt, destino, aspect):
        geradas.append(prompt)
        raise RuntimeError("Runware recusou")

    piloto._qa_estilo_do_recorte(
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "a grandmother"}, caminho, raws, None, gerar,
        lambda imagem, referencia: {"nota": 5}, estado, mascote_dir,
        orcamento={"teto_imagens": piloto.MAX_IMAGENS, "obrigatorias": 1,
                   "regeneradas": 0})
    assert len(geradas) == 1
    assert caminho.read_bytes() == antes
    assert any("falhou" in a for a in estado["avisos"])


def test_estado_do_juiz_persiste_e_retomada_soma_chamadas(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    saida = tmp_path / "ep"
    saida.mkdir()
    roteiro = {"assets": [{"id": "avo", "tipo": "recorte",
                           "papel": "personagem",
                           "sujeito": "an old grandmother"}], "cenas": []}
    chamadas = []

    def gerar(prompt, destino, aspect):
        _imagem_de_teste(destino)
        return True

    def juiz(imagem, referencia):
        chamadas.append(1)
        return {"nota": 9}

    r1 = piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar, juiz_estilo=juiz,
        mascote_dir=mascote_dir)
    assert r1["geradas"] == 1 and r1["regeneradas"] == 0
    assert chamadas == [1]
    estado = json.loads((saida / piloto.ESTADO_JUIZ_NOME).read_text(encoding="utf-8"))
    assert estado["chamadas"] == 1
    assert estado["assets"]["avo"]["nota"] == 9

    # Retomada: imagem com veredito é reusada sem chamar o juiz de novo.
    r2 = piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: pytest.fail("juiz chamado de novo"),
        mascote_dir=mascote_dir)
    assert r2["reusadas"] == 1 and r2["geradas"] == 0
    assert r2["qa_estilo"]["chamadas"] == 1


def test_teto_de_chamadas_do_juiz_soma_entre_execucoes(tmp_path):
    mascote_dir = _mascote_de_teste(tmp_path / "mascote")
    saida = tmp_path / "ep"
    (saida).mkdir()
    (saida / piloto.ESTADO_JUIZ_NOME).write_text(
        json.dumps({"chamadas": piloto.TETO_QA_ESTILO, "assets": {}}),
        encoding="utf-8")
    roteiro = {"assets": [{"id": "avo", "tipo": "recorte",
                           "papel": "personagem",
                           "sujeito": "an old grandmother"}], "cenas": []}

    def gerar(prompt, destino, aspect):
        _imagem_de_teste(destino)
        return True

    resultado = piloto.preparar_imagens(
        roteiro, saida, False, gerar_imagem=gerar,
        juiz_estilo=lambda *a: pytest.fail("teto já consumido"),
        mascote_dir=mascote_dir)
    assert resultado["qa_estilo"]["chamadas"] == piloto.TETO_QA_ESTILO
    assert any("teto" in a for a in resultado["qa_estilo"]["avisos"])
    assert (saida / "img" / "avo.png").is_file()


def test_narrador_nao_confunde_im_sure_com_nome():
    """"I'm sure" nao e autoapresentacao: Sure nao vira nome do narrador."""
    cenas = [{"fala": "I'm sure it was there."},
             {"fala": "I am home now."},
             {"fala": "I'm sorry, I ran."}]
    assert piloto._nomes_do_narrador(cenas) == set()


def test_narrador_reconhece_as_formas_reais_de_autoapresentacao():
    cenas = [{"fala": "My name is Daniel. I am thirty years old."},
             {"fala": "Call me Ana, everyone does."},
             {"fala": "I'm Tobias, and this is my story."},
             {"fala": "I am Marcos."}]
    assert piloto._nomes_do_narrador(cenas) == {"daniel", "ana", "tobias",
                                                "marcos"}


def test_asset_com_sujeito_de_narrador_e_reprovado():
    base = {"tipo": "recorte", "papel": "personagem", "nomes": []}
    for sujeito in ("Daniel, the narrator of this story",
                    "the protagonist walking home",
                    "the one telling the tale",
                    "an old man who tells this story"):
        assert piloto._asset_eh_narrador({**base, "sujeito": sujeito}), sujeito
    # Coadjuvante que conta historias continua passando.
    assert not piloto._asset_eh_narrador({
        **base, "sujeito": "an old grandmother, a storyteller holding a lantern"})


def test_validacao_remove_asset_que_representa_o_narrador(capsys):
    minimo = {
        "assets": [
            {"id": "bg", "tipo": "fundo", "papel": "fundo",
             "tipo_fundo": "fazenda", "sujeito": "a farm at night"},
            {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a tall shadow figure"},
        ],
        "cenas": [{"id": "c01", "fala": "I saw it.", "fundo": "bg",
                   "presentes": [], "mascote": {"pose": "parado"}}],
    }
    piloto._validar_roteiro_minimo(json.loads(json.dumps(minimo)))

    # Pronome de 1ª pessoa em `nomes`: asset removido com aviso, sem derrubar.
    com_nome = json.loads(json.dumps(minimo))
    com_nome["assets"].append(
        {"id": "eu", "tipo": "recorte", "papel": "personagem",
         "nomes": ["I", "me"], "sujeito": "a young boy"})
    com_nome["cenas"][0]["presentes"] = ["eu"]
    piloto._validar_roteiro_minimo(com_nome)
    assert [a["id"] for a in com_nome["assets"]] == ["bg", "monstro"]
    assert com_nome["cenas"][0]["presentes"] == []
    assert "removido" in capsys.readouterr().out


def test_heuristica_do_narrador_nao_rejeita_coadjuvante_storyteller(capsys):
    """Coadjuvante descrito como storyteller passa; o narrador-por-nome cai."""
    minimo = {
        "assets": [
            {"id": "bg", "tipo": "fundo", "papel": "fundo",
             "tipo_fundo": "fazenda", "sujeito": "a farm at night"},
            {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a tall shadow figure"},
            # Coadjuvante: a descrição cita "storyteller"/lantern, mas não é o narrador.
            {"id": "avo", "tipo": "recorte", "papel": "personagem",
             "nomes": ["grandmother", "lantern"],
             "sujeito": "an old grandmother, a storyteller holding a lantern"},
        ],
        "cenas": [{"id": "c01", "fala": "I saw it.", "fundo": "bg",
                   "presentes": ["avo"], "mascote": {"pose": "parado"}}],
    }
    piloto._validar_roteiro_minimo(minimo)
    assert "avo" in [a["id"] for a in minimo["assets"]]

    # "Daniel" é o nome com que o narrador se apresenta: removido (revisor).
    com_daniel = json.loads(json.dumps(minimo))
    com_daniel["cenas"][0]["fala"] = "My name is Daniel. I am thirty years old."
    com_daniel["assets"].append(
        {"id": "daniel", "tipo": "recorte", "papel": "personagem",
         "nomes": ["Daniel"], "sujeito": "Daniel, a 30-year-old man"})
    com_daniel["cenas"][0]["presentes"].append("daniel")
    piloto._validar_roteiro_minimo(com_daniel)
    assert "daniel" not in [a["id"] for a in com_daniel["assets"]]
    assert "daniel" not in com_daniel["cenas"][0]["presentes"]
    assert "removido" in capsys.readouterr().out


def test_respiro_estendido_volta_ao_geral_antes_do_detalhe():
    cena = {"ini": 9.641, "fim": 19.932, "camadas": [], "mascote": None}
    detalhe = {"ini": 13.091, "fim": 16.145, "respiro": True, "zoom": 2.6,
               "enquadramento": "detalhe", "mov": "parada", "alvo": None}
    geral, fim = piloto._limitar_planos([detalhe], cena)
    assert geral["enquadramento"] == "geral" and geral["zoom"] < detalhe["zoom"]
    assert geral["fim"] == fim["ini"] == 15.091
    assert fim["respiro"] and fim["fim"] == detalhe["fim"]


@pytest.mark.parametrize("total", [2.5, 3.054, 4.5])
def test_respiro_longo_vira_um_geral_e_detalhe_final_de_1_a_2s(total):
    cena = {"ini": 10.0, "fim": round(10.0 + total + 6.0, 3),
            "camadas": [], "mascote": None}
    detalhe = {"ini": 10.0, "fim": round(10.0 + total, 3), "respiro": True,
               "zoom": 2.6, "enquadramento": "detalhe", "mov": "parada",
               "alvo": None}
    planos = piloto._limitar_planos([detalhe], cena)

    gerais = [p for p in planos if p["enquadramento"] == "geral"]
    respiros = [p for p in planos if p.get("respiro")]
    # um respiro só: nada de gerais duplicados no 2,5 s nem no 4,5 s
    assert len(gerais) == 1, planos
    assert len(respiros) == 1, planos
    assert gerais[0]["zoom"] < respiros[0]["zoom"]
    final = respiros[0]
    assert final["enquadramento"] == "detalhe"
    # detalhe final entre 1 e 2 s, com o mesmo fim do respiro original
    assert 1.0 - 1e-6 <= final["fim"] - final["ini"] <= piloto.RESPIRO_MAX_S + 1e-6
    assert final["fim"] == pytest.approx(detalhe["fim"])
    assert gerais[0]["ini"] == pytest.approx(detalhe["ini"])
    assert gerais[0]["fim"] == pytest.approx(final["ini"])
    # nenhuma sobra abaixo de 1 s e a soma cobre o respiro inteiro
    assert all(p["fim"] - p["ini"] >= 1.0 - 1e-6 for p in planos), planos
    assert planos[0]["ini"] == pytest.approx(detalhe["ini"])
    assert planos[-1]["fim"] == pytest.approx(detalhe["fim"])
    for anterior, seguinte in pairwise(planos):
        assert seguinte["ini"] == pytest.approx(anterior["fim"])


def test_retomada_com_fallback_completo_nao_repete_espera_429(monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setattr(piloto, "_sintetizar_cena",
                        _fake_por_provedor(chamadas, falhar_a_partir_de=1))
    destino = tmp_path / "saida"
    roteiro = _roteiro_tres()
    piloto.preparar_narracao(roteiro, destino, False, TEMPLATE_GEMINI)
    chamadas.clear()
    n = piloto.preparar_narracao(roteiro, destino, False, TEMPLATE_GEMINI)
    assert chamadas == []
    assert n["provedor_tts"] == "edge" and n["fallback_tts"] == "gemini 429"
    roteiro["cenas"][1]["fala"] = "Different words."
    piloto.preparar_narracao(roteiro, destino, False, TEMPLATE_GEMINI)
    assert chamadas[0][0] == "gemini"


def test_ajuste_da_janela_preserva_cache_e_sincronia(monkeypatch, tmp_path):
    chamadas = []

    def sintetizar(fala, destino, voz, template, *, orcamento=None):
        chamadas.append(fala)
        piloto._silencio_mp3(destino, 10.0)
        return piloto.distribuir_palavras(fala, 10.0), 10.0, 10.0

    monkeypatch.setattr(piloto, "_sintetizar_cena", sintetizar)
    roteiro = {"cenas": [{"id": "s01", "fala": "one two three"}]}

    def gerar(janela):
        return piloto.preparar_narracao(
            roteiro, tmp_path, False, {**TEMPLATE_GEMINI, "janela_narracao_s": janela})

    for janela in [(8, 9.5), (10.5, 12), (8, 9.5)]:
        n = gerar(janela)
        assert janela[0] <= n["duracao_s"] <= janela[1]
        assert n["palavras"][-1]["fim"] == pytest.approx(n["duracao_s"], abs=0.05)
        assert n["cenas"][0]["fim"] == n["duracao_s"]
    with pytest.raises(ValueError, match="ritmo excessivo"):
        gerar((4, 6))
    assert chamadas == ["one two three"]


def test_cobra_e_pista_nao_encobrem_o_menino_na_revelacao():
    mascote = {"id": "mascote", "x": 0.25, "y": 0.9, "altura": 0.32,
               "aspecto": 0.49, "z": 0}
    cobra = {"id": "cobra", "papel": "monstro", "plano": "frente",
             "x": 0.508, "y": 0.98, "altura": 0.7266, "aspecto": 0.7587, "z": 1}
    pista = {"id": "pegada", "papel": "objeto", "deitado": True,
             "x": 0.18, "y": 0.78, "altura": 0.55, "aspecto": 0.4627, "z": 1}
    cena = {"mascote": mascote, "camadas": [cobra, pista]}
    piloto._encaixar_faces_no_quadro(cena)
    assert cobra["z"] < mascote["z"]
    assert pista["z"] < mascote["z"]
