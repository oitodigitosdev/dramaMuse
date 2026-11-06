---
name: fazer-pr-dramamuse
description: Use quando for mudar código ou docs do dramaMuse e abrir um PR (uma coisa por PR, pytest verde, sem merge).
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, git, github, pr]
    requires_toolsets: [terminal]
---

# Fazer um PR no dramaMuse

## When to Use
Qualquer mudança no repo `marcoscoelhov/dramaMuse`: feature, correção, docs. Não use para deploy nem merge.

## Procedure
1. Clone de trabalho (nunca `/projetos/*`):
   ```sh
   mkdir -p /root/hermes-work && cd /root/hermes-work
   [ -d dramaMuse ] || gh repo clone marcoscoelhov/dramaMuse
   cd dramaMuse && git fetch origin && git status --short
   ```
   Working tree sujo = pare e pergunte (pode ser trabalho de outro agente).
2. Branch nova a partir de `origin/main`, **uma coisa por PR**:
   ```sh
   git switch -c feat/<assunto-curto> origin/main   # ou fix/..., docs/...
   ```
   Não edite branch de PR aberto que outro trabalho está tocando (hoje: `feat/perfil-en-folclore`).
3. Ambiente e testes antes de mexer (linha de base):
   ```sh
   uv venv -q .venv && uv pip install -q --python .venv/bin/python -e ".[test]"
   .venv/bin/pytest -q
   ```
4. Faça a mudança. Limites de contrato mudam só em `src/dramamuse/contrato.py` (tabela única). Teste novo em `tests/` para cada comportamento novo; testes são offline (fakes, sem Buffer/Cloudinary/MiniMax reais).
5. Rode de novo `.venv/bin/pytest -q` e, se a mudança afeta mídia, `.venv/bin/dramamuse --verificar out/<slug>` num episódio de teste (skill `verificar-episodio`).
6. Atualize `FEATURE_MAP.md`/`README.md`/`DEPLOY.md` se o comportamento visível mudou.
7. Commit em português, curto, no imperativo: `feat(verificar): ...`, `fix(publicar): ...`, `docs: ...`.
8. Push e PR (sem merge):
   ```sh
   git push -u origin HEAD
   gh pr create --base main --title "<tipo>(<área>): <resumo>" --body-file /tmp/pr-body.md
   ```
   Corpo do PR: o quê, por quê, como testou (número de testes **medido**), o que ficou de fora, riscos.
9. Atualize `docs/HANDOFF.md` se o estado mudou (pode ser no mesmo PR quando for do mesmo assunto; senão, branch `docs/handoff`).

## Pitfalls
- Force-push ou rebase de branch já publicada: proibido. Correção é commit novo.
- `gh pr merge`: proibido sem ok explícito do Jarvis.
- `.env`/`chaves` nunca entram no git nem na conversa; cite só o nome da variável.
- Pytest leva ~70s (os testes do verificar geram vídeo com ffmpeg). Não corte a saída; reporte o resumo final.

## Verification
- A CI do GitHub Actions roda no Instabox (`instabox-medium`), fora da VPS de produção. Confira `gh pr checks <PR>` e `instabox ci` para o mesmo commit; procedimento em `DEPLOY.md#ci-no-instabox`.
- `gh pr view --json url,headRefName,baseRefName` mostra o PR com base `main`.
- Última linha do pytest com `N passed` e 0 failed, citada no relatório.
