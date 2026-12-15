"""Adaptador T3/T4: direção, props, legendas e render com fakes.

Tudo offline: o roteiro nativo e as etapas pesadas dos pilotos (narração,
imagens, props, render) são substituídos por fakes, sem rede, ffmpeg ou Node.
"""
import json
import tempfile
import types
from pathlib import Path

import pytest

from dramamuse.templates import ilustrado


@pytest.fixture
def remotion_dir(monkeypatch):
    base = Path.home() / "agentes-tmp"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as raiz:
        monkeypatch.setenv("DRAMAMUSE_REMOTION_DIR", raiz)
        yield Path(raiz)


def _palavras(n: int = 6) -> list[dict]:
    return [{"palavra": f"w{i}", "inicio_s": i * 0.5, "fim_s": i * 0.5 + 0.4}
            for i in range(n)]


def _fake_piloto(template: str, *, duracao: float = 60.0,
                 palavras: list[dict] | None = None, geradas: int = 1):
    """Piloto mínimo com a assinatura dos scripts reais; registra as chamadas."""
    chamadas: dict = {"preparo": []}
    palavras = _palavras() if palavras is None else palavras
    narracao = {
        "duracao_s": duracao,
        "palavras": palavras,
        "cenas": [{"inicio_s": 0.0, "fim_s": duracao}],
        "provedor_tts": "edge",
    }

    def preparar_narracao(nativo, saida, dry_run):
        _criar_audio(saida)
        chamadas["narracao"] = (nativo, Path(saida), dry_run)
        return narracao

    def _criar_audio(saida: Path) -> None:
        (Path(saida) / "audio").mkdir(parents=True, exist_ok=True)
        (Path(saida) / "audio" / "voz-ficha.mp3").write_bytes(b"voz")
        (Path(saida) / "audio" / "narracao.mp3").write_bytes(b"voz")

    def preparar_imagens(nativo, saida, dry_run, custo=None):
        chamadas["preparo"].append(("imagens", nativo, Path(saida), dry_run, custo))
        (Path(saida) / "img").mkdir(parents=True, exist_ok=True)
        (Path(saida) / "img" / "a.png").write_bytes(b"png")
        _criar_audio(saida)
        return {"geradas": geradas}

    def preparar_silhuetas(nativo, saida, dry_run, custo=None):
        chamadas["preparo"].append(("silhuetas", nativo, Path(saida), dry_run, custo))
        (Path(saida) / "img").mkdir(parents=True, exist_ok=True)
        (Path(saida) / "img" / "s0.png").write_bytes(b"png")
        _criar_audio(saida)
        return [{"imagem": f"atlas/img/s{i}.png", "x": 0.5, "altura": 0.5}
                for i in range(geradas)]

    def montar_props(nativo, narr, silhuetas=None):
        props = {
            "cenas": [{"inicio_s": 0.0, "fim_s": narr["duracao_s"]}],
            "palavras": narr["palavras"],
            "duracao_s": narr["duracao_s"],
            "narracao_mp3": "x",
        }
        if silhuetas is not None:
            props["silhuetas"] = silhuetas
        return props

    def validar_props(props):
        chamadas["validar_props"] = chamadas.get("validar_props", 0) + 1

    def validar_linhas(nativo, narr):
        chamadas["linhas"] = chamadas.get("linhas", 0) + 1

    ns = types.SimpleNamespace(
        MIN_DURACAO_S=55.0 if template == "ficha" else 60.0,
        MAX_DURACAO_S=75.0 if template == "ficha" else 90.0,
        NOME_AUDIO="voz-ficha.mp3",
        AUDIO_PUBLICO="atlas/voz.mp3",
        preparar_narracao=preparar_narracao,
        preparar_imagens=preparar_imagens,
        preparar_silhuetas=preparar_silhuetas,
        montar_props=montar_props,
    )
    if template == "ficha":
        # T3 expõe as duas validações; o T4 não expõe nenhuma das duas.
        ns.validar_props = validar_props
        ns.validar_linhas_visiveis = validar_linhas
    return ns, chamadas


def _instalar(monkeypatch, template: str, **kwargs):
    piloto, chamadas = _fake_piloto(template, **kwargs)
    piloto.PAUSA_CENAS_S = 0.35
    piloto.RITMO_EDGE = piloto.RITMO_PILOTO = -20
    piloto.VOZ_EN_PADRAO = "teste"
    piloto._voz_edge = lambda: "teste"
    monkeypatch.setenv(ilustrado.ENV_SO_PROPS, "1")
    monkeypatch.setitem(ilustrado.PILOTOS, template, piloto)
    montagens: list = []

    def montar(t, roteiro, pasta_cache, dry_run):
        montagens.append((t, roteiro, Path(pasta_cache), dry_run))
        return {"falas": [{"tipo": "abertura", "fala": "x"}]}

    monkeypatch.setattr(ilustrado, "_montar_nativo", montar)
    return chamadas, montagens


def _eventos(caminho: Path) -> list:
    from dramamuse.verificar import _eventos_srt

    return _eventos_srt(str(caminho))


