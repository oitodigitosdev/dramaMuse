"""Geracao nova nao sobrescreve episodio pronto (issue #36): staging + promocao
atomica; a versao anterior de um episodio verificado/publicado e preservada em
`<slug>.anterior-<timestamp>`. Sem ffmpeg e sem rede: TTS/imagem/render falsos."""
import hashlib
import json

import pytest

from dramamuse import capa, minimax, musica, pipeline, render, tts


def _queimar_falso(video_in, capa_jpg, video_out):
    """Sem ffmpeg nos testes: copia o video e devolve o caminho."""
    with open(video_out, "wb") as f:
        f.write(open(video_in, "rb").read())
    return video_out


def _pasta_pronta(tmp_path, nome="tema"):
    """Episodio "pronto": short.mp4 verificado (sha igual) e publicacao.json."""
    pasta = tmp_path / nome
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"short antigo verificado")
    sha = hashlib.sha256(b"short antigo verificado").hexdigest()
    (pasta / "roteiro.json").write_text('{"titulo": "ANTIGO"}', encoding="utf-8")
    (pasta / "post.md").write_text("post antigo", encoding="utf-8")
    (pasta / "verificacao.json").write_text(
        json.dumps({"ok": True, "perfil": "pt_40s", "short_sha256": sha, "checagens": []}),
        encoding="utf-8")
    from dramamuse import artifacts
    intention = {
        "draft": True,
        "schedule": None,
        "short_sha256": sha,
        "destinations": {"youtube": "canal-antigo"},
        "templates": {"youtube": {"channelId": "canal-antigo"}},
    }
    (pasta / "publicacao.json").write_text(json.dumps({
        "schema_version": 2,
        "revisao": 1,
        "short_sha256": sha,
        "bundle_id": "bundle-antigo",
        "resumo": "aceito",
        "posts": {"youtube": {"id": "post-antigo", "canal": "canal-antigo"}},
        "operacoes": [{
            "id": "op-antiga",
            "intencao": intention,
            "intencao_sha256": artifacts.digest(intention),
            "destinos": {"youtube": {
                "canal": "canal-antigo",
                "estado": {"tipo": "confirmado", "post": {"id": "post-antigo", "canal": "canal-antigo"}},
                "tentativas": [],
            }},
        }],
    }), encoding="utf-8")
    return pasta


def _conteudo(pasta):
    return {p.name: p.read_bytes() for p in pasta.iterdir()}


def _tts_falso(capturadas=None, erro=None):
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        if capturadas is not None:
            capturadas.append(list(falas))
        if erro is not None:
            raise RuntimeError(erro)
        durs = [6.6] * len(falas)
        sentencas = [{"inicio": i * 6.6, "fim": (i + 1) * 6.6, "palavras": [], "ritmo": ritmo}
                     for i in range(len(falas))]
        return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry", "sinteses_tts": 0}
    return sintetizar


_tts_quebrado = _tts_falso(erro="parei no TTS")


def _imagem_falsa(prompt, destino, dry_run=False, **kwargs):
    with open(destino, "wb") as f:
        f.write(b"png novo")
    return "placeholder"


def _montar_falso(imagens, audio, ass, saida, durs=None, bgm=None, cena_virada=None, capa=None):
    with open(saida, "wb") as f:
        f.write(b"short novo")
    return saida


def _sem_dependencia_do_ambiente(monkeypatch):
    monkeypatch.delenv("DRAMAMUSE_CAPA", raising=False)
    monkeypatch.setattr(minimax, "gerar_imagem", _imagem_falsa)
    monkeypatch.setattr(musica, "escolher", lambda *a, **k: None)
    monkeypatch.setattr(render, "montar", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)


def test_episodio_pronto_e_o_verificado_ou_publicado(tmp_path):
    pasta = _pasta_pronta(tmp_path, "com-pub")
    assert pipeline._episodio_pronto(str(pasta)) is not None
    (pasta / "publicacao.json").unlink()
    assert pipeline._episodio_pronto(str(pasta)) is None  # legacy video-only approval is refused
    (pasta / "short.mp4").write_bytes(b"outro video")
    assert pipeline._episodio_pronto(str(pasta)) is None  # sha mudou: nao esta verificado
    (pasta / "short.mp4").write_bytes(b"short antigo verificado")
    (pasta / "verificacao.json").write_text(
        '{"ok": false, "short_sha256": "x"}', encoding="utf-8")
    assert pipeline._episodio_pronto(str(pasta)) is None
    (pasta / "verificacao.json").write_text("{corrompido", encoding="utf-8")
    assert pipeline._episodio_pronto(str(pasta)) is None
    (pasta / "verificacao.json").write_text(
        json.dumps({"ok": True, "short_sha256": "x"}), encoding="utf-8")
    (pasta / "short.mp4").unlink()
    assert pipeline._episodio_pronto(str(pasta)) is None  # sem short.mp4 nao esta verificado
    (tmp_path / "vazia").mkdir()
    assert pipeline._episodio_pronto(str(tmp_path / "vazia")) is None


