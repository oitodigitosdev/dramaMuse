"""Roteiro modelado a partir de um viral: selecao, trocas de nome e cartela.

Tudo offline: o LLM e falso, o storyboard e a transcricao vem das fixtures reais
do La Tunda e a midia pesada fica no teste slow.
"""
import json
import os
import sys
from pathlib import Path

import pytest

from dramamuse import (capa, cli, llm, minimax, modelado, musica, pipeline,
                       recuperacao, referencias, render, temas, tts)

FIXTURES = Path(__file__).parent / "fixtures" / "referencias"
ID_TUNDA = "7705604752825928991"


def _transcricao() -> str:
    dados = json.loads((FIXTURES / "treg_tiktok_transcricao.json").read_text(encoding="utf-8"))
    return dados["output"]["data"]["transcript"]


def _frases() -> list[dict]:
    return referencias.parse_vtt(_transcricao())


def _storyboard_bruto():
    return json.loads((FIXTURES / "gemini_storyboard.json").read_text(encoding="utf-8"))


def _candidato(identificador: str) -> dict:
    dados = (FIXTURES / "treg_tiktok_busca.json").read_text(encoding="utf-8")
    return next(c for c in referencias.parse_busca(dados) if c["id"] == identificador)


def _criar_referencia(raiz, identificador: str, *, views=None, publicado_em=None,
                      narrador=False, frases=None, storyboard=None, descricao=None,
                      duracao_s=None) -> Path:
    pasta = Path(raiz) / "referencias" / identificador
    pasta.mkdir(parents=True, exist_ok=True)
    candidato = _candidato(identificador) if identificador == ID_TUNDA else {}
    meta = {
        "id": identificador,
        "plataforma": "tiktok",
        "autor": candidato.get("autor", "autor-teste"),
        "url": candidato.get("url", f"https://example.invalid/video/{identificador}"),
        "views": candidato.get("views", 1000) if views is None else views,
        "duracao_s": duracao_s or candidato.get("duracao_s", 103.68),
        "publicado_em": publicado_em or candidato.get("publicado_em", "2026-01-01"),
        "descricao": descricao if descricao is not None else candidato.get("descricao", ""),
        "coletado_em": "2026-11-19T00:00:00+00:00",
    }
    storyboard = (storyboard if storyboard is not None
                  else referencias.normalizar_storyboard(_storyboard_bruto(), meta["duracao_s"]))
    storyboard = dict(storyboard)
    storyboard["narrador_em_camera"] = narrador
    (pasta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (pasta / "transcricao.vtt").write_text(_transcricao(), encoding="utf-8")
    (pasta / "frases.json").write_text(json.dumps(frases or _frases()), encoding="utf-8")
    (pasta / "storyboard.json").write_text(json.dumps(storyboard), encoding="utf-8")
    return pasta


def _referencia(raiz, identificador: str) -> dict:
    return next(ref for ref in referencias.listar(str(raiz)) if ref["id"] == identificador)


# --- base de nomes -----------------------------------------------------------

def test_base_de_nomes_tem_as_culturas_e_vinte_por_genero():
    base = modelado.base_de_nomes()
    assert set(base) == {
        "filipina", "indonesia_javanesa", "japonesa", "mexicana", "equatoriana",
        "brasileira", "americana", "britanica", "romena", "india", "malaia",
        "chilena", "coreana", "chinesa", "nigeriana", "tailandesa", "generica"}
    for cultura in base.values():
        assert len(cultura["masculino"]) == 20
        assert len(cultura["feminino"]) == 20
        assert len(set(cultura["masculino"])) == 20
        assert len(set(cultura["feminino"])) == 20
    assert "Harjo" in base["indonesia_javanesa"]["masculino"]


def test_toda_cultura_da_base_tem_adjetivo_em_ingles():
    assert set(modelado.ADJETIVOS_CULTURA) >= set(modelado.base_de_nomes())
    assert modelado.ADJETIVOS_CULTURA["tailandesa"] == "Thai"
    assert modelado.ADJETIVOS_CULTURA["generica"] is None


# --- selecao -----------------------------------------------------------------

def test_escolher_referencia_ordena_views_e_publicado_e_pula_narrador(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "antiga", views=100, publicado_em="2026-01-01")
    _criar_referencia(raiz, "recente", views=100, publicado_em="2026-04-01")
    _criar_referencia(raiz, "popular", views=900, publicado_em="2026-02-01")
    _criar_referencia(raiz, "narrador", views=9999, publicado_em="2026-05-01",
                      narrador=True)
    out = tmp_path / "out"

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "popular"
    (out / "ep1").mkdir(parents=True)
    (out / "ep1" / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "popular"}}), encoding="utf-8")
    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "recente"
    (out / "ep2").mkdir()
    (out / "ep2" / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "recente"}}), encoding="utf-8")
    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "antiga"
    assert modelado.escolher_referencia(str(raiz), str(out), preferida="popular") is None


FRASES_NEUTRAS = [
    {"inicio_s": 0.0, "fim_s": 3.0, "texto": "The road was empty that night."},
    {"inicio_s": 3.0, "fim_s": 6.0, "texto": "Nobody answered his call."},
    {"inicio_s": 6.0, "fim_s": 9.0, "texto": "The river kept moving."},
]


def _storyboard_neutro() -> dict:
    """Sem texto na tela: a lenda do candidato vem so da descricao do teste."""
    return {"tomadas": [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao",
         "assunto": "empty road at night", "enquadramento": "wide",
         "texto_tela": "", "prompt_imagem": "woodcut empty road"},
        {"inicio_s": 3.0, "fim_s": 6.0, "tipo": "ilustracao",
         "assunto": "closed wooden door", "enquadramento": "close",
         "texto_tela": "", "prompt_imagem": "woodcut closed door"},
        {"inicio_s": 6.0, "fim_s": 9.0, "tipo": "ilustracao",
         "assunto": "river under the moon", "enquadramento": "wide",
         "texto_tela": "", "prompt_imagem": "woodcut river"},
    ], "estilo": "woodcut", "narrador_em_camera": False}


def _gravar_roteiro(out, nome: str, titulo: str, falas: list[str],
                    referencia: str | None = None, mtime: float | None = None) -> None:
    pasta = Path(out) / nome
    pasta.mkdir(parents=True, exist_ok=True)
    roteiro = {"titulo": titulo, "cenas": [{"fala": fala} for fala in falas]}
    if referencia is not None:
        roteiro["referencia"] = {"id": referencia}
    caminho = pasta / "roteiro.json"
    caminho.write_text(json.dumps(roteiro, ensure_ascii=False), encoding="utf-8")
    if mtime is not None:
        os.utime(caminho, (mtime, mtime))


def _candidata_da_lenda(raiz, identificador: str, lenda: str, views: int,
                        duracao_s: float | None = None) -> None:
    _criar_referencia(raiz, identificador, views=views, descricao=lenda,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro(),
                      duracao_s=duracao_s)


def test_escolher_referencia_prefere_viral_curto_a_popular_longo(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "longa-popular", views=9000, duracao_s=120.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())
    _criar_referencia(raiz, "curta", views=100, duracao_s=60.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())

    assert modelado.escolher_referencia(
        str(raiz), str(tmp_path / "out"))["id"] == "curta"


def test_escolher_referencia_sem_curta_escolhe_a_longa_mais_vista(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "longa-popular", views=9000, duracao_s=120.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())
    _criar_referencia(raiz, "longa-fraca", views=100, duracao_s=90.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())

    assert modelado.escolher_referencia(
        str(raiz), str(tmp_path / "out"))["id"] == "longa-popular"


def test_lenda_recente_continua_acima_da_duracao(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "curta-repetida", "El Silbón whistles on the plains",
                        9000, duracao_s=55.0)
    _candidata_da_lenda(raiz, "longa-nova", "La Llorona cries by the river",
                        100, duracao_s=120.0)
    out = tmp_path / "out"
    _gravar_roteiro(out, "avulso-2026-11-19", "The Whistler on the Plains Road",
                    ["El Silbón followed him home."], mtime=1000)

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "longa-nova"


def test_retomada_preferida_longa_continua_gravada(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "gravada-longa", views=100, duracao_s=120.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())
    _criar_referencia(raiz, "curta-popular", views=9000, duracao_s=50.0,
                      frases=FRASES_NEUTRAS, storyboard=_storyboard_neutro())

    assert modelado.escolher_referencia(
        str(raiz), str(tmp_path / "out"), preferida="gravada-longa")["id"] == "gravada-longa"


def test_referencia_de_lenda_recente_fica_para_tras(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon-popular", "El Silbón whistles on the plains", 9000)
    _candidata_da_lenda(raiz, "llorona", "La Llorona cries by the river", 100)
    out = tmp_path / "out"
    _gravar_roteiro(out, "avulso-2026-11-19", "The Whistler on the Plains Road",
                    ["El Silbón followed him home."], mtime=1000)

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "llorona"


def test_todas_as_referencias_repetindo_lenda_escolhe_a_melhor_e_avisa(
        tmp_path, capsys):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon-popular", "El Silbón whistles on the plains", 9000)
    _candidata_da_lenda(raiz, "silbon-fraco", "El Silbón is still out there", 100)
    out = tmp_path / "out"
    _gravar_roteiro(out, "avulso-2026-11-19", "The Whistler on the Plains Road",
                    ["El Silbón followed him home."], mtime=1000)

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "silbon-popular"
    assert ("aviso: todas as referencias repetem lenda recente (silbon)"
            in capsys.readouterr().out)


def test_lenda_fora_da_janela_dos_seis_episodios_nao_bloqueia(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon", "El Silbón whistles on the plains", 100)
    _candidata_da_lenda(raiz, "llorona", "La Llorona cries by the river", 9000)
    out = tmp_path / "out"
    _gravar_roteiro(out, "avulso-antigo", "The Whistler on the Plains Road",
                    ["El Silbón followed him home."], mtime=1000)
    for indice in range(6):
        _gravar_roteiro(out, f"avulso-llorona-{indice}", "The Crying Woman",
                        ["La Llorona cries by the river."], mtime=2000 + indice)

    # La Llorona e a lenda recente e cede lugar; El Silbon so aparece no
    # episodio mais antigo, fora da janela, e por isso nao bloqueia.
    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "silbon"


def test_retomada_mantem_a_referencia_gravada_mesmo_repetindo_lenda(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon", "El Silbón whistles on the plains", 100)
    _candidata_da_lenda(raiz, "llorona", "La Llorona cries by the river", 9000)
    out = tmp_path / "out"
    _gravar_roteiro(out, "avulso-2026-11-19", "The Whistler on the Plains Road",
                    ["El Silbón followed him home."], mtime=1000)
    _gravar_roteiro(out, "avulso-2026-11-20", "The Whistler Comes Back",
                    ["El Silbón followed him home."], mtime=2000)
    _gravar_roteiro(out, "ep-retomada", "The Night of the Whistler",
                    ["He heard the whistle again."], referencia="silbon", mtime=3000)

    assert (modelado.escolher_referencia(str(raiz), str(out), tema="ep-retomada")["id"]
            == "silbon")


def test_escolher_referencia_pula_recusa_persistente(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "recusada", views=900, publicado_em="2026-02-01")
    _criar_referencia(raiz, "seguinte", views=100, publicado_em="2026-01-01")
    out = tmp_path / "out"
    ref = _referencia(raiz, "recusada")

    assert modelado.recusa_salva(ref) is None
    modelado.recusar_referencia(ref, 7.2, "gancho fraco", tema="ep-1")

    recusa = modelado.recusa_salva(ref)
    assert recusa["referencia_id"] == "recusada"
    assert recusa["nota"] == 7.2
    assert recusa["motivo"] == "gancho fraco"
    assert recusa["tema"] == "ep-1"
    assert recusa["data"].endswith("+00:00")
    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "seguinte"
    assert modelado.escolher_referencia(str(raiz), str(out),
                                        preferida="recusada") is None
    assert modelado.escolher_referencia(str(raiz), str(out),
                                        tema="ep-1")["id"] == "seguinte"


def test_escolher_referencia_trata_recusa_ilegivel_como_recusa(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "quebrada", views=900)
    _criar_referencia(raiz, "seguinte", views=100)
    (raiz / "referencias" / "quebrada" / modelado.RECUSA_JSON).write_text(
        "{nao e json", encoding="utf-8")

    ref = _referencia(raiz, "quebrada")
    assert modelado.recusa_salva(ref) == {}
    assert modelado.escolher_referencia(str(raiz), str(tmp_path / "out"))["id"] == "seguinte"


def test_escolher_referencia_considera_staging_orfao_como_usado_e_retoma_dono(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-1", views=900)
    _criar_referencia(raiz, "viral-2", views=100)
    out = tmp_path / "out"
    staging = out / ".avulso-2026-09-25-manha.staging-abc123"
    staging.mkdir(parents=True)
    (staging / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "viral-1"}}), encoding="utf-8")

    assert (modelado.escolher_referencia(str(raiz), str(out),
                                         tema="avulso-2026-09-25-noite")["id"]
            == "viral-2")
    assert (modelado.escolher_referencia(str(raiz), str(out),
                                         tema="avulso-2026-09-25-manha")["id"]
            == "viral-1")


def test_escolher_referencia_alinha_retomada_com_pipeline_e_nao_colapsa_usados(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "ref-a", views=900)
    _criar_referencia(raiz, "ref-b", views=800)
    _criar_referencia(raiz, "ref-c", views=100)
    out = tmp_path / "out"
    destino = out / "ep-1"
    destino.mkdir(parents=True)
    (destino / "roteiro.json").write_text(
        json.dumps({"modo": "modelado", "titulo": "A", "cenas": [{"fala": "x"}],
                    "referencia": {"id": "ref-a"}}),
        encoding="utf-8",
    )
    (destino / "short.mp4").write_bytes(b"nao-verificado")
    staging = out / ".ep-1.staging-1"
    staging.mkdir(parents=True)
    (staging / "roteiro.json").write_text(
        json.dumps({"modo": "modelado", "titulo": "B", "cenas": [{"fala": "y"}],
                    "referencia": {"id": "ref-b"}}),
        encoding="utf-8",
    )
    recuperacao.salvar(str(staging), recuperacao.novo())

    assert pipeline.roteiro_salvo_na_retomada("ep-1", str(out))["referencia"]["id"] == "ref-b"
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-1")["id"] == "ref-b"
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-2")["id"] == "ref-c"

    # Quando o destino esta realmente pronto (publicado), o proprio episodio fica com ref-a,
    # mas outro episodio ainda considera ambas as referencias como usadas.
    (destino / "publicacao.json").write_text("{}", encoding="utf-8")
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-1")["id"] == "ref-a"
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-2")["id"] == "ref-c"


def test_escolher_referencia_conta_staging_vivo_travado_como_usado(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "ref-a", views=900)
    _criar_referencia(raiz, "ref-b", views=800)
    _criar_referencia(raiz, "ref-c", views=100)
    out = tmp_path / "out"
    destino = out / "ep-1"
    destino.mkdir(parents=True)
    (destino / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "ref-a"}}), encoding="utf-8")
    recuperacao.salvar(str(destino), recuperacao.novo())
    staging_vivo = out / ".ep-1.staging-vivo"
    staging_vivo.mkdir(parents=True)
    (staging_vivo / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "ref-b"}}), encoding="utf-8")

    fd = recuperacao.travar_staging(str(staging_vivo))
    try:
        assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-2")["id"] == "ref-c"
    finally:
        os.close(fd)


