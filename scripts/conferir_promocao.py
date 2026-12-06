#!/usr/bin/env python3
"""Prova que a promoção staging → main não precisa de nova revisão do Neon.

Para cada commit não-merge do PR de promoção, descobre o PR mergeado em
`staging` que o trouxe e confere se aquele PR de origem tem um comentário (ou
review) com `veredito=ok` e o SHA do head final dele (aceita os 7+ primeiros
caracteres). Commit sem PR de origem (push direto) reprova.

Uso: scripts/conferir_promocao.py <numero_do_PR_de_promocao> [--repo owner/repo]

Saída: uma linha por PR de origem (`#M ok <sha7>` ou `#M FALHA <motivo>`).
Código 0 só se tudo ok; 1 se alguma falha; 2 em erro de uso ou do gh.

Só stdlib; o gh é chamado por subprocess. A lógica pura (`conferir`) recebe
dados já lidos, para testar sem rede.
"""
import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass

REPO_PADRAO = "marcoscoelhov/dramaMuse"
MARCA = "veredito=ok"
MARCA_RE = re.compile(r"\bveredito=ok\b")
TOKEN_SHA = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
PREFIXO_MIN = 7


class ErroUso(Exception):
    """Argumento inválido (ex.: base do PR diferente de main)."""


class ErroGh(Exception):
    """O gh falhou, não existe, ou devolveu algo que não é JSON."""


@dataclass(frozen=True)
class Resultado:
    numero: int | None
    ok: bool
    motivo: str = ""
    sha: str = ""

    def linha(self) -> str:
        alvo = f"#{self.numero}" if self.numero is not None else "#?"
        if self.ok:
            return f"{alvo} ok {self.sha[:PREFIXO_MIN]}"
        return f"{alvo} FALHA {self.motivo}"


def e_merge(commit: dict) -> bool:
    """Merge commit: mais de um pai; sem `parents`, cai no prefixo `Merge `.

    Com `parents` presente (caso real via API REST), um commit de 1 pai cujo
    assunto comece com `Merge ` continua sendo conferido normalmente.
    """
    pais = commit.get("parents")
    if isinstance(pais, list):
        return len(pais) > 1
    return (commit.get("messageHeadline") or "").startswith("Merge ")


def e_origem(pr: dict) -> bool:
    """PR mergeado cuja base é staging."""
    return ((pr.get("base") or {}).get("ref") == "staging"
            and bool(pr.get("merged_at")))


def textos(revisao: dict) -> list[str]:
    return [c.get("body") or "" for c in revisao.get("comments") or []] + \
           [r.get("body") or "" for r in revisao.get("reviews") or []]


def tem_veredito_no_head(revisao: dict) -> bool:
    """Algum comentário junta `veredito=ok` com o head final do PR de origem."""
    head = (revisao.get("headRefOid") or "").lower()
    if len(head) < PREFIXO_MIN:
        return False
    for texto in textos(revisao):
        if not MARCA_RE.search(texto):
            continue
        for token in TOKEN_SHA.findall(texto):
            token = token.lower()
            if len(token) >= PREFIXO_MIN and head.startswith(token):
                return True
    return False


def conferir(base_ref: str, commits: list[dict], origens: dict[str, list[dict]],
             revisoes: dict[int, dict]) -> list[Resultado]:
    """Lógica pura: devolve um Resultado por PR de origem do PR de promoção.

    - `commits`: commits do PR de promoção (`oid`, `messageHeadline`).
    - `origens`: sha -> PRs devolvidos por `commits/{sha}/pulls`.
    - `revisoes`: número do PR de origem -> `comments`, `reviews`, `headRefOid`.

    Levanta ErroUso se a base do PR de promoção não for main.
    """
    if base_ref != "main":
        raise ErroUso(f"base do PR de promoção é {base_ref!r}, esperado 'main'")

    resultados: list[Resultado] = []
    tratados: set[int] = set()
    for commit in commits:
        if e_merge(commit):
            continue
        sha = (commit.get("oid") or "").lower()
        origem = next((pr for pr in origens.get(sha) or [] if e_origem(pr)), None)
        if origem is None:
            resultados.append(Resultado(
                None, False,
                f"commit {sha[:PREFIXO_MIN] or '?'} sem PR de origem em staging (push direto?)"))
            continue
        numero = origem.get("number")
        if numero in tratados:
            continue
        tratados.add(numero)
        revisao = revisoes.get(numero) or {}
        if tem_veredito_no_head(revisao):
            resultados.append(Resultado(numero, True, "", revisao.get("headRefOid") or ""))
        else:
            head = (revisao.get("headRefOid") or "?")[:PREFIXO_MIN]
            resultados.append(Resultado(
                numero, False, f"sem comentário com {MARCA} no head {head}"))
    return resultados


