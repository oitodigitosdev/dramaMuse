"""Biblioteca de assets: catálogo, importadores e ligação no T2.

Tudo offline: arquivos fictícios em `tmp_path`, `DRAMAMUSE_BIBLIOTECA` aponta
para a pasta do teste e o piloto roda em `--dry-run`.
"""
import json
import math
import struct
import wave
from pathlib import Path

import pytest

from dramamuse import biblioteca
from dramamuse.templates import animado

RAIZ = Path(__file__).resolve().parents[1]
PILOTO = animado.PILOTO


# --------------------------------------------------------------------------
# ajudantes
# --------------------------------------------------------------------------
def _wav(caminho: Path, dur: float = 0.25) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    taxa = 8000
    quadros = int(taxa * dur)
    dados = b"".join(
        struct.pack("<h", int(1800 * math.sin(2 * math.pi * 440 * i / taxa)))
        for i in range(quadros))
    with wave.open(str(caminho), "wb") as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(taxa)
        arquivo.writeframes(dados)
    return caminho


def _png(caminho: Path) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"\x89PNG\r\n\x1a\nficticio")
    return caminho


def _sfx_entry(id_: str, *, tags=("dog", "bark"), pagina="https://exemplo/sfx"):
    return {
        "id": id_,
        "tipo": "sfx",
        "estilo": "neutro",
        "tags": list(tags),
        "nomes": [],
        "descricao": id_.replace("_", " "),
        "origem": {"fonte": "pixabay", "pagina": pagina,
                   "autor": "Fulano", "licenca": "Pixabay Content License"},
    }


@pytest.fixture
def lib(tmp_path, monkeypatch):
    raiz = tmp_path / "biblioteca"
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(raiz))
    return raiz


# --------------------------------------------------------------------------
# catálogo
# --------------------------------------------------------------------------
def test_importar_obter_buscar_e_verificar(lib, tmp_path):
    fonte = _wav(tmp_path / "fonte" / "latido.wav")
    entrada = biblioteca.importar({"base": fonte}, _sfx_entry("latido_cao"))

    assert entrada["arquivos"] == {"base": "sfx/latido_cao.wav"}
    assert (lib / "sfx" / "latido_cao.wav").is_file()
    assert (lib / biblioteca.PROTECAO).is_file()

    assert biblioteca.obter("latido_cao") == entrada
    achados = biblioteca.buscar("sfx", ["bark"], template="animado")
    assert [e["id"] for e in achados] == ["latido_cao"]
    assert biblioteca.buscar("sfx", ["nada"]) == []

    resultado = biblioteca.verificar()
    assert resultado == {"ok": True, "assets": 1, "problemas": []}


def test_id_duplicado_sha_igual_e_noop_e_sha_diferente_erro(lib, tmp_path):
    fonte = _wav(tmp_path / "a.wav")
    biblioteca.importar({"base": fonte}, _sfx_entry("latido_cao"))
    de_novo = biblioteca.importar({"base": fonte}, _sfx_entry("latido_cao"))
    assert de_novo["id"] == "latido_cao"
    catalogo = (lib / biblioteca.CATALOGO).read_text(encoding="utf-8").splitlines()
    assert len(catalogo) == 1

    outra = _wav(tmp_path / "b.wav", dur=0.4)
    with pytest.raises(ValueError, match="sha diferente"):
        biblioteca.importar({"base": outra}, _sfx_entry("latido_cao"))


def test_linha_corrompida_ignorada(lib, tmp_path):
    fonte = _wav(tmp_path / "a.wav")
    biblioteca.importar({"base": fonte}, _sfx_entry("bark"))
    with open(lib / biblioteca.CATALOGO, "a", encoding="utf-8") as arquivo:
        arquivo.write("isto não é json\n")
    assert list(biblioteca.carregar()) == ["bark"]
    resultado = biblioteca.verificar()
    assert resultado["ok"] is False
    assert any("corrompida" in p for p in resultado["problemas"])


