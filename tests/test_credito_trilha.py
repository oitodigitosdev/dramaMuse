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

    def tts_conta(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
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
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 NC",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 NonCommercial",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 Non-Commercial",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 ND",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 NoDerivs",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 SA",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0 ShareAlike",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-nc/4.0/",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-nd/4.0/",
    "Track — Author\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-sa/4.0/",
    "Track — Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0 License NC",
])
def test_validar_credito_recusa_marcadores_nc_nd_sa(licenca_restritiva):
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(licenca_restritiva)


@pytest.mark.parametrize("clausula", [
    "NonCommercial", "Non-Commercial", "non commercial", "noncommercial",
    "NoDerivatives", "NoDerivs", "noderiv", "No Derivatives", "no-derivatives",
    "ShareAlike", "share alike", "share-alike",
])
def test_validar_credito_recusa_clausula_por_extenso_em_qualquer_linha(clausula):
    """Termo por extenso nao escapa no titulo/autor nem em linha própria."""
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(
            f"Music — John ({clausula})\nhttps://source.test/song\nCC-BY 4.0")
    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(
            f"Music — John\nhttps://source.test/song\n{clausula}\nCC-BY 4.0")


@pytest.mark.parametrize("clausula", [
    "Non\u2011Commercial",    # hifen Unicode (U+2011)
    "Non\u2010Commercial",    # hifen Unicode (U+2010)
    "Non\u2013Commercial",    # meia-risca (U+2013)
    "Non  Commercial",       # dois espacos
    "Non\u00a0Commercial",    # NBSP
    "Share\u2011Alike",
    "No\u2011Derivatives",
    "No\u00a0Derivatives",
    "Non - Commercial",      # espaco + hifen entre as partes
    "Share \u2013 Alike",     # espaco + meia-risca
    "No - Derivatives",
    "No -- Derivatives",
])
def test_validar_credito_recusa_clausula_com_hifen_unicode_ou_espaco_extra(clausula):
    # Antes da normalizacao, 'Non‑Commercial' e 'Non  Commercial' escapavam da
    # busca de clausula restritiva e o credito passava.
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(
            f"Music — John\nhttps://source.test/song\nCC-BY 4.0 {clausula}")


@pytest.mark.parametrize("clausula", [
    "CC-BY 4.0 (Non - Commercial)",
    "CC-BY 4.0 Share \u2013 Alike",
    "CC-BY 4.0 No - Derivatives",
    "CC-BY - NC 4.0",
])
def test_validar_credito_recusa_clausula_com_espaco_e_hifen_na_linha_da_licenca(
        clausula):
    # Achado do PR #272: a regex aceitava so UM caractere entre as partes, entao
    # 'Non - Commercial' (com espaco e hifen) passava como credit valido.
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(f"Track — Author\nhttps://source.test/song\n{clausula}")


@pytest.mark.parametrize("atribuicao", [
    "Shareable Arts — John",
    "Noncommittal Music — John",
    "No Derivation — John",
])
def test_validar_credito_nao_confunde_palavras_comuns_com_as_clausulas(atribuicao):
    # 'Shareable' e 'Derivation' nao sao ShareAlike/NoDerivatives: o separador
    # generoso entre as partes nao pode reprovar palavra comum.
    from dramamuse.artifacts import validar_credito_texto

    texto = validar_credito_texto(f"{atribuicao}\nhttps://source.test/song\nCC-BY 4.0")
    assert "https://creativecommons.org/licenses/by/4.0/" in texto


def test_validar_credito_nao_altera_o_texto_devolvido_ao_normalizar_a_busca():
    # A normalizacao (hifen unicode/espacos) e so a copia usada na busca.
    from dramamuse.artifacts import validar_credito_texto

    bruto = "Song\u2011Name — Ben E. King\nhttps://source.test/song\nCC-BY 4.0"
    assert validar_credito_texto(bruto) == (
        bruto + "\nhttps://creativecommons.org/licenses/by/4.0/")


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


