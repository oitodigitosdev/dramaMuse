"""Piloto do template T3 "ficha": roteiro, props sem buracos e tsc offline.

O áudio real e o provedor de imagens são simulados. O render real fica
fora (roda noutra máquina, pelo `testa`).
"""
import copy
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_ficha.py"
ROTEIRO = RAIZ / "piloto" / "ficha_exemplo.json"
KIT = RAIZ / "src" / "dramamuse" / "remotion_kit"
TSCONFIG = KIT / "tsconfig.ficha.json"


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("piloto_ficha", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ficha = _carregar_modulo()


def _roteiro() -> dict:
    return ficha.carregar_roteiro(ROTEIRO)


def test_roteiro_exemplo_valido_e_no_tamanho_do_formato():
    roteiro = _roteiro()
    ficha.validar_roteiro(roteiro)
    assert 140 <= sum(len(f["fala"].split()) for f in roteiro["falas"]) <= 155
    assert [f["tipo"] for f in roteiro["falas"]] == list(ficha.TIPOS_CENA)
    assert 1 <= roteiro["criatura"]["ameaca"] <= 5
    assert "Bunyip" in roteiro["titulo"]


@pytest.mark.parametrize("ameaca", [0, 6, -1, 2.5, "4", True])
def test_ameaca_precisa_ser_inteiro_de_1_a_5(ameaca):
    roteiro = copy.deepcopy(_roteiro())
    roteiro["criatura"]["ameaca"] = ameaca
    with pytest.raises(ficha.ErroRoteiro, match="ameaca"):
        ficha.validar_roteiro(roteiro)


@pytest.mark.parametrize(
    "caminho",
    [
        ("titulo",),
        ("criatura", "nome"),
        ("criatura", "origem"),
        ("criatura", "linhas"),
        ("criatura", "sujeito_imagem"),
        ("fundo_sujeito",),
        ("regra",),
        ("pergunta",),
    ],
)
def test_campos_obrigatorios(caminho):
    roteiro = copy.deepcopy(_roteiro())
    alvo = roteiro
    for chave in caminho[:-1]:
        alvo = alvo[chave]
    alvo.pop(caminho[-1])
    with pytest.raises(ficha.ErroRoteiro):
        ficha.validar_roteiro(roteiro)


def test_falas_precisam_abrir_e_fechar_o_formato():
    roteiro = copy.deepcopy(_roteiro())
    roteiro["falas"] = roteiro["falas"][1:]
    with pytest.raises(ficha.ErroRoteiro, match="abertura"):
        ficha.validar_roteiro(roteiro)

    roteiro = copy.deepcopy(_roteiro())
    roteiro["falas"] = roteiro["falas"][:-1]
    with pytest.raises(ficha.ErroRoteiro, match="pergunta"):
        ficha.validar_roteiro(roteiro)


def test_tipo_de_fala_desconhecido():
    roteiro = copy.deepcopy(_roteiro())
    roteiro["falas"][2]["tipo"] = "batalha"
    with pytest.raises(ficha.ErroRoteiro, match="tipo"):
        ficha.validar_roteiro(roteiro)


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    saida = tmp_path_factory.mktemp("ficha")
    resultado = ficha.executar(ROTEIRO, saida, dry_run=True, so_props=True)
    props = json.loads((saida / "props_ficha.json").read_text(encoding="utf-8"))
    return saida, props, resultado


def test_dry_run_so_props_gera_props_e_placeholders(dry):
    saida, props, _ = dry
    caminho = saida / "props_ficha.json"
    assert caminho.is_file()

    assert props["titulo"] == "The Bunyip of the Murray River"
    assert props["criatura"]["nome"] == "The Bunyip"
    assert 1 <= props["criatura"]["ameaca"] <= 5
    assert props["criatura"]["linhas"]
    assert props["narracao_mp3"] == "ficha/voz-ficha.mp3"
    assert props["imagens"] == {
        "criatura": "ficha/img/criatura.png",
        "fundo": "ficha/img/fundo.png",
        "fundos": ["ficha/img/fundo.png"],
    }
    # Placeholders existem no disco no caminho que o `public/` vai usar.
    assert (saida / "img" / "criatura.png").is_file()
    assert (saida / "img" / "fundo.png").is_file()
    assert (saida / "audio" / "voz-ficha.mp3").is_file()
    # A criatura é recorte com transparência; o fundo é opaco.
    from PIL import Image

    with Image.open(saida / "img" / "criatura.png") as imagem:
        assert imagem.mode == "RGBA"
        assert imagem.getextrema()[3][0] == 0
    with Image.open(saida / "img" / "fundo.png") as imagem:
        assert imagem.mode == "RGB"


def test_cenas_cobrem_a_narracao_sem_buraco(dry):
    saida, props, _ = dry
    cenas = props["cenas"]

    assert len(cenas) == len(_roteiro()["falas"])
    assert [cena["tipo"] for cena in cenas] == list(ficha.TIPOS_CENA)
    assert cenas[0]["inicio_s"] == 0
    for anterior, seguinte in zip(cenas, cenas[1:], strict=False):
        assert seguinte["inicio_s"] == pytest.approx(anterior["fim_s"], abs=1e-3)
    for cena in cenas:
        assert cena["fim_s"] > cena["inicio_s"]

    duracao = ficha._duracao(saida / "audio" / "voz-ficha.mp3")
    assert cenas[-1]["fim_s"] == pytest.approx(duracao, abs=0.2)
    # Duração do formato: short de 55-61 s no roteiro de exemplo.
    assert 55 <= duracao <= 61


def test_palavras_seguem_o_tipo_e_ficam_dentro_das_cenas(dry):
    _, props, _ = dry
    palavras = props["palavras"]
    falas = _roteiro()["falas"]

    assert len(palavras) == sum(len(f["fala"].split()) for f in falas)
    assert all(set(p) == {"palavra", "inicio_s", "fim_s"} for p in palavras)
    assert all(p["fim_s"] > p["inicio_s"] >= 0 for p in palavras)

    fim_total = props["cenas"][-1]["fim_s"]
    for palavra in palavras:
        assert 0 <= palavra["inicio_s"] <= fim_total
        assert palavra["fim_s"] <= fim_total + 1e-3

    # Marcas em ordem e sem sobreposição dentro de cada fala.
    inicios = [p["inicio_s"] for p in palavras]
    assert inicios == sorted(inicios)
    for anterior, seguinte in zip(palavras, palavras[1:], strict=False):
        assert anterior["fim_s"] <= seguinte["inicio_s"] + 1e-3

    # A primeira palavra da abertura começa na primeira cena; a última fecha
    # dentro da cena final (a pausa de 0,35 s fica no fim das cenas).
    assert palavras[0]["inicio_s"] == pytest.approx(0, abs=0.05)
    assert palavras[-1]["fim_s"] <= props["cenas"][-1]["fim_s"]


def test_dry_run_nao_toca_na_rede_nem_no_render(tmp_path, monkeypatch):
    def explosivo(*_args, **_kwargs):
        raise AssertionError("dry-run não pode chamar rede/render")

    monkeypatch.setattr(ficha, "_gerar_imagem_real", explosivo)
    monkeypatch.setattr(ficha, "_sintetizar_fala", explosivo)
    monkeypatch.setattr(ficha, "montar_kit", explosivo)
    monkeypatch.setattr(ficha, "renderizar", explosivo)

    resultado = ficha.executar(ROTEIRO, tmp_path / "saida", dry_run=True, so_props=True)
    assert resultado["render"] is None
    assert (tmp_path / "saida" / "props_ficha.json").is_file()


def test_props_invalidas_sao_recusadas():
    props = {
        "titulo": "x",
        "regra": "x",
        "pergunta": "x",
        "narracao_mp3": "ficha/voz-ficha.mp3",
        "palavras": [],
        "imagens": {"criatura": "a.png", "fundo": "b.png"},
        "cenas": [
            {"inicio_s": 0, "fim_s": 2, "tipo": "abertura"},
            {"inicio_s": 3, "fim_s": 4, "tipo": "pergunta"},
        ],
    }
    with pytest.raises(ficha.ErroRoteiro, match="buraco"):
        ficha.validar_props(props)

    props["cenas"][1]["inicio_s"] = 2
    props["cenas"][1]["tipo"] = "final"
    with pytest.raises(ficha.ErroRoteiro, match="tipo"):
        ficha.validar_props(props)


def _kit_falso(base: Path) -> Path:
    """Kit mínimo: só o `index.ts` que libera o render, sem node_modules."""
    kit = base / "kit"
    pasta = kit / "src" / "templates" / "ficha"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "index.ts").write_text("// composição Ficha\n", encoding="utf-8")
    return kit