def test_escolher_referencia_varre_out_uma_unica_vez(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "ref-a", views=900)
    _criar_referencia(raiz, "ref-b", views=100)
    out = tmp_path / "out"
    _gravar_roteiro(out, "ep-1", "A", ["He heard a whistle."], referencia="ref-a")

    listdir_real = os.listdir
    varreduras = 0

    def contar_listdir(caminho="."):
        nonlocal varreduras
        if os.path.abspath(str(caminho)) == os.path.abspath(str(out)):
            varreduras += 1
        return listdir_real(caminho)

    monkeypatch.setattr(os, "listdir", contar_listdir)
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep-2")["id"] == "ref-b"
    assert varreduras == 1


def test_escolher_referencia_e_entidades_recentes_usam_slug_do_tema(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon", "El Silbón whistles on the plains", 900)
    _candidata_da_lenda(raiz, "llorona", "La Llorona cries by the river", 100)
    out = tmp_path / "out"
    _gravar_roteiro(out, "the-night-whistle", "The Night Whistle",
                    ["El Silbón whistled in the dark."], referencia="silbon", mtime=1000)

    assert modelado._entidades_recentes(
        str(out), modelado._varrer_out(str(out)), exceto="The Night Whistle") == set()
    assert (modelado.escolher_referencia(str(raiz), str(out),
                                         tema="The Night Whistle")["id"]
            == "silbon")


def test_episodio_dry_run_nao_consome_referencia(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "popular", views=900)
    _criar_referencia(raiz, "outra", views=100)
    out = tmp_path / "out"
    pasta = out / "ep-dry"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(
        json.dumps({
            "referencia": {"id": "popular"},
            "jev": {"vinculo": {"origem": "dry-run"}},
        }),
        encoding="utf-8",
    )

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "popular"


def test_escolher_referencia_pula_viral_so_com_chamada_do_criador(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(
        raiz, "so-cta", views=900,
        frases=[{"inicio_s": 0.0, "fim_s": 5.0,
                 "texto": "Comment your country name and follow me for part 2!"}],
    )
    _criar_referencia(raiz, "com-historia", views=100)
    out = tmp_path / "out"

    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "com-historia"
    assert modelado.escolher_referencia(str(raiz), str(out), preferida="so-cta") is None


def test_entidades_recentes_inclui_descricao_da_referencia_e_hashtags(tmp_path):
    raiz = tmp_path / "dados"
    _candidata_da_lenda(raiz, "silbon", "El Silbón whistles on the plains", 900)
    _candidata_da_lenda(raiz, "llorona", "La Llorona cries by the river", 100)
    out = tmp_path / "out"
    pasta = out / "ep-desc"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(
        json.dumps({
            "titulo": "The Midnight Whistle",
            "cenas": [{"fala": "He heard a distant whistle in the dark."}],
            "referencia": {"id": "outra-antiga",
                           "descricao": "The legend of El Silbón on the plains"},
        }),
        encoding="utf-8",
    )

    assert "silbon" in modelado._entidades_recentes(
        str(out), modelado._varrer_out(str(out)))
    assert modelado.escolher_referencia(str(raiz), str(out))["id"] == "llorona"

    out_tags = tmp_path / "out-tags"
    pasta_tag = out_tags / "ep-tag"
    pasta_tag.mkdir(parents=True)
    (pasta_tag / "roteiro.json").write_text(
        json.dumps({
            "titulo": "The Black Rider",
            "cenas": [{"fala": "A rider waited at the crossroads."}],
            "metadados": {"hashtags": ["#LegendsInInk", "#CharroNegro"]},
        }),
        encoding="utf-8",
    )
    assert "charro negro" in modelado._entidades_recentes(
        str(out_tags), modelado._varrer_out(str(out_tags)))


def test_escolher_referencia_filtra_duracao_efetiva_string_e_none(tmp_path):
    raiz = tmp_path / "dados"
    pasta_str = _criar_referencia(raiz, "longo-str", views=900, duracao_s=180.0)
    meta_str = json.loads((pasta_str / "meta.json").read_text(encoding="utf-8"))
    meta_str["duracao_s"] = "180"
    (pasta_str / "meta.json").write_text(json.dumps(meta_str), encoding="utf-8")
    pasta_none = _criar_referencia(
        raiz, "longo-none", views=800, duracao_s=160.0,
        frases=[{"inicio_s": 0.0, "fim_s": 80.0, "texto": "He walked into the dark woods."},
                {"inicio_s": 80.0, "fim_s": 160.0, "texto": "The shadows closed behind him."}],
        storyboard={"tomadas": [
            {"inicio_s": 0.0, "fim_s": 50.0, "tipo": "ilustracao",
             "assunto": "woods", "enquadramento": "wide", "texto_tela": "",
             "prompt_imagem": "dark woods"},
            {"inicio_s": 50.0, "fim_s": 100.0, "tipo": "ilustracao",
             "assunto": "path", "enquadramento": "medium", "texto_tela": "",
             "prompt_imagem": "misty path"},
            {"inicio_s": 100.0, "fim_s": 150.0, "tipo": "ilustracao",
             "assunto": "shadow", "enquadramento": "close", "texto_tela": "",
             "prompt_imagem": "dark shadow"},
        ], "estilo": "", "narrador_em_camera": False},
    )
    meta_none = json.loads((pasta_none / "meta.json").read_text(encoding="utf-8"))
    meta_none["duracao_s"] = None
    (pasta_none / "meta.json").write_text(json.dumps(meta_none), encoding="utf-8")
    _criar_referencia(raiz, "curto", views=100)

    assert modelado.escolher_referencia(str(raiz), str(tmp_path / "out"))["id"] == "curto"


# --- montagem do roteiro -----------------------------------------------------

def test_montar_roteiro_do_viral_preserva_a_transcricao(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA, views=1234)
    ref = _referencia(raiz, ID_TUNDA)
    roteiro = modelado.montar_roteiro(ref, [])

    assert roteiro["modo"] == "modelado"
    assert roteiro["referencia"] == {
        "id": ID_TUNDA, "url": ref["url"], "autor": ref["autor"], "views": 1234,
        "descricao": ref["descricao"]}
    assert roteiro["humor_bgm"] in musica.HUMORES
    assert 2 <= roteiro["cena_virada"] <= len(roteiro["cenas"])

    frases = modelado.frases_da_referencia(ref)
    grupos = modelado._grupos_de_frases(frases)
    assert [cena["fala"] for cena in roteiro["cenas"]] == [
        " ".join(frase["texto"] for frase in grupo) for grupo in grupos]
    for grupo in grupos[:-1]:
        assert sum(frase["fim_s"] - frase["inicio_s"] for frase in grupo) >= 6.0
    assert roteiro["cenas"][-1]["estilo_voz"] == modelado.ESTILO_VOZ_FINAL
    assert all(cena["estilo_voz"] == modelado.ESTILO_VOZ
               for cena in roteiro["cenas"][:-1])

    assert roteiro["gancho_tela"]["texto"] == "In Ecuador, if your mother calls you"
    assert len(roteiro["gancho_tela"]["texto"]) <= modelado.CAPA_MAX_CARACTERES
    assert roteiro["gancho_tela"]["politica_capa"] == modelado.POLITICA_CAPA
    capa.layout_titulo(roteiro["gancho_tela"]["texto"])
    assert not modelado.termina_em_palavra_funcional(roteiro["gancho_tela"]["texto"])
    assert roteiro["gancho_tela"]["imagem_frame0"]
    assert 3 <= len(roteiro["metadados"]["hashtags"]) <= 5
    assert len(roteiro["metadados"]["titulo_post"]) <= 100
    assert "s0" not in roteiro["metadados"]["titulo_post"].lower()
    assert modelado.conferir_literal(ref, roteiro) is None


def test_montar_roteiro_imagens_seguem_as_tomadas_sobrepostas(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    ref = _referencia(raiz, ID_TUNDA)
    roteiro = modelado.montar_roteiro(ref, [])
    storyboard = modelado.storyboard_da_referencia(ref)
    tomadas = sorted(storyboard["tomadas"], key=lambda tomada: tomada["inicio_s"])
    grupos = modelado._grupos_de_frases(modelado.frases_da_referencia(ref))

    for cena, grupo in zip(roteiro["cenas"], grupos, strict=True):
        inicio, fim = grupo[0]["inicio_s"], grupo[-1]["fim_s"]
        duracao = fim - inicio
        selecionadas = [tomada for tomada in tomadas
                        if tomada["inicio_s"] < fim and tomada["fim_s"] > inicio]
        esperadas = []
        for indice, tomada in enumerate(selecionadas):
            ancora = 0.0 if indice == 0 else (tomada["inicio_s"] - inicio) / duracao
            if indice > 0 and ancora >= modelado.ANCORA_MAX:
                continue
            if esperadas and ancora <= esperadas[-1][0]:
                continue
            esperadas.append((ancora, tomada))
        assert len(cena["imagens"]) == len(esperadas)
        ancoras = [imagem["ancora"] for imagem in cena["imagens"]]
        assert ancoras[0] == 0.0
        assert all(b > a for a, b in zip(ancoras, ancoras[1:], strict=False))
        assert all(0.0 <= ancora < 1.0 for ancora in ancoras)
        for imagem, (ancora, tomada) in zip(cena["imagens"], esperadas, strict=True):
            assert imagem["ancora"] == pytest.approx(ancora)
            assert imagem["personagens"] == ""
            assert imagem["enquadramento"] == tomada["enquadramento"]
            if tomada["tipo"].startswith("cartela"):
                assert imagem["tipo"] == "cartela"
                assert imagem["texto"] == tomada["texto_tela"]
                assert imagem["descricao"].endswith(modelado.SUFIXO_IMAGEM)
                assert "negativo" not in imagem
            else:
                assert imagem["descricao"] == (
                    tomada["prompt_imagem"].rstrip(".") + modelado.SUFIXO_IMAGEM)
                assert imagem["negativo"] == modelado.NEGATIVO_IMAGEM


def test_montar_roteiro_com_troca_de_nome_e_conferir_literal(tmp_path):
    raiz = tmp_path / "dados"
    frases = [
        {"inicio_s": 0.0, "fim_s": 3.0,
         "texto": "My neighbor Pak Harjo warned us about the forest."},
        {"inicio_s": 3.2, "fim_s": 7.2,
         "texto": "He said the old woman calls his name every night."},
    ]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao", "assunto": "a village",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a village at night in woodcut"},
        {"inicio_s": 3.0, "fim_s": 5.0, "tipo": "ilustracao", "assunto": "an old woman",
         "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "an old woman among trees in woodcut"},
        {"inicio_s": 5.0, "fim_s": 8.0, "tipo": "ilustracao", "assunto": "a path",
         "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "a dark path in woodcut"},
    ]
    _criar_referencia(raiz, "custom", frases=frases, duracao_s=8.0,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False})
    ref = _referencia(raiz, "custom")

    roteiro = modelado.montar_roteiro(ref, [{"de": "Harjo", "para": "Sutrisno"}])
    assert "Pak Sutrisno" in roteiro["cenas"][0]["fala"]
    assert "Harjo" not in roteiro["cenas"][0]["fala"]
    assert roteiro["trocas_de_nome"] == [{"de": "Harjo", "para": "Sutrisno"}]
    assert modelado.conferir_literal(ref, roteiro) is None

    roteiro["cenas"][0]["fala"] += " extra"
    with pytest.raises(ValueError, match="literal"):
        modelado.conferir_literal(ref, roteiro)


ID_TAYAO = "7536047076141010198"


def _criar_viral_do_tayao(raiz) -> dict:
    frases = [
        {"inicio_s": 0.0, "fim_s": 4.0,
         "texto": "In the province, people whisper about the Tayao kin,"},
        {"inicio_s": 4.0, "fim_s": 8.0,
         "texto": "and the Taio King will make sure you join her beneath the "
                  "current forever."},
    ]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 2.0, "tipo": "ilustracao", "assunto": "a village",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a village at night in woodcut"},
        {"inicio_s": 2.0, "fim_s": 4.0, "tipo": "ilustracao", "assunto": "a current",
         "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a dark current at night in woodcut"},
        {"inicio_s": 4.0, "fim_s": 8.0, "tipo": "text_card", "assunto": "a title card",
         "enquadramento": "close", "texto_tela": "TEYAU KIN",
         "prompt_imagem": "on-screen text card: TEYAU KIN"},
    ]
    _criar_referencia(raiz, ID_TAYAO, frases=frases, duracao_s=8.0,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False},
                      descricao="TEYAU KIN #folklore")
    return _referencia(raiz, ID_TAYAO)


