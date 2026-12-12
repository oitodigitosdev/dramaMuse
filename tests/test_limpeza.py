"""Limpeza de midia pesada: so o que e pesado, velho e publicado sai."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from dramamuse import cli, limpeza

AGORA = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
ANTIGO = AGORA - timedelta(days=45)
RECENTE = AGORA - timedelta(days=5)

TAMANHOS = {
    "short.mp4": 4096,
    "remotion_episode.tsx": 120,
    "cena-01.png": 256,
    "capa.jpg": 128,
    "fala-01.wav": 512,
    "narracao.mp3": 640,
}
PRESERVADOS = (
    "publicacao.json", "verificacao.json", "roteiro.json", "manifesto.json",
    "recuperacao.json", "post.md", "legendas.srt", "legendas.ass", "capa.json",
    "direitos.json", "credito.txt", "plano_visual.json",
)
_SEM_DATA = object()


def _destino(tipo: str, *, editorial: str | None = None) -> dict:
    estado: dict = {"tipo": tipo}
    if tipo == "confirmado":
        post: dict = {"id": "post-1"}
        if editorial is not None:
            post["estado_editorial"] = editorial
        estado["post"] = post
    elif tipo in {"preparado", "incerto", "retirado"}:
        estado["post_id"] = "post-1"
    return {"canal": "canal-x", "estado": estado, "tentativas": []}


def _journal_v2(resumo: str) -> dict:
    if resumo == "parcial":
        destinos = {"youtube": _destino("retirado"), "tiktok": _destino("preparado")}
    elif resumo in {"no_ar", "agendado"}:
        destinos = {"youtube": _destino("confirmado", editorial=resumo)}
    else:
        destinos = {"youtube": _destino(resumo)}
    return {"schema_version": 2, "resumo": resumo,
            "operacoes": [{"destinos": destinos}]}


def _resolver_journal(conteudo):
    if not isinstance(conteudo, str):
        return conteudo
    if conteudo in {"agendado", "preparado", "parcial", "incerto", "no_ar", "retirado"}:
        return _journal_v2(conteudo)
    if conteudo == "inconsistente":
        return {"schema_version": 2, "resumo": "no_ar",
                "operacoes": [{"destinos": {
                    "youtube": _destino("confirmado", editorial="agendado")}}]}
    if conteudo == "retirado-inconsistente":
        return {"schema_version": 2, "resumo": "retirado",
                "operacoes": [{"destinos": {
                    "youtube": _destino("retirado"),
                    "tiktok": _destino("preparado")}}]}
    if conteudo == "sem_versao":
        return {"schema": 1, "resumo": "no_ar"}
    if conteudo == "operacoes_vazias":
        return {"schema_version": 2, "resumo": "no_ar", "operacoes": []}
    return conteudo


def _ajustar_mtime(caminho: Path, momento: datetime) -> None:
    instante = momento.timestamp()
    os.utime(caminho, (instante, instante))


def _escrever(caminho: Path, tamanho: int) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"x" * tamanho)


def _episodio(out: Path, nome: str, *, journal=None, atualizado_em=_SEM_DATA,
              mtime: datetime | None = None, removiveis: bool = True,
              bundle: str | None = None, marcador: bool = False) -> Path:
    pasta = out / nome
    pasta.mkdir(parents=True)
    conteudo = _resolver_journal(journal)
    if conteudo is not None:
        if isinstance(conteudo, dict) and atualizado_em is not _SEM_DATA:
            conteudo = {**conteudo, "atualizado_em": atualizado_em}
        journal_path = pasta / "publicacao.json"
        journal_path.write_text(
            conteudo if isinstance(conteudo, str) else json.dumps(conteudo),
            encoding="utf-8")
        if mtime is not None:
            _ajustar_mtime(journal_path, mtime)
    for nome_preservado in PRESERVADOS:
        if nome_preservado == "publicacao.json":
            continue
        if nome_preservado == "verificacao.json":
            (pasta / nome_preservado).write_text("{}", encoding="utf-8")
            continue
        _escrever(pasta / nome_preservado, 7)
    if bundle is not None:
        (pasta / "verificacao.json").write_text(
            json.dumps({"ok": True, "bundle": bundle}), encoding="utf-8")
    if marcador:
        (pasta / "publicacao-tentativa.json").write_text("{}", encoding="utf-8")
    if removiveis:
        for nome_arquivo, tamanho in TAMANHOS.items():
            _escrever(pasta / nome_arquivo, tamanho)
    return pasta


def _bytes_dos_removiveis() -> int:
    return sum(TAMANHOS.values())


def _assert_removiveis_fora(pasta: Path) -> None:
    for nome in TAMANHOS:
        assert not (pasta / nome).exists(), f"{nome} devia ter saido"
    for nome in PRESERVADOS:
        assert (pasta / nome).exists(), f"{nome} nao podia sair"


def _assert_intacto(pasta: Path) -> None:
    for nome in (*TAMANHOS, *PRESERVADOS):
        assert (pasta / nome).exists(), f"{nome} nao podia ser tocado"


def _assert_preservados(pasta: Path, *, com_journal: bool = True) -> None:
    for nome in PRESERVADOS:
        if nome == "publicacao.json" and not com_journal:
            continue
        assert (pasta / nome).exists(), f"{nome} nao podia sair"


def _bundle(bundles: Path, nome: str, *, mtime: datetime,
            arquivos: dict[str, int] | None = None) -> Path:
    pasta = bundles / nome
    pasta.mkdir(parents=True)
    for relativo, tamanho in (arquivos or {"pacote.bin": 100}).items():
        _escrever(pasta / relativo, tamanho)
    _ajustar_mtime(pasta, mtime)
    return pasta


# --- episodio elegivel -------------------------------------------------------

@pytest.mark.parametrize("origem", ["iso", "z", "naive", "mtime"])
def test_no_ar_antigo_remove_so_midia_pesada(tmp_path, origem):
    out = tmp_path / "out"
    kwargs: dict = {}
    if origem == "iso":
        kwargs["atualizado_em"] = ANTIGO.isoformat()
    elif origem == "z":
        kwargs["atualizado_em"] = ANTIGO.strftime("%Y-%m-%dT%H:%M:%SZ")
    elif origem == "naive":
        kwargs["atualizado_em"] = ANTIGO.replace(tzinfo=None).isoformat()
    else:
        kwargs["mtime"] = ANTIGO
    pasta = _episodio(out, "avulso-2026-10-01-manha", journal="no_ar", **kwargs)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo == {"episodios": 1, "arquivos": len(TAMANHOS),
                      "bytes_liberados": _bytes_dos_removiveis(),
                      "bundles_removidos": 0, "dry_run": False}
    _assert_removiveis_fora(pasta)


@pytest.mark.parametrize("journal", ["retirado", {"estado": "retirado"},
                                     {"resumo": "retirado"}])
def test_retirado_antigo_tambem_sai(tmp_path, journal):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-09-01-noite", journal=journal, mtime=ANTIGO)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    assert resumo["arquivos"] == len(TAMANHOS)
    _assert_removiveis_fora(pasta)


def test_atualizado_em_invalido_cai_no_mtime(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-02-manha", journal="no_ar",
                      atualizado_em="nao-e-data", mtime=ANTIGO)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    _assert_removiveis_fora(pasta)


def test_atualizado_em_valido_vence_o_mtime_recente(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-03-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat(), mtime=RECENTE)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    _assert_removiveis_fora(pasta)


def test_limite_e_estrito_nao_alcanca_os_dias_exatos(tmp_path):
    out = tmp_path / "out"
    exato = _episodio(out, "avulso-2026-11-06-manha", journal="no_ar",
                      atualizado_em=(AGORA - timedelta(days=30)).isoformat())
    passou = _episodio(out, "avulso-2026-11-05-manha", journal="no_ar",
                       atualizado_em=(AGORA - timedelta(days=31)).isoformat())

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    _assert_intacto(exato)
    _assert_removiveis_fora(passou)


def test_sem_arquivo_removivel_nao_conta_episodio(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-04-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat(), removiveis=False)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo == {"episodios": 0, "arquivos": 0, "bytes_liberados": 0,
                      "bundles_removidos": 0, "dry_run": False}
    _assert_preservados(pasta)
    for nome in TAMANHOS:
        assert not (pasta / nome).exists()


# --- episodio intocado -------------------------------------------------------

@pytest.mark.parametrize("origem", ["atualizado_em", "mtime"])
def test_no_ar_recente_fica_intocado(tmp_path, origem):
    out = tmp_path / "out"
    kwargs: dict = {"atualizado_em": RECENTE.isoformat()} if origem == "atualizado_em" else {"mtime": RECENTE}
    pasta = _episodio(out, "avulso-2026-12-01-manha", journal="no_ar", **kwargs)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    assert resumo["arquivos"] == 0
    _assert_intacto(pasta)


@pytest.mark.parametrize("conteudo", [
    pytest.param("agendado", id="agendado"),
    pytest.param("preparado", id="preparado"),
    pytest.param("parcial", id="parcial"),
    pytest.param("incerto", id="incerto"),
    pytest.param(None, id="sem-publicacao"),
    pytest.param("{quebrado", id="json-quebrado"),
    pytest.param("[]", id="nao-dict"),
    pytest.param("inconsistente", id="v2-resumo-no-ar-destino-agendado"),
    pytest.param("retirado-inconsistente", id="v2-resumo-retirado-destino-parcial"),
    pytest.param("sem_versao", id="schema-sem-versao"),
    pytest.param("operacoes_vazias", id="v2-sem-operacao"),
    pytest.param({"schema_version": 2, "resumo": "no_ar",
                  "operacoes": [{"destinos": {}}]}, id="v2-summary-quebrado"),
    pytest.param({"schema_version": 3, "resumo": "no_ar",
                  "operacoes": [{"destinos": {}}]}, id="v2-versao-errada"),
])
def test_estado_ou_journal_invalido_fica_intocado(tmp_path, conteudo):
    out = tmp_path / "out"
    kwargs: dict = {"atualizado_em": ANTIGO.isoformat(), "mtime": ANTIGO}
    pasta = _episodio(out, "avulso-2026-10-05-manha", journal=conteudo, **kwargs)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    assert resumo["arquivos"] == 0
    assert resumo["bytes_liberados"] == 0
    _assert_preservados(pasta, com_journal=conteudo is not None)
    for nome in TAMANHOS:
        assert (pasta / nome).exists(), f"{nome} nao podia ser tocado"


def test_marcador_de_tentativa_segura_a_limpeza(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-06-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat(), marcador=True)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(pasta)


@pytest.mark.parametrize("nome", ["s01e11", "s01e16", "s01e20", "e20",
                                  "avulso-s01e12-manha"])
def test_congelados_nunca_saem(tmp_path, nome):
    out = tmp_path / "out"
    pasta = _episodio(out, nome, journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(pasta)


def test_pastas_ocultas_e_arquivos_soltos_ignorados(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    oculta = _episodio(out, ".staging-foo", journal="no_ar",
                       atualizado_em=ANTIGO.isoformat())
    _escrever(out / "nota.txt", 10)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(oculta)


# --- seguranca com symlinks ---------------------------------------------------

def test_pasta_symlink_e_ignorada(tmp_path):
    real = _episodio(tmp_path / "fora", "episodio-real", journal="no_ar",
                     atualizado_em=ANTIGO.isoformat())
    out = tmp_path / "out"
    out.mkdir()
    (out / "episodio-link").symlink_to(real, target_is_directory=True)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(real)


def test_publicacao_json_symlink_recusado(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-07-manha", journal=None)
    journal_real = tmp_path / "journal-real.json"
    journal_real.write_text(json.dumps({
        **_journal_v2("no_ar"), "atualizado_em": ANTIGO.isoformat()}),
        encoding="utf-8")
    (pasta / "publicacao.json").symlink_to(journal_real)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    assert (pasta / "short.mp4").exists()
    assert journal_real.exists()


def test_arquivo_symlink_nao_e_apagado(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-08-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat(), removiveis=False)
    alvo = tmp_path / "video-real.mp4"
    alvo.write_bytes(b"v" * 50)
    (pasta / "short.mp4").symlink_to(alvo)
    _escrever(pasta / "cena-01.png", 30)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    assert resumo["arquivos"] == 1
    assert (pasta / "short.mp4").is_symlink()
    assert alvo.read_bytes() == b"v" * 50
    assert not (pasta / "cena-01.png").exists()


def test_publicacao_tentativa_symlink_segura_a_limpeza(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-09-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    (pasta / "publicacao-tentativa.json").symlink_to(tmp_path / "nao-existe")

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    assert (pasta / "short.mp4").exists()


# --- dry run e bundles -------------------------------------------------------

def test_dry_run_conta_bytes_sem_apagar_nada(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-10-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    bundles = out / ".bundles"
    orfao = _bundle(bundles, "bundle-orfao", mtime=ANTIGO,
                    arquivos={"a.bin": 300, "sub/b.bin": 200})
    recente = _bundle(bundles, "bundle-recente", mtime=RECENTE,
                      arquivos={"c.bin": 50})

    resumo = limpeza.limpar_antigos(out, agora=AGORA, dry_run=True)

    assert resumo == {"episodios": 1, "arquivos": len(TAMANHOS),
                      "bytes_liberados": _bytes_dos_removiveis() + 500,
                      "bundles_removidos": 1, "dry_run": True}
    _assert_intacto(pasta)
    assert (orfao / "a.bin").exists() and (orfao / "sub" / "b.bin").exists()
    assert recente.exists()


def test_bundles_orfaos_antigos_saem_e_referenciados_ficam(tmp_path):
    out = tmp_path / "out"
    _episodio(out, "avulso-2026-12-02-manha", mtime=RECENTE,
              bundle="bundle-referenciado")
    bundles = out / ".bundles"
    referenciado = _bundle(bundles, "bundle-referenciado", mtime=ANTIGO,
                           arquivos={"r.bin": 80})
    orfao = _bundle(bundles, "bundle-orfao", mtime=ANTIGO,
                    arquivos={"a.bin": 300, "sub/b.bin": 200})
    recente = _bundle(bundles, "bundle-recente", mtime=RECENTE,
                      arquivos={"c.bin": 50})

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 1
    assert resumo["bytes_liberados"] == 500
    assert not orfao.exists()
    assert (referenciado / "r.bin").exists()
    assert (recente / "c.bin").exists()


def test_bundle_citado_em_episodio_oculto_nao_fica_protegido(tmp_path):
    out = tmp_path / "out"
    _episodio(out, ".staging-oculto", mtime=RECENTE, bundle="bundle-oculto")
    bundle = _bundle(out / ".bundles", "bundle-oculto", mtime=ANTIGO,
                     arquivos={"a.bin": 77})

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 1
    assert resumo["bytes_liberados"] == 77
    assert not bundle.exists()


def test_bundles_symlink_ignorado(tmp_path):
    real = tmp_path / "bundles-reais"
    _bundle(real, "bundle-antigo", mtime=ANTIGO, arquivos={"a.bin": 40})
    out = tmp_path / "out"
    out.mkdir()
    (out / ".bundles").symlink_to(real, target_is_directory=True)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 0
    assert (real / "bundle-antigo" / "a.bin").exists()


def test_bundles_falha_fechado_com_verificacao_corrompida(tmp_path):
    out = tmp_path / "out"
    ep = _episodio(out, "avulso-corrompido", mtime=RECENTE)
    (ep / "verificacao.json").write_text("{corrompido", encoding="utf-8")
    orfao = _bundle(out / ".bundles", "bundle-antigo", mtime=ANTIGO, arquivos={"a.bin": 120})
    resumo = limpeza.limpar_antigos(out, agora=AGORA)
    assert resumo["bundles_removidos"] == 0 and (orfao / "a.bin").exists()


def test_bundles_protege_bundle_id_de_publicacao_preparado(tmp_path):
    out = tmp_path / "out"
    ep = _episodio(out, "avulso-preparado", journal="preparado", mtime=RECENTE)
    (ep / "publicacao.json").write_text(
        json.dumps({"estado": "preparado", "recibo": {"bundle_id": "abc1234"}}), encoding="utf-8")
    protegido = _bundle(out / ".bundles", "abc1234-xyz", mtime=ANTIGO, arquivos={"p.bin": 200})
    orfao = _bundle(out / ".bundles", "zzz9999-old", mtime=ANTIGO, arquivos={"o.bin": 150})
    resumo = limpeza.limpar_antigos(out, agora=AGORA)
    assert resumo["bundles_removidos"] == 1 and resumo["bytes_liberados"] == 150
    assert (protegido / "p.bin").exists() and not orfao.exists()


# --- marcador NAO-APAGAR.md --------------------------------------------------

def _marcar(caminho: Path, tipo: str = "arquivo") -> None:
    if tipo == "arquivo":
        _escrever(caminho, 5)
    elif tipo == "diretorio":
        caminho.mkdir()
    elif tipo == "link-quebrado":
        caminho.symlink_to(caminho.parent / "nao-existe")
    else:  # pragma: no cover
        raise AssertionError(tipo)


@pytest.mark.parametrize("tipo", ["arquivo", "diretorio", "link-quebrado"])
def test_marcador_na_raiz_bloqueia_toda_a_limpeza(tmp_path, tipo):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-13-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    orfao = _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                    arquivos={"a.bin": 30})
    _marcar(out / "NAO-APAGAR.md", tipo)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo == {"episodios": 0, "arquivos": 0, "bytes_liberados": 0,
                      "bundles_removidos": 0, "dry_run": False}
    _assert_intacto(pasta)
    assert (orfao / "a.bin").exists()


@pytest.mark.parametrize("tipo", ["arquivo", "diretorio", "link-quebrado"])
def test_marcador_no_episodio_preserva_o_episodio(tmp_path, tipo):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-14-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    _marcar(pasta / "NAO-APAGAR.md", tipo)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 0
    assert resumo["arquivos"] == 0
    _assert_intacto(pasta)


@pytest.mark.parametrize("tipo", ["arquivo", "diretorio", "link-quebrado"])
def test_marcador_em_bundles_preserva_bundles_mas_limpa_episodio(tmp_path, tipo):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-15-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    orfao = _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                    arquivos={"a.bin": 30})
    _marcar(out / ".bundles" / "NAO-APAGAR.md", tipo)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["episodios"] == 1
    assert resumo["bundles_removidos"] == 0
    assert resumo["bytes_liberados"] == _bytes_dos_removiveis()
    _assert_removiveis_fora(pasta)
    assert (orfao / "a.bin").exists()


@pytest.mark.parametrize("tipo", ["arquivo", "diretorio", "link-quebrado"])
def test_marcador_no_bundle_preserva_o_bundle_inteiro(tmp_path, tipo):
    out = tmp_path / "out"
    out.mkdir()
    protegido = _bundle(out / ".bundles", "bundle-protegido", mtime=ANTIGO,
                        arquivos={"a.bin": 100, "sub/b.bin": 50})
    _marcar(protegido / "NAO-APAGAR.md", tipo)
    _ajustar_mtime(protegido, ANTIGO)
    orfao = _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                    arquivos={"o.bin": 40})

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 1
    assert resumo["bytes_liberados"] == 40
    assert (protegido / "a.bin").exists() and (protegido / "sub" / "b.bin").exists()
    assert not orfao.exists()


@pytest.mark.parametrize("tipo", ["arquivo", "diretorio", "link-quebrado"])
def test_marcador_em_subpasta_do_bundle_preserva_tudo(tmp_path, tipo):
    out = tmp_path / "out"
    out.mkdir()
    protegido = _bundle(out / ".bundles", "bundle-protegido", mtime=ANTIGO,
                        arquivos={"a.bin": 10, "sub/b.bin": 20,
                                  "sub/fundo/c.bin": 30})
    _marcar(protegido / "sub" / "fundo" / "NAO-APAGAR.md", tipo)
    _ajustar_mtime(protegido, ANTIGO)
    orfao = _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                    arquivos={"o.bin": 60})

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 1
    assert resumo["bytes_liberados"] == 60
    assert (protegido / "a.bin").exists()
    assert (protegido / "sub" / "b.bin").exists()
    assert (protegido / "sub" / "fundo" / "c.bin").exists()
    assert not orfao.exists()


def test_erro_de_inspecao_preserva_o_candidato(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    protegido = _bundle(out / ".bundles", "bundle-erro", mtime=ANTIGO,
                        arquivos={"a.bin": 100})
    orfao = _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                    arquivos={"o.bin": 40})
    scandir_real = os.scandir

    def scandir_falho(caminho):
        # shutil.rmtree pode passar um descritor (int) em vez de caminho.
        if not isinstance(caminho, int) and Path(caminho) == protegido:
            raise PermissionError("inspecao proibida")
        return scandir_real(caminho)

    monkeypatch.setattr(limpeza.os, "scandir", scandir_falho)

    resumo = limpeza.limpar_antigos(out, agora=AGORA)

    assert resumo["bundles_removidos"] == 1
    assert resumo["bytes_liberados"] == 40
    assert (protegido / "a.bin").exists()
    assert not orfao.exists()


def test_raiz_symlink_nao_e_seguida(tmp_path):
    real = tmp_path / "real"
    pasta = _episodio(real, "avulso-2026-10-16-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    atalho = tmp_path / "out-link"
    atalho.symlink_to(real, target_is_directory=True)

    resumo = limpeza.limpar_antigos(atalho, agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(pasta)


def test_componente_symlink_do_caminho_nao_e_seguido(tmp_path):
    base = tmp_path / "base"
    out = base / "out"
    pasta = _episodio(out, "avulso-2026-10-17-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    atalho = tmp_path / "atalho"
    atalho.symlink_to(base, target_is_directory=True)

    resumo = limpeza.limpar_antigos(atalho / "out", agora=AGORA)

    assert resumo["episodios"] == 0
    _assert_intacto(pasta)


@pytest.mark.parametrize("dry_run", [True, False])
def test_ponto_no_diretorio_atual_equivale_ao_absoluto(tmp_path, monkeypatch, dry_run):
    def montar(nome: str):
        out = tmp_path / nome
        pasta = _episodio(out, "avulso-2026-10-18-manha", journal="no_ar",
                          atualizado_em=ANTIGO.isoformat())
        _bundle(out / ".bundles", "bundle-orfao", mtime=ANTIGO,
                arquivos={"a.bin": 30})
        protegido = _bundle(out / ".bundles", "bundle-protegido", mtime=ANTIGO,
                            arquivos={"p.bin": 40})
        _marcar(protegido / "NAO-APAGAR.md", "arquivo")
        _ajustar_mtime(protegido, ANTIGO)
        return out, pasta, protegido

    out_ponto, pasta_ponto, protegido_ponto = montar("out-ponto")
    out_abs, pasta_abs, protegido_abs = montar("out-abs")
    monkeypatch.chdir(out_ponto)

    resumo_ponto = limpeza.limpar_antigos(".", agora=AGORA, dry_run=dry_run)
    resumo_abs = limpeza.limpar_antigos(out_abs, agora=AGORA, dry_run=dry_run)

    assert resumo_ponto == resumo_abs
    assert resumo_ponto["episodios"] == 1
    assert resumo_ponto["bundles_removidos"] == 1
    for pasta, protegido in ((pasta_ponto, protegido_ponto),
                             (pasta_abs, protegido_abs)):
        assert (protegido / "p.bin").exists()
        assert (protegido / "NAO-APAGAR.md").exists()
        if dry_run:
            assert (pasta / "short.mp4").exists()
        else:
            assert not (pasta / "short.mp4").exists()
            _assert_preservados(pasta)


# --- argumentos e CLI --------------------------------------------------------

@pytest.mark.parametrize("dias", [0, -5])
def test_dias_menor_que_um_levanta_value_error(tmp_path, dias):
    with pytest.raises(ValueError):
        limpeza.limpar_antigos(tmp_path / "out", dias=dias)


@pytest.mark.parametrize("dias", [True, False, 1.5, "30"])
def test_dias_de_tipo_invalido_levanta_value_error(tmp_path, dias):
    with pytest.raises(ValueError):
        limpeza.limpar_antigos(tmp_path / "out", dias=dias)


def test_saida_inexistente_devolve_zeros(tmp_path):
    resumo = limpeza.limpar_antigos(tmp_path / "nao-existe", agora=AGORA)

    assert resumo == {"episodios": 0, "arquivos": 0, "bytes_liberados": 0,
                      "bundles_removidos": 0, "dry_run": False}


def test_formatar_resumo_mostra_contagens_e_mb():
    texto = limpeza.formatar_resumo({
        "episodios": 2, "arquivos": 7, "bytes_liberados": 3 * 1024 * 1024,
        "bundles_removidos": 1, "dry_run": False})

    assert "episodios=2" in texto
    assert "arquivos=7" in texto
    assert "bundles_removidos=1" in texto
    assert "3.0 MB" in texto


def test_cli_limpar_antigos(tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-11-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", [
        "dramamuse", "--limpar-antigos", "--out", str(out),
        "--dias", "30", "--dry-run"])

    cli.main()

    saida = capsys.readouterr().out
    assert "SIMULACAO" in saida
    assert "MB" in saida
    _assert_intacto(pasta)


def test_cli_limpar_antigos_recusa_dias_invalido(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", [
        "dramamuse", "--limpar-antigos", "--out", str(tmp_path / "out"),
        "--dias", "0"])

    with pytest.raises(SystemExit) as erro:
        cli.main()

    assert erro.value.code == 1
    assert "FALHA limpar-antigos" in capsys.readouterr().out


def test_execucao_via_python_m(tmp_path):
    out = tmp_path / "out"
    pasta = _episodio(out, "avulso-2026-10-12-manha", journal="no_ar",
                      atualizado_em=ANTIGO.isoformat())
    raiz = Path(__file__).resolve().parents[1]
    ambiente = os.environ.copy()
    ambiente["PYTHONPATH"] = os.pathsep.join(
        [str(raiz / "src"), *([ambiente["PYTHONPATH"]] if ambiente.get("PYTHONPATH") else [])])

    resultado = subprocess.run(
        [sys.executable, "-m", "dramamuse.limpeza", str(out),
         "--dias", "30", "--dry-run"],
        capture_output=True, text=True, env=ambiente, timeout=90)

    assert resultado.returncode == 0, resultado.stderr
    assert "SIMULACAO" in resultado.stdout
    _assert_intacto(pasta)
