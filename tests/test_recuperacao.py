"""Recuperação por etapa pelo pipeline público, sem rede."""
import copy
import glob
import json
import os
import shutil
import subprocess
import wave

import pytest

from conftest import CRED_PADRAO
from dramamuse import capa, llm, minimax, pipeline, recuperacao, render, tts


def _trilha_com_credito(tmp_path):
    faixa = tmp_path / "trilha-ok.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha-ok.credito.txt").write_text(
        "Trilha — " + CRED_PADRAO, encoding="utf-8")
    return str(faixa)


def _queimar_falso(video_in, capa_jpg, video_out):
    """Sem ffmpeg nos testes: copia o video e devolve o caminho."""
    with open(video_out, "wb") as f:
        f.write(open(video_in, "rb").read())
    return video_out


def _roteiro():
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": " ".join(["noite"] * 22),
                   "prompt_imagem": "a 40-year-old man"}] * 6,
    })


def _tts_ok():
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        durs = [6.8] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(b"RIFF")
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}
    return sintetizar


def _png(prompt, destino, dry_run=False, **kwargs):
    from PIL import Image
    Image.new("RGB", (8, 8), (30, 30, 30)).save(destino, "PNG")
    return "minimax"


def _mp4(imagens, audio, ass, destino, durs=None, bgm=None, cena_virada=None, capa=None):
    with open(destino, "wb") as f:
        f.write(b"\x00\x00\x00\x18ftypmp42")
    return destino


@pytest.fixture
def geracao(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro())
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_ok())
    monkeypatch.setattr(minimax, "gerar_imagem", _png)
    monkeypatch.setattr(render, "montar", _mp4)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: _trilha_com_credito(tmp_path))
    def _srt(frases, dest):
        with open(dest, "w", encoding="utf-8") as f:
            f.write("1\n")
        return dest

    def _ass(frases, dest, gancho=None):
        with open(dest, "w", encoding="utf-8") as f:
            f.write("Dialogue:")
        return dest

    monkeypatch.setattr("dramamuse.subs.escrever_srt", _srt)
    monkeypatch.setattr("dramamuse.subs.escrever_ass", _ass)
    return tmp_path


def _esperas(monkeypatch):
    registro = []
    monkeypatch.setattr(recuperacao, "_dormir", registro.append, raising=False)
    return registro


def test_render_recebe_a_capa_e_grava_capa_json_do_mp4_final(geracao, monkeypatch):
    """A capa entra no render (sem segunda passada) e capa.json aponta o frame 0."""
    recebidas = []

    def montar(imagens, audio, ass, destino, durs=None, bgm=None,
               cena_virada=None, capa=None):
        assert capa and os.path.isfile(capa)
        recebidas.append(capa)
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    monkeypatch.setattr(render, "montar", montar)
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))

    pasta = res["pasta"]
    assert [os.path.basename(caminho) for caminho in recebidas] == ["capa.jpg"]
    assert os.path.isfile(os.path.join(pasta, "capa.jpg"))
    info = json.loads(
        open(os.path.join(pasta, "capa.json"), encoding="utf-8").read())
    assert info == {"offset_ms": 0, "short_sha256": capa._sha256(res["mp4"]),
                    "segundos": 0}


def test_falha_passageira_de_imagem_retenta_no_mesmo_job(geracao, monkeypatch, capsys):
    chamadas = {"img": 0, "tts": 0}

    def tts_conta(*a, **k):
        chamadas["tts"] += 1
        return _tts_ok()(*a, **k)

    def img(prompt, destino, dry_run=False, **kwargs):
        chamadas["img"] += 1
        if chamadas["img"] == 1:
            raise RuntimeError("minimax 502")
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", img)
    esperas = _esperas(monkeypatch)

    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))

    assert os.path.isfile(res["mp4"])
    assert chamadas["tts"] == 1
    assert chamadas["img"] == 7  # 6 da primeira tentativa + a que falhou de novo
    assert esperas == [recuperacao.ESPERA_S["imagens"]]
    assert ("imagens: tentativa 1/6 falhou (minimax 502); "
            "nova tentativa em 60s") in capsys.readouterr().out


def test_tts_que_sempre_falha_esgota_numa_unica_chamada(geracao, monkeypatch, capsys):
    chamadas = {"tts": 0}

    def tts_falha(*a, **k):
        chamadas["tts"] += 1
        raise RuntimeError("edge offline")

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_falha)
    esperas = _esperas(monkeypatch)

    with pytest.raises(recuperacao.Esgotada) as exc:
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))

    pasta = geracao / "o-quarto-7-estava-ocupado"
    estado = recuperacao.carregar(str(pasta))
    mensagem = str(exc.value)
    assert chamadas["tts"] == 2
    assert esperas == [recuperacao.ESPERA_S["tts"]]
    assert estado["tentativas"]["tts"] == 2
    assert estado["esgotada"] == "tts"
    assert "recuperacao esgotada na etapa tts" in mensagem
    assert "apos 2 tentativas" in mensagem
    assert "edge offline" in mensagem
    assert "precisa de uma pessoa" in mensagem
    assert str(pasta / "recuperacao.json") in mensagem
    assert ("tts: tentativa 1/2 falhou (edge offline); "
            "nova tentativa em 30s") in capsys.readouterr().out


def test_retentativa_no_mesmo_job_preserva_imagens_pagas_e_teto_runware(
        geracao, monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    chamadas, custos = [], []

    def img(prompt, destino, dry_run=False, **kwargs):
        nome = os.path.basename(destino)
        conta = kwargs["custo"]
        chamadas.append(nome)
        custos.append((conta["real_usd"], conta["teto_usd"]))
        if len(chamadas) == 4:
            raise RuntimeError("concurrentRequestLimitExceeded")
        conta["real_usd"] += 0.001
        conta["imagens"][nome] = {"real_usd": 0.001, "estimado_usd": 0.0}
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img)
    esperas = _esperas(monkeypatch)
    roteiro = {**json.loads(_roteiro()), "avulso": True, "id": "ep01"}

    res = pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=roteiro,
                              teto_usd=0.1)

    assert os.path.isfile(res["mp4"])
    assert chamadas == ["cena-01.png", "cena-02.png", "cena-03.png", "cena-04.png",
                        "cena-04.png", "cena-05.png", "cena-06.png"]
    assert [real for real, _ in custos] == pytest.approx(
        [0.0, 0.001, 0.002, 0.003, 0.003, 0.004, 0.005])
    assert {teto for _, teto in custos} == {0.1}
    assert esperas == [recuperacao.ESPERA_S["imagens"]]
    manifesto = json.loads(
        (geracao / "ep01" / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["custo_runware"]["real_usd"] == pytest.approx(0.006)
    assert manifesto["custo_runware"]["teto_usd"] == 0.1


def test_imagem_falha_uma_vez_e_so_repete_a_etapa(geracao, monkeypatch):
    chamadas = {"img": 0, "tts": 0}

    def tts_conta(*a, **k):
        chamadas["tts"] += 1
        return _tts_ok()(*a, **k)

    def img(prompt, destino, dry_run=False, **kwargs):
        chamadas["img"] += 1
        if chamadas["img"] == 1:
            raise RuntimeError("minimax 502")
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", img)
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert os.path.isfile(res["mp4"])
    estado = json.loads(open(os.path.join(res["pasta"], "recuperacao.json"), encoding="utf-8").read())
    assert estado["policy"] == recuperacao.POLICY
    assert "imagens" in estado["concluidas"]
    assert estado["esgotada"] is None
    assert chamadas["tts"] == 1
    assert chamadas["img"] == 7  # 6 imagens + a que falhou, retentada no mesmo job
    assert not os.path.isfile(os.path.join(res["pasta"], "publicacao.json"))


def test_esgotamento_deixa_estado_explicito_sem_publicar(geracao, monkeypatch):
    chamadas = {"img": 0}

    def img(*a, **k):
        chamadas["img"] += 1
        raise RuntimeError("minimax 502")

    monkeypatch.setattr(minimax, "gerar_imagem", img)
    with pytest.raises(recuperacao.Esgotada) as exc:
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = geracao / "o-quarto-7-estava-ocupado"
    estado = json.loads((pasta / "recuperacao.json").read_text(encoding="utf-8"))
    assert chamadas["img"] == recuperacao.TETO["imagens"] * 6
    assert estado["esgotada"] == "imagens"
    assert estado["tentativas"]["imagens"] == recuperacao.TETO["imagens"]
    assert "recuperacao esgotada na etapa imagens" in str(exc.value)
    assert "minimax 502" in str(exc.value)
    assert "precisa de uma pessoa" in str(exc.value)
    assert str(pasta / "recuperacao.json") in str(exc.value)
    assert not (pasta / "publicacao.json").exists()
    assert not (pasta / "short.mp4").exists()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_queda_abrupta_adota_o_staging_orfao_e_nao_repete_tts(geracao, monkeypatch):
    """SIGKILL nao roda o `except`: a midia paga no staging orfao tem de ser adotada.

    Duas quedas seguidas (os._exit logo depois de marcar_ok) deixam um staging
    novo a cada vez; a execucao seguinte adota o mais avancado, entao o TTS roda
    uma unica vez no total e nenhum orfao sobra quando o episodio termina."""
    tema = "o quarto 7 estava ocupado"
    contagem = geracao / "tts.log"

    def tts_conta(*a, **k):
        with open(contagem, "a", encoding="utf-8") as f:
            f.write("tts\n")
        return _tts_ok()(*a, **k)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    original = recuperacao.marcar_ok

    def queda(etapa):
        def marcar(pasta, nome, saida=None):
            estado = original(pasta, nome, saida)
            if nome == etapa:
                os._exit(137)
            return estado

        monkeypatch.setattr(recuperacao, "marcar_ok", marcar)
        pid = os.fork()
        if pid == 0:  # pragma: no cover - o filho nunca volta ao pytest
            try:
                pipeline.rodar_tema(tema, str(geracao))
            except BaseException:
                os._exit(139)
            os._exit(0)
        _, status = os.waitpid(pid, 0)
        monkeypatch.setattr(recuperacao, "marcar_ok", original)
        assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 137

    queda("tts")
    pasta = geracao / "o-quarto-7-estava-ocupado"
    assert not (pasta / "recuperacao.json").exists()
    assert len(list(geracao.glob(".o-quarto-7-estava-ocupado.staging-*"))) == 1

    queda("imagens")
    assert contagem.read_text(encoding="utf-8").splitlines() == ["tts"]
    # o primeiro orfao foi adotado e removido; so o da segunda queda permanece
    assert len(list(geracao.glob(".o-quarto-7-estava-ocupado.staging-*"))) == 1

    res = pipeline.rodar_tema(tema, str(geracao))
    assert os.path.isfile(res["mp4"])
    assert contagem.read_text(encoding="utf-8").splitlines() == ["tts"]
    assert list(geracao.glob(".o-quarto-7-estava-ocupado.staging-*")) == []


def test_adota_orfao_copia_o_relatorio_de_custo_e_exige_sidecar(tmp_path):
    orfao = tmp_path / ".ep.staging-velho"
    orfao.mkdir()
    recuperacao.salvar(str(orfao), recuperacao.novo())
    (orfao / "narracao.mp3").write_bytes(b"RIFF")
    recuperacao.marcar_ok(str(orfao), "tts",
                          {"audio": "narracao.mp3", "durs": [1.0]})
    relatorio = {"real_usd": 0.02, "estimado_usd": 0.0, "teto_usd": 0.05,
                 "imagens": {}}
    (tmp_path / ".ep.staging-velho.custo-runware.json").write_text(
        json.dumps(relatorio), encoding="utf-8")
    novo = tmp_path / ".ep.staging-novo"
    novo.mkdir()

    estado = recuperacao.adotar_orfao(str(tmp_path), "ep", str(novo))

    assert estado["concluidas"] == ["tts"]
    assert (novo / "narracao.mp3").read_bytes() == b"RIFF"
    copiado = novo.parent / (novo.name + ".custo-runware.json")
    assert json.loads(copiado.read_text(encoding="utf-8")) == relatorio
    assert not orfao.exists()
    assert not (tmp_path / ".ep.staging-velho.custo-runware.json").exists()

    sem_sidecar = tmp_path / ".ep.staging-sem-sidecar"
    sem_sidecar.mkdir()
    (sem_sidecar / "narracao.mp3").write_bytes(b"solta")
    assert recuperacao.adotar_orfao(str(tmp_path), "ep", str(novo)) is None
    assert sem_sidecar.is_dir()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_orfao_travado_por_geracao_viva_nao_e_adotado(tmp_path):
    """Staging travado por outro processo nao e orfao.

    O destino e solto antes da geracao (`artifacts.slot`), entao uma segunda
    execucao do mesmo slug poderia adotar e apagar o staging de uma geracao
    ainda viva, levando junto a midia paga. O flock do dono e o sinal de vida."""
    slug = "ep"
    orfao = tmp_path / f".{slug}.staging-vivo"
    orfao.mkdir()
    recuperacao.salvar(str(orfao), recuperacao.novo())
    (orfao / "narracao.mp3").write_bytes(b"RIFF")
    recuperacao.marcar_ok(str(orfao), "tts",
                          {"audio": "narracao.mp3", "durs": [1.0]})
    novo = tmp_path / f".{slug}.staging-novo"
    novo.mkdir()

    pronto_r, pronto_w = os.pipe()
    sair_r, sair_w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - o filho nunca volta ao pytest
        os.close(pronto_r)
        os.close(sair_w)
        try:
            recuperacao.travar_staging(str(orfao))
            os.write(pronto_w, b"1")
            os.read(sair_r, 1)
        finally:
            os._exit(0)
    os.close(pronto_w)
    os.close(sair_r)
    try:
        assert os.read(pronto_r, 1) == b"1"
        assert recuperacao.adotar_orfao(str(tmp_path), slug, str(novo)) is None
        assert orfao.is_dir()
        assert (orfao / "recuperacao.json").is_file()
    finally:
        try:
            os.write(sair_w, b"1")
        except OSError:
            pass
        os.close(sair_w)
        os.close(pronto_r)
        _, status = os.waitpid(pid, 0)
        assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0

    estado = recuperacao.adotar_orfao(str(tmp_path), slug, str(novo))
    assert estado["concluidas"] == ["tts"]
    assert (novo / "narracao.mp3").read_bytes() == b"RIFF"
    assert not orfao.exists()


def test_restart_nao_repete_tts(geracao, monkeypatch):
    tts_n = {"n": 0}

    def tts_conta(*a, **k):
        tts_n["n"] += 1
        return _tts_ok()(*a, **k)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    res1 = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = res1["pasta"]
    primeira = tts_n["n"]
    assert primeira >= 1
    estado = recuperacao.carregar(pasta)
    tts_saida = estado.get("saidas", {}).get("tts")
    for nome in ("short.mp4", "legendas.srt", "legendas.ass", "verificacao.json"):
        p = os.path.join(pasta, nome)
        if os.path.isfile(p):
            os.unlink(p)
    for png in os.listdir(pasta):
        if png.startswith("cena-") and png.endswith(".png"):
            os.unlink(os.path.join(pasta, png))
    estado["concluidas"] = ["tts"]
    estado["saidas"] = {"tts": tts_saida}
    estado["esgotada"] = None
    recuperacao.salvar(pasta, estado)
    res2 = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert tts_n["n"] == primeira
    assert os.path.isfile(res2["mp4"])
    final = recuperacao.carregar(res2["pasta"])
    assert "tts" in final["concluidas"]
    assert "render" in final["concluidas"]


def test_reescrita_de_duracao_retoma_take_aceito(geracao, monkeypatch):
    """Take rejeitado não fecha TTS; resume usa o take de 38–42s e não sintetiza de novo."""
    pps = 3.25
    tts_n = {"n": 0}
    pedidos = []

    def roteiro(n):
        return json.dumps({
            "titulo": "t",
            "metadados": {"titulo_post": "O porteiro abriu a caixa"},
            "cenas": [{"fala": " ".join(["noite"] * n),
                       "prompt_imagem": "a 40-year-old man"}] * 6,
        })

    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        tts_n["n"] += 1
        durs = [len(f.split()) / pps * 1.10 / (1 + ritmo / 100) for f in falas]
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(bytes([tts_n["n"]]))
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}

    def llm_falso(*a, **k):
        pedidos.append(a)
        return roteiro(18 if len(pedidos) == 1 else 22)

    monkeypatch.setattr(llm, "_chamar_llm", llm_falso)
    monkeypatch.setattr(tts, "sintetizar_cenas", sintetizar)
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt("crash apos tts")))
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    pasta = geracao / "o-quarto-7-estava-ocupado"
    estado = recuperacao.carregar(str(pasta))
    assert "tts" in estado["concluidas"]
    tts_antes = tts_n["n"]
    assert tts_antes >= 1
    monkeypatch.setattr(minimax, "gerar_imagem", _png)
    with pytest.raises(RuntimeError, match=r"voz medida .* fora de 38-42s"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert tts_n["n"] == tts_antes
    assert not os.path.isfile(pasta / "short.mp4")


def test_falha_nao_sobrescreve_canonico_sem_sidecar(geracao, monkeypatch):
    pasta = geracao / "o-quarto-7-estava-ocupado"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"antigo")
    (pasta / "roteiro.json").write_text('{"titulo": "ANTIGO"}', encoding="utf-8")
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("parei no TTS")))
    with pytest.raises(RuntimeError, match="parei no TTS"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao), dry_run=True)
    assert json.loads((pasta / "roteiro.json").read_text(encoding="utf-8")) == {"titulo": "ANTIGO"}
    assert (pasta / "short.mp4").read_bytes() == b"antigo"
    assert not (pasta / "recuperacao.json").exists()


