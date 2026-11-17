"""A aprovação do segundo-cérebro dispensa novo julgamento de texto no app."""
import json
from pathlib import Path

import pytest

from dramamuse import auto_proximo, juizes, juizes_llm, pipeline, temporada

FIXTURE = Path(__file__).parent / "fixtures" / "s01e21_aprovado.md"


@pytest.fixture
def episodio(tmp_path, monkeypatch):
    monkeypatch.setenv(auto_proximo.VARIAVEL, "1")
    monkeypatch.setenv(auto_proximo.VARIAVEL_ROTEIROS, str(tmp_path / "sem-json"))
    caminho = tmp_path / "s01e21.md"
    caminho.write_bytes(FIXTURE.read_bytes())
    return caminho


def proibido(*args, **kwargs):
    raise AssertionError("roteiro aprovado não pode passar por reescrita/gate de texto")


@pytest.mark.parametrize("troca,esperado", [
    (None, True),
    (("8.52", "8,5"), True),
    (("8.52", "8.49"), False),
    (("**aprovado**", "aguardando"), False),
    (("**aprovado**", "proposta **aprovado**"), False),
    (("**aprovado**", "rascunho **aprovado**"), False),
    (("**aprovado**", "aguardando **aprovado**"), False),
    (("Status:", "Observação:"), False),
    (("média 8.52", "sem nota"), False),
    (("## Roteiro dos gates", "## Esboço"), False),
])
def test_detectar_aprovacao(troca, esperado):
    texto = FIXTURE.read_text(encoding="utf-8")
    if troca:
        texto = texto.replace(*troca)
    assert auto_proximo.aprovado_no_segundo_cerebro(texto) is esperado


def test_aprovado_pula_texto_e_preserva_secao_byte_a_byte(episodio, monkeypatch):
    original = episodio.read_bytes()
    for modulo, nome in [(auto_proximo.jr, "aprovar"),
                         (juizes_llm, "reescrever_guiado"),
                         (juizes, "julgar_episodio"),
                         (juizes, "julgar_ligacao")]:
        monkeypatch.setattr(modulo, nome, proibido)
    avisos = []
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"),
                             completar=proibido, aviso=avisos.append)
    assert rel["ok"] is True and rel["motivo"] is None
    assert episodio.read_text() == temporada.marcar_proximo(original.decode(), "s01e21")


def test_nao_aprovado_tambem_seleciona_sem_julgar(episodio, monkeypatch):
    episodio.write_text(episodio.read_text().replace("roteiro en+espelho pt **aprovado**. ", ""))
    chamadas = []

    def aprovar(roteiro, **kwargs):
        chamadas.append(roteiro)
        return {"pass": True, "roteiro": roteiro, "regens": 0,
                "det": {"ok": True}, "ligacao": {"ok": True}, "llm": {"ok": True}}

    monkeypatch.setattr(auto_proximo.jr, "aprovar", aprovar)
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"), completar=proibido)
    assert rel["ok"] is True and rel["motivo"] is None
    assert chamadas == []


@pytest.mark.parametrize("numero", [11, 12, 13, 14, 15, 16, 20])
def test_protegidos_nao_sao_candidatos(episodio, numero):
    texto = episodio.read_text().replace("s01e21", f"s01e{numero:02d}").replace(
        "S01E21", f"S01E{numero:02d}").replace('"episodio": 21', f'"episodio": {numero}')
    episodio.unlink()
    (episodio.parent / f"s01e{numero:02d}.md").write_text(texto)
    if numero == 20:
        gerado = episodio.parent / "out" / "e20"
        gerado.mkdir(parents=True)
        (gerado / "temporada.json").write_text(json.dumps({"id": "s01e20"}))
        (gerado / "publicacao-tentativa.json").write_text("{}")
    assert auto_proximo.escolher(str(episodio.parent), pastas=[],
                                 out=str(episodio.parent / "out")) is None


def _com_hash(texto: str, digest: str | None = None) -> str:
    atual = digest or auto_proximo.hash_secao_gates(texto)
    linha = f"Hash do roteiro dos gates: {atual}\n"
    marcador = "\n## Roteiro dos gates"
    if marcador in texto:
        return texto.replace(marcador, "\n" + linha + "## Roteiro dos gates", 1)
    return linha + texto


def test_hash_conferindo_qualifica_e_hash_antigo_com_frase_alterada_nao(episodio, monkeypatch):
    original = episodio.read_text(encoding="utf-8")
    digest = auto_proximo.hash_secao_gates(original)
    assert digest and len(digest) == 64
    conferindo = _com_hash(original, digest)
    assert auto_proximo.aprovado_no_segundo_cerebro(conferindo) is True
    mutado = conferindo.replace("the seventh son turns wolf on Friday",
                                "the seventh child turns wolf on Friday", 1)
    assert "the seventh child turns wolf on Friday" in mutado
    assert auto_proximo.hash_secao_gates(mutado) != digest
    assert auto_proximo.aprovado_no_segundo_cerebro(mutado) is False

    episodio.write_text(mutado, encoding="utf-8")
    chamadas = []

    def aprovar(roteiro, **kwargs):
        chamadas.append(roteiro)
        return {"pass": True, "roteiro": roteiro, "regens": 0,
                "det": {"ok": True}, "ligacao": {"ok": True}, "llm": {"ok": True}}

    monkeypatch.setattr(auto_proximo.jr, "aprovar", aprovar)
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"), completar=proibido)
    assert rel["ok"] is True and rel["motivo"] is None
    assert chamadas == []