def _criar_viral_do_silbon(raiz) -> dict:
    frases = [{"inicio_s": 0.0, "fim_s": 9.0,
               "texto": "They say El Cibón walks the river at night. Mateo saw him."}]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao", "assunto": "a river",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a river at night in woodcut"},
        {"inicio_s": 3.0, "fim_s": 6.0, "tipo": "ilustracao", "assunto": "a shadow",
         "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "a shadow by the river in woodcut"},
        {"inicio_s": 6.0, "fim_s": 9.0, "tipo": "ilustracao", "assunto": "a man",
         "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a man alone at night in woodcut"},
    ]
    _criar_referencia(raiz, "silbon", frases=frases, duracao_s=9.0,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False},
                      descricao="EL SILBÓN")
    return _referencia(raiz, "silbon")


def _fala_do_roteiro(roteiro: dict) -> str:
    return " ".join(cena["fala"] for cena in roteiro["cenas"])


def test_grafia_em_caixa_alta_e_variante_da_legenda_viram_um_nome_so(tmp_path, monkeypatch):
    """Caso real do avulso-2026-11-21-manha: 'Tayao kin' e 'Taio King' no mesmo viral."""
    ref = _criar_viral_do_tayao(tmp_path / "dados")
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: (
        '{"cultura": "generica", "nomes_inventados": [], "grafias": ['
        '{"errado": "Tayao kin", "certo": "TEYAU KIN"}]}'))
    trocas = modelado.trocas_de_nome(
        modelado.texto_da_referencia(ref), False, referencia_id=ID_TAYAO,
        evidencia=modelado.evidencia_da_referencia(ref))
    assert trocas == [{"de": "Tayao kin", "para": "TEYAU KIN"}]

    roteiro = modelado.montar_roteiro(ref, trocas)
    fala = _fala_do_roteiro(roteiro)
    assert fala.count("Teyau Kin") == 2
    for proibido in ("Taio King", "Tayao kin", "TEYAU KIN"):
        assert proibido not in fala
    assert {"de": "Taio King", "para": "Teyau Kin"} in roteiro["trocas_de_nome"]
    assert modelado.conferir_literal(ref, roteiro) is None


def test_trocas_json_gravado_recebe_caixa_e_variantes_na_retomada(tmp_path):
    ref = _criar_viral_do_tayao(tmp_path / "dados")
    (Path(ref["pasta"]) / "trocas.json").write_text(json.dumps(
        {"cultura": "generica",
         "trocas": [{"de": "Tayao kin", "para": "TEYAU KIN"}]}), encoding="utf-8")

    salvas = modelado.trocas_salvas(ref, lambda: pytest.fail("chamou o LLM de novo"))
    roteiro = modelado.montar_roteiro(ref, salvas["trocas"], cultura=salvas["cultura"])
    fala = _fala_do_roteiro(roteiro)
    assert fala.count("Teyau Kin") == 2
    for proibido in ("Taio King", "Tayao kin", "TEYAU KIN"):
        assert proibido not in fala
    assert modelado.conferir_literal(ref, roteiro) is None


def test_grafia_em_caixa_alta_vira_title_case_sem_tocar_the_river_nem_outro_nome(tmp_path):
    ref = _criar_viral_do_silbon(tmp_path / "dados")

    roteiro = modelado.montar_roteiro(ref, [{"de": "El Cibón", "para": "EL SILBÓN"}])
    fala = _fala_do_roteiro(roteiro)
    assert "El Silbón" in fala
    assert "EL SILBÓN" not in fala
    assert "the river" in fala
    assert "Mateo" in fala
    assert modelado.conferir_literal(ref, roteiro) is None


def _criar_viral_com_frases(raiz, identificador: str, frases: list[dict]) -> dict:
    duracao = frases[-1]["fim_s"]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": duracao / 2, "tipo": "ilustracao",
         "assunto": "a face", "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a face in the dark in woodcut"},
        {"inicio_s": duracao / 2, "fim_s": duracao - 0.5, "tipo": "ilustracao",
         "assunto": "a shadow", "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a shadow on the wall in woodcut"},
        {"inicio_s": duracao - 0.5, "fim_s": duracao, "tipo": "ilustracao",
         "assunto": "a road", "enquadramento": "close", "texto_tela": "",
         "prompt_imagem": "a road at night in woodcut"},
    ]
    _criar_referencia(raiz, identificador, frases=frases, duracao_s=duracao,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False})
    return _referencia(raiz, identificador)


def test_variante_de_uma_palavra_nao_troca_andrea(tmp_path):
    """'Andrea' (outra pessoa) nao vira 'Andres' so por parecer com o nome."""
    ref = _criar_viral_com_frases(tmp_path / "dados", "lalo", [
        {"inicio_s": 0.0, "fim_s": 2.0, "texto": "Lola told Lalo."},
        {"inicio_s": 2.0, "fim_s": 4.0, "texto": "Andrea ran."},
        {"inicio_s": 4.0, "fim_s": 6.0, "texto": "Later Lalo slept."},
    ])

    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}])
    fala = _fala_do_roteiro(roteiro)
    assert "Andrea ran." in fala
    assert "Andres ran." not in fala
    assert "Later Andres slept." in fala
    assert {"de": "Andrea", "para": "Andres"} not in roteiro["trocas_de_nome"]
    assert modelado.conferir_literal(ref, roteiro) is None


def test_variante_de_uma_palavra_nao_troca_mario_marie_nem_rose(tmp_path):
    """Mario, Marie e Rose sao pessoas/palavras diferentes de Maria; nenhuma vira Rosa."""
    ref = _criar_viral_com_frases(tmp_path / "dados", "maria", [
        {"inicio_s": 0.0, "fim_s": 2.0, "texto": "Mario and Maria."},
        {"inicio_s": 2.0, "fim_s": 4.0, "texto": "Marie came."},
        {"inicio_s": 4.0, "fim_s": 6.0, "texto": "Rose bloomed."},
    ])

    roteiro = modelado.montar_roteiro(ref, [{"de": "Maria", "para": "Rosa"}])
    fala = _fala_do_roteiro(roteiro)
    assert "Mario and Rosa." in fala
    assert "Marie came." in fala
    assert "Rose bloomed." in fala
    for outra in ("Mario", "Marie", "Rose"):
        assert {"de": outra, "para": "Rosa"} not in roteiro["trocas_de_nome"]
    assert modelado.conferir_literal(ref, roteiro) is None


def test_lallo_ainda_vira_andres_quando_de_e_lalo(tmp_path):
    """Variante real da legenda (0,89 com o `de`) continua virando o nome final."""
    ref = _criar_viral_com_frases(tmp_path / "dados", "lallo", [
        {"inicio_s": 0.0, "fim_s": 2.0, "texto": "Lallo ran."},
        {"inicio_s": 2.0, "fim_s": 4.0, "texto": "Lalo slept."},
        {"inicio_s": 4.0, "fim_s": 6.0, "texto": "The door closed."},
    ])

    roteiro = modelado.montar_roteiro(ref, [{"de": "Lalo", "para": "Andres"}])
    fala = _fala_do_roteiro(roteiro)
    assert "Andres ran." in fala
    assert "Andres slept." in fala
    assert "Lallo" not in fala
    assert {"de": "Lallo", "para": "Andres"} in roteiro["trocas_de_nome"]
    assert modelado.conferir_literal(ref, roteiro) is None


def test_cli_modelar_imprime_as_trocas_efetivas(tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_viral_do_tayao(raiz)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: (
        '{"cultura": "generica", "nomes_inventados": [], "grafias": ['
        '{"errado": "Tayao kin", "certo": "TEYAU KIN"}]}'))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *args, **kwargs: chamadas.append((args, kwargs)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-tayao", "--out",
                       str(tmp_path / "out")])

    saida = capsys.readouterr().out
    assert "nome trocado: Tayao kin -> Teyau Kin" in saida
    assert "nome trocado: Taio King -> Teyau Kin" in saida
    assert "TEYAU KIN" not in saida
    assert _fala_do_roteiro(chamadas[0][1]["roteiro_avulso"]).count("Teyau Kin") == 2


def test_montar_roteiro_com_cultura_qualifica_as_imagens(tmp_path):
    raiz = tmp_path / "dados"
    frases = [
        {"inicio_s": 0.0, "fim_s": 3.0, "texto": "In Thailand, if you come home."},
        {"inicio_s": 3.0, "fim_s": 7.0, "texto": "They call her Mae Nak."},
    ]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao", "assunto": "a house",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a wooden house at night"},
        {"inicio_s": 3.0, "fim_s": 5.0, "tipo": "cartela_texto", "assunto": "title card",
         "enquadramento": "close", "texto_tela": "MAE NAK",
         "prompt_imagem": "on-screen text card: MAE NAK"},
        {"inicio_s": 5.0, "fim_s": 7.0, "tipo": "ilustracao", "assunto": "a woman",
         "enquadramento": "medium", "texto_tela": "",
         "prompt_imagem": "a young woman by the river"},
    ]
    _criar_referencia(raiz, "tailandes", frases=frases, duracao_s=7.0,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False})
    ref = _referencia(raiz, "tailandes")

    roteiro = modelado.montar_roteiro(ref, [], cultura="tailandesa")
    assert roteiro["cultura"] == "tailandesa"
    imagens = [imagem for cena in roteiro["cenas"] for imagem in cena["imagens"]]
    ilustracao = next(imagem for imagem in imagens if imagem.get("tipo") != "cartela")
    cartela = next(imagem for imagem in imagens if imagem.get("tipo") == "cartela")
    assert ilustracao["descricao"] == (
        "a wooden house at night, Thai people and setting" + modelado.SUFIXO_IMAGEM)
    assert "Thai people and setting" not in cartela["descricao"]
    assert roteiro["gancho_tela"]["imagem_frame0"] == (
        "a wooden house at night, Thai people and setting")


# --- chamada do criador ------------------------------------------------------

FRASES_COM_CTA_NO_FIM = [
    {"inicio_s": 0.0, "fim_s": 5.0, "texto": "The woman walked to the river."},
    {"inicio_s": 5.0, "fim_s": 10.0, "texto": "She heard a voice behind her."},
    {"inicio_s": 10.0, "fim_s": 15.0,
     "texto": "no matter how familiar the voice sounds."},
    {"inicio_s": 15.0, "fim_s": 20.0, "texto": "Because if you do,"},
    {"inicio_s": 20.0, "fim_s": 25.0,
     "texto": "the Taio King will make sure you join her beneath the current forever."},
    {"inicio_s": 25.0, "fim_s": 27.0, "texto": "Which country are you from?"},
    {"inicio_s": 27.0, "fim_s": 29.0, "texto": "Comment your country name"},
    {"inicio_s": 29.0, "fim_s": 32.0,
     "texto": "and I will make next video about your country."},
]


def _referencia_com_frases(tmp_path, frases, identificador="viral-cta"):
    fim = frases[-1]["fim_s"]
    cortes = [0.0, fim / 3, 2 * fim / 3, fim]
    tomadas = [
        {"inicio_s": cortes[i], "fim_s": cortes[i + 1], "tipo": "ilustracao",
         "assunto": assunto, "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": f"{assunto} in woodcut"}
        for i, assunto in enumerate(("a dark river", "a woman at night", "the water"))
    ]
    _criar_referencia(tmp_path / "dados", identificador, frases=frases, duracao_s=fim,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False})
    return _referencia(tmp_path / "dados", identificador)


def test_cta_no_fim_do_viral_nao_entra_na_fala(tmp_path):
    ref = _referencia_com_frases(tmp_path, FRASES_COM_CTA_NO_FIM)
    roteiro = modelado.montar_roteiro(ref, [])

    falas = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert roteiro["cenas"][-1]["fala"].endswith("beneath the current forever.")
    assert not modelado.CHAMADA_DO_CRIADOR.search(falas)
    assert modelado.conferir_literal(ref, roteiro) is None

    texto = modelado.texto_da_referencia(ref)
    assert texto.endswith("beneath the current forever.")
    assert "country name" not in texto


def test_cta_no_meio_da_historia_sai_e_a_historia_continua(tmp_path):
    frases = [
        {"inicio_s": 0.0, "fim_s": 5.0, "texto": "The priest walked to the river."},
        {"inicio_s": 5.0, "fim_s": 8.0, "texto": "Follow for part 2!"},
        {"inicio_s": 8.0, "fim_s": 13.0, "texto": "The water rose behind him."},
    ]
    ref = _referencia_com_frases(tmp_path, frases)

    assert [frase["texto"] for frase in modelado.frases_da_historia(ref)] == [
        "The priest walked to the river.", "The water rose behind him."]
    roteiro = modelado.montar_roteiro(ref, [])
    falas = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert "Follow" not in falas
    assert "The priest walked to the river." in falas
    assert "The water rose behind him." in falas
    assert modelado.conferir_literal(ref, roteiro) is None