def test_falha_de_imagem_invalida_render(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"mp4")
    (pasta / "verificacao.json").write_text("{}", encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    recuperacao.marcar_ok(str(pasta), "render", {"mp4": "short.mp4"})
    recuperacao.registrar_falha(str(pasta), "imagens", "boom")
    assert not (pasta / "short.mp4").exists()
    assert not (pasta / "verificacao.json").exists()
    estado = recuperacao.carregar(str(pasta))
    assert "render" not in estado["concluidas"]


@pytest.mark.parametrize("com_rotacao", [False, True])
def test_retomada_de_roteiro_en_preserva_o_recibo_jev(monkeypatch, tmp_path, com_rotacao):
    """Roteiro EN na forma que o app grava (imagens/estilo_voz por cena) e recibo
    Jev valido: retomar nao pode invalidar o recibo so por normalizar.

    Regressao real (2026-10-10): `_normalizar_roteiro` reconstruia cada cena como
    {"fala", "prompt_imagem"} — perdia `imagens` e `estilo_voz` — e o vinculo do
    recibo virava obsoleto; o episodio ja pago ficava preso sem retomar."""
    from dramamuse import temas
    from dramamuse.roteiros import registro

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.delenv(registro.ENV_FIXO, raising=False)
    monkeypatch.delenv(registro.ENV_ROTACAO, raising=False)
    cenas = [
        {"fala": " ".join(["night"] * 47),
         "prompt_imagem": f"scene {i}",
         # 0,5 cabe em tomadas de 1,8-6 s. 0,9 numa cena de 13 s deixa 1,3 s
         # e o planejador recusa, em vez de ignorar o corte.
         "imagens": [{"descricao": f"scene {i} a", "ancora": 0.0},
                     {"descricao": f"scene {i} b", "ancora": 0.5}],
         "estilo_voz": "nervous"}
        for i in range(6)
    ]
    roteiro = {
        "titulo": "t",
        "narracao": " ".join(c["fala"] for c in cenas),
        "metadados": {"titulo_post": "The night bus", "descricao": "t",
                      "hashtags": ["#terror"], "comentario_fixado": "?"},
        "cenas": cenas,
        "humor_bgm": "noturno_neutro",
    }
    contexto = ""
    roteiro["jev"] = {"nota": 9.0, "motivo": "ok", "tentativa": 1,
                      "corte": temas.CORTE_QUALIDADE_ROTEIRO, "aprovado": True,
                      "vinculo": temas.vinculo_jev(roteiro, False, continuidade=contexto)}
    assert temas.recibo_jev_valido(roteiro["jev"], roteiro, continuidade=contexto)

    pasta = tmp_path / "s01e12-season-outline"
    pasta.mkdir()
    template_esperado = {"template": "espelho", "versao": 1, "variantes": {}}
    escolha_esperada = {**template_esperado, "origem": "rotacao" if com_rotacao else "padrao"}
    if com_rotacao:
        (pasta / registro.ARQUIVO).write_text(json.dumps(escolha_esperada), encoding="utf-8")
    (pasta / "roteiro.json").write_text(json.dumps(roteiro, ensure_ascii=False),
                                        encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    ct = pipeline.perfil_ativo()
    falas = [c["fala"] for c in cenas]
    recuperacao.atualizar_insumos(str(pasta), falas, {
        "tts": [falas, [c["estilo_voz"] for c in cenas],
                pipeline.vozes_personagem(roteiro, ct), None, ct.nome, False,
                __import__('dataclasses').asdict(ct.regras),
                {"modelo": "gemini-3.8-flash-tts", "voz": "Kore",
                 "vozes_personagem": pipeline.tts.VOZES_PERSONAGEM, "ritmo": pipeline.tts.RITMO_PCT}],
        "imagens": [[c["imagens"] for c in cenas], ct.nome, False, ct.regras.versao],
        "legendas": [[], []],
    })
    (pasta / "narracao.mp3").write_bytes(b"RIFF")
    (pasta / "fala-01.mp3").write_bytes(b"RIFF")
    recuperacao.marcar_ok(str(pasta), "tts", {"audio": "narracao.mp3",
                                              "durs": [10.5] * 6, "ritmo": 10,
                                              "provedor_tts": "gemini",
                                              "marcas": [], "sentencas": []})
    nomes = []
    for i in range(12):
        nome = f"imagem-{i + 1:02d}.png"
        _png("", str(pasta / nome))
        recuperacao.registrar_imagem(str(pasta), nome, "minimax")
        nomes.append(nome)
    recuperacao.marcar_ok(str(pasta), "imagens", {"imagens": nomes,
                                                  "origens": ["minimax"] * 12})
    (pasta / "narracao.mp3").write_bytes(b"RIFF")
    (pasta / "fala-01.mp3").write_bytes(b"RIFF")
    (pasta / "legendas.srt").write_text("1\n", encoding="utf-8")
    (pasta / "legendas.ass").write_text("Dialogue:", encoding="utf-8")
    recuperacao.marcar_ok(str(pasta), "legendas", {"srt": "legendas.srt",
                                                   "ass": "legendas.ass"})

    upstream = {"llm": 0, "tts": 0, "imagem": 0, "jev": 0}

    def conta(nome):
        def falha(*a, **k):
            upstream[nome] += 1
            raise AssertionError(f"{nome} nao pode rodar na retomada")
        return falha

    monkeypatch.setattr("dramamuse.llm._chamar_llm", conta("llm"))
    monkeypatch.setattr("dramamuse.tts.sintetizar_cenas", conta("tts"))
    monkeypatch.setattr("dramamuse.minimax.gerar_imagem", conta("imagem"))
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", conta("jev"))
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: _trilha_com_credito(tmp_path))

    def montar_tomadas(p, tomadas, audio, ass, saida, bgm=None, cena_virada=None, capa=None):
        with open(saida, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return saida

    monkeypatch.setattr("dramamuse.render.montar_tomadas", montar_tomadas)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)

    res = pipeline.rodar_tema("s01e12 season outline", str(tmp_path))
    assert os.path.isfile(res["mp4"])
    assert upstream == {"llm": 0, "tts": 0, "imagem": 0, "jev": 0}, upstream
    escolha = json.loads((pasta / registro.ARQUIVO).read_text(encoding="utf-8"))
    gravado = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert escolha == escolha_esperada
    assert gravado["roteiro_template"] == template_esperado
    assert gravado["jev"] == roteiro["jev"]
    assert temas.recibo_jev_valido(gravado["jev"], gravado, continuidade=contexto)


def _roteiro_retomada(n_cenas: int, palavras: int) -> dict:
    """Cenas na forma que o app grava no EN: fala, imagens e estilo_voz."""
    base, resto = divmod(palavras, n_cenas)
    cenas = []
    for i in range(n_cenas):
        n = base + (1 if i < resto else 0)
        cenas.append({
            "fala": " ".join(["night"] * n),
            "prompt_imagem": f"scene {i}",
            "imagens": [{"descricao": f"scene {i} a", "ancora": 0.1},
                        {"descricao": f"scene {i} b", "ancora": 0.9}],
            "estilo_voz": "nervous",
        })
    return {
        "titulo": "The night bus",
        "narracao": " ".join(c["fala"] for c in cenas),
        "metadados": {"titulo_post": "The night bus", "descricao": "t",
                      "hashtags": ["#terror"], "comentario_fixado": "?"},
        "cenas": cenas,
    }


def _recibo(roteiro: dict) -> dict:
    from dramamuse import temas

    return {"nota": 9.0, "motivo": "ok", "tentativa": 1,
            "corte": temas.CORTE_QUALIDADE_ROTEIRO, "aprovado": True,
            "vinculo": temas.vinculo_jev(roteiro, False)}


def test_retomada_en_aceita_oito_cenas_e_280_palavras(monkeypatch):
    """Roteiro EN de 8 cenas e 280 palavras cabe no perfil diario e a
    normalizacao da retomada preserva imagens, estilo_voz e o recibo Jev."""
    from dramamuse import temas

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    roteiro = _roteiro_retomada(8, 280)
    roteiro["jev"] = _recibo(roteiro)
    assert temas.recibo_jev_valido(roteiro["jev"], roteiro)
    imagens = copy.deepcopy([c["imagens"] for c in roteiro["cenas"]])
    estilos = [c["estilo_voz"] for c in roteiro["cenas"]]

    normalizado = pipeline._normalizar_roteiro(roteiro, "s01e21")

    assert len(normalizado["cenas"]) == 8
    assert sum(len(c["fala"].split()) for c in normalizado["cenas"]) == 280
    assert [c["imagens"] for c in normalizado["cenas"]] == imagens
    assert [c["estilo_voz"] for c in normalizado["cenas"]] == estilos
    assert temas.recibo_jev_valido(normalizado["jev"], normalizado)


def test_retomada_en_recusa_roteiro_fora_do_contrato(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    fora = _roteiro_retomada(5, 100)
    with pytest.raises(ValueError) as exc:
        pipeline._normalizar_roteiro(fora, "s01e21")
    assert str(exc.value) == (
        "roteiro fora do contrato: cenas: 5 (esperado 6 a 8)")


def test_retomada_pt_continua_no_contrato_de_40s(monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    aceito = pipeline._normalizar_roteiro(_roteiro_retomada(6, 120), "tema")
    assert len(aceito["cenas"]) == 6
    assert aceito["cenas"][0]["estilo_voz"] == "nervous"
    assert aceito["cenas"][0]["imagens"][0]["descricao"] == "scene 0 a"
    with pytest.raises(ValueError) as exc:
        pipeline._normalizar_roteiro(_roteiro_retomada(8, 250), "tema")
    assert str(exc.value) == (
        "roteiro fora do contrato: cenas: 8 (esperado 5 a 7); "
        "palavras: 250 (esperado 90 a 140)")


def test_retomada_nao_repete_imagens_pagas_e_preserva_teto(geracao, monkeypatch):
    from pathlib import Path
    chamadas = []
    def img(prompt, destino, dry_run=False, **kwargs):
        nome = Path(destino).name
        chamadas.append(nome)
        if nome == 'cena-06.png' and chamadas.count(nome) == 1:
            raise RuntimeError('concurrentRequestLimitExceeded')
        conta = kwargs['custo']
        conta['real_usd'] += 0.001
        conta['imagens'][nome] = {'real_usd': 0.001, 'estimado_usd': 0.0}
        return _png(prompt, destino)
    monkeypatch.setattr(minimax, 'gerar_imagem', img)
    esperas = _esperas(monkeypatch)
    res = pipeline.rodar_tema('o quarto 7 estava ocupado', str(geracao))
    assert Path(res['mp4']).is_file()
    for i in range(1, 6):
        assert chamadas.count(f'cena-{i:02d}.png') == 1
    assert chamadas.count('cena-06.png') == 2
    assert esperas == [recuperacao.ESPERA_S['imagens']]
    manifesto = json.loads((Path(res['pasta']) / 'manifesto.json').read_text())
    assert manifesto['custo_runware']['real_usd'] == pytest.approx(0.006)
    assert manifesto['custo_runware']['teto_usd'] is None


def test_imagem_alterada_nao_e_reutilizada(tmp_path):
    imagem = tmp_path / 'imagem-01.png'
    imagem.write_bytes(b'imagem original')
    recuperacao.registrar_imagem(str(tmp_path), imagem.name, 'runware')
    assert recuperacao.origem_imagem(str(tmp_path), imagem.name) == 'runware'
    imagem.write_bytes(b'outra imagem')
    assert recuperacao.origem_imagem(str(tmp_path), imagem.name) is None
    imagem.unlink()
    assert recuperacao.origem_imagem(str(tmp_path), imagem.name) is None


def test_entrada_diaria_refaz_png_alterado_antes_do_render(geracao, monkeypatch):
    """Sem roteiro_avulso, o PNG trocado depois das imagens tambem precisa ser refeito.

    Antes a conferencia de recibo (validade + sha256) so rodava no caminho
    avulso importado; a entrada diaria inventada pulava `_imagens` e levava a
    imagem alterada ao render sem nenhuma chamada de imagem."""
    from PIL import Image

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr("dramamuse.llm.gerar_roteiro",
                        lambda *a, **k: copy.deepcopy(_roteiro_retomada(8, 280)))
    chamadas = {"tts": 0, "img": []}

    def tts_conta(*a, **k):
        chamadas["tts"] += 1
        return _tts_ok()(*a, **k)

    def img(prompt, destino, dry_run=False, **kwargs):
        chamadas["img"].append(os.path.basename(destino))
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", img)
    monkeypatch.setattr(render, "planejar_tomadas", lambda *a, **k: [])

    def render_interrompido(*a, **k):
        raise recuperacao.Permanente("render interrompido")

    monkeypatch.setattr(render, "montar_tomadas", render_interrompido)
    with pytest.raises(recuperacao.Permanente, match="render interrompido"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao), dry_run=True)

    pasta = geracao / "o-quarto-7-estava-ocupado"
    assert chamadas["tts"] == 1
    assert len(chamadas["img"]) == 16
    alterada = pasta / "imagem-01.png"
    Image.new("RGB", (8, 8), "red").save(alterada)
    assert recuperacao.origem_imagem(str(pasta), alterada.name) is None
    chamadas["img"].clear()

    def montar(*a, **k):
        destino = a[4]
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    monkeypatch.setattr(render, "montar_tomadas", montar)
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao), dry_run=True)

    assert os.path.isfile(res["mp4"])
    assert chamadas["tts"] == 1
    # a arquitetura atual resgata as imagens com recibo valido e refaz so a divergente
    assert chamadas["img"] == ["imagem-01.png"]
    assert recuperacao.origem_imagem(str(pasta), alterada.name) is not None