@pytest.mark.parametrize("atribuicao", [
    "Music By John",
    "Stand by Me by Ben E. King",
    "Title by Them Crooked Vultures",
    "Stand by Me (Instrumental)",
])
def test_validar_credito_recusa_autoria_sem_separador_explicito(atribuicao):
    # Autoria so vale como 'Titulo — Autor': o 'by' de um titulo nao declara autor
    # (a heuristica antiga lia 'Stand by Me (Instrumental)' com autor 'Me (Instrumental)').
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="Título — Autor"):
        validar_credito_texto(f"{atribuicao}\nhttps://source.test/song\nCC-BY 4.0")


def test_validar_credito_nao_le_o_autor_como_clausula_de_licenca():
    # 'Sa' e sobrenome, nao ShareAlike: a clausula so vale na linha da licenca.
    from dramamuse.artifacts import validar_credito_texto

    texto = validar_credito_texto("Music — John Sa\nhttps://source.test/song\nCC-BY 4.0")
    assert "John Sa" in texto


@pytest.mark.parametrize("licenca_restritiva", [
    "Music — John\nhttps://source.test/song\nCC-BY-NC 4.0",
    "Music — John\nhttps://source.test/song\nCC-BY-ND 4.0",
    "Music — John\nhttps://source.test/song\nCC-BY-SA 4.0",
    "Music — John\nhttps://source.test/song\nCC-BY 4.0\nhttps://creativecommons.org/licenses/by-nc/4.0/",
])
def test_validar_credito_recusa_clausula_so_na_linha_da_licenca(licenca_restritiva):
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="NC/ND/SA"):
        validar_credito_texto(licenca_restritiva)


@pytest.mark.parametrize("atribuicao,autor", [
    ("Stand by Me — Ben E. King", "Ben E. King"),
    ("Title — Them Crooked Vultures", "Them Crooked Vultures"),
    ("Music — John", "John"),
    ("Music — John Sa", "John Sa"),
])
def test_validar_credito_usa_o_travessao_como_separador(atribuicao, autor):
    # 'Stand by Me — Ben E. King': o 'by' do titulo nao confunde; o travessao
    # explicito declara o autor que vem depois dele.
    from dramamuse.artifacts import validar_credito_texto

    texto = validar_credito_texto(f"{atribuicao}\nhttps://source.test/song\nCC-BY 4.0")
    assert autor in texto
    assert "https://creativecommons.org/licenses/by/4.0/" in texto


@pytest.mark.parametrize("atribuicao", [
    "Stand by Me — Ben E. King",
    "Music — John Sa",
])
def test_validar_credito_aceita_autor_depois_do_travessao(atribuicao):
    from dramamuse.artifacts import validar_credito_texto

    assert validar_credito_texto(
        f"{atribuicao}\nhttps://source.test/song\nCC-BY 4.0") == (
        f"{atribuicao}\nhttps://source.test/song\nCC-BY 4.0\n"
        "https://creativecommons.org/licenses/by/4.0/")


def test_validar_credito_recusa_titulo_by_sem_autor():
    # Limite documentado: sem separador de autoria ('Titulo — Autor'), o 'by' de
    # um titulo seguido de pronome ('Stand by Me') nao declara autor e reprova.
    # O preco e recusar um autor chamado 'Me' nessa forma; 'Titulo — Me' vale.
    from dramamuse.artifacts import validar_credito_texto

    with pytest.raises(RuntimeError, match="author"):
        validar_credito_texto("Stand by Me\nhttps://source.test/song\nCC-BY 4.0")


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


@pytest.mark.parametrize("malformado", ["", [], 42])
def test_verificar_credito_reprova_manifesto_com_credito_malformado(tmp_path, malformado):
    # Valor presente e nao-None que nao e string nao vazia nao e ausencia: reprova.
    from dramamuse import artifacts, verificar

    credito = artifacts.validar_credito_texto("Track A — " + musica.CRED_PADRAO)
    artifacts.gravar_credito(tmp_path, credito)
    (tmp_path / "post.md").write_text(f"# T\n\n🎵 {credito}\n", encoding="utf-8")

    chec = verificar._checar_credito(
        str(tmp_path), {"trilha": "a.mp3", "credito": malformado}, True)
    assert not chec.ok, chec
    assert "malformado" in chec.valor


