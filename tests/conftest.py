"""Fixtures compartilhadas: nenhum teste deve ler o clone real do segundo cerebro."""
import pytest


@pytest.fixture
def temporada_en(tmp_path, monkeypatch):
    """Temporada minima para o portao do EN: sem `DRAMAMUSE_TEMPORADA` o app le a
    pasta real do segundo cerebro; o teste nao depende da maquina ter o clone."""
    pasta = tmp_path / "temporada"
    pasta.mkdir()
    (pasta / "s01e11.md").write_text(
        "Status: feito\n\n# S01E11\n- continuity: the shadow by the corral gate\n",
        encoding="utf-8")
    (pasta / "s01e12.md").write_text(
        "Status: proximo\n\n# S01E12 (draft outline)\n"
        "- the night bus on the river road at midnight\n",
        encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_TEMPORADA", str(pasta))
    return pasta


@pytest.fixture
def audio_wav():
    import io
    import wave
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(b"\0\0" * 2400)
    return out.getvalue()


@pytest.fixture
def audio_mp3(tmp_path):
    import subprocess
    destino = tmp_path / "fixture-audio.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "sine=f=440:d=0.1", "-c:a", "libmp3lame", str(destino)], check=True)
    audio = destino.read_bytes()
    destino.unlink()
    return audio


@pytest.fixture
def trilha_com_credito(tmp_path):
    """Faixa local com sidecar CC-BY valido para geracoes nao-dry-run."""
    from dramamuse import musica

    faixa = tmp_path / "trilha-fixture.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha-fixture.credito.txt").write_text(
        "Trilha — " + musica.CRED_PADRAO, encoding="utf-8")
    return str(faixa)


@pytest.fixture
def tentativa(monkeypatch):
    """Observa a tentativa privada sem impedir sua limpeza ou promoção."""
    from pathlib import Path
    from dramamuse import pipeline

    dados, falhas = {}, []
    gerar = pipeline._gerar_episodio

    def arquivos(pasta):
        return {str(p.relative_to(pasta)): p.read_bytes()
                for p in pasta.rglob("*") if p.is_file()}

    def observar(pasta, *args, **kwargs):
        stage = Path(pasta)
        slug = stage.name.split(".staging-", 1)[0][1:]
        canonico = stage.parent / slug
        antes = arquivos(canonico)
        try:
            return gerar(pasta, *args, **kwargs)
        except BaseException:
            dados.update(arquivos(stage))
            falhas.append((stage, canonico, antes))
            raise

    monkeypatch.setattr(pipeline, "_gerar_episodio", observar)
    yield dados
    for stage, canonico, antes in falhas:
        assert not stage.exists()
        depois = arquivos(canonico)
        assert "publicacao.json" not in depois
        permitidos = {"recuperacao.json", "roteiro.json", "post.md", "narracao.mp3",
                      "narracao.json", "legendas.srt", "legendas.ass", "manifesto.json"}

        def da_recuperacao(k):
            return k in permitidos or k.startswith(("cena-", "imagem-", "fala-"))

        if "recuperacao.json" in depois:
            for k in [k for k in depois if da_recuperacao(k)]:
                depois.pop(k)
            antes = {k: v for k, v in antes.items() if not da_recuperacao(k)}
        else:
            extra = {
                k: v for k, v in depois.items()
                if k not in antes and da_recuperacao(k)
            }
            for k in extra:
                depois.pop(k)
        assert depois == antes

@pytest.fixture(autouse=True)
def dados_em_tmp_por_padrao(monkeypatch, tmp_path):
    """Nenhum teste escreve em `$DRAMAMUSE_DADOS` real (nem `gasto-gemini.jsonl`).

    O teste que precisa de outro destino define a env no proprio corpo, e o que
    exercita o padrao `out/` do cwd a apaga (o monkeypatch do teste roda depois).
    """
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "dados"))


@pytest.fixture(autouse=True)
def sem_juizes_llm_por_env(monkeypatch):
    """A suite existente nao liga os juizes LLM por env acidental.

    Quem precisa do flag chama `escrever_lote(com_juizes_llm=True)` ou seta a
    env no proprio teste (o monkeypatch do teste roda depois deste autouse).
    """
    monkeypatch.delenv("DRAMAMUSE_JUIZES_LLM", raising=False)


@pytest.fixture(autouse=True)
def sem_juiz_visual_por_env(monkeypatch):
    """A suite nao chama o juiz visual (TypeSafe) por acidente.

    Vale para os modulos que redefinem `configuracao_provedores_fake` (o nome
    unico nao e sobrescrito). Os testes do proprio juiz apagam a env no teste,
    e o monkeypatch do teste roda depois deste autouse.
    """
    monkeypatch.setenv("DRAMAMUSE_JUIZ_VISUAL", "0")


@pytest.fixture(autouse=True)
def sem_whisper_por_env(monkeypatch):
    """A suite existente nao dispara whisper real em audios sinteticos."""
    monkeypatch.setenv("DRAMAMUSE_ALINHAR_WHISPER", "0")

def _token_codex_fixture() -> str:
    import base64
    import json

    payload = {"exp": 9999999999,
               "https://api.openai.com/auth": {"chatgpt_account_id": "conta-fixture"}}
    corpo = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"cabecalho.{corpo}.assinatura"


@pytest.fixture(autouse=True)
def configuracao_provedores_fake(monkeypatch, request, tmp_path_factory):
    import json

    from dramamuse import llm, musica
    # Os testes optam pelos provedores explicitamente, sem herdar as chaves reais.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    for nome in ("META_API_KEY", "MINIMAX_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.setenv(nome, "fixture-offline")
    # Credencial Codex de fixture: da um provider ao roteiro sem tocar no login real.
    auth = tmp_path_factory.mktemp("codex-auth") / "auth.json"
    auth.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
        "access_token": _token_codex_fixture(), "account_id": "conta-fixture",
        "refresh_token": "refresh-fixture"}}),
        encoding="utf-8")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(llm, "CODEX_AUTH_PATH", auth)
    if not request.node.name.startswith("test_offline_"):
        monkeypatch.setattr(musica, "classificar_humor", lambda *a, **k: "noturno_neutro")


@pytest.fixture(autouse=True)
def sem_runware_por_env(monkeypatch):
    """Os testes optam pela Runware explicitamente, sem herdar chave da máquina."""
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def sem_espera_real_entre_retentativas(monkeypatch):
    """No job a retentativa espera ESPERA_S; na suíte, o teste que precisa
    medir a espera troca `_dormir` de novo no próprio corpo."""
    from dramamuse import recuperacao
    monkeypatch.setattr(recuperacao, "_dormir", lambda _segundos: None)


@pytest.fixture(autouse=True)
def sem_provedores_frios_entre_testes():
    from dramamuse import llm

    llm.limpar_provedores_frios()
    yield
    llm.limpar_provedores_frios()