def test_avulso_retomado_usa_recibo_jev_sem_nova_chamada(geracao, monkeypatch):
    monkeypatch.setenv('RUNWARE_API_KEY', 'fixture-offline')
    chamadas = []
    monkeypatch.setattr('dramamuse.temas.julgar_roteiro',
                        lambda *a, **k: (chamadas.append('jev') or 9.0, 'ok'))
    def img(prompt, destino, **kwargs):
        if not chamadas.count('falhou'):
            chamadas.append('falhou')
            raise RuntimeError('reserva Runware')
        return _png(prompt, destino)
    monkeypatch.setattr(minimax, 'gerar_imagem', img)
    roteiro = {**json.loads(_roteiro()), 'avulso': True, 'id': 'ep01'}
    res = pipeline.rodar_tema('ep01', str(geracao),
                              roteiro_avulso=copy.deepcopy(roteiro))
    assert os.path.isfile(res['mp4'])
    assert chamadas.count('falhou') == 1
    assert chamadas.count('jev') == 1


def test_migra_teto_antigo_de_imagens_sem_zerar_historico(tmp_path):
    estado = recuperacao.novo()
    estado['policy'] = 'recuperacao-por-etapa-v1'
    estado['teto']['imagens'] = 2
    estado['tentativas']['imagens'] = 2
    estado['esgotada'] = 'imagens'
    estado['custo_runware'] = {'real_usd': 0.01, 'estimado_usd': 0.002, 'teto_usd': 0.025}
    recuperacao.salvar(str(tmp_path), estado)
    novo = recuperacao.carregar(str(tmp_path))
    assert novo['teto']['imagens'] == 6
    assert novo['tentativas']['imagens'] == 2
    assert novo['esgotada'] is None
    assert novo['custo_runware'] == estado['custo_runware']
    assert novo['teto']['tts'] == 2
    recuperacao.salvar(str(tmp_path), novo)
    assert recuperacao.carregar(str(tmp_path)) == novo


def test_teto_novo_esgota_na_sexta_falha_e_nao_reabre(tmp_path):
    for _ in range(5):
        recuperacao.registrar_falha(str(tmp_path), 'imagens', 'ocupada')
    with pytest.raises(recuperacao.Esgotada):
        recuperacao.registrar_falha(str(tmp_path), 'imagens', 'ocupada')
    estado = recuperacao.carregar(str(tmp_path))
    assert estado['tentativas']['imagens'] == 6
    assert estado['esgotada'] == 'imagens'
    with pytest.raises(recuperacao.Esgotada) as exc:
        recuperacao.executar(str(tmp_path), 'imagens', lambda: pytest.fail('não deve gerar'))
    mensagem = str(exc.value)
    assert 'recuperacao esgotada na etapa imagens' in mensagem
    assert '6 tentativas' in mensagem
    assert 'ocupada' in mensagem
    assert 'precisa de uma pessoa' in mensagem
    assert str(tmp_path / 'recuperacao.json') in mensagem


def test_jev_reprovado_nao_trava_a_proxima_tentativa(geracao, monkeypatch):
    """Falha antes das etapas não grava sidecar: a próxima rodada pede roteiro novo."""
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (5.0, "fraco"))
    with pytest.raises(RuntimeError, match="reprovado"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert not (geracao / "o-quarto-7-estava-ocupado" / "recuperacao.json").exists()

    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    res = pipeline.rodar_tema("o quarto 7 estava ocupado", str(geracao))
    assert os.path.isfile(os.path.join(res["pasta"], "short.mp4"))


def _semear_checkpoint(pasta, roteiro, *, concluidas, voz="voz-a", mtime=None,
                       imagens=()):
    os.makedirs(pasta, exist_ok=True)
    recuperacao.salvar(pasta, recuperacao.novo())
    recuperacao.atualizar_insumos(
        pasta, roteiro, {"tts": [roteiro, voz], "imagens": [roteiro]})
    if "tts" in concluidas:
        with open(os.path.join(pasta, "narracao.mp3"), "wb") as f:
            f.write(b"audio:" + roteiro.encode("utf-8"))
        recuperacao.marcar_ok(
            pasta, "tts", {"audio": "narracao.mp3", "durs": [6.8] * 6})
    for nome in imagens:
        _png("", os.path.join(pasta, nome))
        recuperacao.registrar_imagem(pasta, nome, "runware")
    if "imagens" in concluidas:
        for i in range(1, 7):
            nome = f"cena-{i:02d}.png"
            if not os.path.isfile(os.path.join(pasta, nome)):
                _png("", os.path.join(pasta, nome))
                recuperacao.registrar_imagem(pasta, nome, "runware")
        recuperacao.marcar_ok(
            pasta, "imagens",
            {"imagens": [f"cena-{i:02d}.png" for i in range(1, 7)],
             "origens": ["runware"] * 6})
    if mtime is not None:
        sidecar = recuperacao.caminho(pasta)
        os.utime(sidecar, (mtime, mtime))


def test_carregar_checkpoint_prefere_destino_quando_mais_avancado(tmp_path):
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-orfao"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts", "imagens"), mtime=100.0)
    _semear_checkpoint(str(orfao), "fala-1", concluidas=("tts",), mtime=200.0)
    (tmp_path / ".ep.staging-orfao.custo-runware.json").write_text(
        json.dumps({"real_usd": 0.01, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {}}),
        encoding="utf-8")

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(destino)
    estado = pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)

    assert estado["concluidas"] == ["tts", "imagens"]
    assert not orfao.exists()
    assert not (tmp_path / ".ep.staging-orfao.custo-runware.json").exists()
    assert not (staging.parent / (staging.name + ".custo-runware.json")).exists()