def test_geracao_que_falha_nao_toca_no_episodio_pronto(tmp_path, monkeypatch):
    pasta = _pasta_pronta(tmp_path)
    antes = _conteudo(pasta)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_quebrado)
    with pytest.raises(RuntimeError, match="parei no TTS"):
        pipeline.rodar_tema("tema", str(tmp_path), dry_run=True)
    assert _conteudo(pasta) == antes
    assert list(tmp_path.glob("tema.anterior-*")) == []
    assert list(tmp_path.glob(".*.staging-*")) == []


def test_geracao_nova_preserva_o_antigo_e_promove_a_nova(tmp_path, monkeypatch):
    pasta = _pasta_pronta(tmp_path)
    antigo = _conteudo(pasta)
    _sem_dependencia_do_ambiente(monkeypatch)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso())

    res = pipeline.rodar_tema("tema", str(tmp_path), dry_run=True)

    assert res["pasta"] == str(pasta)
    assert res["mp4"] == str(pasta / "short.mp4")
    assert (pasta / "short.mp4").read_bytes() == b"short novo"
    assert (pasta / "manifesto.json").exists() and (pasta / "legendas.srt").exists()
    anteriores = list(tmp_path.glob("tema.anterior-*"))
    assert len(anteriores) == 1
    assert _conteudo(anteriores[0]) == antigo  # publicacao.json e verificacao antigos intactos
    assert list(tmp_path.glob(".*.staging-*")) == []


def test_reaproveitar_episodio_pronto_le_a_versao_preservada(tmp_path, monkeypatch):
    pasta = _pasta_pronta(tmp_path)
    falas = [" ".join(["noite"] * 22)] * 6  # 132 palavras: cabe no contrato pt_40s
    (pasta / "roteiro.json").write_text(json.dumps(
        {"titulo": "roteiro antigo", "cenas": [{"fala": f, "prompt_imagem": "p"} for f in falas]}),
        encoding="utf-8")
    antes = _conteudo(pasta)
    narradas = []
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso(narradas, erro="parei no TTS"))
    from dramamuse import recuperacao

    with pytest.raises(RuntimeError, match="parei no TTS"):
        pipeline.rodar_tema("tema", str(tmp_path), dry_run=True, reaproveitar=True)
    # Reusou o roteiro preservado em todas as tentativas ate esgotar o teto.
    assert len(narradas) == recuperacao.TETO["tts"]
    assert all(narrada == falas for narrada in narradas)
    assert _conteudo(pasta) == antes
    assert list(tmp_path.glob("tema.anterior-*")) == []
    assert list(tmp_path.glob(".*.staging-*")) == []


def test_reaproveitar_episodio_pronto_preserva_escolha_de_roteiro(tmp_path, monkeypatch):
    pasta = _pasta_pronta(tmp_path)
    falas = [" ".join(["noite"] * 22)] * 6
    (pasta / "roteiro.json").write_text(json.dumps(
        {"titulo": "roteiro antigo", "cenas": [{"fala": f, "prompt_imagem": "p"} for f in falas]}),
        encoding="utf-8")
    escolha = {
        "template": "espelho", "versao": 1, "variantes": {}, "origem": "rotacao",
    }
    arquivo = pasta / "roteiro_template.json"
    arquivo.write_text(json.dumps(escolha), encoding="utf-8")
    monkeypatch.delenv("DRAMAMUSE_ROTEIRO", raising=False)
    monkeypatch.delenv("DRAMAMUSE_ROTEIROS_ROTACAO", raising=False)
    _sem_dependencia_do_ambiente(monkeypatch)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso())

    pipeline.rodar_tema("tema", str(tmp_path), dry_run=True, reaproveitar=True)

    assert (pasta / "short.mp4").read_bytes() == b"short novo"
    assert json.loads(arquivo.read_text(encoding="utf-8")) == escolha


def test_failed_render_preserves_even_unverified_canonical_episode(tmp_path, monkeypatch):
    """A failed private render preserves the canonical inputs."""
    pasta = tmp_path / "tema"
    pasta.mkdir()
    (pasta / "short.mp4").write_bytes(b"dry-run antigo")
    (pasta / "roteiro.json").write_text('{"titulo": "ANTIGO"}', encoding="utf-8")
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_quebrado)
    with pytest.raises(RuntimeError, match="parei no TTS"):
        pipeline.rodar_tema("tema", str(tmp_path), dry_run=True)
    dados = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert dados == {"titulo": "ANTIGO"}
    assert (pasta / "short.mp4").read_bytes() == b"dry-run antigo"
    assert not (pasta / "recuperacao.json").exists()
    assert list(tmp_path.glob("tema.anterior-*")) == []
    assert list(tmp_path.glob(".*.staging-*")) == []
