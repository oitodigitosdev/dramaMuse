"""Credito de trilha: recusa antes do gasto e biblioteca do repo sob a mesma regra.

Regressao real (2026-10-10): `musica/dark-ambient-scp-unseen-presence` sem URL de
fonte foi escolhida numa geracao e o `rights` so recusou no escrever_post — depois
de LLM, Jev, TTS, imagens e render. A mesma regra, olhada antes, teria recusado
de graca.
"""
import glob
import json
import os

import pytest

from dramamuse import llm, minimax, musica, pipeline, render, subs, tts


def _roteiro_pt():
    return json.dumps({
        "titulo": "t",
        "metadados": {"titulo_post": "O porteiro abriu a caixa"},
        "cenas": [{"fala": " ".join(["noite"] * 22),
                   "prompt_imagem": "a 40-year-old man"}] * 6,
    })


def test_credito_invalido_recusa_antes_dos_efeitos(monkeypatch, tmp_path):
    """Trilha escolhida com credito incompleto: nenhum TTS, imagem ou render roda."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    efeitos = {"llm": 0, "tts": 0, "imagem": 0, "render": 0}

    def llm_conta(*a, **k):
        efeitos["llm"] += 1
        return _roteiro_pt()

    def tts_conta(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        efeitos["tts"] += 1
        durs = [6.8] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(b"RIFF")
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}

    def img_conta(prompt, destino, dry_run=False, **kwargs):
        efeitos["imagem"] += 1
        with open(destino, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
        return "minimax"

    def render_conta(imagens, audio, ass, destino, durs=None, bgm=None, cena_virada=None):
        efeitos["render"] += 1
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    off = {"llm": 0, "tts": 0, "imagem": 0, "render": 0}
    monkeypatch.setattr(llm, "_chamar_llm", llm_conta)
    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", img_conta)
    monkeypatch.setattr(render, "montar", render_conta)
    monkeypatch.setattr("dramamuse.musica.garantir", lambda *a, **k: 0)
    monkeypatch.setattr(subs, "escrever_srt",
                        lambda frases, dest: (open(dest, "w", encoding="utf-8").write("1\n"), dest)[1])
    monkeypatch.setattr(subs, "escrever_ass",
                        lambda frases, dest, gancho=None: (
                            open(dest, "w", encoding="utf-8").write("Dialogue:"), dest)[1])
    faixa = tmp_path / "trilha-ruim.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha-ruim.credito.txt").write_text(
        "Track — Autor (sem licenca e sem URL)", encoding="utf-8")
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa))

    with pytest.raises(RuntimeError, match="trilha trilha-ruim.mp3: credito"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(tmp_path))
    assert efeitos["tts"] == off["tts"], efeitos
    assert efeitos["imagem"] == off["imagem"], efeitos
    assert efeitos["render"] == off["render"], efeitos


def test_sem_trilha_recusa_antes_de_tts_e_imagem(monkeypatch, tmp_path):
    """Pasta musica/ vazia: recusa de graca, antes do TTS e das imagens."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_pt())
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: None)
    monkeypatch.setattr("dramamuse.musica.garantir", lambda *a, **k: 0)
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("nao deve gastar com TTS"))
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda *a, **k: pytest.fail("nao deve gastar com imagem"))

    with pytest.raises(RuntimeError, match="sem trilha"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(tmp_path))

    assert not (tmp_path / "o-quarto-7-estava-ocupado" / "short.mp4").exists()


def test_credito_para_uso_recusa_faixa_ausente(tmp_path):
    """Sidecar valido nao basta: o arquivo da trilha precisa existir e ser legivel."""
    faixa = tmp_path / "trilha-sumida.mp3"
    (tmp_path / "trilha-sumida.credito.txt").write_text(
        "Trilha — " + musica.CRED_PADRAO, encoding="utf-8")

    with pytest.raises(RuntimeError, match="trilha trilha-sumida.mp3: arquivo ausente"):
        musica.credito_para_uso(str(faixa))


def test_mp3_ausente_com_sidecar_valido_recusa_antes_do_tts(monkeypatch, tmp_path):
    """Regressao (2026-11-20): a mistura caia no ramo sem trilha, sem avisar."""
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    faixa = tmp_path / "trilha-sumida.mp3"
    (tmp_path / "trilha-sumida.credito.txt").write_text(
        "Trilha — " + musica.CRED_PADRAO, encoding="utf-8")
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: pytest.fail("nao deve gastar com TTS"))
    roteiro = {
        "titulo": "The mile",
        "metadados": {"titulo_post": "The mile", "descricao": "d",
                      "hashtags": ["#horror"], "comentario_fixado": "?"},
        "cenas": [{"fala": "A door opened in the hallway.",
                   "imagens": [{"descricao": "a door"}, {"descricao": "a room"}]}
                  for _ in range(6)],
    }

    with pytest.raises(RuntimeError, match="trilha trilha-sumida.mp3: arquivo ausente"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(tmp_path / "out"),
                            bgm=str(faixa), dry_run=True, roteiro_avulso=roteiro)

    assert not (tmp_path / "out" / "o-quarto-7-estava-ocupado" / "short.mp4").exists()