def test_append_depois_de_linha_truncada_nao_cola_entradas(lib, tmp_path):
    fonte_a = _wav(tmp_path / "a.wav")
    fonte_b = _wav(tmp_path / "b.wav", dur=0.4)
    biblioteca.importar({"base": fonte_a}, _sfx_entry("bark"))
    caminho = lib / biblioteca.CATALOGO
    with open(caminho, "rb") as arquivo:
        inteiro = arquivo.read()
    # Simula a última linha truncada no meio, sem `\n`.
    caminho.write_bytes(inteiro[: len(inteiro) // 2])

    biblioteca.importar({"base": fonte_b}, _sfx_entry("latido"))
    catalogo = biblioteca.carregar()
    assert "latido" in catalogo
    assert catalogo["latido"]["arquivos"] == {"base": "sfx/latido.wav"}
    assert biblioteca.verificar()["ok"] is False
    # o arquivo antigo fica isolado numa linha corrompida, não colado na nova
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    assert any("latido" in linha and linha.strip().startswith("{")
               for linha in linhas)


def test_manifesto_recusa_caminho_absoluto_e_fora_da_pasta(lib, tmp_path):
    pasta = tmp_path / "baixados"
    pasta.mkdir()
    fora = _wav(tmp_path / "fora.wav")
    manifesto = tmp_path / "manifesto.jsonl"
    base = {"titulo": "x", "pagina": "https://e", "autor": "A", "licenca": "Pixabay"}
    manifesto.write_text(
        json.dumps({"id": "abs", "arquivo": str(fora), **base}) + "\n"
        + json.dumps({"id": "fora", "arquivo": "../fora.wav", **base}) + "\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="dentro de --pasta"):
        biblioteca.importar_manifesto(manifesto, pasta)
    assert not (lib / "sfx").exists()

    link = pasta / "link.wav"
    link.symlink_to(fora)
    manifesto.write_text(
        json.dumps({"id": "link", "arquivo": "link.wav", **base}) + "\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="dentro de --pasta"):
        biblioteca.importar_manifesto(manifesto, pasta)


def test_leitura_recusa_caminho_fora_da_raiz(lib, tmp_path):
    import hashlib
    fora = tmp_path / "fora.wav"
    fora.write_bytes(b"fora")
    sha = hashlib.sha256(b"fora").hexdigest()
    catalogo = lib / biblioteca.CATALOGO
    lib.mkdir(parents=True, exist_ok=True)
    catalogo.write_text(json.dumps({
        "id": "fuga", "tipo": "sfx", "estilo": "neutro",
        "tags": ["fuga"], "nomes": [], "descricao": "",
        "origem": {"pagina": "https://e", "autor": "A", "licenca": "Pixabay"},
        "arquivos": {"base": "../fora.wav"}, "sha256": {"base": sha},
    }) + "\n", encoding="utf-8")
    assert biblioteca.caminho(biblioteca.obter("fuga")) is None
    assert biblioteca.verificar()["ok"] is False


def test_audio_sem_proveniencia_recusado(lib, tmp_path):
    fonte = _wav(tmp_path / "a.wav")
    entrada = _sfx_entry("bark")
    entrada["origem"] = {"fonte": "piloto", "pagina": "", "autor": "", "licenca": ""}
    with pytest.raises(ValueError, match="sem proveniência"):
        biblioteca.importar({"base": fonte}, entrada)


def test_mixagem_nao_entra_como_sfx(lib, tmp_path):
    fonte = _wav(tmp_path / "ambientes_silbon_mix.wav")
    with pytest.raises(ValueError, match="mixagem"):
        biblioteca.importar({"base": fonte}, _sfx_entry("ambientes_silbon_mix"))


def test_importar_manifesto_de_duas_linhas(lib, tmp_path):
    pasta = tmp_path / "baixados"
    _wav(pasta / "a.wav")
    _wav(pasta / "b.wav")
    manifesto = tmp_path / "manifesto.jsonl"
    manifesto.write_text("\n".join(json.dumps(linha) for linha in [
        {"id": "latido", "arquivo": "a.wav", "titulo": "Dog bark",
         "pagina": "https://exemplo/1", "autor": "A", "licenca": "Pixabay",
         "duracao_s": 1.1, "tags": ["dog", "bark"], "tipo": "sfx"},
        {"id": "grilos", "arquivo": "b.wav", "titulo": "Crickets night",
         "pagina": "https://exemplo/2", "autor": "B", "licenca": "Pixabay",
         "tags": ["grilos"], "tipo": "ambiente"},
    ]) + "\n", encoding="utf-8")

    assert biblioteca.main(["--importar-manifesto", str(manifesto),
                            "--pasta", str(pasta)]) == 0
    assert set(biblioteca.carregar()) == {"latido", "grilos"}
    assert biblioteca.obter("grilos")["tipo"] == "ambiente"


# --------------------------------------------------------------------------
# importar piloto
# --------------------------------------------------------------------------
def _pasta_piloto(base: Path) -> Path:
    for pose in ("parado_curioso", "parado_medo", "pavor", "andando", "correndo",
                 "lanterna", "encolhido", "alivio", "grito"):
        _png(base / "mascote" / f"{pose}.png")
    _png(base / "mascote" / "pavor_raw.png")
    _png(base / "mascote" / "base_raw_0.png")
    _wav(base / "sfx-processados" / "bark.wav")
    _wav(base / "sfx-processados" / "whistle.wav")
    (base / "sfx-processados" / "fontes_audio.txt").write_text(
        "SFX: bark.wav — Pixabay Content License\n", encoding="utf-8")
    img = base / "piloto-silbon-img"
    _png(img / "abuela.png")
    _png(img / "abuela__parada.png")
    _png(img / "abuela__reage.png")
    _png(img / "bg_planicie.png")
    _png(img / "silbon_corpo.png")
    _png(img / "saco_ossos.png")
    _png(img / "mascote_pavor.png")  # duplica o mascote; ignorado
    _png(img / "_raw" / "abuela__parada.png")
    return base


def test_importar_piloto_mapeia_a_estrutura(lib, tmp_path):
    base = _pasta_piloto(tmp_path / "t2")

    assert biblioteca.main(["--importar-piloto", str(base)]) == 0
    catalogo = biblioteca.carregar()

    mascote = catalogo["mascote_menino"]
    assert mascote["tipo"] == "mascote"
    assert "pavor" in mascote["arquivos"] and "base" in mascote["arquivos"]
    assert "pavor_raw" not in mascote["arquivos"]
    assert "base_raw_0" not in mascote["arquivos"]
    assert mascote["arquivos"]["pavor"] == "mascotes/mascote_menino/pavor.png"

    bark_presente = "bark" in catalogo
    whistle_presente = "whistle" in catalogo
    assert not bark_presente and not whistle_presente

    abuela = catalogo["abuela"]
    assert abuela["tipo"] == "personagem"
    assert abuela["estilo"] == "t2_recorte"
    assert set(abuela["arquivos"]) == {"base", "parada", "reage"}

    assert catalogo["bg_planicie"]["tipo"] == "fundo"
    assert catalogo["silbon_corpo"]["tipo"] == "personagem"
    assert catalogo["saco_ossos"]["tipo"] == "objeto"
    assert "mascote_pavor" not in catalogo
    assert biblioteca.verificar()["ok"] is True


# --------------------------------------------------------------------------
# ligação no T2
# --------------------------------------------------------------------------
def _roteiro() -> dict:
    return {
        "titulo": "The Dog at the Gate",
        "cenas": [
            {"fala": "The dog barked at the gate."},
            {"fala": "I walked home in the dark."},
            {"fala": "I never went back to that road."},
        ],
    }


def _rodar_piloto(tmp_path: Path) -> dict:
    minimo = animado.montar_minimo(_roteiro(), dry_run=True)
    caminho = tmp_path / "minimo.json"
    caminho.write_text(json.dumps(minimo), encoding="utf-8")
    sfx_vazio = tmp_path / "sfx_vazio"
    sfx_vazio.mkdir(exist_ok=True)
    saida = tmp_path / "saida"
    resultado = PILOTO.executar(caminho, saida, dry_run=True, so_props=True,
                                sfx_dir=str(sfx_vazio))
    return {**resultado, "saida": saida,
            "fontes": (saida / "fontes_audio.txt").read_text(encoding="utf-8")}


def test_t2_usa_sfx_e_ambiente_da_biblioteca(lib, tmp_path):
    biblioteca.importar({"base": _wav(tmp_path / "bark.wav")},
                        _sfx_entry("bark", pagina="https://exemplo/bark"))
    biblioteca.importar(
        {"base": _wav(tmp_path / "passos.wav")},
        _sfx_entry("footsteps_wood", tags=("footsteps", "steps"),
                   pagina="https://exemplo/passos"))
    biblioteca.importar(
        {"base": _wav(tmp_path / "grilos.wav")},
        {"id": "grilos_noite", "tipo": "ambiente", "estilo": "neutro",
         "tags": ["grilos", "night"], "nomes": [], "descricao": "crickets at night",
         "origem": {"fonte": "pixabay", "pagina": "https://exemplo/grilos",
                    "autor": "Beltrano", "licenca": "Pixabay Content License"}})

    rodada = _rodar_piloto(tmp_path)
    cenas = {c["id"]: c for c in rodada["roteiro"]["cenas"]}

    assert {e["som"] for e in cenas["c01"]["sfx"]} >= {"bark"}
    # som que não está no SFX_VALIDOS fixo entra porque existe na biblioteca
    assert {e["som"] for e in cenas["c02"]["sfx"]} == {"footsteps_wood"}
    # ambiente por tipo_fundo (planicie → tag grilos) vem do catálogo
    assert cenas["c01"]["ambiente"] == "grilos_noite"

    fontes = rodada["fontes"]
    assert "SFX: bark.wav — Pixabay Content License" in fontes
    assert "autor: Fulano" in fontes and "página: https://exemplo/bark" in fontes
    assert "AMBIENTE: grilos_noite.wav" in fontes
    assert "página: https://exemplo/grilos" in fontes


def test_t2_sem_biblioteca_cai_no_sintetico(lib, tmp_path, monkeypatch):
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(tmp_path / "nao_existe"))
    rodada = _rodar_piloto(tmp_path)
    cenas = {c["id"]: c for c in rodada["roteiro"]["cenas"]}

    assert {e["som"] for e in cenas["c01"]["sfx"]} >= {"bark"}
    assert cenas["c01"]["ambiente"] == "grilos"
    assert "https://exemplo" not in rodada["fontes"]
    assert (rodada["saida"] / "audio" / "sfx_procedural" / "bark.wav").is_file()


def test_mascote_vem_da_biblioteca(lib, tmp_path, monkeypatch):
    fonte = _png(tmp_path / "pose.png")
    arquivos = {pose: fonte for pose in PILOTO.MASCOTES_IMAGENS}
    biblioteca.importar(arquivos, {
        "id": "mascote_menino", "tipo": "mascote", "estilo": "t2_recorte",
        "tags": ["mascote", "menino"], "nomes": ["mascote_menino"],
        "descricao": "boy mascot", "origem": {"fonte": "piloto"}})

    monkeypatch.delenv(animado.ENV_MASCOTE_DIR, raising=False)
    pasta = animado.exigir_mascote(dry_run=False)
    assert pasta == str(lib / "mascotes" / "mascote_menino")

    # a sobrescrita explícita continua ganhando
    outro = tmp_path / "outro"
    for pose in PILOTO.MASCOTES_IMAGENS:
        _png(outro / f"{pose}.png")
    monkeypatch.setenv(animado.ENV_MASCOTE_DIR, str(outro))
    assert animado.exigir_mascote(dry_run=False) == str(outro)


# --------------------------------------------------------------------------
# item 3: personagens/objetos reutilizados da biblioteca
# --------------------------------------------------------------------------
def _png_personagem(id_, poses=("base", "parada"), pasta=Path(".")):
    """PNG fictício por pose, com conteúdo distinto por pose."""
    arquivos = {}
    for pose in poses:
        arquivo = _png(Path(pasta) / f"{id_}__{pose}.png")
        arquivo.write_bytes(b"\x89PNG\r\n\x1a\n" + f"{id_}-{pose}".encode())
        arquivos[pose] = arquivo
    return arquivos


def _asset_biblioteca(bib_id, *, papel="personagem", aid=None, poses=None,
                      tipo="recorte", nomes=None):
    asset = {
        "id": aid or bib_id,
        "tipo": tipo,
        "papel": papel,
        "sujeito": f"isolated {bib_id} standing still",
        "nomes": nomes or [bib_id],
        "biblioteca": bib_id,
    }
    if poses:
        asset["poses"] = poses
    return asset


def _rota_imagens(chamadas):
    def gerar(prompt, destino, aspect):
        from PIL import Image

        chamadas.append(Path(destino).name)
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), (10, 20, 30)).save(destino, "PNG")
        return True
    return gerar


def test_diretor_lista_biblioteca_t2_e_ignora_outro_estilo(lib, tmp_path, monkeypatch):
    arquivos = _png_personagem("abuela", pasta=tmp_path)
    biblioteca.importar(arquivos, {
        "id": "abuela", "tipo": "personagem", "estilo": "t2_recorte",
        "tags": ["old", "woman"], "nomes": ["abuela", "grandmother"],
        "descricao": "old woman with a white shawl"})
    biblioteca.importar(_png_personagem("abuela", ("base",), tmp_path / "x"), {
        "id": "abuela__xilogravura", "tipo": "personagem", "estilo": "xilogravura",
        "tags": ["old", "woman"], "nomes": ["abuela"],
        "descricao": "xilogravura old woman"})
    biblioteca.importar(_png_personagem("saco_ossos", ("base",), tmp_path / "o"), {
        "id": "saco_ossos", "tipo": "objeto", "estilo": "t2_recorte",
        "tags": ["bones", "sack"], "nomes": ["sack"],
        "descricao": "sack full of bones"})

    roteiro = {"titulo": "The Grandma at the Gate",
               "cenas": [{"fala": "The grandmother held the sack of bones."}]}
    prompt = animado._prompt_usuario(roteiro)

    assert "REUSABLE LIBRARY" in prompt
    assert "Library entries:" in prompt
    assert "abuela" in prompt and "saco_ossos" in prompt
    assert "abuela__xilogravura" not in prompt
    assert '"biblioteca"' in prompt
    # os termos do roteiro vêm antes dos demais
    assert prompt.index("abuela") < prompt.index("saco_ossos")

    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(tmp_path / "nao_existe"))
    assert "Library entries:" not in animado._prompt_usuario(roteiro)