class _RegistroSubprocesso:
    """Captura os comandos em vez de executá-los (sem render nem ffmpeg)."""

    def __init__(self):
        self.comandos: list[list[str]] = []

    def __call__(self, comando, **_kwargs):
        self.comandos.append([str(parte) for parte in comando])
        return subprocess.CompletedProcess(comando, 0, "1.0", "")

    def do_render(self) -> list[str]:
        return next(
            comando for comando in self.comandos
            if Path(comando[0]).name == "remotion" and "render" in comando
        )


def test_render_inclui_o_browser_quando_informado(tmp_path, monkeypatch):
    kit = _kit_falso(tmp_path)
    props = tmp_path / "props_ficha.json"
    props.write_text("{}", encoding="utf-8")
    registro = _RegistroSubprocesso()
    monkeypatch.setattr(ficha.subprocess, "run", registro)

    assert ficha.renderizar(kit, tmp_path / "saida", props,
                            browser_executable="/usr/bin/google-chrome")
    comando = registro.do_render()
    assert "--browser-executable=/usr/bin/google-chrome" in comando

    # Sem browser informado o comando não ganha a flag.
    registro.comandos.clear()
    assert ficha.renderizar(kit, tmp_path / "saida", props)
    assert not any(p.startswith("--browser-executable=")
                   for p in registro.do_render())