def test_carregar_checkpoint_desempata_etapas_iguais_pelo_mais_recente(tmp_path):
    # Empate em `concluidas`, órfão mais recente: vence o órfão (ex.: queda com imagem parcial).
    caso1 = tmp_path / "caso1"
    destino1 = caso1 / "ep"
    orfao = caso1 / ".ep.staging-orfao"
    staging_a = caso1 / ".ep.staging-a"
    staging_a.mkdir(parents=True)

    _semear_checkpoint(str(destino1), "fala-1", concluidas=("tts",), mtime=100.0)
    _semear_checkpoint(str(orfao), "fala-1", concluidas=("tts",), mtime=200.0,
                       imagens=("cena-01.png",))
    assert recuperacao.pasta_retomada(str(caso1), "ep") == str(orfao)
    estado_a = pipeline._carregar_checkpoint_staging(
        str(caso1), "ep", str(destino1), str(staging_a), pronto=False)
    assert recuperacao.origem_imagem(str(staging_a), "cena-01.png") == "runware"
    assert estado_a["concluidas"] == ["tts"]
    assert not orfao.exists()

    # Empate em `concluidas` e `imagens_parciais`, destino mais recente: vence o destino
    # e o órfão cuja mídia já está coberta pelo vencedor é limpo.
    caso2 = tmp_path / "caso2"
    destino2 = caso2 / "ep"
    orfao_velho = caso2 / ".ep.staging-velho"
    staging_b = caso2 / ".ep.staging-b"
    staging_b.mkdir(parents=True)
    _semear_checkpoint(str(destino2), "fala-1", concluidas=("tts",), mtime=300.0,
                       imagens=("cena-01.png",))
    est_dest2 = recuperacao.carregar(str(destino2))
    est_dest2["ultimo_erro"] = "origem-destino"
    recuperacao.salvar(str(destino2), est_dest2)
    os.utime(recuperacao.caminho(str(destino2)), (300.0, 300.0))
    _semear_checkpoint(str(orfao_velho), "fala-1", concluidas=("tts",), mtime=150.0,
                       imagens=("cena-01.png",))
    assert recuperacao.pasta_retomada(str(caso2), "ep") == str(destino2)
    estado_b = pipeline._carregar_checkpoint_staging(
        str(caso2), "ep", str(destino2), str(staging_b), pronto=False)
    assert estado_b["ultimo_erro"] == "origem-destino"
    assert recuperacao.origem_imagem(str(staging_b), "cena-01.png") == "runware"
    assert not orfao_velho.exists()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_destino_com_checkpoint_adota_orfao_preservando_custo_e_teto_sem_dobrar(
        geracao, monkeypatch):
    """Rodada 1 falha apos 2 imagens (destino com checkpoint e custo); rodada 2
    paga mais 3 imagens e morre com SIGKILL; rodada 3 adota o orfao, paga so
    a 6a imagem e fecha custo/teto sem perda nem dupla contagem."""
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    roteiro = {**json.loads(_roteiro()), "avulso": True, "id": "ep01"}
    chamadas = []

    def img_rodada1(prompt, destino, dry_run=False, **kwargs):
        nome = os.path.basename(destino)
        chamadas.append(("r1", nome))
        if nome == "cena-03.png":
            raise recuperacao.Permanente("falha na 3a imagem")
        conta = kwargs["custo"]
        conta["real_usd"] += 0.001
        conta["imagens"][nome] = {"real_usd": 0.001, "estimado_usd": 0.0}
        return _png(prompt, destino, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img_rodada1)
    with pytest.raises(recuperacao.Permanente):
        pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=copy.deepcopy(roteiro),
                            teto_usd=0.01)

    destino = geracao / "ep01"
    estado1 = recuperacao.carregar(str(destino))
    assert estado1["custo_runware"]["real_usd"] == pytest.approx(0.002)
    assert estado1["custo_runware"]["teto_usd"] == pytest.approx(0.01)

    def img_rodada2(prompt, destino_png, dry_run=False, **kwargs):
        nome = os.path.basename(destino_png)
        if nome == "cena-06.png":
            os._exit(137)
        conta = kwargs["custo"]
        conta["real_usd"] += 0.001
        conta["imagens"][nome] = {"real_usd": 0.001, "estimado_usd": 0.0}
        return _png(prompt, destino_png, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img_rodada2)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - filho morre com os._exit(137)
        try:
            pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=copy.deepcopy(roteiro),
                                teto_usd=0.05)
        except BaseException:
            os._exit(139)
        os._exit(0)
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 137

    orfaos = [p for p in geracao.glob(".ep01.staging-*") if p.is_dir()]
    assert len(orfaos) == 1
    assert recuperacao.carregar(str(orfaos[0]))["custo_runware"]["real_usd"] == pytest.approx(0.005)

    pagas_r3 = []

    def img_rodada3(prompt, destino_png, dry_run=False, **kwargs):
        nome = os.path.basename(destino_png)
        conta = kwargs["custo"]
        pagas_r3.append((nome, conta["real_usd"], conta["teto_usd"]))
        conta["real_usd"] += 0.001
        conta["imagens"][nome] = {"real_usd": 0.001, "estimado_usd": 0.0}
        return _png(prompt, destino_png, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img_rodada3)
    res = pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=copy.deepcopy(roteiro),
                              teto_usd=0.05)

    assert os.path.isfile(res["mp4"])
    assert len(pagas_r3) == 1
    assert pagas_r3[0][0] == "cena-06.png"
    assert pagas_r3[0][1] == pytest.approx(0.005)
    assert pagas_r3[0][2] == pytest.approx(0.01)
    manifesto = json.loads((destino / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["custo_runware"]["real_usd"] == pytest.approx(0.006)
    assert manifesto["custo_runware"]["teto_usd"] == pytest.approx(0.01)
    assert [p for p in geracao.glob(".ep01.staging-*") if p.is_dir()] == []


def test_adotar_orfao_com_destino_traz_relatorio_de_custo_sem_ambiguidade(
        geracao, monkeypatch):
    """Mesmo com relatorio antigo de outro staging em out_dir, o relatorio do
    orfao escolhido e copiado e lido sem erro nem dupla contagem."""
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    roteiro = {**json.loads(_roteiro()), "avulso": True, "id": "ep01"}

    destino = geracao / "ep01"
    _semear_checkpoint(str(destino), "fala-dest", concluidas=("tts",), mtime=100.0)
    (geracao / ".ep01.staging-antigo.custo-runware.json").write_text(
        json.dumps({"real_usd": 0.002, "estimado_usd": 0.0, "teto_usd": 0.01, "imagens": {}}),
        encoding="utf-8")

    orfao = geracao / ".ep01.staging-orfao"
    _semear_checkpoint(str(orfao), "fala-orfao", concluidas=("tts", "imagens"), mtime=200.0)
    relatorio = {
        "real_usd": 0.006, "estimado_usd": 0.0, "teto_usd": 0.02,
        "imagens": {f"cena-{i:02d}.png": {"real_usd": 0.001, "estimado_usd": 0.0}
                    for i in range(1, 7)},
    }
    (geracao / ".ep01.staging-orfao.custo-runware.json").write_text(
        json.dumps(relatorio), encoding="utf-8")

    # Sem roteiro.json no órfão e com `custo_runware` só no arquivo irmão:
    # ainda assim adota e restaura o relatório do órfão sem somar o antigo.
    staging = geracao / ".ep01.staging-novo"
    staging.mkdir()
    estado = pipeline._carregar_checkpoint_staging(
        str(geracao), "ep01", str(destino), str(staging), pronto=False)
    assert estado["concluidas"] == ["tts", "imagens"]
    assert not orfao.exists()
    assert not (geracao / ".ep01.staging-orfao.custo-runware.json").exists()
    copiado = geracao / (staging.name + ".custo-runware.json")
    assert json.loads(copiado.read_text(encoding="utf-8")) == relatorio

    shutil.rmtree(staging)
    copiado.unlink()
    _semear_checkpoint(str(orfao), "fala-orfao", concluidas=("tts", "imagens"), mtime=250.0)
    (geracao / ".ep01.staging-orfao.custo-runware.json").write_text(
        json.dumps(relatorio), encoding="utf-8")
    iniciais = []

    def img_espia(prompt, destino_png, dry_run=False, **kwargs):
        conta = kwargs["custo"]
        iniciais.append((conta["real_usd"], conta["teto_usd"]))
        return _png(prompt, destino_png, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img_espia)
    res = pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=copy.deepcopy(roteiro),
                              teto_usd=0.05)
    assert os.path.isfile(res["mp4"])
    # O roteiro_avulso tem fala diferente de "fala-orfao", então as 6 imagens foram
    # invalidadas/refeitas sobre o custo restaurado do órfão (0.006, não 0.002 nem 0.008)
    # e o teto ficou em min(0.02, 0.05) = 0.02.
    assert iniciais and iniciais[0] == pytest.approx((0.006, 0.02))
    manifesto = json.loads((destino / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["custo_runware"]["teto_usd"] == pytest.approx(0.02)
    assert manifesto["custo_runware"]["real_usd"] == pytest.approx(0.006)


def test_orfao_de_roteiro_diferente_invalida_e_nao_reusa_midia(tmp_path):
    """Órfão de outro roteiro não pode ser adotado reusando mídia errada."""
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-orfao"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(destino), "roteiro-atual", concluidas=("tts",), mtime=100.0)
    _semear_checkpoint(str(orfao), "roteiro-outro", concluidas=("tts", "imagens"), mtime=200.0)

    pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    # A adoção trouxe o hash do órfão; ao validar com `roteiro-atual`, `atualizar_insumos`
    # invalida tudo e impede reuso da mídia de `roteiro-outro`.
    recuperacao.atualizar_insumos(
        str(staging), "roteiro-atual",
        {"tts": ["roteiro-atual", "voz-a"], "imagens": ["roteiro-atual"]})

    assert not recuperacao.pode_pular(str(staging), "tts")
    assert not recuperacao.pode_pular(str(staging), "imagens")
    assert recuperacao.origem_imagem(str(staging), "cena-01.png") is None
    assert not (staging / "narracao.mp3").exists()
    assert not (staging / "cena-01.png").exists()


def test_orfao_mais_recente_de_roteiro_novo_vence_destino_antigo_com_mais_etapas(tmp_path):
    """Se a rodada anterior mudou o roteiro (invalidou) e caiu após TTS, o órfão
    mais recente do roteiro novo vence o destino antigo de outro roteiro."""
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-orfao"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(destino), "roteiro-v1", concluidas=("tts", "imagens"), mtime=100.0)
    _semear_checkpoint(str(orfao), "roteiro-v2", concluidas=("tts",), mtime=200.0)

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(orfao)
    pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    recuperacao.atualizar_insumos(
        str(staging), "roteiro-v2",
        {"tts": ["roteiro-v2", "voz-a"], "imagens": ["roteiro-v2"]})

    assert recuperacao.pode_pular(str(staging), "tts")
    assert (staging / "narracao.mp3").read_bytes() == b"audio:roteiro-v2"


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_destino_com_checkpoint_nao_adota_orfao_travado_por_geracao_viva(tmp_path):
    destino = tmp_path / "ep"
    vivo = tmp_path / ".ep.staging-vivo"
    staging = tmp_path / ".ep.staging-novo"
    staging.mkdir()

    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts",), mtime=100.0)
    _semear_checkpoint(str(vivo), "fala-1", concluidas=("tts", "imagens"), mtime=200.0)

    pronto_r, pronto_w = os.pipe()
    sair_r, sair_w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover
        os.close(pronto_r)
        os.close(sair_w)
        try:
            recuperacao.travar_staging(str(vivo))
            os.write(pronto_w, b"1")
            os.read(sair_r, 1)
        finally:
            os._exit(0)
    os.close(pronto_w)
    os.close(sair_r)
    try:
        assert os.read(pronto_r, 1) == b"1"
        assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(destino)
        estado = pipeline._carregar_checkpoint_staging(
            str(tmp_path), "ep", str(destino), str(staging), pronto=False)
        assert estado["concluidas"] == ["tts"]
        assert vivo.is_dir()
        assert (vivo / "recuperacao.json").is_file()
    finally:
        try:
            os.write(sair_w, b"1")
        except OSError:
            pass
        os.close(sair_w)
        os.close(pronto_r)
        _, status = os.waitpid(pid, 0)
        assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


def test_orfaos_nao_sao_apagados_se_copia_do_destino_falhar(tmp_path, monkeypatch):
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-orfao"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts", "imagens"), mtime=200.0)
    _semear_checkpoint(str(orfao), "fala-1", concluidas=("tts",), mtime=100.0)

    def retomar_falha(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(recuperacao, "retomar", retomar_falha)
    with pytest.raises(OSError, match="disco cheio"):
        pipeline._carregar_checkpoint_staging(
            str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    assert orfao.is_dir()
    assert (orfao / "recuperacao.json").is_file()


def test_seletor_com_dois_orfaos_de_insumos_diferentes_adota_orfao_novo_compativel(tmp_path):
    """Com orf_velho (roteiro-v1, 2 etapas, mtime 100), destino (roteiro-v2, 0 etapas, mtime 200)
    e orf_novo (roteiro-v2, 1 etapa, mtime 300), o seletor único escolhe orf_novo e preserva o TTS pago."""
    orf_velho = tmp_path / ".ep.staging-velho"
    destino = tmp_path / "ep"
    orf_novo = tmp_path / ".ep.staging-novo"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(orf_velho), "roteiro-v1", concluidas=("tts", "imagens"), mtime=100.0)
    _semear_checkpoint(str(destino), "roteiro-v2", concluidas=(), mtime=200.0)
    _semear_checkpoint(str(orf_novo), "roteiro-v2", concluidas=("tts",), mtime=300.0)

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(orf_novo)
    estado = pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    assert estado["concluidas"] == ["tts"]
    assert (staging / "narracao.mp3").read_bytes() == b"audio:roteiro-v2"
    assert recuperacao.pode_pular(str(staging), "tts")
    assert not orf_velho.exists()
    assert not orf_novo.exists()


def test_limpar_orfaos_preserva_orfao_compativel_com_midia_paga_que_vencedor_nao_tem(tmp_path):
    """Órfão compatível com mídia paga válida (sha confere) que o vencedor não tem
    nunca pode ser apagado pela limpeza de órfãos."""
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-orfao"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts",), mtime=300.0,
                       imagens=("cena-02.png",))
    _semear_checkpoint(str(orfao), "fala-1", concluidas=("tts",), mtime=150.0,
                       imagens=("cena-01.png",))
    (tmp_path / ".ep.staging-orfao.custo-runware.json").write_text(
        json.dumps({"real_usd": 0.001, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {}}),
        encoding="utf-8")

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(destino)
    pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    assert recuperacao.origem_imagem(str(staging), "cena-02.png") == "runware"
    assert orfao.is_dir()
    assert recuperacao.origem_imagem(str(orfao), "cena-01.png") == "runware"
    assert (tmp_path / ".ep.staging-orfao.custo-runware.json").is_file()


def test_empate_concluidas_prefere_mais_imagens_parciais_antes_do_mtime(tmp_path):
    """No empate em `concluidas` com insumos compatíveis, 5 imagens parciais (mtime 100)
    vencem 0 imagens parciais (mtime 110), tanto com destino quanto entre dois órfãos."""
    caso1 = tmp_path / "com_destino"
    destino = caso1 / "ep"
    orfao = caso1 / ".ep.staging-parcial"
    staging = caso1 / ".ep.staging-atual"
    staging.mkdir(parents=True)

    imgs5 = tuple(f"cena-0{i}.png" for i in range(1, 6))
    _semear_checkpoint(str(orfao), "fala-1", concluidas=("tts",), mtime=100.0, imagens=imgs5)
    relatorio = {"real_usd": 0.005, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {}}
    (caso1 / ".ep.staging-parcial.custo-runware.json").write_text(
        json.dumps(relatorio), encoding="utf-8")
    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts",), mtime=110.0)

    assert recuperacao.pasta_retomada(str(caso1), "ep") == str(orfao)
    pipeline._carregar_checkpoint_staging(
        str(caso1), "ep", str(destino), str(staging), pronto=False)
    for nome in imgs5:
        assert recuperacao.origem_imagem(str(staging), nome) == "runware"
    assert json.loads((caso1 / (staging.name + ".custo-runware.json")).read_text(encoding="utf-8")) == relatorio
    assert not orfao.exists()

    # Sem destino: `adotar_orfao` também prefere o órfão com 5 imagens parciais ao mais novo com 0.
    caso2 = tmp_path / "sem_destino"
    orf_5 = caso2 / ".ep.staging-5"
    orf_0 = caso2 / ".ep.staging-0"
    staging2 = caso2 / ".ep.staging-atual"
    staging2.mkdir(parents=True)
    _semear_checkpoint(str(orf_5), "fala-1", concluidas=("tts",), mtime=100.0, imagens=imgs5)
    _semear_checkpoint(str(orf_0), "fala-1", concluidas=("tts",), mtime=110.0)

    estado2 = recuperacao.adotar_orfao(str(caso2), "ep", str(staging2))
    assert estado2 is not None
    for nome in imgs5:
        assert recuperacao.origem_imagem(str(staging2), nome) == "runware"
    assert not orf_5.exists()
    assert not orf_0.exists()


def _semear_checkpoint_sem_hash(pasta, *, concluidas, audio=b"audio:legado", mtime=None):
    os.makedirs(pasta, exist_ok=True)
    recuperacao.salvar(pasta, recuperacao.novo())
    if "tts" in concluidas:
        with open(os.path.join(pasta, "narracao.mp3"), "wb") as f:
            f.write(audio)
        recuperacao.marcar_ok(
            pasta, "tts", {"audio": "narracao.mp3", "durs": [6.8] * 6})
    if "imagens" in concluidas:
        for i in range(1, 7):
            nome = f"cena-{i:02d}.png"
            _png("", os.path.join(pasta, nome))
            recuperacao.registrar_imagem(pasta, nome, "runware")
        recuperacao.marcar_ok(
            pasta, "imagens",
            {"imagens": [f"cena-{i:02d}.png" for i in range(1, 7)],
             "origens": ["runware"] * 6})
    if mtime is not None:
        sidecar = recuperacao.caminho(pasta)
        os.utime(sidecar, (mtime, mtime))


def test_seletor_nao_trata_destino_legado_sem_hash_como_coringa_sobre_orfao_novo(tmp_path):
    """Achado 1A: destino legado sem hash (2 etapas, mtime 100) não pode vencer
    órfão roteiro-v2 (1 etapa, mtime 300) nem reusar áudio velho como v2."""
    destino = tmp_path / "ep"
    orfao = tmp_path / ".ep.staging-v2"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint_sem_hash(
        str(destino), concluidas=("tts", "imagens"), audio=b"audio:legado", mtime=100.0)
    _semear_checkpoint(str(orfao), "roteiro-v2", concluidas=("tts",), mtime=300.0)

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(orfao)
    pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    recuperacao.atualizar_insumos(
        str(staging), "roteiro-v2",
        {"tts": ["roteiro-v2", "voz-a"], "imagens": ["roteiro-v2"]})

    assert recuperacao.pode_pular(str(staging), "tts")
    assert (staging / "narracao.mp3").read_bytes() == b"audio:roteiro-v2"
    assert not orfao.exists()

    # Assimetria em hash_insumos[etapa]: None não é coringa.
    assert not recuperacao._insumos_compativeis(
        {"hash_roteiro": "h1", "hash_insumos": {"tts": "a"}},
        {"hash_roteiro": "h1", "hash_insumos": {}},
    )
    assert recuperacao._insumos_compativeis(
        {"hash_roteiro": None, "hash_insumos": {}},
        {"hash_roteiro": None, "hash_insumos": {}},
    )


