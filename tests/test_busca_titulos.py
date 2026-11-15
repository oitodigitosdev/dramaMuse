"""OIT-63: sugestao shadow de titulo/tags por demanda real, sem rede e sem
mudar o que o episodio publica."""
import hashlib
import json

import pytest

from dramamuse import busca_titulos as b


class Resposta:
    def __init__(self, texto, status=200):
        self.text = texto
        self.status_code = status


def _autocomplete(mapa, vistos=None):
    """`get` falso: devolve `["q", [...]]` para o termo da query."""
    def get(url, params, timeout):
        if vistos is not None:
            vistos.append((url, params, timeout))
        sugestoes = mapa.get(params["q"], [])
        return Resposta(json.dumps([params["q"], sugestoes]))
    return get


def test_url_params_e_timeout_do_autocomplete():
    vistos = []
    b.autocompletar("night road", get=_autocomplete({"night road": ["night road horror"]}, vistos))
    url, params, timeout = vistos[0]
    assert url == "https://suggestqueries.google.com/complete/search"
    assert params["client"] == "firefox" and params["ds"] == "yt"
    assert params["q"] == "night road"
    assert timeout <= 5


def test_ler_resposta_aceita_json_texto_bytes_e_lixo():
    assert b.ler_resposta('["q", ["a", " b "]]') == ["a", "b"]
    assert b.ler_resposta(b'["q", ["a"]]') == ["a"]
    assert b.ler_resposta(["q", ["x", 3, None]]) == ["x"]
    assert b.ler_resposta("<xml/>") == []
    assert b.ler_resposta(None) == []
    assert b.ler_resposta({"nada": 1}) == []


def test_http_nao_200_levanta():
    with pytest.raises(RuntimeError):
        b.autocompletar("x", get=lambda *a, **k: Resposta("", status=503))


def test_sugerir_ranqueia_e_monta_tags():
    mapa = {
        "the river keeps my name": [
            "the river keeps my name horror story",
            "the river keeps my name explained",
        ],
        "river keeps name": ["river keeps name horror podcast"],
    }
    dado = b.sugerir("The River Keeps My Name", ["#horror", "#folklore"],
                     get=_autocomplete(mapa))
    assert dado["busca"] == "ok"
    assert dado["titulo_atual"] == "The River Keeps My Name"
    # o mais bem ranqueado compartilha "river"/"keeps"/"name" e cabe nos 100 chars
    assert dado["titulo_sugerido"].startswith("The River Keeps My Name | ")
    assert dado["mudaria_titulo"] is True
    assert dado["tags_sugeridas"][:2] == ["#horror", "#folklore"]
    assert len(dado["tags_sugeridas"]) <= b.MAX_TAGS
    assert dado["mudaria_tags"], "demanda real deve render ao menos uma tag nova"
    assert all(s["nota"] > 0 for s in dado["sugestoes"])


def test_ranking_e_deterministico():
    mapa = {"a horror tape": ["a horror tape found", "a horror tape real"],
            "horror tape": ["a horror tape real", "a horror tape found"]}
    primeira = b.sugerir("A Horror Tape", ["#horror"], get=_autocomplete(mapa))
    segunda = b.sugerir("A Horror Tape", ["#horror"], get=_autocomplete(mapa))
    assert primeira["sugestoes"] == segunda["sugestoes"]
    # o termo que aparece nas duas sementes ganha do que aparece em uma
    assert primeira["sugestoes"][0]["sementes"] == ["a horror tape", "horror tape"]


def test_ruido_do_autocomplete_nao_vira_sugestao():
    """Caso real do endpoint: "The Last Tape" devolve "last night tape ball
    match" e "mapinguari garantido"; nada disso pode entrar no titulo."""
    mapa = {"the last tape | the night road tapes s01e30": ["the last tape horror story"],
            "last tape night": ["last night tape ball match"],
            "mapinguari": ["mapinguari garantido"]}
    dado = b.sugerir("The Last Tape | The Night Road Tapes S01E30", ["#horror"],
                     criatura="mapinguari", get=_autocomplete(mapa))
    por_termo = {s["termo"]: s for s in dado["sugestoes"]}
    assert por_termo["last night tape ball match"]["usavel"] is False
    assert por_termo["mapinguari garantido"]["usavel"] is False
    assert dado["titulo_sugerido"] == "The Last Tape | The Night Road Tapes S01E30 | Horror story"
    assert all("Garantido" not in t and "BallMatch" not in t for t in dado["tags_sugeridas"])


def test_busca_indisponivel_nao_levanta(tmp_path, monkeypatch):
    def get(url, params, timeout):
        raise ConnectionError("sem rede")
    pasta = tmp_path / "ep"
    _episodio(pasta)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    dado = b.registrar(str(pasta), get=get)
    assert dado is not None
    assert dado["busca"] == "indisponivel"
    assert dado["titulo_sugerido"] == dado["titulo_atual"]
    linhas = (tmp_path / "out" / b.LOG_PADRAO).read_text(encoding="utf-8").splitlines()
    assert json.loads(linhas[0])["busca"] == "indisponivel"