def test_frases_da_historia_preserva_palavras_comuns(tmp_path):
    frases = [
        {"inicio_s": 0.0, "fim_s": 5.0, "texto": "She would follow the river."},
        {"inicio_s": 5.0, "fim_s": 10.0, "texto": "A comment from the priest."},
        {"inicio_s": 10.0, "fim_s": 15.0, "texto": "It followed her home."},
    ]
    ref = _referencia_com_frases(tmp_path, frases)
    assert [frase["texto"] for frase in modelado.frases_da_historia(ref)] == [
        "She would follow the river.", "A comment from the priest.",
        "It followed her home."]


def test_verificar_reprova_fala_com_chamada_do_criador():
    from dramamuse import verificar

    limpo = {"cenas": [{"fala": "The water rose behind him."}]}
    assert verificar._checar_fala_sem_chamada(limpo).ok

    sujo = {"cenas": [
        {"fala": "The water rose behind him."},
        {"fala": "Which country are you from? Comment your country name "
                 "and I will make next video about your country."},
    ]}
    check = verificar._checar_fala_sem_chamada(sujo)
    assert check.ok is False and check.estado == "FAIL"
    assert "cena 2" in check.valor
    assert "chamada do criador" in check.valor


def test_conferir_literal_recusa_roteiro_salvo_com_a_cta_antiga(tmp_path):
    ref = _referencia_com_frases(tmp_path, FRASES_COM_CTA_NO_FIM)
    roteiro = modelado.montar_roteiro(ref, [])
    roteiro["cenas"][-1]["fala"] += (
        " Which country are you from? Comment your country name "
        "and I will make next video about your country.")
    with pytest.raises(ValueError, match="chamada do criador"):
        modelado.conferir_literal(ref, roteiro)


# --- trocas de nome ----------------------------------------------------------

def test_cultura_e_trocas_devolve_a_cultura(monkeypatch):
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: (
        '{"cultura": "indonesia_javanesa", "nomes_inventados": ["Harjo"]}'))
    resultado = modelado.cultura_e_trocas(
        "My neighbor Pak Harjo warned us.", False, referencia_id="viral-1")
    assert resultado["cultura"] == "indonesia_javanesa"
    assert [troca["de"] for troca in resultado["trocas"]] == ["Harjo"]


def test_cultura_e_trocas_do_animado_instrui_o_narrador(monkeypatch):
    pedidos = []

    def completar(mensagens, **_kw):
        pedidos.append(mensagens[0]["content"])
        return '{"cultura": "indonesia_javanesa", "nomes_inventados": []}'

    monkeypatch.setattr(llm, "completar", completar)
    modelado.cultura_e_trocas("My name is Daniel. I worked at the mill.",
                              False, template_video="animado")
    assert modelado.INSTRUCAO_NARRADOR_ANIMADO in pedidos[0]
    assert "boy about 10 years old" in pedidos[0]

    modelado.cultura_e_trocas("My name is Daniel. I worked at the mill.",
                              False, template_video="dossie")
    assert modelado.INSTRUCAO_NARRADOR_ANIMADO not in pedidos[1]


def _roteiro_com_fala_adulta() -> dict:
    return {"modo": "modelado", "trocas_de_nome": [], "cenas": [
        {"fala": "My wife called me from the basement while I was at work.",
         "estilo_voz": "x", "imagens": []},
        {"fala": "I ran home but the door was open.",
         "estilo_voz": "x", "imagens": []},
    ]}


def test_marcas_de_adulto_pega_variacoes_de_caixa_e_limite_de_palavra():
    # Marcas no inicio da frase (antes invisiveis sem IGNORECASE).
    assert modelado.marcas_de_adulto("My wife called me from the basement while I was at work.")
    assert modelado.marcas_de_adulto("My boss called me at midnight.")
    assert modelado.marcas_de_adulto("I drove to the old mill alone.")
    assert modelado.marcas_de_adulto(
        "I drove to the mortgage office after my boss called.")
    # Sem primeira pessoa nao e o narrador falando da propria vida adulta.
    assert modelado.marcas_de_adulto("At work, nobody heard the screams.") == []
    assert modelado.marcas_de_adulto("Something waits in the dark.") == []
    # Limite de palavra: "my boss" nao casa dentro de "bossy".
    assert modelado.marcas_de_adulto("I saw my bossy neighbor.") == []


def test_falas_com_marca_de_adulto_percorre_as_cenas():
    assert modelado.falas_com_marca_de_adulto(_roteiro_com_fala_adulta())
    roteiro = {"cenas": [{"fala": "I ran home but the door was open."}]}
    assert modelado.falas_com_marca_de_adulto(roteiro) == []
    assert modelado.falas_com_marca_de_adulto({}) == []


def test_trocas_de_nome_troca_so_pessoa_inventada(monkeypatch):
    texto = "My neighbor Pak Harjo warned us, but La Tunda took him anyway."
    respostas = []

    def completar(mensagens, **_kw):
        respostas.append(mensagens)
        return ("```json\n"
                '{"cultura": "indonesia_javanesa", '
                '"nomes_inventados": ["Harjo", "Budi", "La Tunda", "Pak", "Pak Harjo"]}'
                "\n```")

    monkeypatch.setattr(llm, "completar", completar)
    trocas = modelado.trocas_de_nome(texto, False, referencia_id="viral-1")
    assert [troca["de"] for troca in trocas] == ["Harjo"]
    novo = trocas[0]["para"]
    assert novo in modelado.base_de_nomes()["indonesia_javanesa"]["masculino"]
    assert novo != "Harjo"
    assert modelado.aplicar_trocas(texto, trocas) == (
        f"My neighbor Pak {novo} warned us, but La Tunda took him anyway.")
    assert modelado.trocas_de_nome(texto, False, referencia_id="viral-1") == trocas
    assert len(respostas) == 2
    assert "Harjo" in respostas[0][0]["content"]


@pytest.mark.parametrize("resposta", [
    "isso nao e json",
    '{"cultura": "atlantida", "nomes_inventados": ["Harjo"]}',
    '{"cultura": "indonesia_javanesa", "nomes_inventados": "Harjo"}',
])
def test_trocas_de_nome_resposta_invalida_nao_troca(monkeypatch, capsys, resposta):
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: resposta)
    assert modelado.trocas_de_nome("Pak Harjo warned us.", False,
                                   referencia_id="x") == []
    assert "aviso" in capsys.readouterr().out.lower()


def test_trocas_de_nome_dry_run_nao_chama_llm(monkeypatch):
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: pytest.fail("chamou o LLM"))
    assert modelado.trocas_de_nome("Pak Harjo warned us.", True) == []


def test_aplicar_trocas_e_por_palavra_inteira():
    texto = "Harjo and Harjoko met Harjo."
    assert modelado.aplicar_trocas(
        texto, [{"de": "Harjo", "para": "Sutrisno"}]) == (
        "Sutrisno and Harjoko met Sutrisno.")


# --- cartela -----------------------------------------------------------------

def test_cartela_vira_png_com_pil(tmp_path):
    from PIL import Image

    destino = tmp_path / "cartela.png"
    capa.desenhar_cartela(str(destino), "Don't follow the voice")
    with Image.open(destino) as imagem:
        assert imagem.size == (capa.CARTELA_LARGURA, capa.CARTELA_ALTURA)
        assert imagem.convert("L").getextrema()[1] > 200


CARD_LONGO_VIRAL = (
    "EL CHARRO NEGRO [ THE BLACK HORSEMAN . JALISCO, MEXICO ] "
    "THREAT LEVEL DEADLY REMASTERED EDITION HE OFFERS GOLD ON THE ROAD "
    "AT NIGHT TAKE IT... AND YOU TAKE HIS PLACE THE BLACK HORSEMAN.")


def _roteiro_da_cartela(tmp_path, texto_tela, *, assunto="a title card",
                        prompt="an illustration of the road at night"):
    frases = [{"inicio_s": 0.0, "fim_s": 9.0,
               "texto": "The horseman waits on the dark road tonight."}]
    tomadas = [
        {"inicio_s": 0.0, "fim_s": 3.0, "tipo": "ilustracao", "assunto": "a dark road",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": "a dark road at night"},
        {"inicio_s": 3.0, "fim_s": 5.0, "tipo": "text_card", "assunto": assunto,
         "enquadramento": "close", "texto_tela": texto_tela, "prompt_imagem": prompt},
        {"inicio_s": 5.0, "fim_s": 9.0, "tipo": "ilustracao", "assunto": "a horse",
         "enquadramento": "medium", "texto_tela": "", "prompt_imagem": "a horse at night"},
    ]
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-cartela", frases=frases, duracao_s=9.0,
                      storyboard={"tomadas": tomadas, "estilo": "woodcut",
                                  "narrador_em_camera": False})
    return modelado.montar_roteiro(_referencia(raiz, "viral-cartela"), [])


def _imagem_do_plano(roteiro, indice=1):
    return roteiro["cenas"][0]["imagens"][indice]


def test_card_longo_do_viral_vira_ilustracao(tmp_path):
    roteiro = _roteiro_da_cartela(
        tmp_path, CARD_LONGO_VIRAL, assunto="the card of the black horseman",
        prompt="a masked horseman offering gold on a moonlit road")
    imagem = _imagem_do_plano(roteiro)
    assert imagem.get("tipo") != "cartela"
    assert "texto" not in imagem
    assert imagem["descricao"] == (
        "a masked horseman offering gold on a moonlit road" + modelado.SUFIXO_IMAGEM)


def test_cartela_curta_do_viral_continua_cartela(tmp_path):
    roteiro = _roteiro_da_cartela(tmp_path, "MIGHT NOT BE YOUR MOTHER AT ALL.")
    imagem = _imagem_do_plano(roteiro)
    assert imagem["tipo"] == "cartela"
    assert imagem["texto"] == "MIGHT NOT BE YOUR MOTHER AT ALL."


def test_cartela_perde_colchetes_e_espacos_duplos(tmp_path):
    roteiro = _roteiro_da_cartela(tmp_path, "[  JALISCO  ]")
    imagem = _imagem_do_plano(roteiro)
    assert imagem["tipo"] == "cartela"
    assert imagem["texto"] == "JALISCO"


def test_prompt_de_celular_sai_sem_o_aparelho_e_nao_cita_tela():
    descricao = modelado._descricao_da_tomada({
        "assunto": "a man walking at night",
        "prompt_imagem": "a phone screen showing a message"})
    assert descricao == "a man walking at night" + modelado.SUFIXO_IMAGEM
    assert "phone" not in descricao.casefold()
    assert "screen" not in descricao.casefold()
    assert "phone" in modelado.NEGATIVO_IMAGEM
    assert "screen" in modelado.NEGATIVO_IMAGEM


def test_imagem_ilustrada_leva_o_negativo_de_celular_e_tela(tmp_path):
    roteiro = _roteiro_da_cartela(
        tmp_path, CARD_LONGO_VIRAL,
        prompt="a masked horseman offering gold on a moonlit road")
    imagem = _imagem_do_plano(roteiro)
    assert imagem["negativo"] == modelado.NEGATIVO_IMAGEM
    assert "phone" not in imagem["descricao"].casefold()
    assert "screen" not in imagem["descricao"].casefold()


def test_prompt_misto_remove_so_a_frase_do_celular():
    descricao = modelado._descricao_da_tomada({
        "assunto": "a road",
        "prompt_imagem": "a dark road at night. A phone screen showing a message."})
    assert descricao == "a dark road at night" + modelado.SUFIXO_IMAGEM


def _tts_falso(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
    durs = [6.0] * len(falas)
    sentencas = [{"inicio": i * 6.0, "fim": (i + 1) * 6.0, "palavras": [], "ritmo": ritmo}
                 for i in range(len(falas))]
    return "narracao.mp3", [], sentencas, durs, {"provedor_tts": "dry", "sinteses_tts": 0}


def _imagem_falsa(prompt, destino, **kwargs):
    from PIL import Image
    Image.new("RGB", (768, 1344), (8, 8, 14)).save(destino)
    return "placeholder"


def _montar_falso(pasta, tomadas, audio, ass, saida, bgm=None, cena_virada=None, capa=None):
    Path(saida).write_bytes(b"short modelado")
    return saida


def _queimar_falso(video_in, capa_jpg, video_out):
    Path(video_out).write_bytes(Path(video_in).read_bytes())
    return video_out


def _roteiro_com_cartela():
    return {
        "modo": "modelado",
        "referencia": {"id": "viral-1", "url": "https://example.invalid/1",
                       "autor": "autor", "views": 10},
        "titulo": "The Ticking Door",
        "gancho_tela": {"texto": "NEVER OPEN THE TICKING DOOR",
                        "imagem_frame0": "a ticking wooden door"},
        "humor_bgm": "relato_sobrenatural",
        "metadados": {"titulo_post": "The Ticking Door", "descricao": "A door ticks.",
                      "hashtags": ["#horror"], "comentario_fixado": "Would you open it?",
                      "formato_titulo": "impossible claim", "folklore_note": "note"},
        "trocas_de_nome": [],
        "cenas": [
            {"fala": "A door opened in the hallway.", "estilo_voz": modelado.ESTILO_VOZ,
             "imagens": [{"ancora": 0.0, "descricao": "a red door",
                          "personagens": "", "enquadramento": "close"}]},
            {"fala": "A voice told her to turn back.", "estilo_voz": modelado.ESTILO_VOZ_FINAL,
             "imagens": [{"ancora": 0.0, "tipo": "cartela", "texto": "TURN BACK",
                          "descricao": "on-screen text card: TURN BACK",
                          "personagens": "", "enquadramento": "close"}]},
        ],
    }


def test_verificar_aceita_origem_cartela(tmp_path):
    from PIL import Image

    from dramamuse import verificar

    cartela = tmp_path / "imagem-01.png"
    Image.new("RGB", (768, 1344), (8, 8, 14)).save(cartela)
    assert verificar._checar_imagens([str(cartela)], {"imagens": ["cartela"]}).ok
    assert not verificar._checar_imagens(
        [str(cartela)], {"imagens": ["placeholder"]}).ok


def test_cartela_nao_vai_ao_runware_e_vira_png(tmp_path, monkeypatch):
    from PIL import Image

    chamadas = []
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda prompt, destino, **kwargs: (
                            chamadas.append(prompt), _imagem_falsa(prompt, destino))[1])
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)

    resultado = pipeline.rodar_tema("viral-cartela", str(tmp_path / "out"),
                                    dry_run=True, roteiro_avulso=_roteiro_com_cartela())
    pasta = Path(resultado["pasta"])
    assert (pasta / "short.mp4").is_file()
    assert len(chamadas) == 1
    with Image.open(pasta / "imagem-02.png") as imagem:
        assert imagem.size == (capa.CARTELA_LARGURA, capa.CARTELA_ALTURA)
    manifesto = json.loads((pasta / "manifesto.json").read_text(encoding="utf-8"))
    assert manifesto["imagens"] == ["placeholder", "cartela"]
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["cenas"][1]["imagens"][0]["tipo"] == "cartela"