def test_seletor_destino_sem_hash_nao_vira_coringa_que_promove_orfao_v1_sobre_v2(tmp_path):
    """Achado 1B: orf_v1 (2 etapas, mtime 100), orf_v2 (1 etapa, mtime 200) e
    destino sem hash (0 etapas, mtime 300): destino não vira coringa, orf_v1
    não vence e o TTS pago de orf_v2 é preservado."""
    orf_v1 = tmp_path / ".ep.staging-v1"
    orf_v2 = tmp_path / ".ep.staging-v2"
    destino = tmp_path / "ep"
    staging = tmp_path / ".ep.staging-atual"
    staging.mkdir()

    _semear_checkpoint(str(orf_v1), "roteiro-v1", concluidas=("tts", "imagens"), mtime=100.0)
    _semear_checkpoint(str(orf_v2), "roteiro-v2", concluidas=("tts",), mtime=200.0)
    _semear_checkpoint_sem_hash(str(destino), concluidas=(), mtime=300.0)

    assert recuperacao.pasta_retomada(str(tmp_path), "ep") == str(destino)
    estado = pipeline._carregar_checkpoint_staging(
        str(tmp_path), "ep", str(destino), str(staging), pronto=False)
    assert estado["concluidas"] == []
    assert orf_v2.is_dir()
    assert recuperacao.pode_pular(str(orf_v2), "tts")


@pytest.mark.skipif(not hasattr(os, "fork"), reason="teste usa os.fork")
def test_promocao_em_rodar_tema_limpa_orfaos_preservados_e_relatorios_sem_tocar_vivo(
        geracao, monkeypatch):
    """Achado 2: após promoção bem-sucedida em rodar_tema, órfãos preservados
    (e seus .custo-runware.json) são limpos sem tocar em staging travado por processo vivo."""
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    roteiro = {**json.loads(_roteiro()), "avulso": True, "id": "ep01"}
    destino = geracao / "ep01"
    orf1 = geracao / ".ep01.staging-orf1"
    orf2 = geracao / ".ep01.staging-orf2"
    vivo = geracao / ".ep01.staging-vivo"

    # Destino tem custo_runware embutido; orf1 e orf2 têm mídia exclusiva compatível
    # e relatórios próprios, então são preservados por _limpar_orfaos na abertura.
    _semear_checkpoint(str(destino), "fala-1", concluidas=("tts",), mtime=300.0,
                       imagens=("cena-02.png",))
    est_dest = recuperacao.carregar(str(destino))
    est_dest["custo_runware"] = {
        "real_usd": 0.001, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {},
    }
    recuperacao.salvar(str(destino), est_dest)
    os.utime(recuperacao.caminho(str(destino)), (300.0, 300.0))

    for orf, img, mt in ((orf1, "cena-01.png", 150.0), (orf2, "cena-03.png", 160.0)):
        _semear_checkpoint(str(orf), "fala-1", concluidas=("tts",), mtime=mt, imagens=(img,))
        (geracao / (orf.name + ".custo-runware.json")).write_text(
            json.dumps({"real_usd": 0.001, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {}}),
            encoding="utf-8")

    _semear_checkpoint(str(vivo), "fala-1", concluidas=("tts",), mtime=170.0,
                       imagens=("cena-04.png",))
    vivo_rel = geracao / (vivo.name + ".custo-runware.json")
    vivo_rel.write_text(
        json.dumps({"real_usd": 0.001, "estimado_usd": 0.0, "teto_usd": 0.05, "imagens": {}}),
        encoding="utf-8")

    pronto_r, pronto_w = os.pipe()
    sair_r, sair_w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover
        os.close(pronto_r)
        os.close(sair_w)
        try:
            recuperacao.travar_staging(str(vivo))
            os.write(pronto_w, b"1")
            os.read(sair_r, 1)
        finally:
            os._exit(0)
    os.close(pronto_w)
    os.close(sair_r)
    try:
        assert os.read(pronto_r, 1) == b"1"
        res = pipeline.rodar_tema("ep01", str(geracao), roteiro_avulso=copy.deepcopy(roteiro),
                                  teto_usd=0.05)
        assert os.path.isfile(res["mp4"])
        assert not orf1.exists()
        assert not (geracao / (orf1.name + ".custo-runware.json")).exists()
        assert not orf2.exists()
        assert not (geracao / (orf2.name + ".custo-runware.json")).exists()
        assert vivo.is_dir()
        assert vivo_rel.is_file()
    finally:
        try:
            os.write(sair_w, b"1")
        except OSError:
            pass
        os.close(sair_w)
        os.close(pronto_r)
        _, status = os.waitpid(pid, 0)
        assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


# --- TTS pago cena a cena: recibo por fala na retomada ----------------------
FALAS_TTS = ["um dois", "tres quatro", "cinco seis", "sete oito"]


