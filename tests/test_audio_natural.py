"""Som natural no T2/T5: só efeitos/ambientes licenciados; sem sintéticos.

Cobre o adaptador (WAV licenciado + sidecar e crédito conferido) e o piloto
(omissão em produção, dry-run preservado, sem assobio final universal).
"""
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from dramamuse import biblioteca
from dramamuse.templates import animado

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "piloto_recortes.py"


def _carregar_piloto():
    spec = importlib.util.spec_from_file_location("piloto_recortes_audio", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


piloto = _carregar_piloto()


def _sidecar(tmp_path: Path, fontes: dict) -> Path:
    caminho = tmp_path / "sfx_fontes.json"
    caminho.write_text(json.dumps({"schema": 1, "fontes": fontes}),
                       encoding="utf-8")
    return caminho


def _fonte(pagina="https://exemplo/p/1", autor="Fulano",
           licenca="Pixabay Content License") -> dict:
    return {"pagina": pagina, "autor": autor, "licenca": licenca}


def test_adaptador_aceita_wav_licenciado_e_ignora_mix_e_nao_listado(tmp_path):
    origem = tmp_path / "sfx"
    origem.mkdir()
    (origem / "bark.wav").write_bytes(b"latido real")
    (origem / "ambientes_silbon_mix.wav").write_bytes(b"mix")
    (origem / "solta.wav").write_bytes(b"sem sidecar")
    fontes = _sidecar(tmp_path, {
        "bark.wav": _fonte(),
        "ambientes_silbon_mix.wav": _fonte(),
    })
    credito = animado.carregar_sfx_fontes(fontes)

    pasta, ignorados = animado._preparar_sfx_licenciado(
        origem, credito, tmp_path / "licenciado")

    assert [p.name for p in pasta.iterdir()] == ["bark.wav"]
    assert ignorados == ["ambientes_silbon_mix.wav", "solta.wav"]
    lado = Path(str(pasta) + ".fontes.json")
    meta = json.loads(lado.read_text(encoding="utf-8"))["arquivos"]
    assert meta["bark.wav"] == _fonte()


def test_adaptador_licencia_wav_processado_pelo_mp3_do_sidecar(tmp_path):
    origem = tmp_path / "sfx"
    origem.mkdir()
    (origem / "bark.wav").write_bytes(b"latido processado")
    fontes = _sidecar(tmp_path, {"bark_4.mp3": _fonte()})

    pasta, ignorados = animado._preparar_sfx_licenciado(
        origem, animado.carregar_sfx_fontes(fontes), tmp_path / "licenciado")

    assert [p.name for p in pasta.iterdir()] == ["bark.wav"]
    assert ignorados == []
    meta = json.loads(Path(str(pasta) + ".fontes.json").read_text(
        encoding="utf-8"))["arquivos"]
    assert meta["bark.wav"] == _fonte()


def test_producao_ignora_sfx_de_pasta_sem_credito_conferido(tmp_path, monkeypatch):
    origem = tmp_path / "sfx"
    origem.mkdir()
    (origem / "bark.wav").write_bytes(b"sem credito")
    monkeypatch.setattr(piloto, "_preparar_sfx",
                        lambda *a, **k: pytest.fail("não pode preparar sem crédito"))

    banco, fontes = piloto._preparar_sfx_reais(origem, tmp_path / "audio" / "sfx")

    assert banco == {} and fontes == []


def test_piloto_resolve_wav_logico_e_registra_credito_do_sidecar(tmp_path, monkeypatch):
    origem = tmp_path / "sfx"
    origem.mkdir()
    (origem / "bark.wav").write_bytes(b"latido real")
    fontes = _sidecar(tmp_path, {"bark.wav": _fonte()})
    pasta, _ = animado._preparar_sfx_licenciado(
        origem, animado.carregar_sfx_fontes(fontes), tmp_path / "licenciado")
    monkeypatch.setattr(piloto, "_preparar_sfx",
                        lambda origem_, destino, max_s, nome: shutil.copy2(origem_, destino))

    banco, fontes_usadas = piloto._preparar_sfx_reais(pasta, tmp_path / "audio" / "sfx")

    assert list(banco) == ["bark"]
    assert banco["bark"].read_bytes() == b"latido real"
    assert fontes_usadas == [{"nome": "bark.wav", **_fonte()}]


def test_producao_omite_sfx_sem_candidato_e_sem_credito(tmp_path, monkeypatch):
    lib = tmp_path / "biblioteca"
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(lib))
    conteudo = b"audio"
    relativo = "sfx/chicote.wav"
    arquivo = lib / relativo
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_bytes(conteudo)
    entrada = {
        "id": "chicote", "tipo": "sfx", "estilo": "neutro",
        "tags": ["whip"], "nomes": [], "descricao": "chicote",
        "origem": {"fonte": "pixabay", "pagina": "https://exemplo/sfx"},
        "arquivos": {"base": relativo},
        "sha256": {"base": hashlib.sha256(conteudo).hexdigest()},
    }
    (lib / biblioteca.CATALOGO).write_text(json.dumps(entrada) + "\n",
                                           encoding="utf-8")
    monkeypatch.setattr(piloto, "_gerar_sfx_banco",
                        lambda *a, **k: pytest.fail("não pode sintetizar em produção"))
    roteiro = {"cenas": [{"sfx": [{"som": "chicote"}]}]}

    banco, fontes = piloto._preparar_sfx_biblioteca(
        roteiro, tmp_path / "audio" / "sfx_biblioteca", biblioteca)

    assert banco == {} and fontes == []
    assert not (tmp_path / "audio" / "sfx_procedural").exists()