def test_status_proximo_preserva_qualificacao_e_pula_jev():
    texto = FIXTURE.read_text(encoding="utf-8")
    assert auto_proximo.aprovado_no_segundo_cerebro(texto) is True
    marcado = temporada.marcar_proximo(texto, "s01e21")
    assert marcado.split("## Roteiro dos gates", 1)[1] == texto.split(
        "## Roteiro dos gates", 1)[1]
    assert auto_proximo.aprovado_no_segundo_cerebro(marcado) is True

    assert not hasattr(pipeline, "pular_jev_do_aprovado_literal")


def test_aprovado_com_hash_conferindo_nao_chama_jev(episodio, monkeypatch):
    original = episodio.read_text(encoding="utf-8")
    episodio.write_text(_com_hash(original), encoding="utf-8")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", proibido)
    for modulo, nome in [(auto_proximo.jr, "aprovar"),
                         (juizes_llm, "reescrever_guiado"),
                         (juizes, "julgar_episodio"),
                         (juizes, "julgar_ligacao")]:
        monkeypatch.setattr(modulo, nome, proibido)
    avisos = []
    rel = auto_proximo.rodar(str(episodio.parent), commit=False,
                             out=str(episodio.parent / "out"),
                             completar=proibido, aviso=avisos.append)
    assert rel["ok"] is True and rel["motivo"] is None
    assert episodio.read_text(encoding="utf-8") == temporada.marcar_proximo(_com_hash(original), "s01e21")


@pytest.mark.parametrize("falha_na", [1, 4, None])
def test_lote_runware_para_na_falha_e_retoma_sem_repetir_sucessos(
        monkeypatch, tmp_path, falha_na, trilha_com_credito):
    from PIL import Image
    from dramamuse import minimax, recuperacao, temas
    from dramamuse.contrato import EN_FOLCLORE

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setenv("RUNWARE_API_KEY", "fixture-offline")
    dados = {
        "titulo": "The road", "humor_bgm": "noturno_neutro",
        "metadados": {"titulo_post": "The road"},
        "cenas": [{"fala": " ".join(["night"] * 40), "estilo_voz": "hushed",
                   "imagens": [{"descricao": f"scene {i} wide", "ancora": 0.0},
                               {"descricao": f"scene {i} close", "ancora": 0.5}]}
                  for i in range(7)],
    }
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(pipeline.musica, "escolher", lambda *a, **k: trilha_com_credito)
    tts_chamadas = []

    def narrar(*a, **k):
        tts_chamadas.append(1)
        (tmp_path / "narracao.mp3").write_bytes(b"audio offline")
        return {"audio": "narracao.mp3", "durs": [9.0] * 7,
                "marcas": [], "sentencas": [], "ritmo": 0}, dados, ["hushed"] * 7

    monkeypatch.setattr(pipeline, "_etapa_tts", narrar)
    conta = {"real_usd": 0.0, "teto_usd": 0.05, "imagens": {}}
    chamadas = []
    # Falha passageira agora retenta dentro do mesmo job; Permanente simula a
    # execucao interrompida que exige retomada em outro job.
    erro = recuperacao.Permanente("concurrentRequestLimitExceeded")
    falhar = falha_na is not None

    def gerar(prompt, destino, **kwargs):
        nome = Path(destino).name
        chamadas.append(nome)
        if falhar and len(chamadas) == falha_na:
            raise erro
        Image.new("RGB", (2, 2)).save(destino)
        kwargs["custo"]["real_usd"] += 0.001
        kwargs["custo"]["imagens"][nome] = {"real_usd": 0.001}
        return "runware"

    monkeypatch.setattr(minimax, "gerar_imagem", gerar)

    class ImagensConcluidas(recuperacao.Permanente):
        """Sentinela nao retentavel: o render nao roda neste teste de retomada."""

    def renderizar(*a, **k):
        raise ImagensConcluidas

    monkeypatch.setattr(pipeline.render, "montar_tomadas", renderizar)

    def executar():
        pipeline._gerar_episodio(str(tmp_path), "ep01", ct=EN_FOLCLORE,
                                roteiro_avulso=dados, custo_runware=conta)

    if falha_na is not None:
        with pytest.raises(recuperacao.Permanente) as recebido:
            executar()
        assert recebido.value is erro
        assert len(chamadas) == falha_na
        assert recuperacao.carregar(str(tmp_path))["custo_runware"] == conta
        for i in range(1, falha_na):
            assert recuperacao.origem_imagem(str(tmp_path), f"imagem-{i:02d}.png") == "runware"
        falhar = False
    with pytest.raises(ImagensConcluidas):
        executar()
    assert tts_chamadas == [1]
    for i in range(1, 15):
        esperado = 2 if i == falha_na else 1
        assert chamadas.count(f"imagem-{i:02d}.png") == esperado
        assert recuperacao.origem_imagem(str(tmp_path), f"imagem-{i:02d}.png") == "runware"
    assert conta["real_usd"] == pytest.approx(0.014)
    assert conta["teto_usd"] == 0.05
    assert recuperacao.carregar(str(tmp_path))["custo_runware"] == conta