def _tts_en_pago(monkeypatch, chamadas, queda):
    """Pergunta ao provedor só o que falta; `queda["apos"]` derruba a rodada."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)

    def sintetizar(texto, destino, estilo=None, voz=None):
        if queda["apos"] is not None and len(chamadas) >= queda["apos"]:
            raise SystemExit(137)  # SIGKILL/OOM entre a cena paga e a proxima
        chamadas.append(texto)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=f=220:d=1.2", destino], check=True)

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)


def _falas_no_disco(pasta):
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(pasta, "fala-*.wav")))


def test_queda_no_meio_do_tts_retoma_so_as_cenas_pagas_que_faltam(tmp_path, monkeypatch):
    chamadas: list[str] = []
    queda = {"apos": 2}
    _tts_en_pago(monkeypatch, chamadas, queda)
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)

    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    assert chamadas == FALAS_TTS[:2]
    assert _falas_no_disco(pasta) == ["fala-01.wav", "fala-02.wav"]
    estado = recuperacao.carregar(pasta)
    assert sorted(estado["falas_parciais"]) == ["fala-01.wav", "fala-02.wav"]
    for recibo in estado["falas_parciais"].values():
        assert recibo["insumo"] and recibo["sha256"] and "pausas_cortadas_s" in recibo

    queda["apos"] = None
    _, _, _, durs, info = tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    assert chamadas == FALAS_TTS, f"repagou cena ja paga: {chamadas}"
    assert len(durs) == len(FALAS_TTS)
    assert info["provedor_tts"] == "gemini"
    assert _falas_no_disco(pasta) == [f"fala-{i:02d}.wav" for i in range(1, 5)]
    assert os.path.isfile(os.path.join(pasta, "narracao.mp3"))


def test_texto_novo_na_cena_2_refaz_so_a_cena_2(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    assert chamadas == FALAS_TTS

    chamadas.clear()
    mudadas = list(FALAS_TTS)
    mudadas[1] = "tres quatro cinco"
    tts.sintetizar_cenas(mudadas, pasta, dry_run=False)

    assert chamadas == [mudadas[1]], "insumo diferente nao pode reaproveitar midia"
    recebido = recuperacao.carregar(pasta)["falas_parciais"]["fala-02.wav"]
    atual = recuperacao.impressao({
        "politica": "tts-gemini-cena-v1", "texto": mudadas[1], "estilo": None,
        "voz": tts.tts_gemini.voz_ativa(), "modelo": tts.tts_gemini.modelo_ativo(),
        "base": tts.tts_gemini.base_ativa(), "primeira": False})
    assert recebido["insumo"] == atual


def test_wav_alterado_no_disco_e_refeito(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    chamadas.clear()
    with open(os.path.join(pasta, "fala-02.wav"), "wb") as f:
        f.write(b"wav corrompido")
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    assert chamadas == [FALAS_TTS[1]]
    assert recuperacao.fala_reaproveitavel(
        pasta, "fala-02.wav",
        recuperacao.carregar(pasta)["falas_parciais"]["fala-02.wav"]["insumo"]) is not None


def test_wav_reaproveitado_sem_amostras_refaz_so_a_cena(tmp_path, monkeypatch, capsys):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    recibo = recuperacao.carregar(pasta)["falas_parciais"]["fala-02.wav"]

    # Recibo legado válido (sha e insumo batem) apontando para um wav de 0
    # amostras: a retomada não pode aceitar nem cair no fallback por causa dele.
    vazio = tmp_path / "zero.wav"
    with wave.open(str(vazio), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"")
    os.replace(vazio, os.path.join(pasta, "fala-02.wav"))
    recuperacao.registrar_fala(
        pasta, "fala-02.wav", recibo["insumo"],
        pausas_cortadas_s=float(recibo.get("pausas_cortadas_s") or 0.0))
    assert recuperacao.fala_reaproveitavel(
        pasta, "fala-02.wav", recibo["insumo"]) is not None

    chamadas.clear()
    _, _, _, durs, info = tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    assert chamadas == [FALAS_TTS[1]], "só a cena sem áudio pode ser paga de novo"
    assert len(durs) == len(FALAS_TTS) and all(d > 0 for d in durs)
    assert info["provedor_tts"] == "gemini"
    atual = recuperacao.carregar(pasta)["falas_parciais"]["fala-02.wav"]
    assert recuperacao.fala_reaproveitavel(
        pasta, "fala-02.wav", atual["insumo"]) is not None
    assert "fala-02.wav reaproveitado sem audio valido" in capsys.readouterr().out


def test_timeout_na_validacao_do_wav_pago_nao_cai_no_edge_e_retenta(
        tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    recibos = dict(recuperacao.carregar(pasta)["falas_parciais"])
    chamadas.clear()
    edge: list[str] = []

    def edge_proibido(*args, **kwargs):
        edge.append("edge")
        raise AssertionError("fallback edge nao pode rodar")

    monkeypatch.setattr(tts, "_sintetizar_edge", edge_proibido)

    def ffprobe_sem_resposta(*args, **kwargs):
        raise subprocess.TimeoutExpired(["ffprobe", "fala-01.wav"], 30)

    # Timeout na validação do wav pago (ffprobe/ffmpeg travado): falha
    # operacional, não áudio inválido. Não pode acionar o fallback edge, que
    # trocaria a fala paga: a etapa retenta com a mídia intacta.
    monkeypatch.setattr(subprocess, "run", ffprobe_sem_resposta)

    def produzir():
        return tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    with pytest.raises(recuperacao.Esgotada):
        recuperacao.executar(pasta, "tts", produzir)

    estado = recuperacao.carregar(pasta)
    assert estado["tentativas"]["tts"] == recuperacao.TETO["tts"], "a etapa tem de retentar"
    assert edge == [], "timeout do validador não pode trocar a fala paga pelo edge"
    assert chamadas == [], "timeout do validador não pode repagar cena já paga"
    assert estado["falas_parciais"] == recibos
    for nome, recibo in recibos.items():
        assert recuperacao.fala_reaproveitavel(pasta, nome, recibo["insumo"]) is not None
    assert _falas_no_disco(pasta) == [f"fala-{i:02d}.wav" for i in range(1, 5)]


def test_duracao_do_reaproveitado_so_descarta_audio_invalido(tmp_path, monkeypatch):
    alvo = tmp_path / "fala-01.wav"
    alvo.write_bytes(b"wav qualquer")

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired(["ffprobe"], 30)

    monkeypatch.setattr(tts, "validar_audio", timeout)
    with pytest.raises(tts.ValidadorIndisponivel):
        tts._duracao_do_reaproveitado(str(alvo))

    def erro_de_execucao(*a, **k):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(tts, "validar_audio", erro_de_execucao)
    with pytest.raises(tts.ValidadorIndisponivel):
        tts._duracao_do_reaproveitado(str(alvo))

    def morto_por_sinal(*a, **k):
        raise subprocess.CalledProcessError(-9, ["ffprobe"])

    monkeypatch.setattr(tts, "validar_audio", morto_por_sinal)
    with pytest.raises(tts.ValidadorIndisponivel):
        tts._duracao_do_reaproveitado(str(alvo))

    def audio_invalido(*a, **k):
        raise tts.AudioInvalido("Arquivo sem audio valido no formato wav")

    monkeypatch.setattr(tts, "validar_audio", audio_invalido)
    assert tts._duracao_do_reaproveitado(str(alvo)) is None

    monkeypatch.setattr(tts, "validar_audio", lambda *a, **k: 1.25)
    assert tts._duracao_do_reaproveitado(str(alvo)) == 1.25


def test_tts_com_tudo_pronto_nao_chama_o_provedor(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    chamadas.clear()

    _, _, _, durs, _ = tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)

    assert chamadas == []
    assert len(durs) == len(FALAS_TTS)


def test_staging_orfao_adotado_reaproveita_as_falas_pagas(tmp_path, monkeypatch):
    chamadas: list[str] = []
    queda = {"apos": 2}
    _tts_en_pago(monkeypatch, chamadas, queda)
    out = tmp_path / "out"
    orfao = out / ".ep.staging-queda"
    novo = out / ".ep.staging-novo"
    os.makedirs(orfao)
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(orfao), dry_run=False)
    assert chamadas == FALAS_TTS[:2]

    queda["apos"] = None
    assert recuperacao.adotar_orfao(str(out), "ep", str(novo)) is not None
    assert not orfao.exists()

    tts.sintetizar_cenas(FALAS_TTS, str(novo), dry_run=False)

    assert chamadas == FALAS_TTS, f"adocao perdeu fala paga: {chamadas}"
    assert os.path.isfile(novo / "narracao.mp3")


def test_narrar_nao_apaga_o_wav_pago_na_retomada(tmp_path, monkeypatch):
    from dramamuse.contrato import EN_FOLCLORE

    chamadas: list[str] = []
    queda = {"apos": 2}
    _tts_en_pago(monkeypatch, chamadas, queda)
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)

    with pytest.raises(SystemExit):
        pipeline.narrar(FALAS_TTS, pasta, ct=EN_FOLCLORE)

    queda["apos"] = None
    narracao = pipeline.narrar(FALAS_TTS, pasta, ct=EN_FOLCLORE)

    assert chamadas == FALAS_TTS, f"narrar apagou/repagou fala paga: {chamadas}"
    assert narracao["provedor_tts"] == "gemini"
    assert len(narracao["durs"]) == len(FALAS_TTS)


def test_roteiro_novo_invalida_tts_sem_apagar_fala_paga(tmp_path):
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    with open(os.path.join(pasta, "fala-01.wav"), "wb") as f:
        f.write(b"RIFF-paga")
    with open(os.path.join(pasta, "narracao.mp3"), "wb") as f:
        f.write(b"RIFF-paga")
    insumo = recuperacao.impressao(["um dois", "voz-v1"])
    recuperacao.registrar_fala(pasta, "fala-01.wav", insumo)
    recuperacao.atualizar_insumos(pasta, ["fala-v1"], {"tts": ["voz-v1"]})

    recuperacao.atualizar_insumos(pasta, ["fala-v2"], {"tts": ["voz-v2"]})

    estado = recuperacao.carregar(pasta)
    assert "tts" not in estado["concluidas"]
    assert not os.path.isfile(os.path.join(pasta, "narracao.mp3"))
    assert os.path.isfile(os.path.join(pasta, "fala-01.wav"))
    # insumo novo: a fala antiga fica no disco, mas não é reaproveitada
    assert recuperacao.fala_reaproveitavel(pasta, "fala-01.wav", insumo) is not None
    novo = recuperacao.impressao(["um dois", "voz-v2"])
    assert recuperacao.fala_reaproveitavel(pasta, "fala-01.wav", novo) is None


def _wav_falso(destino: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=f=220:d=1.2", destino], check=True)


def _insumos_da_serie(roteiro) -> dict:
    return {"tts": [roteiro, "voz-a"], "imagens": [roteiro]}


def test_orfaos_com_falas_pagas_vencem_o_mais_recente_sem_wav(tmp_path, monkeypatch):
    """Dois checkpoints compatíveis: o que pagou duas cenas vence o mais recente
    que não pagou nenhuma, e a retomada não repaga as falas."""
    out = tmp_path / "out"
    antigo = out / ".ep.staging-antigo"
    novo = out / ".ep.staging-novo"
    os.makedirs(antigo)

    chamadas: list[str] = []
    queda = {"apos": 2}
    _tts_en_pago(monkeypatch, chamadas, queda)
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(antigo), dry_run=False)
    assert chamadas == FALAS_TTS[:2]

    os.makedirs(novo)
    for pasta in (antigo, novo):
        recuperacao.atualizar_insumos(str(pasta), "roteiro-fixo", _insumos_da_serie("roteiro-fixo"))
    os.utime(recuperacao.caminho(str(antigo)), (100.0, 100.0))
    os.utime(recuperacao.caminho(str(novo)), (200.0, 200.0))

    assert recuperacao.pasta_retomada(str(out), "ep") == str(antigo), (
        "o órfão com duas falas pagas tem que vencer o mais recente sem wav")

    staging = out / ".ep.staging-atual"
    staging.mkdir()
    queda["apos"] = None
    estado = pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(out / "ep"), str(staging), pronto=False)
    assert estado is not None
    assert not antigo.exists() and not novo.exists()

    chamadas.clear()
    tts.sintetizar_cenas(FALAS_TTS, str(staging), dry_run=False)
    assert chamadas == FALAS_TTS[2:], f"repagou fala já paga no órfão: {chamadas}"


def test_orfao_apagado_herda_a_fala_paga_da_cena_que_nao_mudou(tmp_path, monkeypatch):
    """Só a cena 2 mudou: a limpeza do órfão antigo não pode levar a fala paga da cena 1."""
    out = tmp_path / "out"
    orfao = out / ".ep.staging-queda"
    os.makedirs(orfao)
    # Forma real do crash: o sidecar do órfão já tem o hash do roteiro v1
    # (atualizar_insumos roda antes do TTS), que difere do roteiro v2 do destino.
    recuperacao.atualizar_insumos(str(orfao), FALAS_TTS, _insumos_da_serie(FALAS_TTS))

    chamadas: list[str] = []
    queda = {"apos": 1}
    _tts_en_pago(monkeypatch, chamadas, queda)
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(orfao), dry_run=False)
    assert chamadas == FALAS_TTS[:1]
    paga = (orfao / "fala-01.wav").read_bytes()

    destino = out / "ep"
    _semear_checkpoint(str(destino), "roteiro-v2", concluidas=(), mtime=300.0)
    os.utime(recuperacao.caminho(str(orfao)), (100.0, 100.0))
    assert recuperacao.pasta_retomada(str(out), "ep") == str(destino)

    staging = out / ".ep.staging-atual"
    staging.mkdir()
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(destino), str(staging), pronto=False) is not None
    assert not orfao.exists()
    candidatas = recuperacao.carregar(str(staging))["falas_candidatas"]
    assert candidatas, "a limpeza do órfão levou a fala paga da cena que não mudou"
    assert any(
        (staging / recuperacao.CANDIDATAS / f"{insumo}.wav").read_bytes() == paga
        for insumo in candidatas), "a fala paga da cena 1 não está nas candidatas"

    mudadas = list(FALAS_TTS)
    mudadas[1] = "tres quatro mudou"
    recuperacao.atualizar_insumos(str(staging), mudadas, _insumos_da_serie(mudadas))
    chamadas.clear()
    queda["apos"] = None
    tts.sintetizar_cenas(mudadas, str(staging), dry_run=False)

    assert chamadas == mudadas[1:], f"repagou a cena 1 herdada do órfão: {chamadas}"


def test_estilo_novo_em_uma_cena_refaz_so_ela(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    estilos = ["neutro"] * len(FALAS_TTS)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False, estilos=estilos)
    assert chamadas == FALAS_TTS

    chamadas.clear()
    estilos[2] = "urgente"
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False, estilos=estilos)

    assert chamadas == [FALAS_TTS[2]], (
        f"estilo_voz novo não pode reaproveitar a fala paga: {chamadas}")


def test_roteiro_encurtado_remove_recibo_e_wav_da_cena_que_saiu(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    recuperacao.marcar_ok(pasta, "tts", {"audio": "narracao.mp3", "durs": [1.2] * 4})
    assert "fala-04.wav" in recuperacao.carregar(pasta)["falas_parciais"]

    chamadas.clear()
    tts.sintetizar_cenas(FALAS_TTS[:3], pasta, dry_run=False)
    recuperacao.marcar_ok(pasta, "tts", {"audio": "narracao.mp3", "durs": [1.2] * 3})

    assert chamadas == [], f"as cenas 1..3 continuam pagas: {chamadas}"
    assert not os.path.exists(os.path.join(pasta, "fala-04.wav"))
    assert "fala-04.wav" not in recuperacao.carregar(pasta)["falas_parciais"], (
        "recibo de wav ausente ficou no sidecar")


def test_base_do_endpoint_refaz_as_cenas(tmp_path, monkeypatch):
    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)

    monkeypatch.setenv("GEMINI_TTS_BASE", "https://TTS.Exemplo.Test/")
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    assert chamadas == FALAS_TTS

    # Mesma base normalizada (host minúsculo, sem barra final): nada é pago de novo.
    chamadas.clear()
    monkeypatch.setenv("GEMINI_TTS_BASE", "https://tts.exemplo.test")
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    assert chamadas == []

    # Base nova: o wav veio de outro endpoint, então todas as cenas são refeitas.
    monkeypatch.setenv("GEMINI_TTS_BASE", "https://outro.exemplo.test")
    tts.sintetizar_cenas(FALAS_TTS, pasta, dry_run=False)
    assert chamadas == FALAS_TTS, f"base do endpoint fora do insumo: {chamadas}"


def test_edge_que_falha_preserva_o_wav_pago_do_gemini(tmp_path, monkeypatch):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    monkeypatch.setattr(tts.time, "sleep", lambda _s: None)
    pagas: list[str] = []
    gemini = {"falhar": True}

    def sintetizar(texto, destino, estilo=None, voz=None):
        pagas.append(texto)
        if gemini["falhar"] and len(pagas) > 1:
            raise RuntimeError("gemini 503")
        _wav_falso(destino)

    def edge_falho(texto, *a, **k):
        raise RuntimeError("edge fora do ar")

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    monkeypatch.setattr(tts, "_sintetizar_um", edge_falho)
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    falas = FALAS_TTS[:2]

    with pytest.raises(RuntimeError, match="edge"):
        tts.sintetizar_cenas(falas, pasta, dry_run=False)

    assert pagas == [falas[0], falas[1], falas[1]]  # cena 1 paga; cena 2 + retry
    assert os.path.isfile(os.path.join(pasta, "fala-01.wav")), (
        "o edge falho apagou o wav pago do Gemini")
    assert recuperacao.recibo_fala(pasta, "fala-01.wav") is not None
    assert not glob.glob(os.path.join(pasta, "fala-*.mp3"))

    gemini["falhar"] = False
    pagas.clear()
    tts.sintetizar_cenas(falas, pasta, dry_run=False)

    assert pagas == [falas[1]], f"repagou a cena 1 que o Gemini já tinha pago: {pagas}"


def test_orfao_com_a_versao_atual_da_cena_nao_e_descartado_na_limpeza(tmp_path, monkeypatch):
    """Dois órfãos com versões diferentes da mesma cena: a limpeza não pode
    descartar a versão que casa com o insumo atual só porque o vencedor tem
    outra versão com o mesmo nome de arquivo."""
    out = tmp_path / "out"
    atual = out / ".ep.staging-atual"
    vencedor = out / ".ep.staging-vencedor"
    os.makedirs(atual)
    os.makedirs(vencedor)

    chamadas: list[str] = []
    queda = {"apos": 1}
    _tts_en_pago(monkeypatch, chamadas, queda)
    # A versão atual da cena 1 (sem estilo) só existe em `atual`.
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(atual), dry_run=False)
    assert chamadas == FALAS_TTS[:1]

    chamadas.clear()
    queda["apos"] = 2
    # O vencedor paga duas cenas, mas a cena 1 com outro estilo (outro insumo).
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(vencedor), dry_run=False,
                             estilos=["urgente"] + [None] * 3)
    assert chamadas == FALAS_TTS[:2]

    for pasta in (atual, vencedor):
        recuperacao.atualizar_insumos(
            str(pasta), FALAS_TTS, _insumos_da_serie(FALAS_TTS))
    os.utime(recuperacao.caminho(str(atual)), (100.0, 100.0))
    os.utime(recuperacao.caminho(str(vencedor)), (200.0, 200.0))
    assert recuperacao.pasta_retomada(str(out), "ep") == str(vencedor)

    staging = out / ".ep.staging-novo"
    staging.mkdir()
    queda["apos"] = None
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(out / "ep"), str(staging), pronto=False) is not None
    assert not atual.exists() and not vencedor.exists()

    chamadas.clear()
    tts.sintetizar_cenas(FALAS_TTS, str(staging), dry_run=False)

    assert chamadas == FALAS_TTS[2:], (
        f"a limpeza descartou a versão correta da cena 1: {chamadas}")


def test_orfao_vencedor_nao_deixa_de_fora_a_cena_paga_do_destino(tmp_path, monkeypatch):
    """Órfão vence o seletor e é adotado: a cena paga que só existe no destino
    canônico entra como candidata e não é paga de novo."""
    out = tmp_path / "out"
    destino = out / "ep"
    orfao = out / ".ep.staging-orfao"
    os.makedirs(destino)
    os.makedirs(orfao)

    chamadas: list[str] = []
    queda = {"apos": 2}
    _tts_en_pago(monkeypatch, chamadas, queda)
    # O destino já pagou as cenas 1 e 2.
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(destino), dry_run=False)
    assert chamadas == FALAS_TTS[:2]

    chamadas.clear()
    queda["apos"] = 1
    # O órfão pagou só a cena 1, mas avançou em imagens e vence o seletor.
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(orfao), dry_run=False)
    assert chamadas == FALAS_TTS[:1]
    for i in (1, 2):
        _png("", str(orfao / f"cena-{i:02d}.png"))
        recuperacao.registrar_imagem(str(orfao), f"cena-{i:02d}.png", "runware")

    for pasta in (destino, orfao):
        recuperacao.atualizar_insumos(
            str(pasta), FALAS_TTS, _insumos_da_serie(FALAS_TTS))
    assert recuperacao.pasta_retomada(str(out), "ep") == str(orfao)

    staging = out / ".ep.staging-novo"
    staging.mkdir()
    queda["apos"] = None
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(destino), str(staging), pronto=False) is not None
    assert not orfao.exists() and destino.is_dir()

    chamadas.clear()
    tts.sintetizar_cenas(FALAS_TTS, str(staging), dry_run=False)

    assert chamadas == FALAS_TTS[2:], (
        f"a cena paga que só existia no destino foi refeita: {chamadas}")


def test_falha_ao_guardar_a_fala_do_destino_aborta_a_adocao_sem_perder_o_recibo(
        tmp_path, monkeypatch):
    """ENOSPC ao copiar a fala paga do destino para as candidatas do staging:
    `adotar_orfao` propaga antes de `preservar`/limpeza, o destino mantém o
    recibo de `fala-01.wav` e a rodada seguinte paga só a cena 2."""
    out = tmp_path / "out"
    destino = out / "ep"
    orfao = out / ".ep.staging-orfao"
    os.makedirs(destino)

    chamadas: list[str] = []
    queda = {"apos": 1}
    _tts_en_pago(monkeypatch, chamadas, queda)
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(destino), dry_run=False)
    assert chamadas == FALAS_TTS[:1]

    # O órfão avançou em imagens e vence o seletor sem ter pago fala nenhuma.
    _semear_checkpoint(str(orfao), "roteiro-a", concluidas=("imagens",), mtime=300.0)
    recuperacao.atualizar_insumos(
        str(destino), "roteiro-a", _insumos_da_serie("roteiro-a"))
    assert recuperacao.pasta_retomada(str(out), "ep") == str(orfao)

    antes = recuperacao.carregar(str(destino))
    assert "fala-01.wav" in antes["falas_parciais"]
    real_copy2 = shutil.copy2

    def copy_sem_espaco(src, dst, *a, **k):
        if recuperacao.CANDIDATAS in str(dst):
            raise OSError(28, "No space left on device")
        return real_copy2(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copy2", copy_sem_espaco)
    staging = out / ".ep.staging-atual"
    staging.mkdir()
    erro = None
    try:
        pipeline._carregar_checkpoint_staging(
            str(out), "ep", str(destino), str(staging), pronto=False)
    except OSError as exc:
        erro = exc
    else:
        # Sem o estrito a rodada seguia, caía depois e `preservar` sobrescrevia
        # o destino com o sidecar do staging, sem o recibo da fala paga.
        recuperacao.preservar(str(staging), str(destino), None)

    assert erro is not None, "a falha de cópia não abortou a adoção do órfão"
    assert recuperacao.carregar(str(destino)) == antes, (
        "a adoção que falhou mexeu no destino")
    assert (destino / "fala-01.wav").is_file()
    assert orfao.is_dir(), "a adoção que falhou apagou o órfão"

    # Disco livre de novo: a rodada seguinte reaproveita a fala paga.
    monkeypatch.setattr(shutil, "copy2", real_copy2)
    staging2 = out / ".ep.staging-retomada"
    staging2.mkdir()
    queda["apos"] = None
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(destino), str(staging2), pronto=False) is not None

    chamadas.clear()
    tts.sintetizar_cenas(FALAS_TTS, str(staging2), dry_run=False)

    assert chamadas == FALAS_TTS[1:], (
        f"a fala paga do destino foi cobrada de novo: {chamadas}")


def test_checkpoint_legado_sem_base_no_hash_da_etapa_continua_pulando_o_tts(
        tmp_path, monkeypatch):
    """O hash da etapa TTS volta a ser o de antes do recibo por cena quando a
    base é a padrão: checkpoint legado com narração íntegra não paga o TTS de
    novo. Base nova continua entrando no hash da etapa."""
    monkeypatch.delenv("GEMINI_TTS_BASE", raising=False)
    from dramamuse.contrato import EN_FOLCLORE as ct

    roteiro = {"cenas": [{"fala": "um dois", "prompt_imagem": "a"},
                         {"fala": "tres quatro", "prompt_imagem": "b"}]}
    falas, insumos = pipeline._insumos_roteiro(
        roteiro, None, ct=ct, voz=None, dry_run=False)
    assert "base" not in insumos["tts"][-1], (
        "a base padrão não pode entrar no hash da etapa e invalidar o TTS legado")
    legado = copy.deepcopy(insumos)
    # Forma do checkpoint gravado por origin/staging (sem base no config_voz).
    legado["tts"][-1] = {
        "modelo": os.getenv("GEMINI_TTS_MODELO", tts.tts_gemini.MODELO_PADRAO),
        "voz": os.getenv("GEMINI_TTS_VOZ", tts.tts_gemini.VOZ_PADRAO),
        "vozes_personagem": tts.VOZES_PERSONAGEM,
        "ritmo": tts.RITMO_PCT,
    }

    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    recuperacao.atualizar_insumos(pasta, falas, legado)
    for i in range(1, len(falas) + 1):
        _wav_falso(os.path.join(pasta, f"fala-{i:02d}.wav"))
    with open(os.path.join(pasta, "narracao.mp3"), "wb") as f:
        f.write(b"RIFF")
    recuperacao.marcar_ok(pasta, "tts", {"audio": "narracao.mp3",
                                         "durs": [1.2] * len(falas)})
    assert recuperacao.pode_pular(pasta, "tts")

    recuperacao.atualizar_insumos(pasta, falas, insumos)  # a rodada de hoje

    assert "tts" in recuperacao.carregar(pasta)["concluidas"]
    assert os.path.isfile(os.path.join(pasta, "narracao.mp3"))

    def produzir():
        raise AssertionError("o TTS legado íntegro foi sintetizado de novo")

    saida = recuperacao.executar(pasta, "tts", produzir)
    assert saida["durs"] == [1.2] * len(falas)

    monkeypatch.setenv("GEMINI_TTS_BASE", "https://outro.exemplo.test")
    _, outro = pipeline._insumos_roteiro(roteiro, None, ct=ct, voz=None, dry_run=False)
    assert outro["tts"][-1]["base"] == "https://outro.exemplo.test"


def test_instalar_edge_que_falha_no_meio_nao_perde_o_wav_pago(tmp_path, monkeypatch):
    """Falha na segunda transferência das falas pagas: a cena 1 já está na área
    de candidatas e a rodada seguinte a reaproveita sem chamar o Gemini."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    falas = FALAS_TTS[:2]
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    for i, fala in enumerate(falas, 1):
        _wav_falso(os.path.join(pasta, f"fala-{i:02d}.wav"))
        recuperacao.registrar_fala(
            pasta, f"fala-{i:02d}.wav", tts._insumo_fala(fala, None, None, i == 1))

    temporaria = os.path.join(pasta, ".edge-tts-teste")
    os.makedirs(temporaria)
    for i in range(1, 3):
        with open(os.path.join(temporaria, f"fala-{i:02d}.mp3"), "wb") as f:
            f.write(b"MP3")

    real_replace = os.replace
    movidas = {"n": 0}

    def replace_que_falha(src, dst, *a, **k):
        if recuperacao.CANDIDATAS in str(dst):
            movidas["n"] += 1
            if movidas["n"] == 2:
                raise OSError("disco cheio")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(tts.os, "replace", replace_que_falha)
    with pytest.raises(OSError):
        tts._instalar_edge(temporaria, pasta)
    assert movidas["n"] == 2
    monkeypatch.setattr(tts.os, "replace", real_replace)

    pagas: list[str] = []

    def sintetizar(texto, destino, estilo=None, voz=None):
        pagas.append(texto)
        _wav_falso(destino)

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    tts.sintetizar_cenas(falas, pasta, dry_run=False)

    assert pagas == [], f"repagou cena que já estava paga: {pagas}"
    assert os.path.isfile(os.path.join(pasta, "fala-01.wav"))