def test_dry_run_preserva_fallback_sintetico_quando_necessario(tmp_path, monkeypatch):
    lib = tmp_path / "biblioteca"
    monkeypatch.setenv(biblioteca.ENV_RAIZ, str(lib))
    (lib / biblioteca.CATALOGO).parent.mkdir(parents=True, exist_ok=True)
    (lib / biblioteca.CATALOGO).write_text(json.dumps({
        "id": "chicote", "tipo": "sfx", "estilo": "neutro",
        "tags": ["whip"], "nomes": [], "descricao": "chicote",
        "origem": {"pagina": "https://exemplo", "autor": "A", "licenca": "Pixabay"},
        "arquivos": {"base": "sfx/chicote.wav"},
        "sha256": {"base": "0" * 64},
    }) + "\n", encoding="utf-8")

    def banco_falso(pasta: Path) -> dict[str, Path]:
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / "whip.wav"
        alvo.write_bytes(b"sintetico")
        return {"whip": alvo}

    monkeypatch.setattr(piloto, "_gerar_sfx_banco", banco_falso)
    roteiro = {"cenas": [{"sfx": [{"som": "chicote"}]}]}
    banco, fontes = piloto._preparar_sfx_biblioteca(
        roteiro, tmp_path / "audio" / "sfx_biblioteca", biblioteca, dry_run=True)

    assert list(banco) == ["chicote"]
    assert fontes and "fallback sintetizado" in fontes[0]["licenca"]


def test_producao_omite_ambiente_sem_arquivo_real(tmp_path, monkeypatch):
    monkeypatch.setattr(piloto, "_rodar",
                        lambda *a, **k: pytest.fail("não pode gerar ruído procedural"))
    destino = tmp_path / "amb.wav"

    fonte = piloto._gerar_ambiente("grilos", 2.0, destino)

    assert fonte is None
    assert not destino.exists()


def test_dry_run_preserva_ambiente_procedural(tmp_path, monkeypatch):
    destino = tmp_path / "amb.wav"

    def rodar(cmd, *a, **k):
        destino.write_bytes(b"wav")

    monkeypatch.setattr(piloto, "_rodar", rodar)

    fonte = piloto._gerar_ambiente("grilos", 2.0, destino, dry_run=True)

    assert fonte is None
    assert destino.is_file()


def _narracao():
    return {
        "audio": "/nao/usado/narracao.mp3",
        "duracao_s": 1.0,
        "cenas": [{"id": "c01", "ini": 0.0, "fim": 1.0, "palavras": []}],
    }


def _roteiro_mix():
    return {"cenas": [{"id": "c01", "ambiente": None, "sfx": []}]}