@pytest.mark.parametrize("negativo", [modelado.NEGATIVO_IMAGEM, None])
def test_pipeline_repassa_o_negativo_do_roteiro_ao_gerar_imagem(
        tmp_path, monkeypatch, negativo):
    vistos = []

    def gerar(prompt, destino, **kwargs):
        vistos.append(kwargs)
        return _imagem_falsa(prompt, destino)

    monkeypatch.setattr(minimax, "gerar_imagem", gerar)
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)
    roteiro = _roteiro_com_cartela()
    if negativo is not None:
        roteiro["cenas"][0]["imagens"][0]["negativo"] = negativo

    pipeline.rodar_tema("viral-cartela", str(tmp_path / "out"),
                        dry_run=True, roteiro_avulso=roteiro)

    assert len(vistos) == 1
    if negativo is None:
        assert "negativo" not in vistos[0]
    else:
        assert vistos[0]["negativo"] == negativo


def test_pipeline_passa_as_cartelas_ao_plano_de_tomadas(tmp_path, monkeypatch):
    vistos = {}
    original = render.planejar_tomadas

    def espiao(*args, **kwargs):
        vistos.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(render, "planejar_tomadas", espiao)
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda prompt, destino, **kwargs: _imagem_falsa(prompt, destino))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)

    pipeline.rodar_tema("viral-cartela", str(tmp_path / "out"),
                        dry_run=True, roteiro_avulso=_roteiro_com_cartela())
    assert vistos["cartelas"] == [[False], [True]]


# --- CLI ---------------------------------------------------------------------

def _cli(monkeypatch, argv):
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", *argv])
    cli.main()


def test_cli_modelar_monta_roteiro_e_chama_o_pipeline(tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *args, **kwargs: chamadas.append((args, kwargs)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    assert len(chamadas) == 1
    args, kwargs = chamadas[0]
    assert args == ("ep-viral", str(tmp_path / "out"))
    assert kwargs["dry_run"] is True
    assert kwargs["roteiro_avulso"]["modo"] == "modelado"
    assert kwargs["roteiro_avulso"]["referencia"]["id"] == ID_TUNDA
    assert kwargs["roteiro_avulso"]["trocas_de_nome"] == []
    assert "referencia: " in capsys.readouterr().out


def test_cli_modelar_animado_sem_mascote_para_antes_do_llm(tmp_path, monkeypatch):
    from dramamuse import recuperacao
    from unittest.mock import Mock

    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_PILOTO", "1")
    monkeypatch.setenv("DRAMAMUSE_T2_MASCOTE_DIR", str(tmp_path / "mascote-ausente"))
    gerar_trocas = Mock()
    monkeypatch.setattr(modelado, "cultura_e_trocas", gerar_trocas)
    with pytest.raises(recuperacao.Permanente, match="mascote do T2 ausente"):
        _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out", str(tmp_path / "out")])
    gerar_trocas.assert_not_called()
    assert not (tmp_path / "out").exists()


def test_cli_modelar_sem_referencia_cai_no_avulso(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(tmp_path / "vazio"))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *args, **kwargs: chamadas.append((args, kwargs)))

    _cli(monkeypatch, ["--modelar", "--tema", "tema-x", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    assert "SEM_REFERENCIA: gerando avulso inventado" in capsys.readouterr().out
    assert chamadas[0][0] == ("tema-x", str(tmp_path / "out"))
    assert "roteiro_avulso" not in chamadas[0][1]


FRASES_ADULTO = [
    {"inicio_s": 0.0, "fim_s": 3.0,
     "texto": "My wife called me from the basement while I was at work."},
    {"inicio_s": 3.0, "fim_s": 6.0, "texto": "My boss called me at midnight."},
    {"inicio_s": 6.0, "fim_s": 9.0, "texto": "I drove to the old mill alone."},
]


def test_cli_modelado_t1_mantem_fala_adulta_no_modelado(tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-adulto", frases=FRASES_ADULTO)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "dossie")
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas.append((a, k)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    saida = capsys.readouterr().out
    assert "NARRADOR_ADULTO" not in saida
    assert len(chamadas) == 1
    roteiro = chamadas[0][1]["roteiro_avulso"]
    assert roteiro["modo"] == "modelado"
    falas = " ".join(cena["fala"] for cena in roteiro["cenas"])
    assert "My wife called me" in falas
    modelado.conferir_literal(_referencia(raiz, "viral-adulto"), roteiro)


def test_cli_modelado_animado_recusa_fala_adulta_e_cai_no_avulso(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-adulto", frases=FRASES_ADULTO)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_PILOTO", "1")
    monkeypatch.setattr(modelado, "cultura_e_trocas", lambda *a, **k: {
        "cultura": "americana", "trocas": [], "titulo": None,
        "capa": None, "descricao": None})
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas.append((a, k)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    saida = capsys.readouterr().out
    assert "NARRADOR_ADULTO" in saida
    assert "SEM_REFERENCIA: gerando avulso inventado" in saida
    assert chamadas and "roteiro_avulso" not in chamadas[0][1]


def test_cli_modelado_animado_sem_fala_adulta_segue_modelado_literal(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_PILOTO", "1")
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas.append((a, k)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    saida = capsys.readouterr().out
    assert "NARRADOR_ADULTO" not in saida
    assert len(chamadas) == 1
    roteiro = chamadas[0][1]["roteiro_avulso"]
    assert roteiro["modo"] == "modelado"
    assert roteiro["referencia"]["id"] == ID_TUNDA
    modelado.conferir_literal(_referencia(raiz, ID_TUNDA), roteiro)


def test_cli_modelado_animado_nao_reabre_modelado_adulto_na_retomada(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-adulto", frases=FRASES_ADULTO)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_TEMPLATE", "animado")
    monkeypatch.setenv("DRAMAMUSE_TEMPLATES_PILOTO", "1")
    out = tmp_path / "out"
    staging = out / ".ep-viral.staging-crash"
    staging.mkdir(parents=True)
    salvo = modelado.montar_roteiro(_referencia(raiz, "viral-adulto"), [])
    (staging / "roteiro.json").write_text(json.dumps(salvo), encoding="utf-8")
    recuperacao.salvar(str(staging), recuperacao.novo())
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas.append((a, k)))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out", str(out),
                       "--dry-run"])

    saida = capsys.readouterr().out
    assert "NARRADOR_ADULTO" in saida
    assert "SEM_REFERENCIA: gerando avulso inventado" in saida
    assert chamadas and "roteiro_avulso" not in chamadas[0][1]


def test_t2_modelado_adulto_so_recusa_modelado_do_animado_com_marca():
    roteiro = _roteiro_com_fala_adulta()
    assert pipeline._t2_modelado_adulto("animado", roteiro)
    assert not pipeline._t2_modelado_adulto("dossie", roteiro)
    assert not pipeline._t2_modelado_adulto(
        "animado", {"cenas": [{"fala": "I ran home but the door was open."}]})


def test_cli_modelar_recusa_referencia_ja_usada(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA, views=900)
    _criar_referencia(raiz, "outra-disponivel", views=100)
    out = tmp_path / "out"
    (out / "ep-antigo").mkdir(parents=True)
    (out / "ep-antigo" / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": ID_TUNDA}}), encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *args, **kwargs: chamadas.append((args, kwargs)))

    with pytest.raises(SystemExit) as erro:
        _cli(monkeypatch, ["--modelar", "--referencia", ID_TUNDA, "--tema", "ep-novo",
                           "--out", str(out), "--dry-run"])

    assert erro.value.code not in (0, None)
    assert ID_TUNDA in str(erro.value)
    assert chamadas == []


def test_cli_modelar_referencia_explicita_inexistente_ou_recusada_sai_com_erro(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-ok", views=100)
    _criar_referencia(raiz, "viral-recusada", views=900)
    modelado.recusar_referencia(_referencia(raiz, "viral-recusada"), 7.0, "fraco")
    out = tmp_path / "out"
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *args, **kwargs: chamadas.append((args, kwargs)))

    for pedido in ("nao-existe", "viral-recusada"):
        with pytest.raises(SystemExit) as erro:
            _cli(monkeypatch, ["--modelar", "--referencia", pedido, "--tema", "ep-novo",
                               "--out", str(out), "--dry-run"])
        assert erro.value.code not in (0, None)
        assert pedido in str(erro.value)
    assert chamadas == []

    # Retomada (sem --referencia) cuja preferida foi recusada ainda cai no fallback.
    pasta = out / "ep-retoma"
    pasta.mkdir(parents=True)
    (pasta / "roteiro.json").write_text(
        json.dumps({"modo": "modelado", "referencia": {"id": "viral-recusada"}}),
        encoding="utf-8",
    )
    _cli(monkeypatch, ["--modelar", "--tema", "ep-retoma", "--out", str(out), "--dry-run"])
    assert len(chamadas) == 1
    assert chamadas[0][1]["roteiro_avulso"]["referencia"]["id"] == "viral-ok"


def _storyboard_com_marcador(marcador: str) -> dict:
    return {"tomadas": [
        {"inicio_s": float(indice * 6), "fim_s": float((indice + 1) * 6),
         "tipo": "ilustracao", "assunto": f"{marcador} tomada {indice}",
         "enquadramento": "wide", "texto_tela": "",
         "prompt_imagem": f"{marcador} tomada {indice}"}
        for indice in range(3)
    ], "estilo": "", "narrador_em_camera": False}


def test_cli_modelar_recusa_referencia_abaixo_do_corte_e_tenta_a_proxima(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(
        raiz, "viral-fraco", views=9000, storyboard=_storyboard_com_marcador("SHOT-FRACO"),
        frases=[{"inicio_s": 0.0, "fim_s": 4.0, "texto": "WEAK-VIRAL first line."},
                {"inicio_s": 4.0, "fim_s": 8.0, "texto": "WEAK-VIRAL second line."},
                {"inicio_s": 8.0, "fim_s": 12.0, "texto": "WEAK-VIRAL third line."}])
    _criar_referencia(raiz, "viral-forte", views=100)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    notas = {"viral-fraco": (7.2, "gancho fraco"), "viral-forte": (8.4, "pronto")}
    monkeypatch.setattr(temas, "julgar_roteiro",
                        lambda roteiro, *a, **k: notas[roteiro["referencia"]["id"]])
    falas_tts: list[str] = []
    prompts: list[str] = []

    def tts_conta(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, estilos_edge=None):
        falas_tts.extend(falas)
        return _tts_falso(falas, pasta, voz, dry_run, ritmo, estilos)

    def gera(prompt, destino, **kwargs):
        prompts.append(prompt)
        return _imagem_falsa(prompt, destino)

    monkeypatch.setattr("dramamuse.custo.preflight", lambda *a, **k: None)
    monkeypatch.setattr(modelado, "cultura_e_trocas",
                        lambda *a, **k: {"cultura": "generica", "trocas": [],
                                         "titulo": None, "capa": None})
    monkeypatch.setattr(modelado, "reescrever_imagens",
                        lambda roteiro, **k: roteiro)
    monkeypatch.setattr(tts, "sintetizar_cenas", tts_conta)
    monkeypatch.setattr(minimax, "gerar_imagem", gera)
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    out = tmp_path / "out"

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out", str(out)])

    assert "REFERENCIA_RECUSADA viral-fraco 7.2/10 — gancho fraco" in capsys.readouterr().out
    pasta_fraco = raiz / "referencias" / "viral-fraco"
    recusa = json.loads((pasta_fraco / "recusa.json").read_text(encoding="utf-8"))
    assert recusa["referencia_id"] == "viral-fraco"
    assert recusa["nota"] == 7.2
    assert recusa["motivo"] == "gancho fraco"
    assert recusa["tema"] == "ep-viral"
    assert recusa["data"]
    roteiro = json.loads((out / "ep-viral" / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["referencia"]["id"] == "viral-forte"
    assert roteiro["jev"]["nota"] == 8.4
    assert roteiro["jev"]["aprovado"] is True
    assert falas_tts and not any("WEAK-VIRAL" in fala for fala in falas_tts)
    assert prompts and not any("SHOT-FRACO" in prompt for prompt in prompts)
    estado = json.loads(
        (out / "ep-viral" / "recuperacao.json").read_text(encoding="utf-8"))
    assert estado["ultimo_erro"] is None
    assert all(tentativa == 0 for tentativa in estado["tentativas"].values())
    assert list(out.glob(".ep-viral.staging-*")) == []


def test_cli_modelar_limpa_a_tentativa_recusada_antes_da_proxima(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-fraco", views=900)
    _criar_referencia(raiz, "viral-forte", views=100)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    out = tmp_path / "out"
    pasta = out / "ep-viral"
    pasta.mkdir(parents=True)
    salvo = modelado.montar_roteiro(_referencia(raiz, "viral-fraco"), [])
    salvo["jev"] = {"nota": 7.6, "motivo": "fraco", "tentativa": 1, "corte": 8,
                    "aprovado": False,
                    "vinculo": temas.vinculo_jev(salvo, True)}
    (pasta / "roteiro.json").write_text(json.dumps(salvo), encoding="utf-8")
    recuperacao.salvar(str(pasta), recuperacao.novo())
    monkeypatch.setattr(temas, "julgar_roteiro", lambda *a, **k: (8.4, "pronto"))
    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_falso)
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda prompt, destino, **kwargs: _imagem_falsa(prompt, destino))
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out", str(out),
                       "--dry-run"])

    assert "REFERENCIA_RECUSADA viral-fraco 7.6/10 — fraco" in capsys.readouterr().out
    roteiro = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert roteiro["referencia"]["id"] == "viral-forte"
    estado = json.loads((pasta / "recuperacao.json").read_text(encoding="utf-8"))
    assert estado["ultimo_erro"] is None
    assert all(tentativa == 0 for tentativa in estado["tentativas"].values())


def test_cli_modelar_retomada_com_preferida_recusada_tenta_a_proxima(
        tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-recusada", views=900)
    _criar_referencia(raiz, "viral-seguinte", views=100)
    modelado.recusar_referencia(_referencia(raiz, "viral-recusada"), 7.2,
                                "fraco", tema="ep-viral")
    out = tmp_path / "out"
    (out / "ep-viral").mkdir(parents=True)
    (out / "ep-viral" / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "viral-recusada"}}), encoding="utf-8")
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []
    monkeypatch.setattr(pipeline, "rodar_tema",
                        lambda *a, **k: chamadas.append(k["roteiro_avulso"]))

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out", str(out),
                       "--dry-run"])

    assert chamadas[0]["referencia"]["id"] == "viral-seguinte"


def test_cli_modelar_tres_recusas_caem_no_avulso_inventado(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    for indice in range(4):
        _criar_referencia(raiz, f"viral-{indice}", views=1000 - indice)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []

    def rodar(tema, out, **kwargs):
        roteiro = kwargs.get("roteiro_avulso")
        if roteiro is not None:
            identificador = roteiro["referencia"]["id"]
            chamadas.append(identificador)
            raise pipeline.ReferenciaRecusada(7.1, "fraco", identificador)
        chamadas.append(("avulso", tema))

    monkeypatch.setattr("dramamuse.custo.preflight", lambda *a, **k: None)
    monkeypatch.setattr(modelado, "cultura_e_trocas",
                        lambda *a, **k: {"cultura": "generica", "trocas": [],
                                         "titulo": None, "capa": None})
    monkeypatch.setattr(modelado, "reescrever_imagens",
                        lambda roteiro, **k: roteiro)
    monkeypatch.setattr(pipeline, "rodar_tema", rodar)

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out")])

    assert chamadas[:3] == ["viral-0", "viral-1", "viral-2"]
    assert chamadas[3] == ("avulso", "ep-viral")
    saida = capsys.readouterr().out
    assert saida.count("REFERENCIA_RECUSADA") == 3
    assert "SEM_REFERENCIA: gerando avulso inventado" in saida
    for indice in range(3):
        assert (raiz / "referencias" / f"viral-{indice}" / "recusa.json").is_file()
    assert not (raiz / "referencias" / "viral-3" / "recusa.json").exists()


def test_cli_modelar_dry_run_nao_grava_recusa_persistente(
        tmp_path, monkeypatch, capsys):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-fraco", views=9000)
    _criar_referencia(raiz, "viral-forte", views=100)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    chamadas = []

    def rodar(tema, out, **kwargs):
        roteiro = kwargs.get("roteiro_avulso")
        identificador = roteiro["referencia"]["id"]
        chamadas.append(identificador)
        if identificador == "viral-fraco":
            raise pipeline.ReferenciaRecusada(7.2, "gancho fraco", identificador)

    monkeypatch.setattr(pipeline, "rodar_tema", rodar)

    _cli(monkeypatch, ["--modelar", "--tema", "ep-viral", "--out",
                       str(tmp_path / "out"), "--dry-run"])

    saida = capsys.readouterr().out
    assert "REFERENCIA_RECUSADA viral-fraco 7.2/10 — gancho fraco" in saida
    assert "dry-run" in saida
    assert chamadas == ["viral-fraco", "viral-forte"]
    assert not (raiz / "referencias" / "viral-fraco" / "recusa.json").exists()
    assert not (raiz / "referencias" / "viral-forte" / "recusa.json").exists()


def test_cli_avulso_modelado_com_nota_baixa_recusa_antes_da_midia(
        tmp_path, monkeypatch, capsys):
    """A excecao antiga do modelado nao vale mais: nota abaixo do corte recusa."""
    roteiro = _roteiro_com_cartela()
    falas = [cena["fala"] for cena in roteiro["cenas"]]
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "viral-1", frases=[
        {"inicio_s": 0.0, "fim_s": 3.0, "texto": falas[0]},
        {"inicio_s": 3.0, "fim_s": 6.0, "texto": falas[1]},
    ])
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: (2.0, "fala inventada"))
    midia = []
    monkeypatch.setattr(tts, "sintetizar_cenas",
                        lambda *a, **k: midia.append("tts") or _tts_falso(*a))
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda prompt, destino, **kwargs: (
                            midia.append("imagem"), _imagem_falsa(prompt, destino))[1])
    caminho = tmp_path / "legitimo.md"
    caminho.write_text("```json\n" + json.dumps(roteiro) + "\n```", encoding="utf-8")

    with pytest.raises(SystemExit) as saida:
        _cli(monkeypatch, ["--avulso", str(caminho), "--out",
                           str(tmp_path / "out"), "--dry-run"])

    assert saida.value.code == 1
    assert "REFERENCIA_RECUSADA viral-1 2.0/10 — fala inventada" in capsys.readouterr().out
    assert midia == []
    assert not (tmp_path / "out" / "legitimo").exists()