def test_asset_com_biblioteca_copia_arquivos_e_nao_gera(lib, tmp_path, monkeypatch):
    arquivos = _png_personagem("abuela", pasta=tmp_path)
    biblioteca.importar(arquivos, {
        "id": "abuela", "tipo": "personagem", "estilo": "t2_recorte",
        "tags": ["old"], "nomes": ["abuela"], "descricao": "old woman"})
    asset = _asset_biblioteca("abuela", poses={"parada": "calm", "reage": "recoiling"})
    roteiro = {"assets": [asset], "cenas": []}
    chamadas: list[str] = []
    gerar = _rota_imagens(chamadas)

    imagens = PILOTO.preparar_imagens(
        roteiro, tmp_path / "saida", dry_run=False, gerar_imagem=gerar)

    # base e parada vêm da biblioteca; só `corre`, que não existe, é gerada
    assert chamadas == ["abuela__reage.parcial.png"]
    assert imagens["reutilizadas"] == 1
    assert imagens["geradas"] == 1
    assert (tmp_path / "saida" / "img" / "abuela__parada.png").read_bytes() == \
        (lib / "personagens" / "abuela" / "parada.png").read_bytes()
    assert imagens["usados"] == ["abuela"]

    novos = imagens["novos"]
    assert {item["pose"] for item in novos} == {"reage"}
    PILOTO._importar_novos_na_biblioteca(roteiro, novos, "ep-001")
    entrada = biblioteca.obter("abuela")
    assert "reage" in entrada["arquivos"]
    assert biblioteca.verificar()["ok"] is True

    PILOTO._registrar_usos_da_biblioteca(imagens["usados"], "ep-001")
    usos = (lib / biblioteca.USOS).read_text(encoding="utf-8").splitlines()
    assert json.loads(usos[-1])["id"] == "abuela"
    assert json.loads(usos[-1])["template"] == "animado"


