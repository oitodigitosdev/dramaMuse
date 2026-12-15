"""Comportamento de scripts/analise_desempenho.py (offline, fixtures em tmp_path)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "analise_desempenho.py"
LIDO = "2026-11-30 12:00 BRT"
PUBLICADO = "2026-11-20 21:01 BRT"
AVISO_AMOSTRA = "Amostra pequena (n<10): trate como pista, não conclusão."


def _carregar_modulo():
    spec = importlib.util.spec_from_file_location("analise_desempenho_teste", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


MODULO = _carregar_modulo()


def _gravar(caminho: Path, dados) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def _roteiro(**mudancas):
    roteiro = {
        "modo": "modelado",
        "titulo": "The Ticking Roof",
        "gancho_tela": {"texto": "In the Philippines, if you hear"},
        "cenas": [
            {"fala": "First sentence here. Second one follows.", "imagens": [{}, {}]},
            {"fala": "More words here.", "imagens": [{}]},
        ],
    }
    roteiro.update(mudancas)
    return roteiro


def _manifesto(**mudancas):
    dados = {
        "duracao_narracao_s": 100.0,
        "provedor_tts": "gemini",
        "humor": "relato_sobrenatural",
        "trilha": "faixa.mp3",
    }
    dados.update(mudancas)
    return dados


def _post(episodio, rede, *, publicado=PUBLICADO, views=None, watch=None,
          reactions=None, comments=None, shares=None, saves=None, youtube=None,
          buffer=None):
    metricas = {"views": views, "averageTimeWatched": watch}
    for chave, valor in (
        ("reactions", reactions), ("comments", comments),
        ("shares", shares), ("saves", saves),
    ):
        if valor is not None:
            metricas[chave] = valor
    if buffer is not None:
        metricas = buffer
    return {
        "episodio": episodio,
        "rede": rede,
        "publicado_brt": publicado,
        "buffer_metricas": metricas,
        "youtube_api": youtube,
    }


def _rodar(tmp_path: Path, posts, episodios=None, *, lido=LIDO,
           nome="20261130T1200Z.json", extra_snapshots=None, min_horas=None):
    metricas_dir = tmp_path / "metricas"
    out_dir = tmp_path / "out"
    saida = tmp_path / "saida"
    _gravar(metricas_dir / nome, {"lido_em_brt": lido, "posts": posts})
    for outro_nome, dados in (extra_snapshots or {}).items():
        _gravar(metricas_dir / outro_nome, dados)
    out_dir.mkdir(parents=True, exist_ok=True)
    for episodio, (roteiro, manifesto) in (episodios or {}).items():
        pasta = out_dir / episodio
        pasta.mkdir(parents=True, exist_ok=True)
        if roteiro is not None:
            _gravar(pasta / "roteiro.json", roteiro)
        if manifesto is not None:
            _gravar(pasta / "manifesto.json", manifesto)

    argumentos = [
        sys.executable, str(SCRIPT),
        "--metricas", str(metricas_dir),
        "--out", str(out_dir),
        "--saida", str(saida),
    ]
    if min_horas is not None:
        argumentos += ["--min-horas", str(min_horas)]
    resultado = subprocess.run(
        argumentos, cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert resultado.returncode == 0, resultado.stderr
    analise = json.loads((saida / "analise.json").read_text(encoding="utf-8"))
    md = (saida / "analise.md").read_text(encoding="utf-8")
    return analise, md


def _episodios(analise):
    return {ep["episodio"]: ep for ep in analise["episodios"]}


def _nomes_na_tabela(md: str) -> list[str]:
    return [
        linha.split("|")[1].strip()
        for linha in md.splitlines()
        if linha.startswith("| avulso-")
    ]


def test_snapshot_mais_recente_pelo_nome(tmp_path):
    velho = {"lido_em_brt": "2026-11-29 23:59 BRT",
             "posts": [_post("ep-velho", "tiktok", views=1)]}
    analise, _ = _rodar(
        tmp_path,
        [_post("ep-novo", "tiktok", views=2)],
        nome="20261130T0900Z.json",
        extra_snapshots={
            "20261129T2359Z.json": velho,
            # `.md` com nome mais novo nao e snapshot e nao pode ser escolhido.
            "20261201T0000Z.md": {"lido_em_brt": "2026-12-01 00:00 BRT", "posts": []},
        },
    )

    assert analise["snapshot"] == "20261130T0900Z.json"
    assert analise["lido_em"] == LIDO
    assert list(_episodios(analise)) == ["ep-novo"]


def test_post_mais_novo_que_min_horas_fica_fora(tmp_path):
    posts = [
        # Exatamente 48 h antes da leitura: entra no corte padrao.
        _post("avulso-2026-11-28-manha", "tiktok",
              publicado="2026-11-28 12:00 BRT", views=10),
        _post("avulso-2026-11-30-manha", "tiktok",
              publicado="2026-11-30 09:00 BRT", views=99),
    ]
    episodios = {
        nome: (_roteiro(), _manifesto())
        for nome in ("avulso-2026-11-28-manha", "avulso-2026-11-30-manha")
    }

    padrao, _ = _rodar(tmp_path / "padrao", posts, episodios)
    assert list(_episodios(padrao)) == ["avulso-2026-11-28-manha"]
    assert padrao["n_episodios"] == 1

    curto, _ = _rodar(tmp_path / "curto", posts, episodios, min_horas=2)
    assert sorted(_episodios(curto)) == [
        "avulso-2026-11-28-manha", "avulso-2026-11-30-manha",
    ]


def test_metricas_por_rede_e_retencao(tmp_path):
    posts = [
        _post("ep", "tiktok", views=1000, watch=25.0, reactions=7,
              comments=2, shares=1, saves=3),
        # YouTube usa viewCount da API, nao as views do Buffer.
        _post("ep", "youtube", views=3, youtube={"viewCount": 55, "likeCount": 9}),
        _post("ep-sem-api", "youtube", views=9, youtube=None),
        _post("ep", "instagram", buffer={}),
        _post("ep-sem-manifesto", "tiktok", views=4, watch=10.0),
    ]
    episodios = {
        "ep": (_roteiro(), _manifesto(duracao_narracao_s=100.0)),
        "ep-sem-api": (_roteiro(), _manifesto(duracao_narracao_s=50.0)),
        "ep-sem-manifesto": (_roteiro(), None),
    }
    analise, _ = _rodar(tmp_path, posts, episodios)
    eps = _episodios(analise)

    tiktok = eps["ep"]["redes"]["tiktok"]
    assert tiktok["views"] == 1000
    assert tiktok["watch_medio_s"] == pytest.approx(25.0)
    assert tiktok["retencao"] == pytest.approx(0.25)
    assert tiktok["likes"] == 7
    assert tiktok["comentarios"] == 2
    assert tiktok["shares"] == 1
    assert tiktok["saves"] == 3

    assert eps["ep"]["redes"]["youtube"]["views"] == 55
    assert eps["ep-sem-api"]["redes"]["youtube"]["views"] == 9
    assert eps["ep"]["redes"]["instagram"]["views"] is None
    assert eps["ep"]["redes"]["instagram"]["watch_medio_s"] is None

    # Sem duracao no manifesto nao ha retencao, mas a metrica bruta fica.
    sem_manifesto = eps["ep-sem-manifesto"]
    assert sem_manifesto["caracteristicas"]["duracao_s"] is None
    assert sem_manifesto["redes"]["tiktok"]["watch_medio_s"] == pytest.approx(10.0)
    assert sem_manifesto["redes"]["tiktok"]["retencao"] is None


def test_episodio_sem_roteiro_entra_com_caracteristicas_null(tmp_path):
    posts = [
        _post("avulso-2026-11-20-noite", "tiktok", views=12, watch=5.0),
        {"episodio": "avulso-2026-11-20-noite", "rede": "instagram",
         "publicado_brt": PUBLICADO, "buffer_metricas": None, "youtube_api": None},
    ]
    analise, md = _rodar(tmp_path, posts, episodios={})
    ep = analise["episodios"][0]

    assert ep["caracteristicas"] is None
    assert ep["redes"]["tiktok"]["views"] == 12
    assert ep["redes"]["tiktok"]["retencao"] is None
    assert ep["redes"]["instagram"]["views"] is None
    assert "avulso-2026-11-20-noite" in md


def test_caracteristicas_do_roteiro_e_do_manifesto(tmp_path):
    roteiro = {
        # sem `modo`: o padrao e 'inventado'; gancho como string tambem vale.
        "gancho_tela": "A string hook",
        "cenas": [
            {"fala": "One two. Three four.", "imagens": [{}, {}]},
            {"fala": "Five.", "imagens": [{}]},
        ],
    }
    posts = [_post("avulso-2026-11-20-noite", "tiktok",
                   publicado="2026-11-20 21:01 BRT", views=1, watch=10.0)]
    analise, _ = _rodar(
        tmp_path, posts, {"avulso-2026-11-20-noite": (roteiro, _manifesto())},
    )
    carac = analise["episodios"][0]["caracteristicas"]

    assert carac["modo"] == "inventado"
    assert carac["gancho_tela"] == "A string hook"
    assert carac["primeira_frase"] == "One two."
    assert carac["palavras"] == 5
    assert carac["n_cenas"] == 2
    assert carac["n_imagens"] == 3
    assert carac["turno"] == "noite"
    assert carac["hora_publicacao"] == "21:01"
    assert carac["duracao_s"] == pytest.approx(100.0)
    assert carac["provedor_tts"] == "gemini"
    assert carac["humor"] == "relato_sobrenatural"
    assert carac["trilha"] == "faixa.mp3"


def test_spearman_monotonico_e_com_empates():
    assert MODULO.spearman([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) == pytest.approx(1.0)
    assert MODULO.spearman([1, 2, 3, 4, 5], [10, 8, 6, 4, 2]) == pytest.approx(-1.0)

    # Empate nos postos de x: a nota media (1,5) e (1,5) evita o 1,0 falso.
    assert MODULO.spearman([10, 10, 20, 30, 40], [1, 2, 3, 4, 5]) == pytest.approx(
        0.974679, abs=1e-5,
    )
    # Sequencia constante deixa a correlacao indefinida.
    assert MODULO.spearman([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]) is None


def test_correlacoes_e_grupos_com_amostra_suficiente(tmp_path):
    posts = []
    episodios = {}
    for indice in range(6):
        turno = "manha" if indice % 2 == 0 else "noite"
        nome = f"avulso-2026-11-{10 + indice:02d}-{turno}"
        modo = "modelado" if indice < 3 else "inventado"
        posts.append(_post(
            nome, "tiktok", views=(indice + 1) * 100,
            watch=10.0 + indice, reactions=indice,
        ))
        episodios[nome] = (
            _roteiro(modo=modo),
            _manifesto(duracao_narracao_s=60.0 + indice * 10.0),
        )

    analise, md = _rodar(tmp_path, posts, episodios)

    assert analise["correlacoes"]["tiktok"]["views"]["duracao_s"] == {
        "spearman": 1.0, "n": 6,
    }
    assert analise["correlacoes"]["tiktok"]["views"]["duracao_s"]["n"] == 6

    grupos = analise["grupos"]["tiktok"]
    modelado = grupos["modo"]["modelado"]
    assert modelado["n"] == 3
    assert modelado["mediana_views"] == 200.0
    assert modelado["mediana_watch"] == 11.0
    assert modelado["mediana_retencao"] == pytest.approx(11.0 / 70.0)
    inventado = grupos["modo"]["inventado"]
    assert inventado["n"] == 3
    assert inventado["mediana_views"] == 500.0
    assert inventado["mediana_watch"] == 14.0
    assert inventado["mediana_retencao"] == pytest.approx(14.0 / 100.0)
    assert grupos["turno"]["manha"]["n"] == 3
    assert grupos["turno"]["noite"]["n"] == 3
    assert grupos["humor"]["relato_sobrenatural"]["n"] == 6

    assert "| tiktok | modo | modelado | 3 | 200 | 11 s |" in md
    assert "| tiktok | modo | inventado | 3 | 500 | 14 s |" in md


def test_correlacao_so_entra_com_n_maior_ou_igual_a_5(tmp_path):
    posts = []
    episodios = {}
    for indice in range(4):
        nome = f"avulso-2026-11-{10 + indice:02d}-manha"
        posts.append(_post(nome, "tiktok", views=100 + indice, watch=5.0))
        episodios[nome] = (_roteiro(), _manifesto(duracao_narracao_s=50.0 + indice))

    analise, md = _rodar(tmp_path, posts, episodios)

    assert analise["correlacoes"] == {}
    assert "Sem pares suficientes (n>=5)." in md
    assert analise["n_episodios"] == 4
    assert md.rstrip().splitlines()[-1] == AVISO_AMOSTRA


def test_md_ordena_por_views_do_tiktok_e_trunca_a_frase(tmp_path):
    frase_longa = " ".join(["palavra"] * 30) + "."
    nomes = {
        # Nome em ordem alfabetica inversa das views, de proposito.
        "avulso-2026-11-01-manha": 50,
        "avulso-2026-11-02-manha": 500,
        "avulso-2026-11-03-manha": 100,
    }
    posts = [
        _post(nome, "tiktok", views=views, watch=5.0)
        for nome, views in nomes.items()
    ]
    episodios = {
        nome: (_roteiro(cenas=[{"fala": frase_longa, "imagens": [{}]}]), _manifesto())
        for nome in nomes
    }
    analise, md = _rodar(tmp_path, posts, episodios)

    assert _nomes_na_tabela(md) == [
        "avulso-2026-11-02-manha",
        "avulso-2026-11-03-manha",
        "avulso-2026-11-01-manha",
    ]
    linha_02 = next(
        linha for linha in md.splitlines()
        if linha.startswith("| avulso-2026-11-02-manha ")
    )
    frase_celula = linha_02.split("|")[4].strip()
    assert frase_celula.endswith("…")
    assert len(frase_celula) <= 80
    assert md.rstrip().splitlines()[-1] == AVISO_AMOSTRA
    assert "| tiktok | modo | modelado | 3 |" in md


def test_aviso_de_amostra_pequena_nao_aparece_com_n_10(tmp_path):
    posts = []
    episodios = {}
    for indice in range(10):
        nome = f"avulso-2026-11-{10 + indice:02d}-manha"
        posts.append(_post(nome, "tiktok", views=10 + indice, watch=4.0))
        episodios[nome] = (_roteiro(), _manifesto())

    analise, md = _rodar(tmp_path, posts, episodios)

    assert analise["n_episodios"] == 10
    assert AVISO_AMOSTRA not in md


def test_cli_sem_snapshot_falha_sem_traceback(tmp_path):
    metricas = tmp_path / "vazio"
    metricas.mkdir()
    resultado = subprocess.run(
        [sys.executable, str(SCRIPT),
         "--metricas", str(metricas),
         "--out", str(tmp_path / "out"),
         "--saida", str(tmp_path / "saida")],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )

    assert resultado.returncode == 1
    assert "snapshot" in resultado.stderr
    assert "Traceback" not in resultado.stderr


def test_metrica_none_fica_fora_da_mediana_e_do_spearman(tmp_path):
    posts = []
    episodios = {}
    for indice in range(6):
        nome = f"avulso-2026-11-{10 + indice:02d}-manha"
        # Episodio 5 sem views/watch e episodio 4 sem watch: ausente nao pode virar 0.
        views = (indice + 1) * 100 if indice < 5 else None
        watch = (indice + 1) * 10.0 if indice < 4 else None
        posts.append(_post(nome, "tiktok", views=views, watch=watch))
        episodios[nome] = (
            _roteiro(modo="modelado"),
            _manifesto(duracao_narracao_s=50.0 + indice * 10.0),
        )

    analise, _ = _rodar(tmp_path, posts, episodios)

    # Com 6 episodios e 1 None, sobram 5 pares monotonicos (spearman=1.0, n=5).
    assert analise["correlacoes"]["tiktok"]["views"]["duracao_s"] == {
        "spearman": 1.0, "n": 5,
    }
    # Com 2 None em watch, sobram 4 pares (< 5): nao pode entrar na correlacao.
    assert "watch_medio_s" not in analise["correlacoes"]["tiktok"]
    assert "retencao" not in analise["correlacoes"]["tiktok"]

    # Mediana de [100..500] = 300 (se None virasse 0 seria 250);
    # mediana de [10..40] = 25 (se None virasse 0 seria 15).
    grupo = analise["grupos"]["tiktok"]["modo"]["modelado"]
    assert grupo["n"] == 6
    assert grupo["mediana_views"] == pytest.approx(300.0)
    assert grupo["mediana_watch"] == pytest.approx(25.0)


def test_cena_sem_imagens_usa_prompt_imagem_ou_none(tmp_path):
    posts = [
        _post("ep-legado", "tiktok", views=10, watch=5.0),
        _post("ep-sem-imagem", "tiktok", views=20, watch=6.0),
        _post("ep-misto", "tiktok", views=30, watch=7.0),
    ]
    episodios = {
        "ep-legado": (
            _roteiro(cenas=[
                {"fala": "Cena um.", "prompt_imagem": "xilogravura floresta"},
                {"fala": "Cena dois.", "prompt_imagem": "xilogravura cabana"},
            ]),
            _manifesto(),
        ),
        "ep-sem-imagem": (
            _roteiro(cenas=[
                {"fala": "So texto."},
                {"fala": "Mais texto."},
            ]),
            _manifesto(),
        ),
        "ep-misto": (
            _roteiro(cenas=[
                {"fala": "Com lista.", "imagens": [{}, {}]},
                {"fala": "Com legado.", "prompt_imagem": "xilogravura porta"},
                {"fala": "Sem campo."},
            ]),
            _manifesto(),
        ),
    }

    analise, _ = _rodar(tmp_path, posts, episodios)
    eps = _episodios(analise)

    assert eps["ep-legado"]["caracteristicas"]["n_imagens"] == 2
    assert eps["ep-sem-imagem"]["caracteristicas"]["n_imagens"] is None
    assert eps["ep-misto"]["caracteristicas"]["n_imagens"] == 3


def test_json_nao_snapshot_e_ignorado(tmp_path):
    analise, _ = _rodar(
        tmp_path / "com-snapshot",
        [_post("ep-certo", "tiktok", views=42)],
        nome="20261130T0900Z.json",
        extra_snapshots={
            "z-resumo.json": {"lido_em_brt": LIDO, "posts": [_post("ep-errado", "tiktok", views=1)]},
            "20261130T090000Z.json": {"lido_em_brt": LIDO, "posts": []},
            "ultimo.json": {"lido_em_brt": LIDO, "posts": []},
        },
    )

    assert analise["snapshot"] == "20261130T0900Z.json"
    assert list(_episodios(analise)) == ["ep-certo"]

    so_outros = tmp_path / "so-outros"
    _gravar(so_outros / "resumo.json", {"lido_em_brt": LIDO, "posts": []})
    _gravar(so_outros / "20261130T090000Z.json", {"lido_em_brt": LIDO, "posts": []})
    assert MODULO.escolher_snapshot(so_outros) is None


def _ep_tiktok(nome: str, publicado_brt: str, views: int, watch: float, retencao: float) -> dict:
    return {
        "episodio": nome,
        "redes": {
            "tiktok": {
                "publicado_brt": publicado_brt,
                "views": views,
                "watch_medio_s": watch,
                "retencao": retencao,
            }
        },
    }


def test_avaliar_experimento_early_stopping_aborta_em_3_posts_piores():
    eps = [
        _ep_tiktok("ep-antes", "2026-12-01 08:30 BRT", 200, 5.0, 0.06),
        _ep_tiktok("ep-1", "2026-12-05 08:30 BRT", 100, 3.1, 0.03),
        _ep_tiktok("ep-2", "2026-12-05 21:00 BRT", 110, 3.5, 0.035),
        _ep_tiktok("ep-3", "2026-12-06 08:30 BRT", 95, 3.8, 0.04),
    ]
    res = MODULO.avaliar_experimento(
        eps, desde_brt="2026-12-05 08:30 BRT", base_watch_s=4.2, base_retencao=0.0425,
    )
    assert res["n_posts_tiktok"] == 3
    assert res["decisao"] == "abortar_cedo"
    assert res["early_stopping"] is True
    assert res["fase1_validada"] is False


def test_avaliar_experimento_continua_com_sinal_positivo_e_valida_fase1():
    eps = [
        _ep_tiktok(f"ep-{i}", f"2026-12-{5 + i:02d} 08:30 BRT", 1500, 14.0, 0.38)
        for i in range(6)
    ]
    res = MODULO.avaliar_experimento(
        eps, desde_brt="2026-12-05 08:30 BRT", base_watch_s=4.2, base_retencao=0.0425,
    )
    assert res["n_posts_tiktok"] == 6
    assert res["decisao"] == "manter"
    assert res["early_stopping"] is False
    assert res["fase1_validada"] is True

    md = MODULO.montar_md({
        "lido_em": "2026-12-12 08:00 BRT",
        "min_horas": 48.0,
        "n_episodios": 6,
        "episodios": [],
        "correlacoes": {},
        "grupos": {},
        "experimento": res,
    })
    assert "## Experimento em curso" in md
    assert "meta Fase 1 atingida: sim" in md


def test_template_ausente_vira_dossie_e_agrupa_com_retencao(tmp_path):
    posts = []
    episodios = {}
    for indice in range(4):
        nome = f"avulso-2026-11-{10 + indice:02d}-manha"
        posts.append(_post(nome, "tiktok", views=(indice + 1) * 100, watch=10.0))
        episodios[nome] = (_roteiro(), _manifesto(duracao_narracao_s=50.0))
    # Episodio com o campo do registro entra no mesmo grupo dos antigos (dossie).
    posts.append(_post("avulso-2026-11-20-manha", "tiktok", views=900, watch=20.0))
    episodios["avulso-2026-11-20-manha"] = (
        _roteiro(), _manifesto(duracao_narracao_s=50.0, template="dossie"),
    )

    analise, md = _rodar(tmp_path, posts, episodios)
    eps = _episodios(analise)

    assert eps["avulso-2026-11-10-manha"]["caracteristicas"]["template"] == "dossie"
    assert eps["avulso-2026-11-20-manha"]["caracteristicas"]["template"] == "dossie"

    grupo = analise["grupos"]["tiktok"]["template"]["dossie"]
    assert grupo["n"] == 5
    assert grupo["mediana_views"] == pytest.approx(300.0)
    assert grupo["mediana_watch"] == pytest.approx(10.0)
    assert grupo["mediana_retencao"] == pytest.approx(0.2)
    # Um so template com dados: a secao comparativa nao aparece.
    assert "## Por template" not in md


def test_secao_por_template_compara_rede_e_avisa_amostra_pequena():
    episodios = []
    for template, views, watch in (("dossie", 100, 10.0), ("dossie", 300, 12.0),
                                   ("animado", 900, 20.0)):
        episodios.append({
            "episodio": f"ep-{template}-{views}",
            "caracteristicas": {"template_rotacao": template, "duracao_s": 50.0},
            "redes": {"tiktok": {"views": views, "watch_medio_s": watch,
                                 "retencao": watch / 50.0}},
        })
    analise = {
        "lido_em": LIDO,
        "min_horas": 48.0,
        "n_episodios": len(episodios),
        "episodios": episodios,
        "correlacoes": {},
        "grupos": MODULO.medianas_por_grupo(episodios),
    }
    md = MODULO.montar_md(analise)

    assert "## Por template" in md
    assert "| tiktok | dossie | 2 | 200 | 11 s | 22% |" in md
    assert "| tiktok | animado | 1 | 900 | 20 s | 40% |" in md
    assert f"<{MODULO.EXPERIMENTO_MIN_POSTS} posts" in md


def test_relatorio_exclui_dossies_fora_da_rotacao_da_comparacao(tmp_path):
    posts = []
    episodios = {}
    for i in range(27):
        nome = f"avulso-2026-11-{i + 1:02d}-manha"
        if i < 21:
            views = 100
            manifesto = _manifesto()
            if i == 20:
                _gravar(tmp_path / "out" / nome / "template.json",
                        {"template": "dossie", "origem": "rotacao_unica"})
        else:
            views = 900
            manifesto = _manifesto(template="animado", duracao_narracao_s=50.0)
            _gravar(tmp_path / "out" / nome / "template.json",
                    {"template": "animado", "origem": "rotacao"})
        posts.append(_post(nome, "tiktok", views=views, watch=20.0))
        episodios[nome] = (_roteiro(), manifesto)

    analise, md = _rodar(tmp_path, posts, episodios)

    assert analise["grupos"]["tiktok"]["template"]["dossie"]["n"] == 21
    tabela = md.split("## Por template", 1)[1]
    assert "| tiktok | animado | 6 | 900 | 20 s | 40% |" in tabela
    assert "| tiktok | dossie |" not in tabela
    assert "Amostra pequena por template (<6 posts)" in tabela
    assert "outro template em tiktok (0)" in tabela


def test_roteiro_e_roteiro_rotacao_nas_caracteristicas(tmp_path):
    out_dir = tmp_path / "out"
    pasta = out_dir / "ep"
    pasta.mkdir(parents=True, exist_ok=True)
    _gravar(pasta / "roteiro.json", _roteiro())
    _gravar(pasta / "manifesto.json", _manifesto())

    # Sem `roteiro_template.json` (episodio antigo): padrao "espelho".
    carac = MODULO.caracteristicas_do_episodio("ep", out_dir)
    assert carac["roteiro"] == "espelho"
    assert carac["roteiro_rotacao"] is None

    _gravar(pasta / "roteiro_template.json",
            {"template": "ficha", "versao": 1, "variantes": {}, "origem": "rotacao"})
    carac = MODULO.caracteristicas_do_episodio("ep", out_dir)
    assert carac["roteiro"] == "ficha"
    assert carac["roteiro_rotacao"] == "ficha"

    # Fora da rotacao o roteiro conta no grupo geral, mas nao na comparacao.
    _gravar(pasta / "roteiro_template.json",
            {"template": "ficha", "versao": 1, "variantes": {}, "origem": "fixo"})
    carac = MODULO.caracteristicas_do_episodio("ep", out_dir)
    assert carac["roteiro"] == "ficha"
    assert carac["roteiro_rotacao"] is None


def test_medianas_por_grupo_inclui_roteiro():
    assert "roteiro" in MODULO.CATEGORICAS
    assert "roteiro_rotacao" not in MODULO.CATEGORICAS
    episodios = [
        {
            "episodio": "ep-1",
            "caracteristicas": {"roteiro": "espelho", "roteiro_rotacao": None},
            "redes": {"tiktok": {"views": 100, "watch_medio_s": 10.0,
                                 "retencao": 0.1}},
        },
        {
            "episodio": "ep-2",
            "caracteristicas": {"roteiro": "sobreviva", "roteiro_rotacao": "sobreviva"},
            "redes": {"tiktok": {"views": 300, "watch_medio_s": 20.0,
                                 "retencao": 0.2}},
        },
    ]
    grupos = MODULO.medianas_por_grupo(episodios)
    assert grupos["tiktok"]["roteiro"]["espelho"]["n"] == 1
    assert grupos["tiktok"]["roteiro"]["espelho"]["mediana_views"] == 100.0
    assert grupos["tiktok"]["roteiro"]["sobreviva"]["mediana_views"] == 300.0
    assert "roteiro_rotacao" not in grupos["tiktok"]


def test_grupos_medianas_sem_roteiro_rotacao():
    episodios = [
        _ep_roteiro("ep-1", "espelho", rotacao=False),
        _ep_roteiro("ep-2", "sobreviva", rotacao=True),
    ]
    md = _md_por_roteiro(episodios)
    grupos = md.split("## Grupos (medianas)", 1)[1].split("## Por template", 1)[0]
    assert "roteiro_rotacao" not in grupos
    assert "## Por roteiro" in md


def _ep_roteiro(nome, roteiro, *, views=1000, watch=10.0, retencao=None,
                rede="tiktok", rotacao=True, variantes=None,
                comentarios=None, shares=None):
    if retencao is None:
        retencao = watch / 100.0
    met = {"views": views, "watch_medio_s": watch, "retencao": retencao}
    if comentarios is not None:
        met["comentarios"] = comentarios
    if shares is not None:
        met["shares"] = shares
    return {
        "episodio": nome,
        "caracteristicas": {
            "roteiro": roteiro,
            "roteiro_rotacao": roteiro if rotacao else None,
            "duracao_s": 100.0,
            "roteiro_variantes": variantes or {},
        },
        "redes": {rede: met},
    }


def _md_por_roteiro(episodios):
    return MODULO.montar_md({
        "lido_em": LIDO,
        "min_horas": 48.0,
        "n_episodios": len(episodios),
        "episodios": episodios,
        "correlacoes": {},
        "grupos": MODULO.medianas_por_grupo(episodios),
        "por_roteiro": MODULO.medianas_por_roteiro(episodios),
    })


def test_taxas_por_1k_medianas_por_post():
    episodios = [
        _ep_roteiro("ep-1", "espelho", views=1000, watch=10.0, retencao=0.20,
                    comentarios=10, shares=10),
        _ep_roteiro("ep-2", "espelho", views=2000, watch=12.0, retencao=0.24,
                    comentarios=30, shares=20),
    ]
    grupos = MODULO.medianas_por_grupo(episodios, ("roteiro_rotacao",))
    grupo = grupos["tiktok"]["roteiro_rotacao"]["espelho"]
    # 10/1000*1000=10 e 30/2000*1000=15 -> mediana 12,5.
    assert grupo["comentarios_1k"] == pytest.approx(12.5)
    # 10/1000*1000=10 e 20/2000*1000=10 -> mediana 10.
    assert grupo["shares_1k"] == pytest.approx(10.0)


def test_taxas_por_1k_ignoram_post_sem_views():
    episodios = [
        _ep_roteiro("ep-1", "espelho", views=1000, comentarios=5, shares=2),
        _ep_roteiro("ep-2", "espelho", views=None, comentarios=99, shares=99),
    ]
    for ep in episodios:
        ep["redes"]["tiktok"].pop("retencao")
        if ep["redes"]["tiktok"]["views"] is None:
            ep["redes"]["tiktok"]["watch_medio_s"] = None
    grupo = MODULO.medianas_por_grupo(
        episodios, ("roteiro_rotacao",))["tiktok"]["roteiro_rotacao"]["espelho"]
    assert grupo["comentarios_1k"] == pytest.approx(5.0)
    assert grupo["shares_1k"] == pytest.approx(2.0)


def test_secao_por_template_mostra_taxas_por_1k():
    episodios = [
        _ep_roteiro("ep-1", "dossie", views=1000, watch=10.0, retencao=0.20,
                    comentarios=10, shares=10),
        _ep_roteiro("ep-2", "dossie", views=2000, watch=12.0, retencao=0.24,
                    comentarios=30, shares=20),
    ]
    for ep in episodios:
        ep["caracteristicas"]["template_rotacao"] = "dossie"
    md = _md_por_roteiro(episodios)
    assert "coment./1k views" in md
    assert "| tiktok | dossie | 2 | 1500 | 11 s | 22% | 12,5 | 10 |" in md


def test_situacao_base_e_coletando():
    episodios = [
        # Espelho com origem rotacao conta como base.
        _ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20),
        _ep_roteiro("s1", "sobreviva", watch=18.0, retencao=0.18),
    ]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert tabela["tiktok"]["espelho"]["situacao"] == "base"
    assert tabela["tiktok"]["sobreviva"]["situacao"] == "coletando"


def test_espelho_padrao_sem_rotacao_nao_entra_na_base():
    episodios = [
        # Episodio antigo sem roteiro_template.json: roteiro_rotacao None.
        _ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20, rotacao=False),
        _ep_roteiro("s1", "sobreviva", watch=18.0, retencao=0.18),
    ]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert "espelho" not in tabela["tiktok"]
    assert tabela["tiktok"]["sobreviva"]["situacao"] == "sem base"


def test_situacao_cortar_pior_que_metade_do_espelho():
    episodios = [_ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20)]
    episodios += [_ep_roteiro(f"t{i}", "top5", watch=5.0, retencao=0.05)
                  for i in range(3)]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert tabela["tiktok"]["top5"]["situacao"] == "cortar"


def test_situacao_candidato_com_amostra_suficiente_aguarda_base():
    episodios = [_ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20)]
    episodios += [_ep_roteiro(f"d{i}", "duelo", watch=22.0, retencao=0.40)
                  for i in range(MODULO.EXPERIMENTO_MIN_POSTS)]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert tabela["tiktok"]["duelo"]["situacao"] == "continuar"


def test_situacao_lider_melhor_retencao_com_watch_acima_do_espelho():
    episodios = [_ep_roteiro(f"e{i}", "espelho", watch=20.0, retencao=0.20)
                 for i in range(6)]
    episodios += [_ep_roteiro(f"d{i}", "duelo", watch=22.0, retencao=0.40)
                  for i in range(6)]
    episodios += [_ep_roteiro(f"s{i}", "sobreviva", watch=21.0, retencao=0.30)
                  for i in range(6)]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert tabela["tiktok"]["duelo"]["situacao"] == "lider"
    assert tabela["tiktok"]["sobreviva"]["situacao"] == "continuar"


@pytest.mark.parametrize(("watch_sobreviva", "lider"), [(23.0, "sobreviva"), (22.0, "duelo")])
def test_situacao_lider_desempata_por_watch_e_nome(watch_sobreviva, lider):
    episodios = [
        _ep_roteiro(f"{nome}-{i}", nome, watch=watch, retencao=retencao)
        for nome, watch, retencao in [
            ("espelho", 20.0, 0.20),
            ("duelo", 22.0, 0.40),
            ("sobreviva", watch_sobreviva, 0.40),
        ]
        for i in range(MODULO.EXPERIMENTO_MIN_POSTS)
    ]
    comando = """
