import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dramamuse import llm


def test_cena_numerica_rejeitada():
    with pytest.raises(ValueError, match="cena"):
        llm._normalizar({"cenas": [42]}, "tema")


def test_fala_numerica_rejeitada():
    with pytest.raises(ValueError, match="fala"):
        llm._normalizar({"cenas": [{"fala": 123, "prompt_imagem": "night"}]}, "tema")


def test_otimizacao_nao_remove_validacao():
    script = "from dramamuse.llm import _normalizar; _normalizar({'cenas': []}, 't')"
    r = subprocess.run([sys.executable, "-O", "-c", script], capture_output=True, text=True)
    assert r.returncode == 1
    assert "LLM fora do contrato" in r.stderr


def test_preflight_sem_minimax_antes_de_api(monkeypatch, tmp_path):
    from dramamuse import pipeline
    monkeypatch.setenv("COMMANDCODE_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    chamadas = []
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append("llm"))
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert chamadas == []


def test_conta_reservas_falhas_e_restart(tmp_path):
    from dramamuse.custo import execucao, reservar, contagens, OrcamentoEsgotado
    destino = tmp_path / "episode"
    with pytest.raises(RuntimeError, match="partial"):
        with execucao(destino, limite=8):
            for _ in range(7):
                reservar("tts_gemini")
            assert contagens() == {"tts_gemini": 7}
            raise RuntimeError("partial")
    with execucao(destino, limite=8):
        reservar("tts_gemini")
        with pytest.raises(OrcamentoEsgotado):
            reservar("tts_gemini")
        assert contagens() == {"tts_gemini": 8}


def test_render_timeout_mata_processo_e_limpa(monkeypatch, tmp_path):
    from dramamuse import render
    bindir = tmp_path / "bin"
    bindir.mkdir()
    ffmpeg = bindir / "ffmpeg"
    ffmpeg.write_text("#!/bin/sh\nexec sleep 30\n")
    ffmpeg.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("DRAMAMUSE_RENDER_TIMEOUT_S", "0.1")
    saida = tmp_path / "short.mp4"
    with pytest.raises(TimeoutError, match="render"):
        render.montar(["image.png"], "audio.mp3", "subs.ass", str(saida), [1])
    assert not list(tmp_path.glob("short.mp4*"))


def test_sete_requests_gemini_e_retry_contabilizados(monkeypatch, tmp_path, audio_wav):
    from dramamuse import tts, tts_gemini
    from dramamuse.custo import execucao, contagens
    import base64
    import requests
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    chamadas = []
    class Resposta:
        def raise_for_status(self):
            pass
        def json(self):
            return {"steps": [{"type": "model_output", "content": [
                {"type": "audio", "data": base64.b64encode(audio_wav).decode()}]}]}
    def post(*args, **kwargs):
        chamadas.append(1)
        if len(chamadas) == 2:
            raise requests.Timeout("timeout fixture")
        return Resposta()
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(tts, "duracao_audio", lambda *a: 1)
    monkeypatch.setattr(tts, "cortar_silencio_inicial", lambda *a: False)
    monkeypatch.setattr(tts, "_concatenar", lambda *a: "narracao.mp3")
    monkeypatch.setattr(tts.time, "sleep", lambda *a: None)
    with execucao(tmp_path / "episode", limite=8):
        resultado = tts.sintetizar_cenas(["scene"] * 7, str(tmp_path))
        assert resultado[-1]["provedor_tts"] == "gemini"
        assert len(chamadas) == 8
        assert contagens() == {"tts_gemini": 8}


def test_orcamento_nao_dispara_fallback(monkeypatch, tmp_path):
    from dramamuse import tts
    from dramamuse.custo import execucao, OrcamentoEsgotado, reservar
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    monkeypatch.setattr(tts, "_sintetizar_gemini", lambda *a: reservar("tts_gemini"))
    chamadas = []
    monkeypatch.setattr(tts, "_sintetizar_edge", lambda *a, **k: chamadas.append(1))
    with execucao(tmp_path / "episode", limite=1):
        reservar("llm")
        with pytest.raises(OrcamentoEsgotado):
            tts.sintetizar_cenas(["scene"], str(tmp_path), "voz")
    assert chamadas == []