def test_verificar_credito_none_com_trilha_vale_a_evidencia_do_arquivo(tmp_path):
    # Manifesto legado com trilha e `credito: null` (sidecar sumia entre escrever
    # o post e reler) e ausencia do campo: credito.txt e post.md validos passam.
    from dramamuse import artifacts, verificar

    credito = artifacts.validar_credito_texto("Track A — " + musica.CRED_PADRAO)
    artifacts.gravar_credito(tmp_path, credito)
    (tmp_path / "post.md").write_text(f"# T\n\n🎵 {credito}\n", encoding="utf-8")

    chec = verificar._checar_credito(
        str(tmp_path), {"trilha": "a.mp3", "credito": None}, True)
    assert chec.ok, chec


def test_verificar_credito_aceita_none_sem_trilha(tmp_path):
    # O pipeline grava `credito: None` no episodio sem trilha; ali o campo nao
    # promete credito (com trilha, None reprova).
    from dramamuse import artifacts, verificar

    (tmp_path / "short.mp4").write_bytes(b"video")
    artifacts.record_render_rights(tmp_path, None)
    (tmp_path / "post.md").write_text("# T\n", encoding="utf-8")

    chec = verificar._checar_credito(
        str(tmp_path), {"trilha": None, "credito": None}, False)
    assert chec.ok, chec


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


def test_credito_invalido_em_escolher_trilha_levanta_permanente(monkeypatch, tmp_path):
    from dramamuse import recuperacao as rec

    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_pt())
    faixa = tmp_path / "trilha-ruim.mp3"
    faixa.write_bytes(b"x")
    (tmp_path / "trilha-ruim.credito.txt").write_text("Sem autor nem licenca", encoding="utf-8")
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa))

    with pytest.raises(rec.Permanente, match="trilha trilha-ruim.mp3"):
        pipeline.rodar_tema("o quarto 7 estava ocupado", str(tmp_path))


def _setup_pipeline_retomada_trilha(monkeypatch, tmp_path):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "pt_40s")
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))
    monkeypatch.setattr(llm, "_chamar_llm", lambda *a, **k: _roteiro_pt())
    monkeypatch.setattr("dramamuse.recuperacao._dormir", lambda s: None)

    def _tts(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None):
        durs = [6.8] * len(falas)
        sentencas = [{"inicio": 0.0, "fim": d, "palavras": [], "ritmo": ritmo} for d in durs]
        dest = os.path.join(pasta, "narracao.mp3")
        with open(dest, "wb") as f:
            f.write(b"RIFF")
        return dest, [], sentencas, durs, {"provedor_tts": "edge", "sinteses_tts": 1}

    def _img(prompt, destino, dry_run=False, **kwargs):
        with open(destino, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
        return "minimax"

    monkeypatch.setattr(tts, "sintetizar_cenas", _tts)
    monkeypatch.setattr(minimax, "gerar_imagem", _img)
    monkeypatch.setattr(subs, "escrever_srt",
                        lambda frases, dest: (open(dest, "w", encoding="utf-8").write("1\n"), dest)[1])
    monkeypatch.setattr(subs, "escrever_ass",
                        lambda frases, dest, gancho=None: (
                            open(dest, "w", encoding="utf-8").write("Dialogue:"), dest)[1])
    monkeypatch.setattr(pipeline, "_queimar_capa_no_frame0", lambda pasta, rot, mp: None)


def test_retomada_preserva_trilha_gravada_mesmo_se_biblioteca_mudar(monkeypatch, tmp_path):
    from dramamuse import recuperacao as rec

    _setup_pipeline_retomada_trilha(monkeypatch, tmp_path)
    out = tmp_path / "out"
    faixa_a = tmp_path / "faixa-a.mp3"
    faixa_a.write_bytes(b"audio-a")
    (tmp_path / "faixa-a.credito.txt").write_text("Track A — " + musica.CRED_PADRAO, encoding="utf-8")
    faixa_b = tmp_path / "faixa-b.mp3"
    faixa_b.write_bytes(b"audio-b")
    (tmp_path / "faixa-b.credito.txt").write_text("Track B — " + musica.CRED_PADRAO, encoding="utf-8")

    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa_a))
    monkeypatch.setattr(render, "montar", lambda *a, **k: (_ for _ in ()).throw(rec.Permanente("falha simulada")))
    with pytest.raises(rec.Permanente, match="falha simulada"):
        pipeline.rodar_tema("o corredor 7", str(out))

    # Biblioteca muda: escolher agora devolveria faixa_b
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa_b))
    bgm_usada = []

    def _montar_ok(imagens, audio, ass, destino, durs=None, bgm=None, cena_virada=None):
        bgm_usada.append(bgm)
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    monkeypatch.setattr(render, "montar", _montar_ok)
    res = pipeline.rodar_tema("o corredor 7", str(out))
    assert bgm_usada == [str(faixa_a)]
    assert os.path.basename(res["trilha"]) == "faixa-a.mp3"


