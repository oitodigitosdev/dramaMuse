import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("conferir_promocao",
                                              RAIZ / "scripts" / "conferir_promocao.py")
assert SPEC and SPEC.loader
cp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cp)

HEAD = "0123456789abcdef0123456789abcdef01234567"


def commit(sha, assunto="feat(verificar): mede a abertura"):
    return {"oid": sha, "messageHeadline": assunto}


def origem(numero, base="staging", mergeado="2026-12-01T12:00:00Z"):
    return {"number": numero, "base": {"ref": base}, "merged_at": mergeado}


def revisao(comentarios=(), reviews=(), head=HEAD):
    return {"comments": [{"body": c} for c in comentarios],
            "reviews": [{"body": r} for r in reviews],
            "headRefOid": head}


def test_pr_de_origem_com_veredito_no_head_final_passa():
    resultados = cp.conferir(
        "main",
        [commit("a" * 40)],
        {"a" * 40: [origem(7)]},
        {7: revisao(comentarios=[f"revisão concluída: veredito=ok para {HEAD}"])},
    )
    assert [r.linha() for r in resultados] == ["#7 ok 0123456"]
    assert all(r.ok for r in resultados)


def test_sha_curto_de_7_caracteres_basta():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(7)]},
        {7: revisao(reviews=[f"veredito=ok {HEAD[:7]}"])},
    )
    assert resultados[0].ok
    assert resultados[0].linha() == "#7 ok 0123456"


def test_veredito_em_sha_antigo_reprova():
    antigo = "fedcba9876543210fedcba9876543210fedcba98"
    resultados = cp.conferir(
        "main",
        [commit("b" * 40)],
        {"b" * 40: [origem(8)]},
        {8: revisao(comentarios=[f"veredito=ok {antigo}"], head=HEAD)},
    )
    assert [r.ok for r in resultados] == [False]
    assert resultados[0].linha() == "#8 FALHA sem comentário com veredito=ok no head 0123456"


def test_marca_sem_sha_do_head_reprova():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(9)]},
        {9: revisao(comentarios=["veredito=ok"])},
    )
    assert not resultados[0].ok


def test_commit_sem_pr_de_origem_reprova():
    resultados = cp.conferir("main", [commit("c" * 40)], {"c" * 40: []}, {})
    assert [r.ok for r in resultados] == [False]
    assert resultados[0].linha() == "#? FALHA commit ccccccc sem PR de origem em staging (push direto?)"


def test_commit_trazido_por_pr_de_outra_base_reprova():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(10, base="main")]},
        {10: revisao(comentarios=[f"veredito=ok {HEAD}"])},
    )
    assert not resultados[0].ok


def test_merge_commit_fica_isento():
    resultados = cp.conferir(
        "main",
        [commit(HEAD, assunto="Merge pull request #7 de fix/x")],
        {HEAD: []},
        {},
    )
    assert resultados == []


def test_mesmo_pr_em_varios_commits_conta_uma_vez():
    resultados = cp.conferir(
        "main",
        [commit("d" * 40), commit("e" * 40)],
        {"d" * 40: [origem(11)], "e" * 40: [origem(11)]},
        {11: revisao(comentarios=[f"veredito=ok {HEAD}"])},
    )
    assert [r.linha() for r in resultados] == ["#11 ok 0123456"]


def test_base_diferente_de_main_e_erro_de_uso():
    with pytest.raises(cp.ErroUso):
        cp.conferir("staging", [commit(HEAD)], {HEAD: [origem(7)]},
                    {7: revisao(comentarios=[f"veredito=ok {HEAD}"])})


def test_main_sai_2_quando_a_base_nao_e_main(monkeypatch):
    monkeypatch.setattr(cp, "ler_pr", lambda repo, numero: ("staging", [commit(HEAD)]))
    assert cp.main(["12"]) == 2


def test_main_sai_0_com_tudo_ok(monkeypatch, capsys):
    monkeypatch.setattr(cp, "ler_pr", lambda repo, numero: ("main", [commit(HEAD)]))
    monkeypatch.setattr(cp, "ler_origens", lambda repo, sha: [origem(7)])
    monkeypatch.setattr(cp, "ler_revisao", lambda repo, numero: revisao(
        comentarios=[f"veredito=ok {HEAD}"]))
    assert cp.main(["13"]) == 0
    assert capsys.readouterr().out == "#7 ok 0123456\n"


def test_main_sai_2_quando_o_gh_falha(monkeypatch, capsys):
    def falha(repo, numero):
        raise cp.ErroGh("gh falhou (1)")
    monkeypatch.setattr(cp, "ler_pr", falha)
    assert cp.main(["14"]) == 2
    assert "erro:" in capsys.readouterr().err


def test_prefixo_sha_menor_que_7_reprova():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(15)]},
        {15: revisao(comentarios=[f"veredito=ok {HEAD[:6]}"])},
    )
    assert not resultados[0].ok


def test_sha_embutido_em_palavra_ou_maior_que_40_reprova():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(16)]},
        {16: revisao(comentarios=[
            f"veredito=ok x{HEAD[:7]}y",
            f"veredito=ok {HEAD}a",
        ])},
    )
    assert not resultados[0].ok