def test_origem_tempos_declara_estimativas():
    from dramamuse import tts
    palavra = [{"word": "hello", "start_ms": 0, "end_ms": 100}]
    assert tts._montar_sentencas(palavra, [], "hello", 1)[0]["origem_tempos"] == "provider_word_boundary"
    assert tts._montar_sentencas([], [], "hello", 1)[0]["origem_tempos"] == "estimated_duration_distribution"
    frase = [{"text": "hello", "offset": 0, "duration": 1000000}]
    assert tts._montar_sentencas([], frase, "hello", 1)[0]["origem_tempos"] == "estimated_sentence_distribution"


def test_llm_transporte_oculta_url_e_header(monkeypatch):
    import requests
    import traceback
    segredo = "fixture-r5-secret"
    monkeypatch.setenv("COMMANDCODE_API_KEY", segredo)
    def post(*args, **kwargs):
        raise requests.ConnectionError("URL ?key=" + segredo + " header Authorization: Bearer " + segredo)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(requests.ConnectionError) as erro:
        llm._chamar_llm("https://fixture.invalid", "fixture", segredo, [])
    assert segredo not in str(erro.value)
    assert segredo not in "".join(traceback.format_exception(erro.type, erro.value, erro.tb))


@pytest.mark.parametrize("valor", ["0", "-1", "invalid", "nan"])
def test_config_orcamento_invalida_sem_api_ou_arquivo(monkeypatch, tmp_path, valor):
    from dramamuse import pipeline
    monkeypatch.setenv("DRAMAMUSE_MAX_REQUESTS", valor)
    chamadas = []
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append(1))
    with pytest.raises(ValueError, match="DRAMAMUSE_MAX_REQUESTS"):
        pipeline.rodar_tema("tema", str(tmp_path))
    assert chamadas == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("valor", ["0", "-1", "nan", "inf"])
def test_timeout_invalido_recusa_antes_de_api(monkeypatch, tmp_path, valor):
    from dramamuse import pipeline
    monkeypatch.setenv("DRAMAMUSE_RENDER_TIMEOUT_S", valor)
    chamadas = []
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append(1))
    with pytest.raises(ValueError, match="DRAMAMUSE_RENDER_TIMEOUT_S"):
        pipeline.rodar_tema("tema", str(tmp_path), dry_run=True)
    assert chamadas == []
    assert list(tmp_path.iterdir()) == []


def test_execucao_concorrente_recusa_mesmo_episodio(tmp_path):
    from dramamuse.custo import execucao, reservar, contagens
    import threading
    destino = tmp_path / "episode"
    erros = []
    def concorrente():
        try:
            with execucao(destino, limite=8):
                reservar("tts")
        except RuntimeError as erro:
            erros.append(str(erro))
    with execucao(destino, limite=8):
        reservar("llm")
        worker = threading.Thread(target=concorrente)
        worker.start()
        worker.join(timeout=3)
        assert not worker.is_alive()
        assert erros == ["Geracao do episodio ja esta em execucao"]
        assert contagens() == {"llm": 1}


def test_escopo_nao_pode_contar_outro_episodio(tmp_path):
    from dramamuse.custo import execucao
    with execucao(tmp_path / "one", limite=1):
        with pytest.raises(RuntimeError, match="Outro episodio"):
            with execucao(tmp_path / "two", limite=1):
                pass


def _cache_aprovado(pasta):
    from dramamuse import pipeline, temas
    dados = pipeline._normalizar_roteiro({
        "titulo": "Night", "cenas": [{"fala": " ".join(["noite"] * 22),
                                    "prompt_imagem": "a man at night"}] * 6,
    }, "tema")
    dados["jev"] = {"nota": 9.0, "corte": 8, "aprovado": True,
                    "vinculo": temas.vinculo_jev(dados, False)}
    pasta.mkdir()
    (pasta / "roteiro.json").write_text(json.dumps(dados))
    return dados