def test_biblioteca_invalida_gera_normal_com_aviso(lib, tmp_path, capsys):
    lib.mkdir(parents=True, exist_ok=True)
    asset = _asset_biblioteca("nao_existe", papel="monstro", aid="monstro")
    roteiro = {"assets": [asset], "cenas": [
        {"id": "c1", "fala": "It came.", "fundo": "x", "presentes": []}]}
    fundo = {"id": "x", "tipo": "fundo", "papel": "fundo", "tipo_fundo": "planicie",
             "sujeito": "night field"}
    roteiro["assets"].append(fundo)
    roteiro["cenas"][0]["mascote"] = {"pose": "parado"}

    PILOTO._validar_roteiro_minimo(roteiro)
    assert "biblioteca" in capsys.readouterr().err

    chamadas: list[str] = []
    imagens = PILOTO.preparar_imagens(
        roteiro, tmp_path / "saida", dry_run=False,
        gerar_imagem=_rota_imagens(chamadas))
    assert "monstro.parcial.png" in chamadas
    assert imagens["reutilizadas"] == 0
    assert biblioteca.carregar() == {}


def test_recorte_novo_aprovado_entra_com_origem_e_criado_por(lib, tmp_path):
    lib.mkdir(parents=True, exist_ok=True)
    asset = {
        "id": "monstro_silbon", "tipo": "recorte", "papel": "monstro",
        "sujeito": "tall gaunt man in a straw hat", "nomes": ["Silbon"],
    }
    roteiro = {"assets": [asset], "cenas": []}
    chamadas: list[str] = []
    imagens = PILOTO.preparar_imagens(
        roteiro, tmp_path / "saida", dry_run=False,
        gerar_imagem=_rota_imagens(chamadas))

    importados = PILOTO._importar_novos_na_biblioteca(
        roteiro, imagens["novos"], "episodio-abc")
    assert importados == ["monstro_silbon"]
    entrada = biblioteca.obter("monstro_silbon")
    assert entrada["tipo"] == "personagem"
    assert entrada["estilo"] == "t2_recorte"
    assert entrada["templates"] == ["animado"]
    assert entrada["nomes"] == ["Silbon"]
    assert entrada["origem"]["fonte"] == "runware"
    assert entrada["origem"]["prompt"]
    assert entrada["criado_por"] == "episodio-abc"
    assert biblioteca.verificar()["ok"] is True


