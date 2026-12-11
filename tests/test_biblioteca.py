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
    assert biblioteca.verificar()["ok"] is True


def test_audio_sem_proveniencia_recusado(lib, tmp_path):
    fonte = _wav(tmp_path / "a.wav")
    entrada = _sfx_entry("bark")
    entrada["origem"] = {"fonte": "piloto", "pagina": "", "autor": "", "licenca": ""}
    with pytest.raises(ValueError, match="sem proveniência"):
        biblioteca.importar({"base": fonte}, entrada)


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

    bark = catalogo["bark"]
    assert bark["tipo"] == "sfx"
    assert bark["origem"]["fonte"] == "piloto"
    assert bark["origem"]["licenca"] == "Pixabay Content License"
    assert bark["origem"]["pagina"] == biblioteca.NOTA_PILOTO
    assert bark["origem"]["autor"] == "desconhecido"
    assert "desconhecidos" in bark["qa"]["nota"]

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