def test_saida_relativa_poe_o_mp4_absoluto_dentro_da_saida(tmp_path, monkeypatch, dry):
    monkeypatch.setattr(ficha, "preparar_narracao", lambda *_: dry[2]["narracao"])
    monkeypatch.chdir(tmp_path)
    kit = _kit_falso(tmp_path)
    monkeypatch.setattr(ficha, "_kit_preparado", lambda: kit)
    monkeypatch.setattr(ficha, "montar_kit", lambda _saida, _origem: kit)
    registro = _RegistroSubprocesso()
    monkeypatch.setattr(ficha.subprocess, "run", registro)

    resultado = ficha.executar(ROTEIRO, "saida", dry_run=True)

    assert resultado["render"] is True
    comando = registro.do_render()
    mp4 = next(Path(parte) for parte in comando if str(parte).endswith(".mp4"))
    esperado = (tmp_path / "saida").resolve()
    assert mp4.is_absolute()
    assert mp4.parent == esperado
    props = next(Path(parte.split("=", 1)[1])
                 for parte in comando if parte.startswith("--props="))
    assert props.is_absolute()
    assert props == esperado / "props_ficha.json"


@pytest.fixture
def tsc():
    binario = KIT / "node_modules" / ".bin" / "tsc"
    if not binario.is_file():
        pytest.skip("tsc ausente: prepare as dependências do kit fora da suíte offline")
    return binario


def _rodar_ts(comando, pasta):
    return subprocess.run(comando, cwd=pasta, capture_output=True, text=True, timeout=45)