def _montar_mix_falso(monkeypatch, tmp_path, *, com_whistle_far=False):
    chamadas: dict = {}

    def sfx_reais(sfx_dir, pasta, *, dry_run=False):
        pasta.mkdir(parents=True, exist_ok=True)
        banco = {}
        if com_whistle_far:
            alvo = pasta / "whistle_far.wav"
            alvo.write_bytes(b"real")
            banco["whistle_far"] = alvo
        return banco, []

    def biblioteca_sfx(roteiro, pasta, bib, *, dry_run=False):
        chamadas["dry_run_biblioteca"] = dry_run
        return {}, []

    def gerar_banco(pasta):
        chamadas["gerou_banco"] = True
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / "thump.wav"
        alvo.write_bytes(b"sintetico")
        return {"thump": alvo}

    def montar_ambientes(roteiro, narracao, pasta, total, sfx_dir=None,
                         bib=None, *, dry_run=False):
        chamadas["dry_run_ambientes"] = dry_run
        saida = pasta / "ambientes.wav"
        saida.write_bytes(b"")
        return saida, []

    def montar_sfx(posicoes, banco, total, pasta):
        chamadas["posicoes"] = list(posicoes)
        saida = pasta / "sfx.wav"
        saida.write_bytes(b"")
        return saida

    def rodar(cmd, *a, **k):
        chamadas["cmd"] = cmd

    monkeypatch.setattr(piloto, "_preparar_sfx_reais", sfx_reais)
    monkeypatch.setattr(piloto, "_preparar_sfx_biblioteca", biblioteca_sfx)
    monkeypatch.setattr(piloto, "_gerar_sfx_banco", gerar_banco)
    monkeypatch.setattr(piloto, "_montar_ambientes", montar_ambientes)
    monkeypatch.setattr(piloto, "_montar_sfx", montar_sfx)
    monkeypatch.setattr(piloto, "_biblioteca_ativa", lambda: None)
    monkeypatch.setattr(piloto, "_escolher_musica", lambda *a, **k: None)
    monkeypatch.setattr(piloto, "_rodar", rodar)
    monkeypatch.setattr(piloto, "_duracao", lambda *a, **k: 1.0)
    return chamadas


def test_mix_producao_sem_assobio_final_e_sem_sinteticos(tmp_path, monkeypatch):
    chamadas = _montar_mix_falso(monkeypatch, tmp_path, com_whistle_far=True)

    resultado = piloto.preparar_mix(
        _roteiro_mix(), _narracao(), tmp_path, template={"musica": {}},
        cauda_s=0.8, dry_run=False)

    assert chamadas["posicoes"] == []
    assert "gerou_banco" not in chamadas
    assert not (tmp_path / "audio" / "musica_sintetizada.wav").exists()
    assert not (tmp_path / "audio" / "sfx_procedural").exists()
    assert resultado["musica"] is None
    assert "amix=inputs=3" in " ".join(chamadas["cmd"])
    fontes = (tmp_path / "fontes_audio.txt").read_text(encoding="utf-8")
    assert "sintetizada" not in fontes and "nenhuma" in fontes


def test_mix_dry_run_preserva_sinteticos_offline(tmp_path, monkeypatch):
    chamadas = _montar_mix_falso(monkeypatch, tmp_path, com_whistle_far=True)

    piloto.preparar_mix(
        _roteiro_mix(), _narracao(), tmp_path, template={"musica": {}},
        cauda_s=0.8, dry_run=True)

    assert chamadas["posicoes"] == []  # assobio final universal removido
    assert chamadas["gerou_banco"] is True
    assert "musica_sintetizada.wav" in " ".join(chamadas["cmd"])
    fontes = (tmp_path / "fontes_audio.txt").read_text(encoding="utf-8")
    assert "sintetizada" in fontes


def test_mix_sem_musica_executa_ffmpeg_real(tmp_path, monkeypatch):
    import wave

    voz = tmp_path / "voz.wav"
    with wave.open(str(voz), "wb") as arquivo:
        arquivo.setparams((1, 2, 16000, 0, "NONE", ""))
        arquivo.writeframes(b"\x00\x00" * 16000)
    monkeypatch.setattr(piloto, "_biblioteca_ativa", lambda: None)
    monkeypatch.setattr(piloto, "_escolher_musica", lambda *args: None)
    mix = piloto.preparar_mix(
        _roteiro_mix(), dict(_narracao(), audio=voz), tmp_path,
        template={"musica": {}}, cauda_s=0.8, dry_run=False)
    assert mix["musica"] is None
    assert mix["duracao_s"] == pytest.approx(1.8, abs=0.06)