def test_cache_aprovado_dispensa_o_roteiro_e_o_jev_mas_nao_minimax(monkeypatch, tmp_path):
    from dramamuse import pipeline, temas
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture")
    for nome in ("COMMANDCODE_API_KEY", "COMMAND_CODE_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(llm, "_chave_do_arquivo", lambda: "")
    _cache_aprovado(tmp_path / "tema")
    chamadas = []
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append("roteiro"))
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: chamadas.append("jev"))
    def tts(*args, **kwargs):
        chamadas.append("tts")
        raise RuntimeError("fronteira TTS")
    monkeypatch.setattr(pipeline, "narrar", tts)
    with pytest.raises(RuntimeError, match="fronteira TTS"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert chamadas == ["tts"]
    chamadas.clear()
    monkeypatch.delenv("MINIMAX_API_KEY")
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert chamadas == []


def test_recibo_obsoleto_recusa_sem_reservas_e_cache_intacto(monkeypatch, tmp_path):
    from dramamuse import pipeline
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture")
    pasta = tmp_path / "tema"
    dados = _cache_aprovado(pasta)
    dados["cenas"][0] = {**dados["cenas"][0], "fala": "fala alterada"}
    caminho = pasta / "roteiro.json"
    caminho.write_text(json.dumps(dados))
    antes = caminho.read_bytes()
    chamadas = []
    monkeypatch.setattr(pipeline, "narrar", lambda *a, **k: chamadas.append("tts"))
    monkeypatch.setattr(llm, "gerar_roteiro", lambda *a, **k: chamadas.append("roteiro"))
    with pytest.raises(RuntimeError, match="recibo Jev"):
        pipeline.rodar_tema("tema", str(tmp_path), reaproveitar=True)
    assert chamadas == []
    assert caminho.read_bytes() == antes
    assert not (tmp_path / ".budgets").exists()


def _resposta_musica(blocos):
    class Resposta:
        def raise_for_status(self):
            pass
        def iter_content(self, tamanho):
            yield from blocos()
    return Resposta()


def test_download_interrompido_nao_deixa_audio_ou_sidecars(monkeypatch, tmp_path):
    from dramamuse import musica
    import requests
    def blocos():
        yield b"parcial"
        raise requests.ConnectionError("interrompido")
    monkeypatch.setattr(requests, "get", lambda *a, **k: _resposta_musica(blocos))
    with pytest.raises(requests.ConnectionError):
        musica._baixar_faixa({"title": "Track", "filename": "track.mp3"}, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("duracao", ["nan", "0", "-2"])
def test_download_audio_invalido_nao_promove(monkeypatch, tmp_path, duracao):
    from dramamuse import musica
    monkeypatch.setattr(musica.requests, "get",
                        lambda *a, **k: _resposta_musica(lambda: iter([b"fake"])))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k:
                        subprocess.CompletedProcess(a, 0, json.dumps({"format": {"duration": duracao, "format_name": "mp3"}, "streams": [{"codec_type": "audio"}]}), ""))
    with pytest.raises(ValueError, match="audio valido"):
        musica._baixar_faixa({"title": "Track", "filename": "track.mp3"}, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_falha_promocao_sidecar_desfaz_arquivos_novos(monkeypatch, tmp_path):
    from dramamuse import musica
    monkeypatch.setattr(musica.requests, "get",
                        lambda *a, **k: _resposta_musica(lambda: iter([b"fake"])))
    monkeypatch.setattr(musica, "validar_audio", lambda *a: 1)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    original = os.replace
    def replace(origem, destino):
        if str(destino).endswith(".humor.txt"):
            raise OSError("promocao interrompida")
        return original(origem, destino)
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError, match="promocao interrompida"):
        musica._baixar_faixa({"title": "Track", "filename": "track.mp3"}, str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_minimax_bytes_invalidos_preservam_imagem_anterior(monkeypatch, tmp_path):
    from dramamuse import minimax
    class Resposta:
        content = b"not an image"
        def raise_for_status(self):
            pass
        def json(self):
            return {"images": ["https://fixture.invalid/image"]}
    monkeypatch.setattr(minimax.requests, "get", lambda *a, **k: Resposta())
    monkeypatch.setattr(minimax.requests, "post", lambda *a, **k: Resposta())
    destino = tmp_path / "image.png"
    destino.write_bytes(b"previous approved bytes")
    with pytest.raises(Exception):
        minimax._gerar_minimax("prompt", str(destino), "https://fixture.invalid", "m", "fake")
    assert destino.read_bytes() == b"previous approved bytes"
    assert list(tmp_path.iterdir()) == [destino]


def test_candidatos_conta_tres_tentativas_e_redige_erro(monkeypatch, tmp_path):
    from dramamuse import temas
    import requests
    segredo = "fixture-candidate-secret"
    monkeypatch.setenv("META_API_KEY", segredo)
    monkeypatch.setenv("DRAMAMUSE_OPERATION_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DRAMAMUSE_MAX_REQUESTS", "3")
    chamadas = []
    def post(*args, **kwargs):
        chamadas.append(1)
        raise requests.ConnectionError("url ?key=" + segredo)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(RuntimeError) as erro:
        temas.gerar_candidatos(3, [])
    assert segredo not in str(erro.value)
    assert len(chamadas) == 3
    journal = next(tmp_path.glob(".budgets/*/run.json"))
    dados = json.loads(journal.read_text())
    assert dados["reservas"] == {"llm_temas": 3}
    assert dados["concluido"] is False
    from dramamuse.custo import OrcamentoEsgotado
    with pytest.raises(OrcamentoEsgotado):
        temas.gerar_candidatos(3, [])
    assert len(chamadas) == 3


def test_abastecer_exaustao_nao_grava_fila_e_inclui_jev_no_mesmo_run(monkeypatch, tmp_path):
    from dramamuse import temas
    from dramamuse.custo import OrcamentoEsgotado
    import requests
    monkeypatch.setenv("META_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.setenv("DRAMAMUSE_MAX_REQUESTS", "1")
    monkeypatch.delenv("DRAMAMUSE_EN_DRY", raising=False)
    chamadas = []
    class Resposta:
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"temas": [
                "O vigia encontrou uma porta no corredor vazio que desaparecia toda vez que ele piscava"]})}}]}
    def post(*args, **kwargs):
        chamadas.append(args[0])
        return Resposta()
    monkeypatch.setattr(requests, "post", post)
    fila = tmp_path / "temas.txt"
    with pytest.raises(OrcamentoEsgotado):
        temas.abastecer(1, str(fila), str(tmp_path / "historico.txt"))
    assert len(chamadas) == 1
    assert not fila.exists()
    journal = next(tmp_path.glob(".budgets/*/run.json"))
    assert json.loads(journal.read_text())["reservas"] == {"llm_temas": 1}