import json
import runpy
import sys

medianas = runpy.run_path(sys.argv[1])["medianas_por_roteiro"]
tabela = medianas(json.load(sys.stdin))["tiktok"]
print(json.dumps([nome for nome, dados in tabela.items() if dados["situacao"] == "lider"]))
"""
    for seed in ("1", "2", "6", "7"):
        resultado = subprocess.run(
            [sys.executable, "-c", comando, str(SCRIPT)],
            input=json.dumps(episodios), capture_output=True, text=True, check=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        assert json.loads(resultado.stdout) == [lider], seed


def test_situacao_sem_base_quando_espelho_nao_tem_dados_na_rede():
    episodios = [
        _ep_roteiro("s1", "sobreviva", watch=18.0, retencao=0.18),
        _ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20, rede="youtube"),
    ]
    tabela = MODULO.medianas_por_roteiro(episodios)
    assert tabela["tiktok"]["sobreviva"]["situacao"] == "sem base"
    assert tabela["youtube"]["espelho"]["situacao"] == "base"


def test_tabela_variantes_por_roteiro():
    episodios = [
        _ep_roteiro("e1", "espelho", watch=20.0, retencao=0.20),
        _ep_roteiro("s1", "sobreviva", retencao=0.30,
                    variantes={"gancho": "would_you"}),
        _ep_roteiro("s2", "sobreviva", retencao=0.10,
                    variantes={"gancho": "would_you"}),
        _ep_roteiro("s3", "sobreviva", retencao=0.20,
                    variantes={"gancho": "atlas"}),
    ]
    md = _md_por_roteiro(episodios)
    assert "## Por roteiro" in md
    assert "| rede | roteiro | n |" in md
    assert "| tiktok | sobreviva | 3 |" in md
    assert "### Variantes" in md
    assert "| sobreviva | gancho | would_you | 2 | 20% |" in md
    assert "| sobreviva | gancho | atlas | 1 | 20% |" in md
    assert "Só vale depois que um roteiro vencer." in md


def test_par_atlas_na_rotacao_unica_nao_entra_no_experimento(tmp_path):
    pasta = tmp_path / "ep"
    pasta.mkdir()
    _gravar(pasta / "roteiro.json", _roteiro())
    _gravar(pasta / "manifesto.json", _manifesto())
    _gravar(pasta / "template.json", {"template": "atlas", "origem": "rotacao"})
    _gravar(pasta / "roteiro_template.json", {
        "template": "sobreviva", "origem": "rotacao_unica",
        "variantes": {"gancho": "atlas", "fecho": "ordem"},
    })
    ep = _ep_roteiro("ep", "sobreviva", watch=35.0, retencao=0.55)
    ep["caracteristicas"] = MODULO.caracteristicas_do_episodio("ep", tmp_path)
    assert MODULO.medianas_por_roteiro([ep]) == {}
    fixo = {**ep, "caracteristicas": {**ep["caracteristicas"], "origem_roteiro": "fixo"}}
    md = _md_por_roteiro([ep, fixo])
    assert "| tiktok | atlas / R5 Atlas | 1 |" in md
    assert "atlas / R5 Atlas" not in _md_por_roteiro([fixo])