def test_grafia_da_legenda_so_corrige_com_a_grafia_do_proprio_viral(monkeypatch):
    texto = "This is Hatishak Summer, the tall woman. She saw Kuchi Sake."
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: (
        '{"cultura": "japonesa", "nomes_inventados": [], "grafias": ['
        '{"errado": "Hatishak Summer", "certo": "Hachishakusama"},'
        '{"errado": "Kuchi Sake", "certo": "Kuchisake-onna"}]}'))
    trocas = modelado.trocas_de_nome(texto, False, referencia_id="v",
                                     evidencia="Hachishakusama Japanese folklore")
    assert trocas == [{"de": "Hatishak Summer", "para": "Hachishakusama"}]


def test_pontuacao_reconstruida_quando_a_proxima_frase_comeca_maiuscula(tmp_path):
    frases = [
        {"inicio_s": 0.0, "fim_s": 2.0, "texto": "In Thailand, if you come home"},
        {"inicio_s": 2.0, "fim_s": 4.0, "texto": "and your wife is waiting"},
        {"inicio_s": 4.0, "fim_s": 6.0, "texto": "They call her Mae Nak"},
        {"inicio_s": 6.0, "fim_s": 8.0, "texto": "a young wife"},
    ]
    (tmp_path / "frases.json").write_text(json.dumps(frases), encoding="utf-8")

    assert [frase["texto"] for frase in modelado.frases_da_referencia(
        {"pasta": str(tmp_path)})] == [
        "In Thailand, if you come home",
        "and your wife is waiting.",
        "They call her Mae Nak",
        "a young wife.",
    ]


def test_cena_fecha_no_fim_da_frase():
    frases = [{"inicio_s": 0.0, "fim_s": 4.0, "texto": "If you hear a deep voice going, Po,"},
              {"inicio_s": 4.0, "fim_s": 7.0, "texto": "Po, Po, don't look"},
              {"inicio_s": 7.0, "fim_s": 9.0, "texto": "because she will come."},
              {"inicio_s": 9.0, "fim_s": 16.0, "texto": "I learned that rule too late."}]
    grupos = modelado._grupos_de_frases(frases)
    assert [len(grupo) for grupo in grupos] == [3, 1]


def test_trocas_salvas_reusa_a_primeira_resposta(tmp_path):
    ref = {"pasta": str(tmp_path)}
    chamadas = []
    esperado = {"cultura": "indonesia_javanesa",
                "trocas": [{"de": "Harjo", "para": "Budi"}]}

    def calcular():
        chamadas.append(1)
        return esperado

    assert modelado.trocas_salvas(ref, calcular) == esperado
    assert modelado.trocas_salvas(ref, lambda: pytest.fail("chamou de novo")) == esperado
    assert len(chamadas) == 1
    assert json.loads((tmp_path / "trocas.json").read_text(encoding="utf-8")) == esperado
    assert modelado.trocas_salvas({"pasta": str(tmp_path / "x")}, lambda: [],
                                  dry_run=True) == {"cultura": None, "trocas": []}


def test_trocas_salvas_le_formato_antigo_e_novo(tmp_path):
    ref = {"pasta": str(tmp_path)}
    antigo = [{"de": "Harjo", "para": "Budi"}]
    (tmp_path / "trocas.json").write_text(json.dumps(antigo), encoding="utf-8")
    assert modelado.trocas_salvas(ref, lambda: pytest.fail("chamou de novo")) == {
        "cultura": None, "trocas": antigo}

    novo = {"cultura": "indonesia_javanesa", "trocas": antigo}
    (tmp_path / "trocas.json").write_text(json.dumps(novo), encoding="utf-8")
    assert modelado.trocas_salvas(ref, lambda: pytest.fail("chamou de novo")) == novo


def _tts_grava_e_conta(contador):
    def sintetizar(falas, pasta, voz=None, dry_run=False, ritmo=10, estilos=None, **kwargs):
        contador.append(1)
        durs = [6.0] * len(falas)
        sentencas = [{"inicio": i * 6.0, "fim": (i + 1) * 6.0,
                      "palavras": [], "ritmo": ritmo} for i in range(len(falas))]
        destino = Path(pasta) / "narracao.mp3"
        destino.write_bytes(b"RIFF")
        return str(destino), [], sentencas, durs, {"provedor_tts": "dry",
                                                   "sinteses_tts": 1}
    return sintetizar


def test_retomada_modelado_usa_o_roteiro_salvo_quando_a_forma_muda(tmp_path, monkeypatch):
    """Release que muda a forma do roteiro nao pode invalidar o recibo da voz paga.

    `_modelar` remonta o roteiro a cada execucao. Na retomada, o recibo Jev tem
    de ser conferido contra o roteiro.json salvo (forma real do artefato), nao
    contra a forma nova que a release produziu."""
    from dramamuse import temas

    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    ref = _referencia(raiz, ID_TUNDA)
    roteiro = modelado.montar_roteiro(ref, [])
    tts_chamadas = []

    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_grava_e_conta(tts_chamadas))
    monkeypatch.setattr(render, "planejar_tomadas", lambda *a, **k: [])
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    def interrompe(*a, **k):
        raise recuperacao.Permanente("imagem interrompida")

    monkeypatch.setattr(minimax, "gerar_imagem", interrompe)
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-viral", str(out), dry_run=True, roteiro_avulso=roteiro)
    assert len(tts_chamadas) == 1
    assert (out / "ep-viral" / "roteiro.json").is_file()

    base = modelado.montar_roteiro

    def montar_com_campo(nova_ref, trocas, **kwargs):
        novo = base(nova_ref, trocas, **kwargs)
        for cena in novo["cenas"]:
            for imagem in cena["imagens"]:
                imagem["campo_novo"] = "da release"
        return novo

    monkeypatch.setattr(modelado, "montar_roteiro", montar_com_campo)
    novo = modelado.montar_roteiro(ref, [])
    assert "campo_novo" in novo["cenas"][0]["imagens"][0]

    conferidos = []
    original_conferir = modelado.conferir_literal

    def conferir(rec_ref, rec_roteiro):
        conferidos.append(rec_ref.get("id"))
        return original_conferir(rec_ref, rec_roteiro)

    monkeypatch.setattr(modelado, "conferir_literal", conferir)
    geradas = []

    def gera(prompt, destino, **kwargs):
        geradas.append(Path(destino).name)
        return _imagem_falsa(prompt, destino)

    monkeypatch.setattr(minimax, "gerar_imagem", gera)

    resultado = pipeline.rodar_tema("ep-viral", str(out), dry_run=True,
                                    roteiro_avulso=novo)

    assert (Path(resultado["pasta"]) / "short.mp4").is_file()
    assert len(tts_chamadas) == 1
    assert geradas  # chegou as imagens sem parar no recibo
    assert conferidos == [ID_TUNDA]
    final = json.loads((Path(resultado["pasta"]) / "roteiro.json").read_text(
        encoding="utf-8"))
    assert all("campo_novo" not in imagem
               for cena in final["cenas"] for imagem in cena["imagens"])
    assert temas.recibo_jev_valido(final["jev"], final, dry_run=True)