def test_candidatos_sem_chave_nao_cria_registro(monkeypatch, tmp_path):
    from dramamuse import temas
    monkeypatch.setenv("DRAMAMUSE_OPERATION_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("META_API_KEY", raising=False)
    monkeypatch.delenv("MUSE", raising=False)
    chamadas = []
    monkeypatch.setattr(temas.requests, "post", lambda *a, **k: chamadas.append(1))
    with pytest.raises(RuntimeError, match="META_API_KEY ausente"):
        temas.gerar_candidatos(3, [])
    assert chamadas == []
    assert list(tmp_path.iterdir()) == []


def test_timeout_mata_filho_do_ffmpeg(monkeypatch, tmp_path):
    from dramamuse import render
    bindir = tmp_path / "bin"
    bindir.mkdir()
    pidfile = tmp_path / "child.pid"
    ffmpeg = bindir / "ffmpeg"
    ffmpeg.write_text(f'#!/bin/sh\nsleep 30 &\necho $! > "{pidfile}"\nwait\n')
    ffmpeg.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("DRAMAMUSE_RENDER_TIMEOUT_S", "0.2")
    with pytest.raises(TimeoutError):
        render.montar(["image.png"], "audio.mp3", "subs.ass",
                      str(tmp_path / "short.mp4"), [1])
    filho = int(pidfile.read_text())
    status = Path(f"/proc/{filho}/status")
    import time
    def terminou():
        try:
            return "State:\tZ" in status.read_text()
        except (FileNotFoundError, ProcessLookupError, OSError):
            return True
    deadline = time.monotonic() + 1
    while not terminou() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert terminou()
    assert not list(tmp_path.glob("short.mp4*"))


@pytest.mark.parametrize("campo,valor", [
    ("metadados", False), ("metadados", 0), ("titulo", 123),
    ("metadados", {"descricao": 123}), ("metadados", {"hashtags": ["#horror", 42]}),
    ("gancho", 12), ("continuidade", []),
])
def test_schema_nao_coage_metadados_numericos(campo, valor):
    dados = {"cenas": [{"fala": "fala", "prompt_imagem": "night"}], campo: valor}
    with pytest.raises(ValueError, match="LLM fora do contrato"):
        llm._normalizar(dados, "tema")