def test_dry_run_nunca_importa(lib, tmp_path):
    lib.mkdir(parents=True, exist_ok=True)
    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "tall shadow", "nomes": []}
    imagens = PILOTO.preparar_imagens({"assets": [asset], "cenas": []},
                                      tmp_path / "saida", dry_run=True)
    assert imagens["novos"] == []
    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]}, imagens["novos"], "ep") == []
    assert not (lib / biblioteca.CATALOGO).exists()


def test_falha_de_importacao_nao_derruba(lib, tmp_path, capsys):
    fonte = _png(tmp_path / "a.png")
    fonte.write_bytes(b"\x89PNG\r\n\x1a\nA")
    biblioteca.importar({"base": fonte}, {
        "id": "monstro", "tipo": "personagem", "estilo": "t2_recorte",
        "tags": ["monster"], "nomes": ["monstro"], "descricao": "existing"})

    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "another monster", "nomes": []}
    imagens = PILOTO.preparar_imagens(
        {"assets": [asset], "cenas": []}, tmp_path / "saida", dry_run=False,
        gerar_imagem=_rota_imagens([]))
    # mesmo id com sha diferente: importar recusa, mas o episódio segue
    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]}, imagens["novos"], "ep") == []
    assert "não importou" in capsys.readouterr().err
    assert biblioteca.obter("monstro")["descricao"] == "existing"


def _abuela_na_biblioteca(lib, tmp_path):
    arquivos = _png_personagem("abuela", pasta=tmp_path)
    biblioteca.importar(arquivos, {
        "id": "abuela", "tipo": "personagem", "estilo": "t2_recorte",
        "tags": ["old"], "nomes": ["abuela"], "descricao": "old woman"})


def test_imagem_alterada_na_biblioteca_e_gerada_com_aviso(lib, tmp_path, capsys):
    _abuela_na_biblioteca(lib, tmp_path)
    # alteração depois da importação: o sha256 do catálogo não bate mais
    (lib / "personagens" / "abuela" / "base.png").write_bytes(
        b"\x89PNG\r\n\x1a\nadulterado")
    chamadas: list[str] = []
    imagens = PILOTO.preparar_imagens(
        {"assets": [_asset_biblioteca("abuela")], "cenas": []},
        tmp_path / "saida", dry_run=False,
        gerar_imagem=_rota_imagens(chamadas))

    assert chamadas == ["abuela.parcial.png"]  # gerou em vez de copiar
    assert imagens["reutilizadas"] == 0
    assert imagens["geradas"] == 1
    aviso = capsys.readouterr().err
    assert "sha256" in aviso and "abuela" in aviso


def test_arquivo_da_biblioteca_nao_sai_da_raiz(lib, tmp_path, capsys):
    _abuela_na_biblioteca(lib, tmp_path)
    entrada = biblioteca.obter("abuela")
    entrada["arquivos"]["base"] = "../fora.png"
    assert PILOTO._arquivo_da_biblioteca(entrada, None) is None
    assert "fora da biblioteca" in capsys.readouterr().err


def test_recorte_novo_precisa_estar_dentro_da_saida(lib, tmp_path, capsys):
    lib.mkdir(parents=True, exist_ok=True)
    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "tall shadow", "nomes": []}
    saida = tmp_path / "saida"
    fora = _png(tmp_path / "fora.png")
    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]},
        [{"asset": asset, "pose": None, "arquivo": fora}],
        "ep", saida=saida) == []
    assert "fora de" in capsys.readouterr().err
    assert biblioteca.obter("monstro") is None

    dentro = _png(saida / "img" / "_cache_real" / "monstro.png")
    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]},
        [{"asset": asset, "pose": None, "arquivo": dentro}],
        "ep", saida=saida) == ["monstro"]
    assert biblioteca.verificar()["ok"] is True


def test_registrar_uso_nao_duplica_asset_no_episodio(lib, tmp_path):
    _abuela_na_biblioteca(lib, tmp_path)
    biblioteca.registrar_uso("abuela", "ep-1", "animado")
    assert biblioteca.registrar_uso("abuela", "ep-1", "animado") is None
    biblioteca.registrar_uso("abuela", "ep-2", "animado")
    usos = [json.loads(linha) for linha in
            (lib / biblioteca.USOS).read_text(encoding="utf-8").splitlines()]
    assert [(u["id"], u["episodio"]) for u in usos] == [
        ("abuela", "ep-1"), ("abuela", "ep-2")]
# --------------------------------------------------------------------------
# achados da revisão (políticas novas)
# --------------------------------------------------------------------------
def _catalogo_audio_manual(lib: Path, id_: str, arquivo: str, conteudo: bytes,
                           *, tags=("bark",), pagina="https://exemplo/sfx") -> dict:
    import hashlib
    destino = lib / arquivo
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(conteudo)
    entrada = {
        "id": id_, "tipo": "sfx", "estilo": "neutro",
        "tags": list(tags), "nomes": [], "descricao": id_,
        "origem": {"fonte": "pixabay", "pagina": pagina, "autor": "Fulano",
                   "licenca": "Pixabay Content License"},
        "arquivos": {"base": arquivo},
        "sha256": {"base": hashlib.sha256(conteudo).hexdigest()},
    }
    (lib / biblioteca.CATALOGO).parent.mkdir(parents=True, exist_ok=True)
    with open(lib / biblioteca.CATALOGO, "a", encoding="utf-8") as cat:
        cat.write(json.dumps(entrada) + "\n")
    return entrada