def test_tsc_da_composicao_ficha_sem_erro(tsc):
    proc = _rodar_ts([tsc, "-p", TSCONFIG, "--noEmit"], KIT)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_config_padrao_isola_templates_e_permite_config_propria(tsc, tmp_path):
    from dramamuse import remotion_m4

    kit = tmp_path / "kit"
    shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns("node_modules", ".remotion"))
    (kit / "node_modules").symlink_to(KIT / "node_modules", target_is_directory=True)
    (kit / "src/Root.tsx").write_text(
        remotion_m4._root_tsx(360, tem_capa=True), encoding="utf-8",
    )
    exemplo = remotion_m4._exemplo_piloto()
    (kit / "src/Episode.tsx").write_text(
        remotion_m4.gerar_tsx_deterministico(exemplo["plano"], [], total_frames=360),
        encoding="utf-8",
    )
    (kit / "src/captions.json").write_text("[]", encoding="utf-8")
    erro_ficha = kit / "src/templates/ficha/erro.ts"
    erro_atlas = kit / "src/templates/atlas/erro.ts"
    erro_atlas.parent.mkdir(exist_ok=True)
    for arquivo in (erro_ficha, erro_atlas):
        arquivo.write_text('const valor: number = "erro"; export { valor };', encoding="utf-8")

    padrao = _rodar_ts([tsc, "-p", "tsconfig.json", "--listFiles"], kit)
    diagnosticos = [linha for linha in padrao.stdout.splitlines() if "error TS" in linha]
    assert padrao.returncode == 0, diagnosticos or padrao.stderr
    arquivos_ts = {Path(linha) for linha in padrao.stdout.splitlines()}
    fontes = {
        arquivo for ext in ("*.ts", "*.tsx", "*.json")
        for arquivo in (kit / "src").rglob(ext)
        if not arquivo.is_relative_to(kit / "src/templates")
    }
    assert fontes
    assert {p for p in arquivos_ts if p.is_relative_to(kit / "src")} == fontes

    atlas = kit / "tsconfig.atlas.prova.json"
    atlas.write_text(json.dumps({
        "extends": "./tsconfig.json",
        "include": ["src/templates/atlas/**/*"],
    }), encoding="utf-8")
    for config, erro in (("tsconfig.ficha.json", erro_ficha), (atlas, erro_atlas)):
        proc = _rodar_ts([tsc, "-p", config], kit)
        assert proc.returncode != 0
        assert f"{erro.relative_to(kit)}(1," in proc.stdout
        assert "TS2322" in proc.stdout


def test_ultimo_quadro_tem_cena(tsc):
    node = shutil.which("node")
    assert node is not None
    # Carrega a composição e seu metadata com transpileModule. Só os hooks que
    # precisam do navegador são substituídos para inspecionar as Sequences.
    codigo = """
const assert = require("node:assert/strict");
const fs = require("node:fs");
const ts = require("typescript");
const remotion = require("remotion");
for (const extensao of [".ts", ".tsx"]) {
  require.extensions[extensao] = (modulo, arquivo) => {
    const {outputText} = ts.transpileModule(fs.readFileSync(arquivo, "utf8"), {
      fileName: arquivo,
      compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
                        esModuleInterop: true},
    });
    modulo._compile(outputText, arquivo);
  };
}
require.cache[require.resolve("remotion")].exports = {
  ...remotion, useCurrentFrame: () => 184, useVideoConfig: () => ({fps: 30}),
  staticFile: (caminho) => caminho,
};
const {RemotionRoot} = require("./src/templates/ficha/Root.tsx");
const {Ficha} = require("./src/templates/ficha/Ficha.tsx");
const props = {...RemotionRoot().props.defaultProps, cenas: [
  {inicio_s: 0, fim_s: 1.001, tipo: "abertura"},
  {inicio_s: 1.001, fim_s: 6.148, tipo: "pergunta"},
]};
const total = RemotionRoot().props.calculateMetadata({props}).durationInFrames;
const [primeira, ultima] = Ficha(props).props.children[1].map((cena) => cena.props);
assert.equal(184, total - 1);
assert.equal(0, primeira.from);
assert.equal(primeira.from + primeira.durationInFrames, ultima.from);
assert.equal(total, ultima.from + ultima.durationInFrames);
"""
    proc = _rodar_ts([node, "-e", codigo], KIT)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(("conteudo", "erro"), [
    (None, "roteiro não encontrado"),
    ("{", "roteiro não é JSON válido"),
    ("{}", "titulo obrigatório"),
])
def test_cli_recusa_roteiro_sem_traceback(tmp_path, capsys, conteudo, erro):
    roteiro = tmp_path / "roteiro.json"
    if conteudo is not None:
        roteiro.write_text(conteudo, encoding="utf-8")
    saida = tmp_path / "saida"
    with pytest.raises(SystemExit) as exc:
        ficha.main(["--roteiro", str(roteiro), "--saida", str(saida), "--dry-run"])
    assert exc.value.code == 2
    stderr = capsys.readouterr().err
    assert erro in stderr
    assert "Traceback" not in stderr
    assert not saida.exists()