def _gh(args: list[str]) -> str:
    cmd = ["gh", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise ErroGh("gh não encontrado no PATH") from exc
    if proc.returncode != 0:
        detalhe = (proc.stderr or "").strip()
        raise ErroGh(f"gh falhou ({proc.returncode}): {' '.join(cmd)}" +
                     (f"\n{detalhe}" if detalhe else ""))
    return proc.stdout


def _json(args: list[str]):
    try:
        return json.loads(_gh(args))
    except json.JSONDecodeError as exc:
        raise ErroGh(f"gh devolveu JSON inválido para: {' '.join(args)}") from exc


def _ndjson(args: list[str], contexto: str) -> list[dict]:
    """Lê saída NDJSON de `gh api --paginate --jq '.[] | ...'`."""
    saida = _gh(args)
    itens: list[dict] = []
    for linha in saida.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            itens.append(json.loads(linha))
        except json.JSONDecodeError as exc:
            raise ErroGh(f"gh devolveu JSON inválido em {contexto}") from exc
    return itens


def ler_pr(repo: str, numero: int) -> tuple[str, list[dict]]:
    pr = _json(["api", f"repos/{repo}/pulls/{numero}"])
    base_ref = (pr.get("base") or {}).get("ref") or ""
    commits_brutos = _ndjson(
        ["api", "--paginate", f"repos/{repo}/pulls/{numero}/commits?per_page=100",
         "--jq", '.[] | {oid: .sha, parents: .parents, '
                 'messageHeadline: ((.commit.message // "") | split("\n")[0])}'],
        f"pulls/{numero}/commits",
    )
    commits = [
        {
            "oid": (c.get("oid") or "").lower(),
            "parents": c.get("parents") if isinstance(c.get("parents"), list) else [],
            "messageHeadline": c.get("messageHeadline") or "",
        }
        for c in commits_brutos
    ]
    return base_ref, commits


def ler_origens(repo: str, sha: str) -> list[dict]:
    return _ndjson(
        ["api", "--paginate", f"repos/{repo}/commits/{sha}/pulls?per_page=100",
         "--jq", ".[] | {number: .number, base: .base, merged_at: .merged_at}"],
        f"commits/{sha}/pulls",
    )


def ler_revisao(repo: str, numero: int) -> dict:
    pr = _json(["api", f"repos/{repo}/pulls/{numero}"])
    comments = _ndjson(
        ["api", "--paginate", f"repos/{repo}/issues/{numero}/comments?per_page=100",
         "--jq", '.[] | {body: (.body // "")}'],
        f"issues/{numero}/comments",
    )
    reviews = _ndjson(
        ["api", "--paginate", f"repos/{repo}/pulls/{numero}/reviews?per_page=100",
         "--jq", '.[] | {body: (.body // "")}'],
        f"pulls/{numero}/reviews",
    )
    return {
        "comments": comments,
        "reviews": reviews,
        "headRefOid": ((pr.get("head") or {}).get("sha") or ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Confere se a promoção staging→main já foi aprovada nos PRs de origem.")
    parser.add_argument("numero", type=int, help="número do PR de promoção (base main)")
    parser.add_argument("--repo", default=REPO_PADRAO, help=f"owner/repo (padrão: {REPO_PADRAO})")
    args = parser.parse_args(argv)

    try:
        base_ref, commits = ler_pr(args.repo, args.numero)
        if base_ref != "main":
            raise ErroUso(f"base do PR #{args.numero} é {base_ref!r}, esperado 'main'")
        origens: dict[str, list[dict]] = {}
        for c in commits:
            if e_merge(c):
                continue
            sha = (c.get("oid") or "").lower()
            if sha and sha not in origens:
                origens[sha] = ler_origens(args.repo, sha)
        numeros = {pr.get("number") for prs in origens.values() for pr in prs if e_origem(pr)}
        revisoes = {n: ler_revisao(args.repo, n) for n in sorted(numeros) if n is not None}
        resultados = conferir(base_ref, commits, origens, revisoes)
    except (ErroUso, ErroGh) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2

    if not resultados:
        print("#? FALHA PR de promoção sem commit de origem para conferir")
        return 1
    for resultado in resultados:
        print(resultado.linha())
    return 0 if all(r.ok for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