def _candidata_falsa(pasta, insumo, sha256="a" * 64):
    os.makedirs(os.path.join(pasta, recuperacao.CANDIDATAS), exist_ok=True)
    with open(os.path.join(pasta, recuperacao.CANDIDATAS, f"{insumo}.wav"), "wb") as f:
        f.write(b"wav")
    estado = recuperacao.carregar(pasta)
    estado.setdefault("falas_candidatas", {})[insumo] = {
        "sha256": sha256, "pausas_cortadas_s": 0.0}
    recuperacao.salvar(pasta, estado)


def test_queda_no_salvar_do_edge_nao_perde_a_fala_paga(tmp_path, monkeypatch):
    """SystemExit(137) entre a cópia da candidata e o índice: o `fala-01.wav`
    com recibo continua no disco e a rodada seguinte não paga a cena 1."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")
    monkeypatch.setattr(tts.tts_gemini, "disponivel", lambda: True)
    falas = FALAS_TTS[:2]
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    _wav_falso(os.path.join(pasta, "fala-01.wav"))
    recuperacao.registrar_fala(
        pasta, "fala-01.wav", tts._insumo_fala(falas[0], None, None, True))

    temporaria = os.path.join(pasta, ".edge-tts-teste")
    os.makedirs(temporaria)
    for i in range(1, 3):
        with open(os.path.join(temporaria, f"fala-{i:02d}.mp3"), "wb") as f:
            f.write(b"MP3")

    real_salvar = recuperacao.salvar

    def salvar_que_cai(*_a, **_k):
        raise SystemExit(137)  # queda entre a copia da candidata e o indice

    monkeypatch.setattr(recuperacao, "salvar", salvar_que_cai)
    with pytest.raises(SystemExit):
        tts._instalar_edge(temporaria, pasta)
    assert os.path.isfile(os.path.join(pasta, "fala-01.wav")), (
        "o wav pago sumiu antes de o índice da candidata ser gravado")
    assert recuperacao.recibo_fala(pasta, "fala-01.wav") is not None
    monkeypatch.setattr(recuperacao, "salvar", real_salvar)

    chamadas: list[str] = []

    def sintetizar(texto, destino, estilo=None, voz=None):
        chamadas.append(texto)
        _wav_falso(destino)

    monkeypatch.setattr(tts.tts_gemini, "sintetizar", sintetizar)
    tts.sintetizar_cenas(falas, pasta, dry_run=False)

    assert chamadas == falas[1:], f"repagou a cena 1 depois da queda no edge: {chamadas}"


def test_limpeza_resgata_candidata_do_orfao_sem_wav(tmp_path, monkeypatch):
    """O órfão 1 passou pelo edge e caiu antes do `marcar_ok`: a cena 1 só existe
    em `falas_candidatas`. O órfão 2 vence a retomada e a cena 1 não é repaga."""
    out = tmp_path / "out"
    orfao_edge = out / ".ep.staging-edge"
    vencedor = out / ".ep.staging-vencedor"
    staging = out / ".ep.staging-atual"
    destino = out / "ep"
    os.makedirs(orfao_edge)

    _semear_checkpoint(str(orfao_edge), "roteiro-a", concluidas=(), mtime=100.0)
    _wav_falso(os.path.join(str(orfao_edge), "fala-01.wav"))
    recuperacao.registrar_fala(
        str(orfao_edge), "fala-01.wav",
        tts._insumo_fala(FALAS_TTS[0], None, None, True))
    temporaria = os.path.join(str(orfao_edge), ".edge-tts-teste")
    os.makedirs(temporaria)
    with open(os.path.join(temporaria, "fala-01.mp3"), "wb") as f:
        f.write(b"MP3")
    tts._instalar_edge(temporaria, str(orfao_edge))
    shutil.rmtree(temporaria)
    assert not os.path.isfile(os.path.join(str(orfao_edge), "fala-01.wav"))
    assert os.path.isfile(os.path.join(
        str(orfao_edge), recuperacao.CANDIDATAS,
        f"{tts._insumo_fala(FALAS_TTS[0], None, None, True)}.wav"))
    os.utime(recuperacao.caminho(str(orfao_edge)), (100.0, 100.0))

    _semear_checkpoint(str(vencedor), "roteiro-a", concluidas=(), mtime=200.0,
                       imagens=("cena-01.png",))
    assert recuperacao.pasta_retomada(str(out), "ep") == str(vencedor)
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(destino), str(staging), pronto=False) is not None
    assert not orfao_edge.exists()
    resgatadas = recuperacao.carregar(str(staging)).get("falas_candidatas") or {}
    assert resgatadas, "a candidata do órfão do edge não foi resgatada"

    chamadas: list[str] = []
    _tts_en_pago(monkeypatch, chamadas, {"apos": None})
    tts.sintetizar_cenas(FALAS_TTS, str(staging), dry_run=False)

    assert chamadas == FALAS_TTS[1:], (
        f"a cena que só existia em falas_candidatas foi paga de novo: {chamadas}")


def test_falha_de_copia_preserva_o_orfao_com_a_fala_paga(tmp_path, monkeypatch):
    """ENOSPC na cópia para as candidatas: o órfão fica no disco e a cena paga
    continua aproveitável em vez de ser apagada com a limpeza."""
    out = tmp_path / "out"
    orfao = out / ".ep.staging-queda"
    destino = out / "ep"
    staging = out / ".ep.staging-atual"
    staging.mkdir(parents=True)

    _semear_checkpoint(str(destino), "roteiro-a", concluidas=("tts", "imagens"),
                       mtime=300.0)
    os.makedirs(orfao)
    _semear_checkpoint(str(orfao), "roteiro-a", concluidas=(), mtime=100.0)
    chamadas: list[str] = []
    queda = {"apos": 1}
    _tts_en_pago(monkeypatch, chamadas, queda)
    with pytest.raises(SystemExit):
        tts.sintetizar_cenas(FALAS_TTS, str(orfao), dry_run=False)
    os.utime(recuperacao.caminho(str(orfao)), (100.0, 100.0))

    real_copy2 = shutil.copy2

    def copy_sem_espaco(src, dst, *a, **k):
        if recuperacao.CANDIDATAS in str(dst):
            raise OSError(28, "No space left on device")
        return real_copy2(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copy2", copy_sem_espaco)
    assert recuperacao.pasta_retomada(str(out), "ep") == str(destino)
    assert pipeline._carregar_checkpoint_staging(
        str(out), "ep", str(destino), str(staging), pronto=False) is not None

    assert orfao.is_dir(), "a limpeza apagou o órfão que guardava a fala paga"
    insumo = tts._insumo_fala(FALAS_TTS[0], None, None, True)
    assert recuperacao.fala_reaproveitavel(str(orfao), "fala-01.wav", insumo) is not None


def test_copia_de_candidata_interrompida_nao_deixa_temporario(tmp_path, monkeypatch):
    """`KeyboardInterrupt`/`SystemExit` no meio da cópia também apaga o
    `.tmp-*.wav`, não só `OSError`."""
    origem = tmp_path / "fala.wav"
    origem.write_bytes(b"RIFF")
    alvo = tmp_path / "cand" / "insumo.wav"
    alvo.parent.mkdir()

    def copia_interrompida(src, dst, *a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(shutil, "copy2", copia_interrompida)
    with pytest.raises(KeyboardInterrupt):
        recuperacao._copiar_candidata(str(origem), str(alvo))

    assert list(alvo.parent.iterdir()) == []


def test_marcar_ok_poda_falas_candidatas(tmp_path):
    pasta = str(tmp_path / "ep")
    os.makedirs(pasta)
    recuperacao.salvar(pasta, recuperacao.novo())
    _candidata_falsa(pasta, "cena-1")
    with open(os.path.join(pasta, "narracao.mp3"), "wb") as f:
        f.write(b"RIFF")

    recuperacao.marcar_ok(pasta, "tts", {"audio": "narracao.mp3", "durs": [1.2]})

    assert not os.path.isdir(os.path.join(pasta, recuperacao.CANDIDATAS))
    assert "falas_candidatas" not in recuperacao.carregar(pasta)


def test_executar_que_pula_tts_poda_falas_candidatas(tmp_path):
    pasta = str(tmp_path / "ep")
    _semear_checkpoint(pasta, "roteiro-a", concluidas=("tts",))
    _candidata_falsa(pasta, "cena-1")
    assert recuperacao.pode_pular(pasta, "tts")

    def produzir():
        raise AssertionError("o TTS já concluído foi sintetizado de novo")

    saida = recuperacao.executar(pasta, "tts", produzir)

    assert saida["durs"] == [6.8] * 6
    assert not os.path.isdir(os.path.join(pasta, recuperacao.CANDIDATAS))
    assert "falas_candidatas" not in recuperacao.carregar(pasta)


def test_falha_na_adocao_do_orfao_em_rodar_tema_limpa_staging_e_fecha_trava(
        tmp_path, monkeypatch):
    """ENOSPC em `guardar_candidatas` durante `rodar_tema`: o erro propaga,
    o staging novo (e seu relatório de custo, se criado) é apagado, o fd da
    trava é fechado, e destino/órfão permanecem intactos. Na rodada seguinte
    com o disco livre, a retomada adota o órfão original com custo preservado
    e paga só as cenas que faltam."""
    import errno
    from dramamuse.contrato import EN_FOLCLORE as ct

    out = tmp_path / "out"
    destino = out / "ep01"
    orfao = out / ".ep01.staging-orfao"
    os.makedirs(destino)

    monkeypatch.setenv("GEMINI_API_KEY", "fixture-offline")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    monkeypatch.setenv("MINIMAX_API_KEY", "fixture-offline")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture-offline")

    chamadas_tts: list[str] = []
    queda: dict[str, int | None] = {"apos": 1}
    _tts_en_pago(monkeypatch, chamadas_tts, queda)

    roteiro = {**_roteiro_retomada(6, 180), "avulso": True, "id": "ep01",
               "humor_bgm": "noturno_neutro"}
    for i, cena in enumerate(roteiro["cenas"]):
        cena["fala"] = f"scene {i + 1} " + cena["fala"]
    roteiro["narracao"] = " ".join(c["fala"] for c in roteiro["cenas"])
    roteiro["jev"] = _recibo(roteiro)

    falas = [c["fala"] for c in roteiro["cenas"]]
    estilos = [c["estilo_voz"] for c in roteiro["cenas"]]
    _, insumos = pipeline._insumos_roteiro(
        roteiro, estilos, ct=ct, voz=None, dry_run=False)

    # Destino tem a 1a fala paga (caiu antes da 2a).
    with pytest.raises(SystemExit):
        pipeline.narrar(falas, str(destino), dry_run=False, ct=ct, estilos=estilos)
    assert chamadas_tts == falas[:1]
    recuperacao.atualizar_insumos(str(destino), falas, insumos)
    antes_destino = recuperacao.carregar(str(destino))

    # Órfão avançou nas imagens com o custo só no arquivo irmão `.custo-runware.json`.
    os.makedirs(orfao)
    pipeline.gravar_roteiro(str(orfao), roteiro)
    recuperacao.atualizar_insumos(str(orfao), falas, insumos)
    nomes_img = []
    for i in range(12):
        nome = f"imagem-{i + 1:02d}.png"
        _png("", str(orfao / nome))
        recuperacao.registrar_imagem(str(orfao), nome, "minimax")
        nomes_img.append(nome)
    recuperacao.marcar_ok(str(orfao), "imagens", {
        "imagens": nomes_img, "origens": ["minimax"] * 12,
    })
    relatorio = {
        "real_usd": 0.012,
        "estimado_usd": 0.0,
        "teto_usd": 0.5,
        "imagens": {n: {"real_usd": 0.001, "estimado_usd": 0.0} for n in nomes_img},
    }
    relatorio_orfao = out / (orfao.name + ".custo-runware.json")
    relatorio_orfao.write_text(json.dumps(relatorio), encoding="utf-8")

    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: _trilha_com_credito(tmp_path))
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)

    def _montar_tomadas(p, tomadas, audio, ass, saida, bgm=None, cena_virada=None, capa=None):
        with open(saida, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return saida

    monkeypatch.setattr(render, "planejar_tomadas",
                        lambda durs, imgs, *a, **k: [
                            {"imagem": imgs[0], "duracao_s": sum(durs),
                             "movimento": "zoom_in", "cena": 0}])
    monkeypatch.setattr(render, "montar_tomadas", _montar_tomadas)
    monkeypatch.setattr("dramamuse.subs.escrever_srt",
                        lambda frases, dest: (open(dest, "w", encoding="utf-8").write("1\n"), dest)[1])
    monkeypatch.setattr("dramamuse.subs.escrever_ass",
                        lambda frases, dest, gancho=None: (open(dest, "w", encoding="utf-8").write("Dialogue:"), dest)[1])

    imagens_pagas: list[str] = []

    def img_espia(prompt, destino_png, dry_run=False, **kwargs):
        imagens_pagas.append(os.path.basename(destino_png))
        return _png(prompt, destino_png, dry_run=dry_run)

    monkeypatch.setattr(minimax, "gerar_imagem", img_espia)

    fds: list[int] = []
    real_travar = recuperacao.travar_staging

    def travar_espia(pasta: str) -> int:
        fd = real_travar(pasta)
        fds.append(fd)
        return fd

    monkeypatch.setattr(recuperacao, "travar_staging", travar_espia)

    # Rodada 1: ENOSPC ao copiar as falas candidatas do destino para o staging.
    real_copy2 = shutil.copy2

    def copy_sem_espaco(src, dst, *a, **k):
        if recuperacao.CANDIDATAS in str(dst):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy2(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copy2", copy_sem_espaco)
    with pytest.raises(OSError) as exc_info:
        pipeline.rodar_tema("ep01", str(out), roteiro_avulso=copy.deepcopy(roteiro),
                            teto_usd=1.0)
    assert exc_info.value.errno == errno.ENOSPC

    # Nenhum staging novo sobrou e a trava foi fechada.
    assert [p for p in out.glob(".ep01.staging-*") if p.is_dir()] == [orfao]
    assert list(out.glob(".ep01.staging-*.custo-runware.json")) == [relatorio_orfao]
    assert len(fds) == 1
    with pytest.raises(OSError) as fd_exc:
        os.fstat(fds[0])
    assert fd_exc.value.errno == errno.EBADF
    assert recuperacao.carregar(str(destino)) == antes_destino
    assert (destino / "fala-01.wav").is_file()
    assert orfao.is_dir() and relatorio_orfao.is_file()

    # Rodada 2: disco livre — adota o órfão original, preserva custo e paga só o que falta.
    monkeypatch.setattr(shutil, "copy2", real_copy2)
    queda["apos"] = None
    chamadas_tts.clear()

    res = pipeline.rodar_tema("ep01", str(out), roteiro_avulso=copy.deepcopy(roteiro),
                              teto_usd=1.0)

    assert os.path.isfile(res["mp4"])
    assert chamadas_tts == falas[1:], f"repagou cena já paga: {chamadas_tts}"
    assert imagens_pagas == [], f"repagou imagens do órfão: {imagens_pagas}"
    manifesto = json.loads((destino / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["custo_runware"]["real_usd"] == pytest.approx(0.012)
    assert manifesto["custo_runware"]["teto_usd"] == pytest.approx(0.5)
    assert [p for p in out.glob(".ep01.staging-*") if p.is_dir()] == []


@pytest.mark.parametrize("etapa", recuperacao.ETAPAS)
def test_orcamento_esgotado_propaga_sem_retentar_nem_esgotar_etapa(tmp_path, monkeypatch, etapa):
    from dramamuse.custo import OrcamentoEsgotado

    dormidas: list[float] = []
    chamadas = 0
    monkeypatch.setattr(recuperacao, "_dormir", dormidas.append)

    def produzir():
        nonlocal chamadas
        chamadas += 1
        raise OrcamentoEsgotado("Orcamento esgotado: 10 requests reservados")

    pasta = str(tmp_path / f"ep-{etapa}")
    os.makedirs(pasta)
    with pytest.raises(OrcamentoEsgotado):
        recuperacao.executar(pasta, etapa, produzir)

    assert chamadas == 1
    assert dormidas == []
    estado = recuperacao.carregar(pasta)
    assert estado["esgotada"] is None
    assert estado["tentativas"][etapa] == 0


def test_insumos_roteiro_usa_modelo_e_voz_ativos_sem_mudar_hash_padrao(monkeypatch):
    from dramamuse.contrato import EN_FOLCLORE as ct

    roteiro = {"cenas": [{"fala": "um dois", "prompt_imagem": "a"}]}
    for var in ("GEMINI_TTS_MODELO", "GEMINI_TTS_VOZ", "GEMINI_TTS_BASE"):
        monkeypatch.delenv(var, raising=False)
    _, padrao = pipeline._insumos_roteiro(roteiro, None, ct=ct, voz=None, dry_run=False)
    hash_padrao = recuperacao.impressao(padrao["tts"])

    monkeypatch.setenv("GEMINI_TTS_MODELO", "")
    monkeypatch.setenv("GEMINI_TTS_VOZ", f"  {tts.tts_gemini.VOZ_PADRAO}  ")
    _, normalizado = pipeline._insumos_roteiro(roteiro, None, ct=ct, voz=None, dry_run=False)
    assert normalizado["tts"][-1]["modelo"] == tts.tts_gemini.MODELO_PADRAO
    assert normalizado["tts"][-1]["voz"] == tts.tts_gemini.VOZ_PADRAO
    assert recuperacao.impressao(normalizado["tts"]) == hash_padrao


# --- plano visual e recortes do Remotion sobrevivem à recuperação ----------

ARTEFATOS_REMOTION = (
    "plano_visual.json",
    "recorte-sujeito_0.png",
    "recorte-sujeito_1.png",
    "fundo-rua.png",
)


def _plano_visual_e_recortes(pasta) -> dict[str, bytes]:
    """Grava plano visual, recortes e fundos do Remotion e devolve os bytes."""
    conteudo = {
        "plano_visual.json": json.dumps(
            {"recortes": [{"id": "sujeito_0"}], "fundos": [{"id": "rua"}]}
        ).encode("utf-8"),
        "recorte-sujeito_0.png": b"png-recorte-0",
        "recorte-sujeito_1.png": b"png-recorte-1",
        "fundo-rua.png": b"png-fundo-rua",
    }
    for nome, dados in conteudo.items():
        (pasta / nome).write_bytes(dados)
    return conteudo


def test_retomar_preserva_plano_visual_recortes_e_fundos_remotion(tmp_path):
    origem = tmp_path / "origem"
    origem.mkdir()
    recuperacao.salvar(str(origem), recuperacao.novo())
    esperado = _plano_visual_e_recortes(origem)

    staging = tmp_path / ".ep.staging-render"
    assert recuperacao.retomar(str(origem), str(staging)) is not None
    for nome in ARTEFATOS_REMOTION:
        assert (staging / nome).read_bytes() == esperado[nome]

    # `preservar` usa o mesmo `retomar` para levar o incompleto ao canônico.
    staging2 = tmp_path / ".ep.staging-preservar"
    staging2.mkdir()
    recuperacao.salvar(str(staging2), recuperacao.novo())
    esperado2 = _plano_visual_e_recortes(staging2)
    destino = tmp_path / "ep"
    recuperacao.preservar(str(staging2), str(destino), None)
    for nome in ARTEFATOS_REMOTION:
        assert (destino / nome).read_bytes() == esperado2[nome]
    assert recuperacao.carregar(str(destino))["concluidas"] == []


def test_adotar_orfao_preserva_plano_visual_recortes_e_fundos_remotion(tmp_path):
    orfao = tmp_path / ".ep.staging-crash"
    orfao.mkdir()
    recuperacao.salvar(str(orfao), recuperacao.novo())
    esperado = _plano_visual_e_recortes(orfao)
    novo = tmp_path / ".ep.staging-novo"
    novo.mkdir()

    assert recuperacao.adotar_orfao(str(tmp_path), "ep", str(novo)) is not None

    for nome in ARTEFATOS_REMOTION:
        assert (novo / nome).read_bytes() == esperado[nome]
    # o órfão adotado foi limpo, sem levar os recortes do plano visual
    assert not orfao.exists()


def test_atualizar_insumos_limpa_plano_visual_recortes_e_fundos_quando_roteiro_muda(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    recuperacao.salvar(str(pasta), recuperacao.novo())
    insumos = {"tts": {"voz": "v1"}, "imagens": {"estilo": "e1"}, "legendas": {"fmt": "ass"}}
    recuperacao.atualizar_insumos(str(pasta), {"cenas": [{"fala": "v1"}]}, insumos)
    _plano_visual_e_recortes(pasta)

    # Falha na etapa render preserva os assets pagos do Remotion para retomada.
    recuperacao.registrar_falha(str(pasta), "render", "timeout remotion")
    for nome in ARTEFATOS_REMOTION:
        assert (pasta / nome).exists()

    # Mudança no roteiro invalida dependentes (render) e limpa assets obsoletos.
    recuperacao.atualizar_insumos(str(pasta), {"cenas": [{"fala": "v2"}]}, insumos)
    for nome in ARTEFATOS_REMOTION:
        assert not (pasta / nome).exists()


def test_retomada_do_t2_copia_midia_sem_workspace_de_render(tmp_path):
    origem = tmp_path / "ep"
    staging = tmp_path / ".ep.staging-x"
    arquivos = ("t2/audio/tempos.json", "t2/img/_cache_real/fundo.png",
                "t2/kit/public/piloto/props.json", "t2/kit/node_modules/remotion",
                "t2/node_modules/remotion")
    for nome in arquivos:
        arquivo = origem / nome
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(b"teste")
    recuperacao.salvar(str(origem), recuperacao.carregar(str(origem)))

    assert recuperacao.retomar(str(origem), str(staging)) is not None
    assert sorted(str(p.relative_to(staging)) for p in (staging / "t2").rglob("*") if p.is_file()) == sorted(arquivos[:2])