def _episodio(pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    roteiro = {
        "id": "s01e30", "titulo": "The Last Tape", "criatura": "mapinguari",
        "metadados": {"titulo_post": "The Last Tape | The Night Road Tapes S01E30",
                      "hashtags": ["#horror", "#folklore", "#shorts"]},
    }
    (pasta / "roteiro.json").write_text(json.dumps(roteiro), encoding="utf-8")
    (pasta / "post.md").write_text("# The Last Tape\n\ntexto\n", encoding="utf-8")
    (pasta / "manifesto.json").write_text('{"tomadas": []}', encoding="utf-8")


def _hashes(pasta):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in pasta.iterdir()}


def test_registrar_nao_muda_titulo_tags_nem_arquivos(tmp_path, monkeypatch):
    pasta = tmp_path / "s01e30-the-last-tape"
    _episodio(pasta)
    antes = _hashes(pasta)
    mapa = {"the last tape | the night road tapes s01e30": [
        "the last tape horror story", "the last tape ending explained"]}
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    dado = b.registrar(str(pasta), get=_autocomplete(mapa))

    assert dado is not None
    assert dado["modo"] == "shadow" and dado["episodio"] == "s01e30"
    assert dado["titulo_atual"] == "The Last Tape | The Night Road Tapes S01E30"
    assert dado["tags_atuais"] == ["#horror", "#folklore", "#shorts"]
    assert _hashes(pasta) == antes, "shadow nao escreve no episodio"
    meta = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))["metadados"]
    assert meta["titulo_post"] == "The Last Tape | The Night Road Tapes S01E30"
    assert meta["hashtags"] == ["#horror", "#folklore", "#shorts"]
    registro = json.loads((tmp_path / "out" / b.LOG_PADRAO).read_text(encoding="utf-8"))
    assert registro["titulo_sugerido"] and registro["fonte"] == "youtube-autocomplete"


def test_dry_run_e_desligado_nao_abrem_socket(tmp_path, monkeypatch):
    def get(*a, **k):
        raise AssertionError("dry-run nao pode abrir socket")
    pasta = tmp_path / "ep"
    _episodio(pasta)
    assert b.registrar(str(pasta), dry_run=True, get=get) is None
    monkeypatch.setenv(b.VARIAVEL_LIGA, "0")
    assert b.registrar(str(pasta), get=get) is None
    assert not (tmp_path / "out" / b.LOG_PADRAO).exists()


def test_sem_roteiro_nao_levanta(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    vazia = tmp_path / "vazia"
    vazia.mkdir()
    assert b.registrar(str(vazia)) is None
    assert b.registrar("") is None


def test_suite_nao_abre_socket(tmp_path, monkeypatch):
    """A CI roda sem rede: fora do dry-run, pytest tampem nao busca nada."""
    pasta = tmp_path / "ep"
    _episodio(pasta)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path))
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_busca_titulos.py::x (call)")
    monkeypatch.delenv(b.VARIAVEL_LIGA, raising=False)
    assert b.registrar(str(pasta)) is None
    assert not (tmp_path / "out" / b.LOG_PADRAO).exists()


def test_lote_nao_registra_titulo_mesmo_com_flag(tmp_path, monkeypatch):
    """rodar_lote devolve o episodio e nao chama a busca, com a flag ligada."""
    from dramamuse import pipeline

    monkeypatch.setenv(b.VARIAVEL_LIGA, "1")
    monkeypatch.delenv("DRAMAMUSE_PERFIL", raising=False)
    monkeypatch.delenv("DRAMAMUSE_EN_DRY", raising=False)
    temas = tmp_path / "temas.txt"
    temas.write_text("o quarto 7 estava ocupado\n", encoding="utf-8")
    pasta = tmp_path / "out" / "ep"
    pasta.mkdir(parents=True)
    monkeypatch.setattr(pipeline, "rodar_tema", lambda *a, **k: {"pasta": str(pasta)})

    chamadas = []

    def registrar(p, **k):
        chamadas.append((p, k))
        raise RuntimeError("boom")

    monkeypatch.setattr(b, "registrar", registrar)
    res = pipeline.rodar_lote(str(temas), str(tmp_path / "out"), dry_run=True)
    assert len(res) == 1 and chamadas == []
    assert len(pipeline.rodar_lote(str(temas), str(tmp_path / "out"), dry_run=False)) == 1
    assert chamadas == []


def test_termos_do_canal_entram_como_semente(tmp_path):
    terms = tmp_path / "termos-busca.txt"
    terms.write_text("gravador na estrada\n\nfolclore brasileiro\n", encoding="utf-8")
    seeds = b.sementes("The Last Tape", ["#horror"], criatura="mapinguari",
                       extras=b._termos_do_canal(str(terms)))
    assert "mapinguari" in seeds and "the last tape" in seeds