def test_cli_sem_dependencias_falha_antes_de_gerar_ou_instalar(tmp_path, monkeypatch, capsys):
    from dramamuse import remotion_m4

    kit = _kit_falso(tmp_path)
    monkeypatch.setattr(remotion_m4, "KIT_DIR", kit)
    subprocesso = Mock(side_effect=AssertionError("não deve executar comandos"))
    ambiente = Mock(side_effect=AssertionError("não deve carregar o ambiente"))
    monkeypatch.setattr(ficha.subprocess, "run", subprocesso)
    monkeypatch.setattr(ficha, "_carregar_ambiente", ambiente)
    saida = tmp_path / "saida"
    with pytest.raises(SystemExit) as exc:
        ficha.main(["--roteiro", str(ROTEIRO), "--saida", str(saida)])
    assert exc.value.code == 2
    assert "npm ci --prefix src/dramamuse/remotion_kit" in capsys.readouterr().err
    subprocesso.assert_not_called()
    ambiente.assert_not_called()
    assert not saida.exists()


def test_kit_copia_audio_no_caminho_dos_props(dry, tmp_path):
    from dramamuse.artifacts import DONOS

    saida, props, resultado = dry
    origem = _kit_falso(tmp_path)
    (origem / "node_modules").mkdir()
    kit = ficha.montar_kit(saida, origem)
    asset = kit / "public" / props["narracao_mp3"]
    assert asset.name not in DONOS
    assert asset.read_bytes() == resultado["narracao"]["audio"].read_bytes()


def test_cache_real_distingue_os_prompts_e_reutiliza_os_anteriores(tmp_path, monkeypatch):
    def gerar(sujeito, tipo, destino, _raws):
        destino.write_text(ficha.prompt_do_asset(sujeito, tipo), encoding="utf-8")

    provedor = Mock(side_effect=gerar)
    monkeypatch.setattr(ficha, "_gerar_imagem_real", provedor)
    roteiro = _roteiro()
    assert ficha.preparar_imagens(roteiro, tmp_path, False) == {"geradas": 2}
    assert ficha.preparar_imagens(roteiro, tmp_path, False) == {"geradas": 0}

    variante = copy.deepcopy(roteiro)
    variante["criatura"]["sujeito_imagem"] = "brown bear"
    assert ficha.preparar_imagens(variante, tmp_path, False) == {"geradas": 1}
    assert "brown bear" in (tmp_path / "img/criatura.png").read_text(encoding="utf-8")
    variante["fundo_sujeito"] = "icy lake"
    assert ficha.preparar_imagens(variante, tmp_path, False) == {"geradas": 1}
    assert "icy lake" in (tmp_path / "img/fundo.png").read_text(encoding="utf-8")
    assert ficha.preparar_imagens(roteiro, tmp_path, False) == {"geradas": 0}
    assert roteiro["fundo_sujeito"] in (tmp_path / "img/fundo.png").read_text(encoding="utf-8")
    assert roteiro["criatura"]["sujeito_imagem"] in (
        tmp_path / "img/criatura.png"
    ).read_text(encoding="utf-8")
    assert provedor.call_count == 4


def test_sintese_pede_e_preserva_tempos_de_cada_palavra(tmp_path, monkeypatch):
    from dramamuse import tts

    marcas = [
        {"word": "Stay", "start_ms": 100, "end_ms": 250},
        {"word": "inside", "start_ms": 900, "end_ms": 1370},
    ]
    sintetizar = Mock(return_value=([{"palavras": marcas}], 1.4))
    monkeypatch.setattr(tts, "_sintetizar_um", sintetizar)
    monkeypatch.setattr(ficha, "_padronizar_fala", Mock())
    monkeypatch.setattr(ficha, "_duracao", lambda _destino: 1.42)
    destino = tmp_path / "fala.mp3"
    assert ficha._sintetizar_fala("Stay inside", destino, "voz") == (1.42, marcas)
    sintetizar.assert_called_once_with(
        "Stay inside", str(destino), "voz", False, ficha.RITMO_EDGE, boundary="WordBoundary",
    )


def _lancar_preparar_imagens(*_args, **_kwargs):
    raise AssertionError("narração reprovada chegou às imagens")


def test_estimativa_acima_da_faixa_recusa_antes_das_imagens(tmp_path, monkeypatch):
    roteiro = copy.deepcopy(_roteiro())
    roteiro["falas"][1]["fala"] += " " + " ".join(["word"] * 80)
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    monkeypatch.setattr(ficha, "preparar_imagens", _lancar_preparar_imagens)
    with pytest.raises(ficha.ErroRoteiro, match=r"narração estimada em \d+\.\d+ s; .*55-75 s"):
        ficha.executar(caminho, tmp_path / "saida", dry_run=True, so_props=True)
    assert not (tmp_path / "saida" / "img").exists()