@pytest.mark.parametrize("modo_falha,esperado", [
    ("sumiu", "trilha da retomada ausente"),
    ("alterada", "trilha da retomada alterada"),
])
def test_retomada_recusa_trilha_sumida_ou_alterada_como_permanente(monkeypatch, tmp_path, modo_falha, esperado):
    from dramamuse import recuperacao as rec

    _setup_pipeline_retomada_trilha(monkeypatch, tmp_path)
    out = tmp_path / "out"
    faixa = tmp_path / "faixa-a.mp3"
    faixa.write_bytes(b"audio-original")
    (tmp_path / "faixa-a.credito.txt").write_text("Track A — " + musica.CRED_PADRAO, encoding="utf-8")
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa))
    monkeypatch.setattr(render, "montar", lambda *a, **k: (_ for _ in ()).throw(rec.Permanente("falha 1")))
    with pytest.raises(rec.Permanente, match="falha 1"):
        pipeline.rodar_tema("o corredor 8", str(out))

    if modo_falha == "sumiu":
        faixa.unlink()
    else:
        faixa.write_bytes(b"audio-adulterado")

    with pytest.raises(rec.Permanente, match=esperado):
        pipeline.rodar_tema("o corredor 8", str(out))


def _faixa_com_credito(pasta, nome, audio):
    from pathlib import Path

    pasta = Path(pasta)
    faixa = pasta / nome
    faixa.write_bytes(audio)
    (pasta / (faixa.stem + ".credito.txt")).write_text(
        f"{faixa.stem} — " + musica.CRED_PADRAO, encoding="utf-8")
    return faixa


def _primeira_rodada_da_retomada(monkeypatch, tmp_path, faixa, tema="o corredor 9"):
    from dramamuse import recuperacao as rec

    _setup_pipeline_retomada_trilha(monkeypatch, tmp_path)
    out = tmp_path / "out"
    monkeypatch.setattr("dramamuse.musica.escolher", lambda *a, **k: str(faixa))
    monkeypatch.setattr(
        render, "montar", lambda *a, **k: (_ for _ in ()).throw(rec.Permanente("falha 1")))
    with pytest.raises(rec.Permanente, match="falha 1"):
        pipeline.rodar_tema(tema, str(out))
    return out