def test_biblioteca_do_repo_tem_credito_completo():
    """Toda faixa versionada em musica/ tem sidecar com autor, fonte e licenca."""
    raiz = os.path.join(os.path.dirname(__file__), os.pardir, "musica")
    faixas = sorted(glob.glob(os.path.join(raiz, "*.mp3")))
    assert faixas, "biblioteca musica/ do repo ausente"
    for faixa in faixas:
        texto = musica.credito_para_uso(faixa)
        assert "https://incompetech.com/" in texto, faixa
        assert "creativecommons.org/licenses/by/4.0/" in texto, faixa


@pytest.mark.parametrize("licenca_restritiva", [
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 NC",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 NonCommercial",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 Non-Commercial",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 ND",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 NoDerivs",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 SA",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0 ShareAlike",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-nc/4.0/",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-nd/4.0/",
    "Track by Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-sa/4.0/",
    "Track — Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License NC",
])
def test_validar_credito_recusa_marcadores_nc_nd_sa(licenca_restritiva):
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(licenca_restritiva)


@pytest.mark.parametrize("sem_autor", [
    "Licensed under Creative Commons: By Attribution 4.0 License\nhttps://source.test/song",
    "By Attribution 4.0 License\nhttps://source.test/song\nCC-BY 4.0",
    "Stand By Me\nhttps://source.test/song\nCC-BY 4.0",
    "Dark Track — Attribution 4.0 License\nhttps://source.test/song\nCC-BY 4.0",
    "Dark Track by Attribution 4.0\nhttps://source.test/song\nCC-BY 4.0",
    "Dark Track by Creative Commons\nhttps://source.test/song\nCC-BY 4.0",
    "Dark Track by License Holder\nhttps://source.test/song\nCC-BY 4.0",
])
def test_validar_credito_recusa_autor_falso_positivo(sem_autor):
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="author"):
        validar_credito_texto(sem_autor)


def test_validar_credito_aceita_titulo_com_by_quando_ha_autor_separado():
    from dramamuse.artifacts import validar_credito_texto

    texto = validar_credito_texto(
        "Stand By Me — Jane Doe\nhttps://source.test/song\nCC-BY 4.0"
    )
    assert "Jane Doe" in texto
    assert "https://creativecommons.org/licenses/by/4.0/" in texto


def test_verificar_credito_cruza_com_manifesto_e_preserva_legado(tmp_path):
    from dramamuse import artifacts, verificar

    cred_a_bruto = "Track A — " + musica.CRED_PADRAO
    cred_a_norm = artifacts.validar_credito_texto(cred_a_bruto)
    cred_b_bruto = "Track B — " + musica.CRED_PADRAO

    artifacts.gravar_credito(tmp_path, cred_a_norm)
    (tmp_path / "post.md").write_text(f"# T\n\n🎵 {cred_a_norm}\n", encoding="utf-8")

    # Mesmo credito (bruto no manifesto vs normalizado em credito.txt) -> PASS
    chec_ok = verificar._checar_credito(
        str(tmp_path), {"trilha": "a.mp3", "credito": cred_a_bruto}, True
    )
    assert chec_ok.ok, chec_ok

    # Manifesto antigo sem campo "credito" -> PASS (compatibilidade legado)
    chec_legado = verificar._checar_credito(str(tmp_path), {"trilha": "a.mp3"}, True)
    assert chec_legado.ok, chec_legado

    # Divergencia entre credito.txt e manifesto["credito"] -> FAIL
    chec_div = verificar._checar_credito(
        str(tmp_path), {"trilha": "b.mp3", "credito": cred_b_bruto}, True
    )
    assert not chec_div.ok
    assert "diverges" in chec_div.valor


@pytest.mark.parametrize("manifesto", [{}, {"trilha": ""}, {"trilha": "   "}, {"trilha": None}])
def test_verificar_trilha_reprova_manifesto_ou_trilha_vazia(monkeypatch, manifesto):
    from dramamuse import verificar

    monkeypatch.setattr(verificar, "_pausas_mudas", lambda mp4, dur: 0)
    chec = verificar._checar_trilha("fake.mp4", 40.0, manifesto)
    assert not chec.ok, (manifesto, chec)


def test_verificar_trilha_aceita_string_nao_vazia_sem_pausas(monkeypatch):
    from dramamuse import verificar

    monkeypatch.setattr(verificar, "_pausas_mudas", lambda mp4, dur: 0)
    chec = verificar._checar_trilha("fake.mp4", 40.0, {"trilha": "faixa.mp3"})
    assert chec.ok, chec