def test_estimativa_abaixo_da_faixa_recusa_antes_das_imagens(tmp_path, monkeypatch):
    roteiro = copy.deepcopy(_roteiro())
    for fala in roteiro["falas"]:
        fala["fala"] = "Short."
    caminho = tmp_path / "roteiro.json"
    caminho.write_text(json.dumps(roteiro), encoding="utf-8")
    monkeypatch.setattr(ficha, "preparar_imagens", _lancar_preparar_imagens)
    with pytest.raises(ficha.ErroRoteiro, match=r"narração estimada em \d+\.\d+ s; .*55-75 s"):
        ficha.executar(caminho, tmp_path / "saida", dry_run=True, so_props=True)
    assert not (tmp_path / "saida" / "img").exists()


def test_duracao_medida_manda_antes_das_imagens(tmp_path, monkeypatch):
    def sintetizar(fala, destino, _voz):
        ficha._silencio_mp3(destino, 2.0)
        return 2.0, ficha.distribuir_palavras(fala, 2.0)

    monkeypatch.setattr(ficha, "_sintetizar_fala", sintetizar)
    monkeypatch.setattr(ficha, "_carregar_ambiente", lambda: None)
    monkeypatch.setattr(ficha, "preparar_imagens", _lancar_preparar_imagens)
    with pytest.raises(ficha.ErroRoteiro, match=r"narração medida em \d+\.\d+ s; .*55-75 s"):
        ficha.executar(ROTEIRO, tmp_path / "saida", so_props=True)


def test_linhas_que_a_composicao_descartaria_sao_recusadas():
    # FichaCard revela 1,6 s + 0,75 s por linha e 0,35 s de fade.
    assert ficha.linhas_visiveis(0, 30.0) == 0
    assert ficha.linhas_visiveis(3, 3.44) == 2
    assert ficha.linhas_visiveis(3, 3.45) == 3
    assert ficha.linhas_visiveis_sinais(3, 1.5) == 1
    assert ficha.linhas_visiveis_sinais(3, 10.0) == 3

    narracao = {
        "duracao_s": 5.0,
        "cenas": [
            {"inicio_s": 0.0, "fim_s": 1.0, "tipo": "ficha"},
            {"inicio_s": 1.0, "fim_s": 5.0, "tipo": "sinais"},
        ],
    }
    with pytest.raises(ficha.ErroRoteiro, match=r"cena ficha de 1\.000 s mostra no máximo 0"):
        ficha.validar_linhas_visiveis(_roteiro(), narracao)


def test_linhas_do_exemplo_cabem_nas_cenas(dry):
    _, _, resultado = dry
    ficha.validar_linhas_visiveis(_roteiro(), resultado["narracao"])


def test_concatenar_aceita_apostrofo_no_caminho(tmp_path):
    pasta = tmp_path / "o'brien"
    pasta.mkdir()
    partes = [pasta / "a.mp3", pasta / "b.mp3"]
    for parte in partes:
        ficha._silencio_mp3(parte, 1.0)
    destino = pasta / "voz-ficha.mp3"
    ficha._concatenar(partes, destino)
    assert ficha._duracao(destino) == pytest.approx(2.0, abs=0.2)


def test_dry_run_com_apostrofo_no_caminho_de_saida(tmp_path):
    saida = tmp_path / "o'brien" / "ficha"
    resultado = ficha.executar(ROTEIRO, saida, dry_run=True, so_props=True)
    assert (saida / "props_ficha.json").is_file()
    assert (saida / "audio" / "voz-ficha.mp3").is_file()
    assert 55 <= resultado["narracao"]["duracao_s"] <= 75


@pytest.mark.parametrize("linhas", [["x"] * 6, ["x" * 65]])
def test_ficha_recusa_excesso_de_texto(linhas):
    roteiro = _roteiro()
    roteiro["criatura"]["linhas"] = linhas
    with pytest.raises(ficha.ErroRoteiro, match="linhas"):
        ficha.validar_roteiro(roteiro)