def test_retomada_do_episodio_mantem_a_propria_referencia(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "popular", views=900, publicado_em="2026-02-01")
    _criar_referencia(raiz, "outra", views=100, publicado_em="2026-01-01")
    out = tmp_path / "out"
    (out / "ep1").mkdir(parents=True)
    (out / "ep1" / "roteiro.json").write_text(
        json.dumps({"referencia": {"id": "popular"}}), encoding="utf-8")
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep1")["id"] == "popular"
    assert modelado.escolher_referencia(str(raiz), str(out), tema="ep2")["id"] == "outra"


def test_viral_longo_demais_para_o_shorts_fica_de_fora(tmp_path):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, "longo", views=9000, duracao_s=177.0)
    _criar_referencia(raiz, "curto", views=100, duracao_s=120.0)
    assert modelado.escolher_referencia(str(raiz), str(tmp_path / "out"))["id"] == "curto"


def test_modelado_acima_de_3_minutos_reprova_antes_das_imagens():
    from dramamuse.contrato import EN_MODELADO
    assert EN_MODELADO.checar_duracao(170.0).ok
    assert not EN_MODELADO.checar_duracao(199.6).ok


def test_grafia_e_troca_do_mesmo_personagem_viram_um_nome_so(monkeypatch):
    texto = "My cousin Lalo picked me up. The next day, Lallo didn't wake up."
    monkeypatch.setattr(llm, "completar", lambda mensagens, **_kw: (
        '{"cultura": "mexicana", "nomes_inventados": ["Lalo"],'
        ' "grafias": [{"errado": "Lallo", "certo": "Lalo"}]}'))
    trocas = modelado.trocas_de_nome(texto, False, referencia_id="charro",
                                     evidencia="LALO KEPT DRIVING Lalo")
    novo = {troca["para"] for troca in trocas}
    assert len(novo) == 1 and "Lalo" not in novo
    resultado = modelado.aplicar_trocas(texto, trocas)
    assert "Lalo" not in resultado and "Lallo" not in resultado
    assert resultado.count(next(iter(novo))) == 2


@pytest.mark.parametrize("texto,aceito", [
    ("The Dyatlov Pass expedition", True), ("it followed her home", True),
    ("Part 2", False), ("REMASTERED EDITION", False), ("follow for more", False),
    ("@darkatlas", False), ("darkatlas.com", False)])
def test_marca_do_viral_casa_palavra_inteira(texto, aceito):
    assert (modelado._texto_de_cartela(texto) is not None) is aceito


@pytest.mark.parametrize("prompt,esperado", [
    ("A woman behind a shoji screen, lantern light", "A woman behind a shoji screen, lantern light"),
    ("Hand holding a cellphone, dark forest behind", "dark forest behind"),
    ("A screen door creaks open at night", "A screen door creaks open at night")])
def test_sem_tela_corta_so_o_trecho_do_celular(prompt, esperado):
    assert modelado._sem_tela(prompt) == esperado


def test_cartela_recebe_as_trocas_de_nome():
    tomada = {"inicio_s": 0, "fim_s": 3, "tipo": "cartela", "texto_tela": "Lalo knew",
              "enquadramento": "wide", "prompt_imagem": "x", "assunto": "y"}
    imagens = modelado._imagens_da_cena([tomada], 0, 3, None, [{"de": "Lalo", "para": "Andres"}])
    assert imagens[0]["texto"] == "Andres knew"


# --- capa e titulo em frase inteira ------------------------------------------

def test_cultura_e_trocas_aceita_capa_do_llm_e_recusa_invalidas(monkeypatch):
    chamadas = []

    def completar(mensagens, **_kw):
        chamadas.append(mensagens)
        return json.dumps({
            "cultura": "equatoriana",
            "nomes_inventados": ["Mateo"],
            "titulo": "The Voice in the Woods",
            "capa": "NEVER ANSWER THE WHISTLE",
            "grafias": [],
        })

    monkeypatch.setattr(llm, "completar", completar)
    res = modelado.cultura_e_trocas(
        "My friend Mateo heard whistling in the woods.", False, referencia_id="v1")
    assert len(chamadas) == 1  # mesma chamada unica de LLM
    assert res["capa"] == "NEVER ANSWER THE WHISTLE"
    assert "capa" in chamadas[0][0]["content"]

    def _recusa(capa_ruim):
        monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
            "cultura": "equatoriana",
            "nomes_inventados": ["Mateo"],
            "titulo": "The Voice in the Woods",
            "capa": capa_ruim,
            "grafias": [],
        }))
        out = modelado.cultura_e_trocas(
            "My friend Mateo heard whistling in the woods.", False, referencia_id="v1")
        assert out["capa"] is None

    for caso in [
        "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE",  # 9 palavras
        "THE CURSE OF",                                  # termina em "of"
        "A TERRIFYINGLY LONG SENTENCE WITH OVER FORTY CHARS",  # > 40 chars
        "NEVER OPEN THE DOOR 💀",                        # emoji
        "NEVER OPEN #HORROR",                            # hashtag
        "NEVER TRUST MATEO",                             # nome inventado
        "WHISTLING",                                     # 1 palavra
    ]:
        _recusa(caso)


def test_capa_e_titulo_nos_quatro_casos_reais(tmp_path):
    # 1. Capa valida do LLM prevalece sobre fala e titulo.
    fala_assobio = "If you hear whistling at night, don't move or answer."
    assert modelado.texto_da_capa(
        "IF YOU HEAR WHISTLING", fala_assobio, "The Night Whistle"
    ) == "IF YOU HEAR WHISTLING"

    # 1b. Sem capa valida do LLM, usa 1a oracao pontuada de 3-7 palavras (ORACAO_MIN_PALAVRAS=3).
    assert modelado.texto_da_capa(
        "THE CURSE OF", fala_assobio, "A Very Long Episode Title That Exceeds Cover Limit"
    ) == "If you hear whistling at night"
    assert modelado.texto_da_capa(
        "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE",
        fala_assobio,
        "A Very Long Episode Title That Exceeds Cover Limit",
    ) == "If you hear whistling at night"

    # 2. Myanmar: nunca termina em "the" (nem com fallback de corte nem com titulo).
    fala_myanmar = (
        "Did you know that in the small villages of Myanmar, people whisper "
        "about a bride beneath the water."
    )
    capa_myanmar = modelado.texto_da_capa(
        None, fala_myanmar, "Did you know that in the small villages of Myanmar"
    )
    assert not modelado.termina_em_palavra_funcional(capa_myanmar)
    assert capa_myanmar.split()[-1].casefold() != "the"
    assert len(capa_myanmar) <= modelado.CAPA_MAX_CARACTERES
    capa.layout_titulo(capa_myanmar)
    # Mesmo sem palavras alem de "the", remove funcionais do fim.
    capa_so_the = modelado.texto_da_capa(
        None, "Did you know that in the",
        "A Title With More Than Ten Words Here And Even More Words Beyond Limit"
    )
    assert capa_so_the == "Did you know"

    # 3. Rejected by heaven and hell: poda de corte longo nunca termina em "by".
    fala_rejected = (
        "Imagine dying and being rejected by both heaven and hell. "
        "That is the curse of the wandering soul."
    )
    capa_rejected = modelado.texto_da_capa(
        None, fala_rejected,
        "A Long Title With More Than Ten Words Now And Even More Words Beyond Limit"
    )
    assert not modelado.termina_em_palavra_funcional(capa_rejected)
    assert capa_rejected.split()[-1].casefold() != "by"
    assert capa_rejected == "Imagine dying and being rejected"

    # 3b. Sem oracao de 3-7 palavras, usa o titulo se tiver 2-10 palavras (CAPA_TITULO_MAX_PALAVRAS=10) e couber na capa.
    assert modelado.texto_da_capa(
        None, fala_rejected, "Rejected by Heaven and Hell"
    ) == "Rejected by Heaven and Hell"

    # 4. In India: nunca termina em "on" nem "calls" cortado; titulo reserva <= 60 e inteiro.
    fala_india = (
        "In India, if someone knocks on your door at night and calls your name. "
        "Never open it."
    )
    ref = _referencia_com_frases(tmp_path, [
        {"inicio_s": 0.0, "fim_s": 5.0, "texto": fala_india},
        {"inicio_s": 5.0, "fim_s": 9.0, "texto": "Never open it."},
    ], identificador="india-knocks")
    roteiro = modelado.montar_roteiro(ref, [])
    capa_india = roteiro["gancho_tela"]["texto"]
    titulo_india = roteiro["titulo"]
    assert not modelado.termina_em_palavra_funcional(capa_india)
    assert capa_india.split()[-1].casefold() not in {"on", "calls", "your"}
    assert len(capa_india) <= modelado.CAPA_MAX_CARACTERES
    capa.layout_titulo(capa_india)
    assert len(titulo_india) <= modelado.TITULO_MAX
    assert not modelado.termina_em_palavra_funcional(titulo_india)
    assert titulo_india.split()[-1].casefold() != "calls"

    # Sem virgula apos India, ainda nao termina em "on", "your" ou "calls".
    capa_india_sem_virgula = modelado.texto_da_capa(
        None,
        "In India if someone knocks on your door at night and calls your name.",
        "A Very Long Episode Title That Has More Than Ten Words Beyond The Limit",
    )
    assert capa_india_sem_virgula == "In India if someone knocks"


def test_titulo_reserva_corta_em_pontuacao_de_oracao_e_tira_funcionais():
    # Corte em ponto e virgula / travessao / dois pontos dentro dos 60 chars.
    fala_ponto_virgula = (
        "She opened the wooden door at midnight; nobody was standing in the dark hall."
    )
    assert modelado._titulo_da_fala(fala_ponto_virgula) == "She opened the wooden door at midnight"

    fala_travessao = (
        "She heard three knocks on the glass — a cold shadow waited outside the house."
    )
    assert modelado._titulo_da_fala(fala_travessao) == "She heard three knocks on the glass"

    fala_dois_pontos = (
        "Rule number one at midnight: never answer the wooden door when it knocks."
    )
    assert modelado._titulo_da_fala(fala_dois_pontos) == "Rule number one at midnight"

    # Sem pontuacao de oracao, corta em palavra e remove funcionais do fim.
    fala_sem_virgula = (
        "The black horseman waited beside the dark river in the midnight fog."
    )
    titulo = modelado._titulo_da_fala(fala_sem_virgula)
    assert len(titulo) <= modelado.TITULO_MAX
    assert not modelado.termina_em_palavra_funcional(titulo)
    assert titulo == "The black horseman waited beside the dark river"


def test_gate_reduzido_aceita_fechamentos_naturais_e_titulo_inteiro():
    for frase in (
        "NEVER LET IT IN",
        "KEEP THE LIGHTS ON",
        "DID YOU HEAR THAT",
        "IT KNOWS WHERE YOU ARE",
        "RUN WHILE YOU CAN",
        "THE EVIL WITHIN",
        "NOT DEAD YET",
    ):
        assert not modelado.termina_em_palavra_funcional(frase), frase
        assert modelado.problema_capa_frase_inteira(frase) is None, frase
        assert modelado._capa_valida(frase) == frase, frase

    # Frase que coube inteira em TITULO_MAX com pontuacao final nao e podada.
    assert modelado._titulo_da_fala("Never let it in.") == "Never let it in."
    assert modelado._titulo_da_fala("Where did it come from?") == "Where did it come from?"
    assert modelado._titulo_da_fala("Run while you can!") == "Run while you can!"
    assert modelado._titulo_da_fala("Never look behind you…") == "Never look behind you…"
    # Texto curto inteiro (sem truncamento) com particula valida nao e podado na capa.
    assert modelado.texto_da_capa(None, "Never let it in", "") == "Never let it in"
    assert modelado.texto_da_capa(None, "Keep the lights on", "") == "Keep the lights on"


def test_texto_da_capa_respeita_largura_e_layout_titulo_em_todos_os_ramos():
    # 1a oracao de 89 chars (7 palavras longas): nao estoura CAPA_MAX_CARACTERES nem layout_titulo.
    fala_89 = (
        "Extraordinary subterranean manifestations instantaneously overwhelmed "
        "bewildered villager, screaming loudly."
    )
    assert len(fala_89.split(",")[0]) == 89
    assert modelado._primeira_oracao_capa(fala_89) is None
    res_89 = modelado.texto_da_capa(None, fala_89, fala_89)
    assert len(res_89) <= modelado.CAPA_MAX_CARACTERES
    assert modelado.problema_capa_frase_inteira(res_89) is None
    capa.layout_titulo(res_89)

    # Palavra larga sem quebra (em fala e titulo): reduz tokens ou usa fallback sem ValueError.
    larga = "W" * 50
    for fala, titulo in (
        (larga, larga),
        ("W" * 25 + " shadow", ""),
        ("Run " + larga, ""),
        ("The " + larga, "The " + larga),
    ):
        res = modelado.texto_da_capa(None, fala, titulo)
        assert len(res) <= modelado.CAPA_MAX_CARACTERES
        assert modelado.problema_capa_frase_inteira(res) is None
        capa.layout_titulo(res)

    # Capa do LLM larga demais para BebasNeue tambem e recusada por _capa_valida.
    assert modelado._capa_valida("W" * 25 + " NOW") is None