def test_dry_run_ficha_para_nas_props(tmp_path, monkeypatch):
    chamadas, montagens = _instalar(monkeypatch, "ficha")
    roteiro = {"titulo": "T", "cenas": [{"fala": "a"}]}
    custo: dict = {}

    resultado = ilustrado.renderizar_ilustrado(
        str(tmp_path), roteiro, template="ficha", dry_run=True,
        custo_runware=custo)

    assert resultado["so_props"] is True
    assert resultado["renderer"] == "remotion_t3"
    assert resultado["template"] == "ficha"
    assert resultado["metricas"]["duracao_s"] == 60.0
    assert resultado["metricas"]["provedor_tts"] == "edge"
    assert resultado["metricas"]["imagens_geradas"] == 1
    assert resultado["metricas"]["renderizado"] is False
    assert resultado["custo_runware"] is custo
    # normalização do acumulador de custo, como no T1/T2
    assert custo["imagens"] == {} and custo["teto_usd"] is None

    assert montagens == [("ficha", roteiro, tmp_path / "ficha", True)]
    assert chamadas["narracao"][1] == tmp_path / "ficha"
    assert chamadas["preparo"][0][0] == "imagens"
    assert chamadas["preparo"][0][4] is custo
    assert chamadas["validar_props"] == 1
    assert chamadas["linhas"] == 1

    props = json.loads((tmp_path / "ficha" / "props.json").read_text(encoding="utf-8"))
    assert props["palavras"] == _palavras()
    assert props["cenas"][0]["inicio_s"] == 0.0

    # 6 palavras em grupos de 3 -> 2 eventos
    assert len(_eventos(tmp_path / "legendas.srt")) == 2
    # dry-run nunca renderiza
    assert not (tmp_path / "short.mp4").exists()
    assert not (tmp_path / "ficha" / "ficha.mp4").exists()


def test_dry_run_atlas_usa_silhuetas_e_uma_palavra_por_legenda(tmp_path, monkeypatch):
    chamadas, montagens = _instalar(monkeypatch, "atlas", geradas=2)

    resultado = ilustrado.renderizar_ilustrado(
        str(tmp_path), {"titulo": "T", "cenas": []}, template="atlas",
        dry_run=True)

    assert resultado["renderer"] == "remotion_t4"
    assert resultado["template"] == "atlas"
    assert resultado["metricas"]["silhuetas"] == 2
    assert resultado["metricas"]["imagens_geradas"] == 2
    # T4 não expõe validar_props/validar_linhas_visiveis: nada quebra.
    assert chamadas["preparo"][0][0] == "silhuetas"
    assert "linhas" not in chamadas
    props = json.loads((tmp_path / "atlas" / "props.json").read_text(encoding="utf-8"))
    assert len(props["silhuetas"]) == 2
    # 6 palavras, 1 por evento
    assert len(_eventos(tmp_path / "legendas.srt")) == 6
    assert montagens[0][0] == "atlas"


def test_duracao_fora_da_faixa_falha_antes_das_props(tmp_path, monkeypatch):
    _instalar(monkeypatch, "ficha", duracao=10.0)

    with pytest.raises(ValueError, match="55-75 s"):
        ilustrado.renderizar_ilustrado(
            str(tmp_path), {"titulo": "T"}, template="ficha", dry_run=True)

    assert not (tmp_path / "ficha" / "props.json").exists()
    assert not (tmp_path / "legendas.srt").exists()


def test_trilha_inexistente_e_recusada_na_entrada(tmp_path, monkeypatch):
    _, montagens = _instalar(monkeypatch, "ficha")

    with pytest.raises(ValueError, match="trilha.*não existe"):
        ilustrado.renderizar_ilustrado(
            str(tmp_path), {"titulo": "T"}, template="ficha", dry_run=True,
            trilha=str(tmp_path / "sumiu.mp3"))

    assert montagens == []


def test_template_desconhecido_falha(tmp_path):
    with pytest.raises(ValueError, match="desconhecido"):
        ilustrado.renderizar_ilustrado(
            str(tmp_path), {"titulo": "T"}, template="dossie", dry_run=True)


def _kit_falso(tmp_path: Path, template: str) -> Path:
    origem = tmp_path / "kit_origem"
    pasta = origem / "src" / "templates" / template
    pasta.mkdir(parents=True)
    (pasta / "index.ts").write_text("// kit", encoding="utf-8")
    (origem / "public").mkdir()
    return origem


