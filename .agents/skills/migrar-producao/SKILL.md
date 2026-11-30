---
name: migrar-producao
description: Use quando o Marcos autorizar a migração da produção do dramaMuse para /projetos/dramaMuse-prod + dramaMuse-dados, ou pedir rollback dela.
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, deploy, vps, cron]
    requires_toolsets: [terminal]
---

# Migrar produção (PR 2) e rollback

## When to Use
Só com ok explícito do Marcos **nesta conversa** para migrar ou reverter. Sem ok: mostre o plano e pare.

## Procedure
1. Confirme: hora atual BRT fora de 17h50–18h40; `pgrep -f 'dramamuse-job-en.sh|dramamuse-job-2030-en.sh' || echo "job parado"`; `origin/main` contém o PR 2 (`git log origin/main --oneline | grep checkout-producao`).
2. Se o PR 3 já estiver no `main`: o Marcos precisa ter posto `DRAMAMUSE_PERFIL=pt_40s` e `BUFFER_CHANNEL_YOUTUBE/INSTAGRAM/TIKTOK` no `.env` de dados. Pergunte ao Marcos; não abra o arquivo para conferir.
3. Execute **exatamente** a seção "Migração (uma vez, na VPS)" do `DEPLOY.md` do `origin/main`, passo a passo, mostrando a saída de cada um:
   - cópia dos dados com `cp -a` para `/projetos/dramaMuse-dados`;
   - `git clone` para `/projetos/dramaMuse-prod` + `/projetos/dramaMuse-prod/scripts/deploy.sh`;
   - `--verificar` do episódio antigo a partir de `dramaMuse-dados`: tem que dar REPROVADO, código 1;
   - `crontab -l > /root/crontab.antes-prod` e a troca da linha com o `sed` do `DEPLOY.md`.
4. Confira: `crontab -l | grep -E 'dramamuse-job-en\.sh|dramamuse-job-2030-en\.sh'` mostra só as linhas novas do `scripts/cron-dramamuse.txt`.
5. No dia seguinte (depois das 21h BRT): `tail -20 /projetos/dramaMuse-dados/out/job.log` e o `verificacao.json` do episódio do dia.
6. Atualize `docs/HANDOFF.md` (tabela de estado) e o segundo-cerebro.

## Rollback
- Cron: `crontab /root/crontab.antes-prod` e `crontab -l | grep -E 'dramamuse-job-en\.sh|dramamuse-job-2030-en\.sh'`.
- Código: `deploy.sh` já volta sozinho se o pytest falhar. À mão: `cd /projetos/dramaMuse-prod && git checkout -q --detach <commit> && uv pip install -q --python .venv/bin/python -e ".[test]"`.
- `/projetos/dramaMuse` não é alterado pela migração; é o ponto de volta.

## Pitfalls
- A troca do cron é por `sed` numa linha exata; se o `crontab -l` estiver diferente do esperado, o `sed` não troca nada. Confira antes e depois.
- A virada EN (troca do cron PT pelo `job_episodio.sh`, shortsflow, conversão do canal) é **outro** runbook: spec §7 e §7.1 (R0–R7). Não misture.
- Não mexa no Hermes nem no shortsflow nesta tarefa.

## Verification
- `ls -d /projetos/dramaMuse-prod/.git /projetos/dramaMuse-dados/temas.txt` existem.
- `/projetos/dramaMuse-prod/.venv/bin/dramamuse --verificar ...` rodou e o cron aponta para prod.