def test_marca_com_sufixo_nao_conta_como_veredito_ok():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(17)]},
        {17: revisao(comentarios=[f"veredito=ok_parcial {HEAD}"])},
    )
    assert not resultados[0].ok


def test_pr_de_origem_com_varios_comentarios_aceita_ultimo_no_head():
    antigo = "fedcba9876543210fedcba9876543210fedcba98"
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(18)]},
        {18: revisao(comentarios=[
            f"veredito=achados {antigo}",
            f"veredito=ok {antigo}",
            f"revisão final: veredito=ok `{HEAD[:7]}`",
        ])},
    )
    assert resultados[0].ok
    assert resultados[0].linha() == "#18 ok 0123456"


def test_pr_fechado_sem_merge_reprova():
    resultados = cp.conferir(
        "main",
        [commit(HEAD)],
        {HEAD: [origem(19, mergeado=None)]},
        {19: revisao(comentarios=[f"veredito=ok {HEAD}"])},
    )
    assert not resultados[0].ok


def test_commit_com_um_pai_e_titulo_merge_nao_fica_isento():
    c = {"oid": HEAD, "parents": [{"sha": "1" * 40}], "messageHeadline": "Merge configs de áudio"}
    resultados = cp.conferir("main", [c], {HEAD: []}, {})
    assert len(resultados) == 1
    assert not resultados[0].ok


def test_commit_com_dois_pais_fica_isento_sem_prefixo_merge():
    c = {"oid": HEAD, "parents": [{"sha": "1" * 40}, {"sha": "2" * 40}],
         "messageHeadline": "Integra fix/x em staging"}
    assert cp.conferir("main", [c], {HEAD: []}, {}) == []


def test_main_sai_1_quando_so_tem_merge_commit(monkeypatch, capsys):
    merge = {"oid": HEAD, "parents": [{"sha": "1" * 40}, {"sha": "2" * 40}],
             "messageHeadline": "Merge pull request #7"}
    monkeypatch.setattr(cp, "ler_pr", lambda repo, numero: ("main", [merge]))
    assert cp.main(["20"]) == 1
    assert "FALHA" in capsys.readouterr().out


def test_main_sai_1_com_um_ok_e_uma_falha(monkeypatch, capsys):
    sha_a = "a" * 40
    sha_b = "b" * 40
    monkeypatch.setattr(cp, "ler_pr", lambda repo, numero: ("main", [commit(sha_a), commit(sha_b)]))
    monkeypatch.setattr(cp, "ler_origens", lambda repo, sha: [origem(21)] if sha == sha_a else [])
    monkeypatch.setattr(cp, "ler_revisao", lambda repo, numero: revisao(
        comentarios=[f"veredito=ok {HEAD}"]))
    assert cp.main(["22"]) == 1
    linhas = capsys.readouterr().out.splitlines()
    assert linhas == [
        "#21 ok 0123456",
        "#? FALHA commit bbbbbbb sem PR de origem em staging (push direto?)",
    ]


def test_leitores_usam_paginate_e_juntam_ndjson(monkeypatch):
    chamadas = []

    def fake_gh(args):
        chamadas.append(args)
        caminho = next(a for a in args if a.startswith("repos/"))
        if caminho.endswith("/pulls/30"):
            return '{"base": {"ref": "main"}, "head": {"sha": "' + HEAD + '"}}'
        if "/pulls/30/commits" in caminho:
            return (
                '{"oid": "' + HEAD.upper() + '", "parents": [{"sha": "1"}], "messageHeadline": "feat: a"}\n'
                '{"oid": "' + "f" * 40 + '", "parents": [{"sha": "1"}, {"sha": "2"}], "messageHeadline": "Merge"}\n'
            )
        if "/issues/30/comments" in caminho:
            return '{"body": "c1"}\n{"body": "veredito=ok ' + HEAD + '"}\n'
        if "/pulls/30/reviews" in caminho:
            return '{"body": "r1"}\n'
        raise AssertionError(f"chamada inesperada: {args}")

    monkeypatch.setattr(cp, "_gh", fake_gh)
    base, commits = cp.ler_pr("o/r", 30)
    assert base == "main"
    assert len(commits) == 2
    assert commits[0]["oid"] == HEAD
    assert not cp.e_merge(commits[0])
    assert cp.e_merge(commits[1])

    rev = cp.ler_revisao("o/r", 30)
    assert rev["headRefOid"] == HEAD
    assert len(rev["comments"]) == 2
    assert len(rev["reviews"]) == 1
    assert cp.tem_veredito_no_head(rev)

    paginadas = [c for c in chamadas if "--paginate" in c]
    assert len(paginadas) == 3


def test_gh_erro_e_json_invalido_levantam_erro_gh(monkeypatch):
    def sem_gh(*args, **kwargs):
        raise FileNotFoundError("gh")
    monkeypatch.setattr(cp.subprocess, "run", sem_gh)
    with pytest.raises(cp.ErroGh):
        cp._gh(["api", "x"])

    monkeypatch.setattr(cp, "_gh", lambda args: "nao-e-json\n")
    with pytest.raises(cp.ErroGh):
        cp._ndjson(["api", "x"], "teste")