def test_abreviacoes_siglas_horarios_e_reticencias_nao_quebram_frase_nem_capa():
    fala_mr = "Mr. Silva never came home from the night road."
    assert modelado._frases_da_fala(fala_mr, 1) == fala_mr
    assert modelado._titulo_da_fala(fala_mr) == fala_mr
    capa_mr = modelado.texto_da_capa(None, fala_mr, "Mr.")
    assert capa_mr != "Mr" and capa_mr.startswith("Mr. Silva")
    capa.layout_titulo(capa_mr)

    fala_wait = "Wait... did you just hear whistling"
    assert modelado._frases_da_fala(fala_wait, 1) == fala_wait
    assert modelado._titulo_da_fala(fala_wait) == fala_wait
    capa_wait = modelado.texto_da_capa(None, fala_wait, "Wait...")
    assert capa_wait == fala_wait
    assert capa_wait != "Wait"

    fala_retic = "Wait… did you just hear whistling"
    assert modelado._frases_da_fala(fala_retic, 1) == fala_retic
    assert modelado.texto_da_capa(None, fala_retic, "Wait…") == fala_retic

    fala_siglas = "Dr. Morales met Mrs. Gomez at St. Jude at 3:00 a.m. in the U.S. forest. They vanished."
    assert modelado._frases_da_fala(fala_siglas, 1) == (
        "Dr. Morales met Mrs. Gomez at St. Jude at 3:00 a.m. in the U.S. forest."
    )
    assert modelado._frases_da_fala("At 3:00 p.m. the bell rang. Everyone froze.", 1) == (
        "At 3:00 p.m. the bell rang."
    )
    # Ramo do titulo exige CAPA_MIN_PALAVRAS: titulo de 1 palavra e ignorado.
    assert modelado._titulo_para_capa("Wait") is None
    assert modelado._titulo_para_capa("Mr.") is None


def test_aspas_balanceadas_e_orfas_na_capa():
    # Aspa aberta no corte da 1a oracao sai sem estragar apostrofo interno.
    assert modelado.texto_da_capa(
        None, '"Don\'t open the door," she warned.', ""
    ) == "Don't open the door"

    # Aspa aberta orfa no meio ao truncar e removida.
    assert modelado.texto_da_capa(
        None, 'He whispered, "It is already inside the walls of the house.', ""
    ) == "He whispered, It is already inside"

    # Par balanceado interno permanece inteiro (nunca remove so a abertura).
    assert modelado.texto_da_capa(
        None, "“Hello?” a voice called from under the bed.", ""
    ) == "“Hello?” a voice called"
    assert modelado._frases_da_fala(
        "“Hello?” a voice called from under the bed. She froze.", 1
    ) == "“Hello?” a voice called from under the bed."

    # Dois pares separados nas pontas nao sao tratados como par externo unico.
    assert modelado._limpar_aspas('"Never" means "never"') == '"Never" means "never"'
    # Par externo unico cercando toda a string e removido.
    assert modelado._limpar_aspas('"Don\'t open the door"') == "Don't open the door"
    # Aspa aberta orfa em frase curta que cabe em TITULO_MAX tambem e removida.
    assert modelado._titulo_da_fala('He whispered, "Never let it in.') == "He whispered, Never let it in."


def test_titulo_llm_valido_tem_prioridade_sobre_primeira_virgula(tmp_path):
    fala = "If you hear whistling at night, don't move or answer."
    # Titulo do LLM que cabe na capa vence a 1a oracao na virgula.
    assert modelado.texto_da_capa(
        None, fala, "The Night Whistle", titulo_llm="The Night Whistle"
    ) == "The Night Whistle"

    # Titulo do LLM longo demais (> CAPA_MAX_CARACTERES) cai para a 1a oracao.
    titulo_longo = "The Endless Whispering From Beneath The Old Bridge"
    assert modelado.texto_da_capa(
        None, fala, titulo_longo, titulo_llm=titulo_longo
    ) == "If you hear whistling at night"

    # Integrado no montar_roteiro: sem capa LLM, titulo valido do LLM vence a virgula.
    ref = _referencia_com_frases(tmp_path, [
        {"inicio_s": 0.0, "fim_s": 5.0, "texto": fala},
        {"inicio_s": 5.0, "fim_s": 9.0, "texto": "Nobody survived."},
    ], identificador="prioridade-titulo-llm")
    roteiro = modelado.montar_roteiro(ref, [], titulo="The Night Whistle", capa=None)
    assert roteiro["gancho_tela"]["texto"] == "The Night Whistle"


def test_numeros_pontuacao_e_pares_coordenados_no_titulo_e_capa():
    # Numeros com :, , e . contam como 1 token.
    assert modelado._palavras_da_frase("At 3:00 a.m., 1,000 shadows moved 3.5 miles.") == [
        "At", "3:00", "a.m.", "1,000", "shadows", "moved", "3.5", "miles"
    ]
    assert modelado._capa_valida("3:00") is None
    assert modelado._capa_valida("1,000") is None
    assert modelado._capa_valida("AT 3:00") == "AT 3:00"

    # : e … consistentes no strip da capa.
    assert modelado._capa_valida("NEVER LOOK BACK…") == "NEVER LOOK BACK"
    assert modelado._capa_valida("RULE ONE:") == "RULE ONE"

    # Corte antes da ultima conjuncao nao quebra par coordenado curto ("men and women").
    for fala in (
        "The ancient spirit of the woods hunted young men and women in the valley.",
        "The village warned men and women about the whispering shadow in the dark forest.",
        "The cursed well swallowed innocent men and women before sunrise came.",
        "At midnight the shadow stalked the terrified men and women hiding in the cellar.",
        "The strange folklore story about old men and women vanished quickly from town.",
    ):
        tit = modelado._titulo_da_fala(fala)
        assert "men and women" in tit, (fala, tit)
        assert len(tit) <= modelado.TITULO_MAX


def test_montar_roteiro_repassa_nomes_trocados_e_evita_fallback_invalido(tmp_path):
    ref = _referencia_com_frases(tmp_path, [
        {"inicio_s": 0.0, "fim_s": 5.0, "texto": "My friend Mateo heard whistling at night."},
        {"inicio_s": 5.0, "fim_s": 9.0, "texto": "Mateo never came back."},
    ], identificador="nome-na-capa")
    roteiro = modelado.montar_roteiro(
        ref, [{"de": "Mateo", "para": "Diego"}], capa="NEVER TRUST MATEO"
    )
    assert "mateo" not in roteiro["gancho_tela"]["texto"].casefold()
    assert roteiro["gancho_tela"]["politica_capa"] == modelado.POLITICA_CAPA

    # Sem fallback invalido quando todos os tokens sao funcionais.
    res = modelado.texto_da_capa(None, "And if the of with from into", "The of and")
    assert modelado.problema_capa_frase_inteira(res) is None
    assert len(res) <= modelado.CAPA_MAX_CARACTERES
    capa.layout_titulo(res)


def test_cli_modelar_repassa_capa_salva_para_o_roteiro(tmp_path, monkeypatch):
    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    monkeypatch.setenv("DRAMAMUSE_PERFIL", "en_folclore")
    monkeypatch.setattr(llm, "completar", lambda m, **_kw: json.dumps({
        "cultura": "equatoriana",
        "nomes_inventados": [],
        "titulo": "Not Your Mother",
        "capa": "LOOK AT HER FEET",
        "grafias": [],
    }))
    capturado = {}

    def fake_rodar(tema, out_dir, **kwargs):
        capturado["roteiro"] = kwargs["roteiro_avulso"]
        return {"pasta": str(tmp_path / "out" / tema), "mp4": "x.mp4", "srt": "x.srt", "post": "x.md"}

    monkeypatch.setattr(pipeline, "rodar_tema", fake_rodar)
    monkeypatch.setattr(cli, "carregar_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", ["dramamuse", "--modelar", "--out", str(tmp_path / "out")])
    cli.main()

    assert capturado["roteiro"]["gancho_tela"]["texto"] == "LOOK AT HER FEET"
    salvo = json.loads((raiz / "referencias" / ID_TUNDA / "trocas.json").read_text(encoding="utf-8"))
    assert salvo["capa"] == "LOOK AT HER FEET"


def test_retomada_modelado_nao_reescreve_gancho_tela_salvo(tmp_path, monkeypatch):
    """Roteiro antigo sem politica_capa mantem seu gancho_tela e passa no verificar como aviso."""
    from PIL import Image
    from dramamuse import audiovisual, verificar

    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    monkeypatch.setenv("DRAMAMUSE_DADOS", str(raiz))
    ref = _referencia(raiz, ID_TUNDA)
    roteiro_antigo = modelado.montar_roteiro(ref, [])
    roteiro_antigo["gancho_tela"]["texto"] = "DID YOU KNOW THAT IN THE"
    roteiro_antigo["gancho_tela"].pop("politica_capa", None)
    tts_chamadas = []

    monkeypatch.setattr(tts, "sintetizar_cenas", _tts_grava_e_conta(tts_chamadas))
    monkeypatch.setattr(render, "planejar_tomadas", lambda *a, **k: [])
    monkeypatch.setattr(render, "montar_tomadas", _montar_falso)
    monkeypatch.setattr(capa, "queimar_no_frame0", _queimar_falso)
    monkeypatch.setattr(musica, "escolher", lambda *args, **kwargs: None)
    monkeypatch.setattr("dramamuse.temas.julgar_roteiro", lambda *a, **k: (9.0, "ok"))

    def interrompe(*a, **k):
        raise recuperacao.Permanente("imagem interrompida")

    monkeypatch.setattr(minimax, "gerar_imagem", interrompe)
    out = tmp_path / "out"
    with pytest.raises(recuperacao.Permanente, match="imagem interrompida"):
        pipeline.rodar_tema("ep-retomada", str(out), dry_run=True, roteiro_avulso=roteiro_antigo)
    assert len(tts_chamadas) == 1

    # Na retomada, a regra nova produz outro gancho_tela (com politica_capa=1), mas o salvo permanece.
    roteiro_novo = modelado.montar_roteiro(ref, [], capa="NOT YOUR MOTHER")
    assert roteiro_novo["gancho_tela"]["texto"] == "NOT YOUR MOTHER"
    assert roteiro_novo["gancho_tela"]["politica_capa"] == modelado.POLITICA_CAPA

    monkeypatch.setattr("dramamuse.temas.julgar_roteiro",
                        lambda *a, **k: pytest.fail("nao deve rejulgar na retomada"))
    monkeypatch.setattr(minimax, "gerar_imagem",
                        lambda prompt, destino, **k: _imagem_falsa(prompt, destino))

    resultado = pipeline.rodar_tema("ep-retomada", str(out), dry_run=True,
                                    roteiro_avulso=roteiro_novo)
    pasta = Path(resultado["pasta"])
    final = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert len(tts_chamadas) == 1
    assert final["gancho_tela"]["texto"] == "DID YOU KNOW THAT IN THE"
    assert "politica_capa" not in final["gancho_tela"]
    assert temas.recibo_jev_valido(final["jev"], final, dry_run=True)

    # Verificar no episodio retomado antigo: capa_frase_inteira aprova como aviso (obrigatoria=False).
    monkeypatch.setattr(verificar, "_ffprobe", lambda _: {
        "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1080,
                     "height": 1920, "r_frame_rate": "30/1"},
                    {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"}],
        "format": {"duration": "30.0"}})
    monkeypatch.setattr(verificar, "_moov_antes_de_mdat", lambda _: True)
    monkeypatch.setattr(verificar, "_lufs", lambda _: -14.0)
    monkeypatch.setattr(verificar, "_pausas_mudas", lambda *_: 0)
    monkeypatch.setattr(verificar, "_inicio_da_fala", lambda _: 0.0)
    monkeypatch.setattr(verificar, "_quadro", lambda *_: Image.new("RGB", (64, 64), "yellow"))
    monkeypatch.setattr(audiovisual, "medir", lambda *_: ([], {"fixture": "retomada"}))

    rel_antigo = verificar.verificar(str(pasta))
    chk_antigo = next(c for c in rel_antigo["checagens"] if c["nome"] == "capa_frase_inteira")
    assert chk_antigo["ok"] is True
    assert chk_antigo["obrigatoria"] is False
    assert chk_antigo["estado"] == "NOT_MEASURED"

    # Roteiro novo (com politica_capa=1) e capa cortada reprova em capa_frase_inteira.
    final["gancho_tela"]["politica_capa"] = modelado.POLITICA_CAPA
    (pasta / "roteiro.json").write_text(json.dumps(final), encoding="utf-8")
    rel_novo = verificar.verificar(str(pasta))
    chk_novo = next(c for c in rel_novo["checagens"] if c["nome"] == "capa_frase_inteira")
    assert chk_novo["ok"] is False
    assert chk_novo["obrigatoria"] is True
    assert chk_novo["estado"] == "FAIL"


def test_cultura_e_trocas_e_reescrever_imagens_usam_effort_low(tmp_path, monkeypatch):
    chamadas: list[tuple[str | None, int | None]] = []

    def fake_completar(mensagens, *, effort=None, max_tokens=None):
        chamadas.append((effort, max_tokens))
        if len(chamadas) == 1:
            return json.dumps({"cultura": "equatoriana", "nomes_inventados": [],
                               "titulo": "Not Your Mother", "capa": "LOOK AT HER FEET", "grafias": []})
        return json.dumps({"imagens": []})

    monkeypatch.setattr(llm, "completar", fake_completar)
    res = modelado.cultura_e_trocas("La Tunda called.", dry_run=False, referencia_id="v-low")
    assert res["cultura"] == "equatoriana"

    raiz = tmp_path / "dados"
    _criar_referencia(raiz, ID_TUNDA)
    ref = _referencia(raiz, ID_TUNDA)
    roteiro = modelado.montar_roteiro(ref, [], cultura="equatoriana")
    modelado.reescrever_imagens(roteiro, dry_run=False, referencia=ref, usar_cache=False)
    assert chamadas == [("low", 8192), ("low", 8192)]