def test_adaptador_nao_aceita_homonimo_com_sha_diferente(lib, tmp_path):
    _catalogo_audio_manual(lib, "bark", "sfx/bark_4.mp3", b"original")
    origem = tmp_path / "legado"
    origem.mkdir()
    (origem / "bark_4.mp3").write_bytes(b"outro arquivo")
    fontes = animado.carregar_sfx_fontes()
    assert "bark" in fontes
    pasta, ignorados = animado._preparar_sfx_licenciado(
        origem, fontes, tmp_path / "licenciado")
    assert ignorados == ["bark_4.mp3"]
    # o catálogo (sha correto) é a fonte; o arquivo local diferente não passa
    assert (pasta / "bark_4.mp3").read_bytes() == b"original"


def test_adaptador_aceita_homonimo_com_sha_igual(lib, tmp_path):
    _catalogo_audio_manual(lib, "bark", "sfx/bark_4.mp3", b"original")
    origem = tmp_path / "legado"
    origem.mkdir()
    (origem / "bark_4.mp3").write_bytes(b"original")
    fontes = animado.carregar_sfx_fontes()
    pasta, ignorados = animado._preparar_sfx_licenciado(
        origem, fontes, tmp_path / "licenciado")
    assert [p.name for p in pasta.iterdir()] == ["bark_4.mp3"]
    assert ignorados == []


def test_busca_ignora_arquivo_ausente_e_tenta_o_proximo(lib, tmp_path):
    _catalogo_audio_manual(lib, "au_au", "sfx/au_au.wav", b"a")
    _catalogo_audio_manual(lib, "latido", "sfx/latido.wav", b"b")
    (lib / "sfx" / "au_au.wav").unlink()
    achados = biblioteca.buscar("sfx", ["bark"], contexto=["barked"])
    assert [e["id"] for e in achados] == ["latido"]


def test_ranking_premia_distancia_so_quando_a_frase_pede(lib, tmp_path):
    _catalogo_audio_manual(lib, "assobio", "sfx/assobio.wav", b"a",
                           tags=("whistle",))
    _catalogo_audio_manual(lib, "assobio_longe", "sfx/assobio_longe.wav", b"b",
                           tags=("whistle", "distant"))
    perto = biblioteca.buscar("sfx", ["whistle"],
                              contexto="A whistle. Loud. Right next to my ear".split())
    longe = biblioteca.buscar("sfx", ["whistle"],
                              contexto="A whistle far away".split())
    assert perto[0]["id"] == "assobio"
    assert longe[0]["id"] == "assobio_longe"


def test_glasses_nao_dispara_vidro_quebrando():
    config = PILOTO.carregar_template(PILOTO.TEMPLATE_PADRAO)
    assert "glasses" not in (config.get("sfx") or {}).get("gatilhos", {})
    assert PILOTO._gatilhos_da_cena("She put on her glasses.", config) == []


def test_gatilho_usa_id_da_biblioteca_mas_efeito_do_gatilho(lib, tmp_path):
    _catalogo_audio_manual(lib, "chicote", "sfx/chicote.wav", b"w",
                           tags=("whip", "crack"))
    config = PILOTO.carregar_template(PILOTO.TEMPLATE_PADRAO)
    entradas = PILOTO._gatilhos_da_cena("And the crack of a whip.", config)
    whip = next(e for e in entradas if e["gatilho"] == "whip")
    assert whip["som"] == "chicote"


def test_s12_mantem_rastros_e_flashes_com_sfx_da_biblioteca(lib, tmp_path):
    _catalogo_audio_manual(lib, "chicote", "sfx/chicote.wav", b"w",
                           tags=("whip", "crack"))
    minimo = json.loads(
        (RAIZ / "piloto" / "silbon_minimo.json").read_text(encoding="utf-8"))
    config = PILOTO.carregar_template(PILOTO.TEMPLATE_PADRAO)
    rico = PILOTO.gerar_roteiro_rico(minimo, config)
    s12 = next(c for c in rico["cenas"] if c["id"] == "s12")
    assert {e["som"] for e in s12["sfx"]} >= {"chicote"}
    tipos = [e["tipo"] for e in s12["efeitos"] if e["tipo"] in
             ("rastro_chicote", "flash")]
    assert tipos.count("rastro_chicote") == 2
    assert tipos.count("flash") == 2


def test_ambiente_por_tipo_de_fundo_usa_tags_do_catalogo(lib, tmp_path):
    _catalogo_audio_manual(lib, "amb_floresta_noite", "ambientes/floresta.wav",
                           b"f", tags=("forest", "night"))
    entrada = biblioteca.obter("amb_floresta_noite")
    entrada["tipo"] = "ambiente"
    (lib / biblioteca.CATALOGO).write_text(json.dumps(entrada) + "\n",
                                           encoding="utf-8")
    minimo = {
        "titulo": "T",
        "assets": [
            {"id": "bg", "tipo": "fundo", "papel": "fundo",
             "tipo_fundo": "arvores", "sujeito": "woods"},
            {"id": "m", "tipo": "recorte", "papel": "monstro",
             "sujeito": "creature"},
        ],
        "cenas": [{"id": "c01", "fala": "The woods.", "fundo": "bg",
                   "presentes": ["m"], "mascote": {"pose": "parado"}}],
    }
    rico = PILOTO.gerar_roteiro_rico(
        minimo, PILOTO.carregar_template(PILOTO.TEMPLATE_PADRAO))
    assert rico["cenas"][0]["ambiente"] == "amb_floresta_noite"


