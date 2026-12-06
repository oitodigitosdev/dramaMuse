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
