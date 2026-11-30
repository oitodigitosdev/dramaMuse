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
        "        _apagar_padroes(pasta, APAGAR_AO_INVALIDAR.get(etapa, ARTEFATOS[etapa]))\n",
        "    for etapa in alteradas:\n"
        "        pass\n")]))
    violacao = _capturar(str(tmp_path / "m"), ["pagar", "mudar_roteiro"])
    assert violacao.invariante == "D4"
    assert "imagem-01.png" in violacao.detalhe
    print("\n" + violacao.contraexemplo)


# --- CONTRAEXEMPLO (dinheiro): queda entre a síntese paga e `marcar_ok` ------
def test_queda_antes_do_marcar_ok_nao_repaga_o_tts(tmp_path):
    """Queda depois da cena 1 paga (recibo já gravado) não paga a cena 1 de novo.

    Antes do recibo por cena, `marcar_ok('tts')` era o único registro: uma queda
    no meio deixava `concluidas=[]` e a rodada seguinte pagava todas as cenas.
    O produtor pago aqui espelha `tts._sintetizar_gemini`: consulta
    `fala_reaproveitavel` antes de cada chamada e grava `registrar_fala` na hora."""
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    rec.atualizar_insumos(pasta, ["fala-v1"], {"tts": ["voz-v1"]})
    falas = ("cena um", "cena dois")
    pagas: list[str] = []

    def narrar(queda: bool) -> dict:
        for i, fala in enumerate(falas, 1):
            nome = f"fala-{i:02d}.wav"
            insumo = rec.impressao([fala, "voz-v1"])
            if rec.fala_reaproveitavel(pasta, nome, insumo) is not None:
                continue
            pagas.append(nome)  # chamada paga ao provedor de TTS
            with open(os.path.join(pasta, nome), "wb") as f:
                f.write(f"RIFF-{fala}".encode())
            rec.registrar_fala(pasta, nome, insumo)
            if queda and i == 1:
                raise SystemExit(137)
        return {"audio": "narracao.mp3", "durs": [2.0, 2.0]}

    with pytest.raises(SystemExit):
        rec.executar(pasta, "tts", lambda: narrar(queda=True))
    assert rec.artefatos_presentes(pasta, "tts")
    rec.executar(pasta, "tts", lambda: narrar(queda=False))
    assert pagas == ["fala-01.wav", "fala-02.wav"], (
        f"TTS pago 2x na mesma pasta e insumos: {pagas}")