def test_ambiente_acha_por_pedaco_do_id_mas_sfx_nao(lib, tmp_path):
    """Id `amb_floresta_noite` casa `floresta`; `latido_cao` não casa `cao` em SFX."""
    _catalogo_audio_manual(lib, "amb_floresta_noite", "ambientes/floresta.wav",
                           b"f", tags=("ambience",))
    entrada = biblioteca.obter("amb_floresta_noite")
    entrada["tipo"] = "ambiente"
    (lib / biblioteca.CATALOGO).write_text(json.dumps(entrada) + "\n",
                                           encoding="utf-8")
    _catalogo_audio_manual(lib, "latido_cao", "sfx/latido.wav", b"l",
                           tags=("dog",))
    assert [e["id"] for e in biblioteca.buscar("ambiente", ["floresta"])] \
        == ["amb_floresta_noite"]
    # o pedaço do id não vale para SFX: som incompatível não pode casar
    assert biblioteca.buscar("sfx", ["cao"]) == []


AMBIENTES_REAIS = RAIZ / "tests" / "fixtures" / "ambientes_manifesto.jsonl"


def _catalogo_dos_ambientes_reais(lib: Path) -> list[dict]:
    """Lê o manifesto REAL (só as linhas tipo=ambiente) e cria áudio falso."""
    import hashlib
    linhas = [json.loads(linha) for linha in
              AMBIENTES_REAIS.read_text(encoding="utf-8").splitlines()
              if linha.strip()]
    for dados in linhas:
        relativo = f"ambientes/{dados['id']}.mp3"
        conteudo = f"audio ficticio {dados['id']}".encode()
        arquivo = lib / relativo
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(conteudo)
        entrada = {
            "id": dados["id"], "tipo": "ambiente", "estilo": "neutro",
            "templates": ["animado", "dossie"], "tags": dados["tags"],
            "nomes": [], "descricao": dados.get("titulo") or "",
            "duracao_s": dados.get("duracao_s"),
            "origem": {"fonte": "pixabay", "pagina": dados["pagina"],
                       "autor": dados["autor"], "licenca": dados["licenca"]},
            "arquivos": {"base": relativo},
            "sha256": {"base": hashlib.sha256(conteudo).hexdigest()},
        }
        with open(lib / biblioteca.CATALOGO, "a", encoding="utf-8") as cat:
            cat.write(json.dumps(entrada) + "\n")
    return linhas


TIPOS_FUNDO_ESPERADOS = {
    "planicie": "amb_grilos_noite",
    "cerca": "amb_grilos_noite",
    "fazenda": "amb_grilos_noite",
    "quintal": "amb_grilos_noite",
    "amanhecer": "amb_vento_forte",
    "cidade": "amb_cidade_noite",
    "arvores": "amb_floresta_noite",
    "floresta": "amb_floresta_noite",
    "rio": "amb_rio",
    "pantano": "amb_pantano_sapos",
    "caverna": "amb_caverna_gotas",
    "casa": "amb_casa_vazia",
    "interior": "amb_casa_vazia",
}


def test_todo_tipo_fundo_do_mapa_acha_ambiente_no_catalogo_real(lib):
    manifestos = _catalogo_dos_ambientes_reais(lib)
    assert len(manifestos) == 9
    mapa = PILOTO.carregar_template(PILOTO.TEMPLATE_PADRAO)["ambientes_por_fundo"]
    assert set(mapa) == set(TIPOS_FUNDO_ESPERADOS)
    # cada tipo de fundo acha o ambiente específico, não o primeiro no alfabeto
    for tipo_fundo, esperado in TIPOS_FUNDO_ESPERADOS.items():
        tag = mapa[tipo_fundo]
        achado = PILOTO._ambiente_de_biblioteca(tag, biblioteca)
        assert achado == esperado, (tipo_fundo, tag, achado)
        entrada = biblioteca.obter(achado)
        assert entrada is not None and entrada["tipo"] == "ambiente", \
            (tipo_fundo, tag, achado)


def test_adaptador_t2_ignora_audio_do_catalogo_com_sha_alterado(lib, tmp_path):
    _catalogo_audio_manual(lib, "chicote", "sfx/chicote.wav", b"original")
    (lib / "sfx" / "chicote.wav").write_bytes(b"adulterado")
    pasta, ignorados = animado._preparar_sfx_licenciado(
        None, {}, tmp_path / "licenciado", biblioteca=biblioteca)
    assert list(pasta.iterdir()) == []
    assert ignorados == ["chicote.wav"]


def test_t2_registra_uso_dos_assets_da_biblioteca(lib, tmp_path, monkeypatch):
    _catalogo_audio_manual(lib, "bark", "sfx/bark.wav", b"b")
    resultado = {"roteiro": {"cenas": [
        {"id": "c01", "sfx": [{"som": "bark"}], "ambiente": None},
    ]}}
    animado._registrar_usos(tmp_path / "ep-01", resultado, None)
    usos = [json.loads(linha) for linha in
            (lib / biblioteca.USOS).read_text(encoding="utf-8").splitlines()]
    assert usos == [{"id": "bark", "episodio": "ep-01", "template": "animado",
                     "quando": usos[0]["quando"]}]


# --------------------------------------------------------------------------
# integração com o juiz de estilo (#385): reuso aprovado, novo filtrado
# --------------------------------------------------------------------------
def _mascote_de_teste(pasta: Path) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / f"{PILOTO.MASCOTE_REFERENCIA}.png").write_bytes(b"png")
    return pasta


