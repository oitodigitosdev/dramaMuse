"""Coesao do seriado The Night Road Tapes, sem LLM: campos e tokens mensuraveis."""
from dramamuse import seriado, temporada


def _roteiro(abre, fio, gancho,
             primeira="The shadow at the corral gate answered. I reached for the recorder.",
             ultima="At the next bend, the recorder asks who is driving."):
    return {
        "abre_do_anterior": abre,
        "fio_que_avanca": fio,
        "gancho_proximo": gancho,
        "cenas": [
            {"fala": primeira},
            {"fala": ultima},
        ],
    }


ANTERIOR = (
    "Rain hit the cab all night. The driver kept his eyes on the bend. "
    "Before dawn he whispered about the corral gate and the shadow."
)


def test_coesao_ok_quando_os_tres_campos_batem_com_a_cauda_e_a_ultima_fala():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
    )
    assert seriado.checar_coesao(roteiro, ANTERIOR) == []


def test_falha_se_abre_do_anterior_nao_tem_tokens_do_anterior():
    roteiro = _roteiro(
        "I keep driving alone tonight.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert any("abre_do_anterior" in p and "tokens" in p for p in problemas)


def test_falha_se_gancho_proximo_nao_esta_na_ultima_fala():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The season ends in the dark.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert any("gancho_proximo" in p and "tokens" in p for p in problemas)


def test_falha_se_fio_que_avanca_e_curto_demais():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "One thread.",
        "The recorder asks who is driving.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert any("fio_que_avanca" in p and "minimo 3" in p for p in problemas)


def test_coesao_ok_com_primeira_fala_parafraseada_e_gancho_na_ultima_frase():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
        # 3 dos 4 tokens de abre_do_anterior: exatamente o piso de 60%.
        primeira="THE CORRAL GATE held me. I answered the recorder.",
        ultima="At the next bend he slows down. THE RECORDER ASKS WHO IS DRIVING?",
    )
    assert seriado.checar_coesao(roteiro, ANTERIOR) == []


def test_falha_se_primeira_fala_nao_abre_com_abre_do_anterior():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
        primeira="I keep driving alone tonight. I reached for the recorder.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert problemas == [
        "primeira fala não abre com abre_do_anterior (0 de 4 tokens)"]


def test_falha_se_primeira_fala_tem_menos_de_60_pct_dos_tokens():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
        primeira="The corral gate stayed shut. I reached for the recorder.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert problemas == [
        "primeira fala não abre com abre_do_anterior (2 de 4 tokens)"]


def test_falha_se_gancho_so_esta_no_meio_da_ultima_fala():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
        ultima="The recorder asks who is driving. Then the rain returns to the road.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert problemas == [
        "última frase não fecha com gancho_proximo (0 de 3 tokens)"]


def test_falha_se_gancho_tem_menos_de_60_pct_dos_tokens_na_ultima_frase():
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving tonight.",
        ultima="At the next bend, the recorder asks about the weather.",
    )
    problemas = seriado.checar_coesao(roteiro, ANTERIOR)
    assert problemas == [
        "última frase não fecha com gancho_proximo (2 de 4 tokens)"]


def test_campo_sem_tokens_nao_duplica_a_mensagem_da_fala():
    abre_vazio = _roteiro(
        "The the the the",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
    )
    problemas = seriado.checar_coesao(abre_vazio, ANTERIOR)
    assert problemas == [
        "abre_do_anterior sem 2 tokens do final do capitulo anterior"]

    gancho_vazio = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The them who is",
    )
    problemas = seriado.checar_coesao(gancho_vazio, ANTERIOR)
    assert problemas == ["gancho_proximo sem 2 tokens da ultima fala"]


def test_primeira_e_ultima_fala_pulam_cenas_sem_fala():
    roteiro = {"cenas": [{"fala": "  "}, {"fala": " First line. "},
                         {"fala": "Second line."}, {"fala": ""}]}
    assert seriado._primeira_fala(roteiro) == "First line."
    assert seriado._ultima_fala(roteiro) == "Second line."


def test_ultima_frase_ignora_trechos_vazios_e_termina_sem_pontuacao():
    assert seriado._ultima_frase("One. Two! Three?") == "Three"
    assert seriado._ultima_frase("No final punctuation") == "No final punctuation"


def test_contexto_contem_as_regras_do_seriado(tmp_path, monkeypatch):
    (tmp_path / "README.md").write_text("BIBLE\n", encoding="utf-8")
    (tmp_path / "s01e15.md").write_text(
        "Status: no ar.\n\n# S01E15\n\nThe last spoken hook.\n", encoding="utf-8")
    (tmp_path / "s01e16.md").write_text(
        "Status: proximo.\n\n# S01E16\n\nDraft outline.\n", encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_PLANO_TEMPORADA", str(tmp_path / "sem-plano.json"))
    anterior = temporada.Episodio(
        1, 15, "s01e15", "no ar.", temporada.NO_AR,
        (tmp_path / "s01e15.md").read_text(encoding="utf-8"),
        str(tmp_path / "s01e15.md"))
    episodio = temporada.Episodio(
        1, 16, "s01e16", "proximo.", temporada.PROXIMO,
        (tmp_path / "s01e16.md").read_text(encoding="utf-8"),
        str(tmp_path / "s01e16.md"))

    ctx = temporada.contexto([anterior, episodio], episodio)

    assert "SERIAL" in ctx or "next chapter" in ctx
    assert seriado.REGRAS_SERIADO in ctx
    assert '"abre_do_anterior"' in ctx
    assert '"fio_que_avanca"' in ctx
    assert '"gancho_proximo"' in ctx


def test_coesao_ignora_bloco_json_dos_gates_no_fim_do_anterior():
    cauda_json = " ".join(["metadados", "escolhas", "criativas", "ritmo", "persona"] * 25)
    anterior_com_gates = (
        f"{ANTERIOR}\n\n## Roteiro dos gates\n\n### Cena 7\n"
        "```en\nBefore dawn he whispered about the corral gate and the shadow.\n```\n\n"
        f"```json\n{{\"escolhas_criativas\": \"{cauda_json}\"}}\n```\n"
    )
    roteiro = _roteiro(
        "The shadow at the corral gate answered.",
        "The driver follows the river road.",
        "The recorder asks who is driving.",
    )
    assert seriado.checar_coesao(roteiro, anterior_com_gates) == []