@pytest.mark.parametrize(("template", "renderer", "composicao", "audio"), [
    ("ficha", "remotion_t3", "Ficha", "public/ficha/voz-ficha.mp3"),
    ("atlas", "remotion_t4", "AtlasT4", "public/atlas/voz.mp3"),
])
def test_render_monta_kit_finaliza_audio_e_publica_short(
    tmp_path, monkeypatch, remotion_dir, template, renderer, composicao, audio,
):
    _instalar(monkeypatch, template, geradas=1)
    trilha = tmp_path / "trilha.mp3"
    trilha.write_bytes(b"mp3")

    from dramamuse import remotion_executor, remotion_m4

    kit_origem = _kit_falso(tmp_path, template)
    monkeypatch.setattr(remotion_m4, "KIT_DIR", kit_origem)
    # O env só vale em dry-run: aqui o vídeo tem de sair mesmo assim.
    monkeypatch.setenv(ilustrado.ENV_SO_PROPS, "1")

    vistos: dict = {}

    def executar_render(work_dir, saida, **kwargs):
        kit = Path(work_dir)
        vistos["kwargs"] = kwargs
        vistos["audio"] = (kit / audio).read_bytes()
        vistos["props"] = json.loads(
            (kit / "public" / template / "props.json").read_text(encoding="utf-8"))
        vistos["imagem"] = (kit / "public" / template / "img" / "a.png").is_file() \
            or (kit / "public" / template / "img" / "s0.png").is_file()
        Path(saida).write_bytes(b"mp4-remotion")
        return {"render_executor": "local"}

    monkeypatch.setattr(remotion_executor, "executar_render", executar_render)
    finalizados = []

    def finalizar(origem, destino, *, bgm=None, total_s=None):
        finalizados.append((Path(origem), Path(destino), bgm, total_s))
        assert Path(origem).read_bytes() == b"mp4-remotion"
        return str(destino)

    monkeypatch.setattr(remotion_m4, "finalizar_mp4_com_audio", finalizar)

    resultado = ilustrado.renderizar_ilustrado(
        str(tmp_path), {"titulo": "T"}, template=template, dry_run=False,
        trilha=str(trilha))

    assert "so_props" not in resultado
    assert resultado["renderer"] == renderer
    assert resultado["template"] == template
    assert resultado["metricas"]["renderizado"] is True
    assert resultado["mp4"] == "short.mp4"

    assert vistos["kwargs"]["entry"] == f"src/templates/{template}/index.ts"
    assert vistos["kwargs"]["composicao"] == composicao
    assert vistos["kwargs"]["props"] == f"public/{template}/props.json"
    assert vistos["kwargs"]["preparar_deps"] is True
    assert vistos["audio"] == b"voz"
    assert vistos["props"]["palavras"] == _palavras()
    assert vistos["imagem"] is True

    assert finalizados == [
        (tmp_path / template / f"{template}.mp4",
         tmp_path / template / f"{template}.mp4", str(trilha), 60.0)]
    assert (tmp_path / "short.mp4").read_bytes() == b"mp4-remotion"
    assert (tmp_path / "legendas.srt").is_file()


def test_render_vazio_preserva_short_anterior(
    tmp_path, monkeypatch, remotion_dir,
):
    _instalar(monkeypatch, "ficha")
    from dramamuse import remotion_executor, remotion_m4

    kit_origem = _kit_falso(tmp_path, "ficha")
    monkeypatch.setattr(remotion_m4, "KIT_DIR", kit_origem)
    # O executor "renderiza" sem gravar nada no destino.
    monkeypatch.setattr(
        remotion_executor, "executar_render",
        lambda work_dir, saida, **kwargs: {"render_executor": "local"})
    anterior = tmp_path / "short.mp4"
    anterior.write_bytes(b"short-antigo")

    with pytest.raises(RuntimeError, match="vídeo final válido"):
        ilustrado.renderizar_ilustrado(
            str(tmp_path), {"titulo": "T"}, template="ficha", dry_run=False, trilha=__file__)

    assert anterior.read_bytes() == b"short-antigo"


def test_sem_palavras_remove_legendas_antigas(tmp_path, monkeypatch):
    _instalar(monkeypatch, "ficha", palavras=[])
    antigo = tmp_path / "legendas.srt"
    antigo.write_text("1\n", encoding="utf-8")

    ilustrado.renderizar_ilustrado(
        str(tmp_path), {"titulo": "T"}, template="ficha", dry_run=True)

    assert not antigo.exists()


@pytest.mark.parametrize("template", ["ficha", "atlas"])
def test_retomada_confere_audio_marcas_e_voz(tmp_path, monkeypatch, template):
    from unittest.mock import Mock

    _instalar(monkeypatch, template)
    piloto = ilustrado.PILOTOS[template]
    piloto.preparar_narracao = Mock(wraps=piloto.preparar_narracao)
    roteiro = {"falas": [{"fala": "A warning."}]}

    def gerar():
        return ilustrado._narrar(template, piloto, roteiro, tmp_path, False)

    tempos = gerar()
    assert gerar() == tempos
    assert piloto.preparar_narracao.call_count == 1
    audio = tmp_path / "audio"
    (audio / ("voz-ficha.mp3" if template == "ficha" else "narracao.mp3")).write_bytes(b"outra")
    gerar()
    (audio / "tempos.json").write_text("{")
    gerar()
    roteiro["falas"][0]["fala"] = "New warning."
    gerar()
    piloto.PAUSA_CENAS_S += 0.05
    gerar()
    assert piloto.preparar_narracao.call_count == 5