def test_imagem_da_biblioteca_nao_passa_pelo_juiz_nem_conta_no_orcamento(
        lib, tmp_path, monkeypatch):
    """Reuso já aprovado: nem juiz, nem gerada/regenerada, nem cota de imagem."""
    _abuela_na_biblioteca(lib, tmp_path)
    # Sem contar a biblioteca como obrigatória sobra verba para 1 reforço;
    # contando, o reforço do recorte novo não caberia.
    monkeypatch.setenv("DRAMAMUSE_T2_TETO_USD", "0.0016")
    mascote = _mascote_de_teste(tmp_path / "mascote")
    novo = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
            "sujeito": "a tall shadow in the field", "nomes": []}
    roteiro = {"assets": [novo, _asset_biblioteca("abuela")], "cenas": []}
    chamadas: list[str] = []
    juiz_chamadas: list[str] = []

    def juiz(imagem, referencia):
        juiz_chamadas.append(Path(imagem).name)
        return {"nota": 5}

    saida = tmp_path / "saida"
    imagens = PILOTO.preparar_imagens(
        roteiro, saida, dry_run=False, gerar_imagem=_rota_imagens(chamadas),
        juiz_estilo=juiz, mascote_dir=mascote)

    assert [Path(nome).name for nome in chamadas] == [
        "monstro.parcial.png", "monstro.parcial.reforco.png"]
    assert juiz_chamadas == ["monstro.parcial.png", "monstro.parcial.png"]
    assert imagens["reutilizadas"] == 1
    assert imagens["geradas"] == 2 and imagens["regeneradas"] == 1
    assert imagens["qa_estilo"]["chamadas"] == 2
    assert imagens["usados"] == ["abuela"]
    assert {item["asset"]["id"] for item in imagens["novos"]} == {"monstro"}


def test_recorte_reprovado_no_juiz_nao_entra_na_biblioteca(lib, tmp_path, capsys):
    lib.mkdir(parents=True, exist_ok=True)
    mascote = _mascote_de_teste(tmp_path / "mascote")
    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a tall shadow", "nomes": []}
    saida = tmp_path / "saida"
    imagens = PILOTO.preparar_imagens(
        {"assets": [asset], "cenas": []}, saida, dry_run=False,
        gerar_imagem=_rota_imagens([]), juiz_estilo=lambda *a: {"nota": 4},
        mascote_dir=mascote)

    importados = PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]}, imagens["novos"], "ep", saida=saida)
    assert importados == []
    assert biblioteca.obter("monstro") is None
    assert "reprovada no juiz de estilo" in capsys.readouterr().err


def test_recorte_aprovado_no_juiz_entra_com_a_nota(lib, tmp_path):
    lib.mkdir(parents=True, exist_ok=True)
    mascote = _mascote_de_teste(tmp_path / "mascote")
    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a tall shadow", "nomes": []}
    saida = tmp_path / "saida"
    imagens = PILOTO.preparar_imagens(
        {"assets": [asset], "cenas": []}, saida, dry_run=False,
        gerar_imagem=_rota_imagens([]), juiz_estilo=lambda *a: {"nota": 9},
        mascote_dir=mascote)

    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]}, imagens["novos"], "ep", saida=saida) == ["monstro"]
    assert biblioteca.obter("monstro")["qa"]["nota"] == \
        "recorte novo do T2 com juiz de estilo 9/10"


def test_recorte_sem_juiz_entra_com_a_nota_sem_juiz(lib, tmp_path):
    lib.mkdir(parents=True, exist_ok=True)
    mascote = _mascote_de_teste(tmp_path / "mascote")
    asset = {"id": "monstro", "tipo": "recorte", "papel": "monstro",
             "sujeito": "a tall shadow", "nomes": []}
    saida = tmp_path / "saida"

    def juiz(imagem, referencia):
        raise RuntimeError("juiz sem visão")

    imagens = PILOTO.preparar_imagens(
        {"assets": [asset], "cenas": []}, saida, dry_run=False,
        gerar_imagem=_rota_imagens([]), juiz_estilo=juiz,
        mascote_dir=mascote)
    assert imagens["qa_estilo"]["indisponivel"] is True

    assert PILOTO._importar_novos_na_biblioteca(
        {"assets": [asset]}, imagens["novos"], "ep", saida=saida) == ["monstro"]
    assert biblioteca.obter("monstro")["qa"]["nota"] == "sem juiz"


def test_prompt_da_biblioteca_convive_com_o_narrador_mascote(lib, tmp_path, capsys):
    """A lista oferecida ao diretor nunca sugere o narrador; reuso narrador cai."""
    arquivos = _png_personagem("garoto", pasta=tmp_path)
    biblioteca.importar(arquivos, {
        "id": "garoto", "tipo": "personagem", "estilo": "t2_recorte",
        "tags": ["boy"], "nomes": ["I", "narrator"],
        "descricao": "boy in a green hoodie"})
    _abuela_na_biblioteca(lib, tmp_path)

    roteiro = {"titulo": "The Boy at the Gate",
               "cenas": [{"fala": "I ran to the gate."}]}
    prompt = animado._prompt_usuario(roteiro)
    assert "REUSABLE LIBRARY" in prompt
    assert "abuela" in prompt
    assert "garoto" not in prompt
    assert "NEVER reuse a library entry for the narrator" in prompt
    assert "NARRATOR" in prompt

    # Mesmo que o diretor tente, o reuso do narrador é retirado do mínimo.
    minimo = {"assets": [
        {"id": "narrador", "tipo": "recorte", "papel": "personagem",
         "sujeito": "the narrator, a boy", "nomes": ["I"],
         "biblioteca": "garoto"},
        {"id": "avo", "tipo": "recorte", "papel": "personagem",
         "sujeito": "an old grandmother", "nomes": ["grandmother"]},
    ], "cenas": [{"id": "c1", "fala": "I ran.", "fundo": "x",
                  "presentes": ["narrador", "avo"]}]}
    PILOTO._remover_recortes_do_narrador(minimo)
    assert [a["id"] for a in minimo["assets"]] == ["avo"]
    assert minimo["cenas"][0]["presentes"] == ["avo"]
    assert "removido" in capsys.readouterr().out