def _render_ok(usadas):
    def _montar(imagens, audio, ass, destino, durs=None, bgm=None, cena_virada=None):
        usadas.append(bgm)
        with open(destino, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42")
        return destino

    return _montar


def test_retomada_sem_musica_reutiliza_a_registrada(monkeypatch, tmp_path):
    faixa = _faixa_com_credito(tmp_path, "faixa-a.mp3", b"audio-a")
    out = _primeira_rodada_da_retomada(monkeypatch, tmp_path, faixa)
    usadas = []
    monkeypatch.setattr(render, "montar", _render_ok(usadas))

    res = pipeline.rodar_tema("o corredor 9", str(out))

    assert usadas == [str(faixa)]
    assert os.path.basename(res["trilha"]) == "faixa-a.mp3"


def test_retomada_com_musica_igual_a_registrada_ok(monkeypatch, tmp_path):
    faixa = _faixa_com_credito(tmp_path, "faixa-a.mp3", b"audio-a")
    out = _primeira_rodada_da_retomada(monkeypatch, tmp_path, faixa)
    usadas = []
    monkeypatch.setattr(render, "montar", _render_ok(usadas))

    pipeline.rodar_tema("o corredor 9", str(out), bgm=str(faixa))

    assert usadas == [str(faixa)]


def test_retomada_com_musica_diferente_acusa_conflito(monkeypatch, tmp_path):
    from dramamuse import recuperacao as rec

    faixa_a = _faixa_com_credito(tmp_path, "faixa-a.mp3", b"audio-a")
    faixa_b = _faixa_com_credito(tmp_path, "faixa-b.mp3", b"audio-b")
    out = _primeira_rodada_da_retomada(monkeypatch, tmp_path, faixa_a)

    # A faixa gravada manda: --musica de outra faixa nao troca em silencio.
    with pytest.raises(rec.Permanente, match="diverge de --musica"):
        pipeline.rodar_tema("o corredor 9", str(out), bgm=str(faixa_b))


def test_trilha_da_retomada_legada_procura_a_original_por_sha(tmp_path, monkeypatch):
    """Checkpoint sem 'pasta': a faixa e achada pelo sha entre os caminhos conhecidos."""
    from dramamuse import recuperacao as rec

    monkeypatch.chdir(tmp_path)
    (tmp_path / "musica").mkdir()
    original = tmp_path / "musica" / "faixa-a.mp3"
    original.write_bytes(b"audio-original")
    outra = tmp_path / "outra"
    outra.mkdir()
    homonima = outra / "faixa-a.mp3"
    homonima.write_bytes(b"audio-de-outra-pasta")
    gravada = {"nome": "faixa-a.mp3", "sha256": rec._digest_arquivo(str(original))}

    # Sem --musica a original intacta na biblioteca e retomada.
    assert pipeline._trilha_da_retomada(gravada, None) == os.path.join(
        "musica", "faixa-a.mp3")
    # --musica com homonimo de outro diretorio e conflito, nunca "trilha alterada".
    with pytest.raises(rec.Permanente, match="diverge de --musica") as exc:
        pipeline._trilha_da_retomada(gravada, str(homonima))
    assert "alterada" not in str(exc.value)
    # --musica apontando para a propria original continua valendo.
    assert pipeline._trilha_da_retomada(gravada, str(original)) == str(original)

    original.write_bytes(b"audio-adulterado")
    with pytest.raises(rec.Permanente, match="trilha da retomada alterada"):
        pipeline._trilha_da_retomada(gravada, None)


def test_retomada_com_mesmo_nome_em_outra_pasta_acusa_conflito_nao_alteracao(
        monkeypatch, tmp_path):
    from dramamuse import recuperacao as rec

    origem = tmp_path / "origem"
    outra = tmp_path / "outra"
    origem.mkdir()
    outra.mkdir()
    faixa_a = _faixa_com_credito(origem, "faixa-a.mp3", b"audio-a")
    _faixa_com_credito(outra, "faixa-a.mp3", b"audio-de-outra-pasta")
    out = _primeira_rodada_da_retomada(monkeypatch, tmp_path, faixa_a)

    # Mesmo basename em outro diretorio nao e a faixa gravada: conflito claro,
    # nunca "trilha alterada" (a original esta intacta).
    with pytest.raises(rec.Permanente, match="diverge de --musica") as exc:
        pipeline.rodar_tema("o corredor 9", str(out), bgm=str(outra / "faixa-a.mp3"))
    assert "alterada" not in str(exc.value)


@pytest.mark.parametrize("usar_tomadas", [False, True])
def test_render_falha_sem_fallback_se_bgm_sumir_no_meio(monkeypatch, tmp_path, usar_tomadas):
    img = tmp_path / "imagem-01.png"
    img.write_bytes(b"png")
    audio = tmp_path / "narracao.mp3"
    audio.write_bytes(b"mp3")
    ass = tmp_path / "legendas.ass"
    ass.write_text("", encoding="utf-8")
    bgm = tmp_path / "trilha.mp3"
    bgm.write_bytes(b"bgm")
    saida = tmp_path / "short.mp4"

    def _apagar_bgm_nos_segmentos(comandos):
        bgm.unlink()

    monkeypatch.setattr(render, "_rodar_segmentos", _apagar_bgm_nos_segmentos)
    monkeypatch.setattr(render, "_rodar", lambda cmd: None)

    with pytest.raises(RuntimeError, match="arquivo ausente no render"):
        if usar_tomadas:
            render.montar_tomadas(
                str(tmp_path),
                [{"imagem": img.name, "duracao_s": 2.0, "movimento": "zoom_in", "cena": 1}],
                str(audio), str(ass), str(saida), bgm=str(bgm),
            )
        else:
            render.montar([str(img)], str(audio), str(ass), str(saida), durs=[2.0], bgm=str(bgm))
