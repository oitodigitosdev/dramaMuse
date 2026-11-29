"""Testes do modelo do dinheiro + contraexemplo real da janela de queda do TTS."""
from __future__ import annotations

import inspect
import os
import tempfile
import textwrap
import time

import pytest

from dramamuse import pipeline
from dramamuse import recuperacao as rec
from tests.formal import modelo_dinheiro as modelo


def _mutante(modulo, nome: str, trocas: list[tuple[str, str]]):
    fonte = textwrap.dedent(inspect.getsource(getattr(modulo, nome)))
    for antigo, novo in trocas:
        assert fonte.count(antigo) == 1, (
            f"forma de {modulo.__name__}.{nome} mudou; sincronize a mutação: {antigo!r}")
        fonte = fonte.replace(antigo, novo)
    namespace = dict(modulo.__dict__)
    exec(compile(fonte, f"<{nome}-mutante>", "exec"), namespace)
    return namespace[nome]


def _normalizar_espacos(texto: str) -> str:
    return " ".join(texto.split())


def test_modelo_espelha_o_restauro_do_ledger_no_rodar_tema():
    fonte = _normalizar_espacos(inspect.getsource(pipeline.rodar_tema.__wrapped__))
    for citacao in modelo.RESTAURO_CITACOES:
        assert _normalizar_espacos(citacao) in fonte, (
            "rodar_tema mudou; sincronize tests/formal/modelo_dinheiro.py:\n" + citacao)


def test_bfs_do_dinheiro_sem_violar_d1_a_d4(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "_dormir", lambda _s: None)
    monkeypatch.setattr(rec, "ESPERA_S", {})
    monkeypatch.setattr(os, "fsync", lambda _fd: None)
    base_shm = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    inicio = time.monotonic()
    with tempfile.TemporaryDirectory(dir=base_shm or str(tmp_path)) as raiz:
        vistos, eventos, expansoes = modelo.explorar(raiz)
    duracao = time.monotonic() - inicio
    assert len(vistos) >= modelo.MIN_ESTADOS, len(vistos)
    assert eventos == {"pagar", "queda", "falha", "mudar_roteiro"}, sorted(eventos)
    print(f"\nBFS do dinheiro: {len(vistos)} estados, {expansoes} expansões, "
          f"profundidade<={modelo.MAX_EVENTOS}, {duracao:.2f}s")


def _capturar(raiz: str, eventos: list[str]) -> modelo.Violacao:
    m = modelo.Modelo(raiz)
    try:
        for evento in eventos:
            m.aplicar(evento)
    except modelo.Violacao as violacao:
        return violacao
    finally:
        m.fechar()
    raise AssertionError(f"mutação não foi pega; passos: {[p for p in m.passos]}")


def test_mutacao_registrar_imagem_sem_gravar_custo_perde_o_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "registrar_imagem", _mutante(rec, "registrar_imagem", [(
        "    if custo is not None:\n"
        "        estado[\"custo_runware\"] = copy.deepcopy(custo)\n", "")]))
    violacao = _capturar(str(tmp_path / "m"), ["pagar", "queda"])
    assert violacao.invariante == "D1"
    assert "imagem-01.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_registrar_imagem_sem_o_total_do_ledger(tmp_path, monkeypatch):
    # Guarda só o mapa por imagem: o gasto total (real/estimado) some na retomada
    # e o teto volta a ter orçamento que já foi gasto.
    monkeypatch.setattr(rec, "registrar_imagem", _mutante(rec, "registrar_imagem", [(
        "    if custo is not None:\n"
        "        estado[\"custo_runware\"] = copy.deepcopy(custo)\n",
        "    if custo is not None:\n"
        "        estado[\"custo_runware\"] = {\"imagens\": copy.deepcopy(custo[\"imagens\"])}\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["pagar", "queda"])
    assert violacao.invariante == "D2"
    assert "soma dos passos pagos" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_origem_imagem_sem_recibo_repaga_a_imagem(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "origem_imagem", _mutante(rec, "origem_imagem", [(
        "    return recibo[\"origem\"] if digest == recibo[\"sha256\"] else None",
        "    return None")]))
    violacao = _capturar(str(tmp_path / "m"), ["pagar", "pagar"])
    assert violacao.invariante == "D3"
    assert "imagem-01.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


def test_mutacao_atualizar_insumos_nao_apaga_midia_de_insumo_antigo(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "atualizar_insumos", _mutante(rec, "atualizar_insumos", [(
        "    for etapa in alteradas:\n"
        "        _apagar_padroes(pasta, ARTEFATOS[etapa])\n",
        "    for etapa in alteradas:\n"
        "        pass\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["pagar", "mudar_roteiro"])
    assert violacao.invariante == "D4"
    assert "imagem-01.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


# --- CONTRAEXEMPLO (dinheiro): queda entre a síntese paga e `marcar_ok` ------
@pytest.mark.xfail(
    strict=True,
    reason=(
        "contraexemplo: queda (SystemExit/SIGKILL) depois de o TTS pago gravar "
        "narracao.mp3/fala-01.wav e antes de recuperacao.marcar_ok('tts') deixa "
        "concluidas=[] e hash_artefatos_tts ausente; a rodada seguinte chama o "
        "produtor pago outra vez. Causa: recuperacao.executar (l. 243-262) só "
        "protege a etapa depois do marcar_ok; tts._sintetizar_gemini (l. 849-868) "
        "paga cena a cena e não grava recibo por cena como registrar_imagem faz."),
)
def test_queda_antes_do_marcar_ok_nao_repaga_o_tts(tmp_path):
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    rec.atualizar_insumos(pasta, ["fala-v1"], {"tts": ["voz-v1"]})
    chamadas: list[str] = []

    def pago_que_cai():
        chamadas.append("tts-1")
        for nome in ("narracao.mp3", "fala-01.wav"):
            with open(os.path.join(pasta, nome), "wb") as f:
                f.write(b"RIFF")
        raise SystemExit(137)

    def pago_2():
        chamadas.append("tts-2")
        for nome in ("narracao.mp3", "fala-01.wav"):
            with open(os.path.join(pasta, nome), "wb") as f:
                f.write(b"RIFF")
        return {"audio": "narracao.mp3", "durs": [2.0]}

    with pytest.raises(SystemExit):
        rec.executar(pasta, "tts", pago_que_cai)
    assert rec.artefatos_presentes(pasta, "tts")
    rec.executar(pasta, "tts", pago_2)
    assert chamadas == ["tts-1"], (
        f"TTS pago 2x na mesma pasta e insumos: {chamadas}")
