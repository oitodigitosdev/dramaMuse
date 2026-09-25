---
name: continuidade-jarvis
description: Use no começo e no fim de toda tarefa do Jarvis para ler e registrar o estado no segundo-cerebro (e no HANDOFF do dramaMuse).
version: 1.0.0
metadata:
  hermes:
    tags: [jarvis, continuidade, memoria, segundo-cerebro]
    requires_toolsets: [terminal]
---

# Continuidade do Jarvis

## When to Use
Sempre: antes de começar qualquer tarefa e antes de dar a resposta final. É o que liga os bots entre si e com o
trabalho feito em outras plataformas (Grok Bot, Cursor).

## Procedure
Início:
1. Segundo cérebro (fonte principal):
   ```sh
   cd /root/hermes-work/segundo-cerebro 2>/dev/null && git pull -q --ff-only || echo "segundo-cerebro ausente ou pull falhou"
   ```
   Leia `README.md` (tem o protocolo; se ele divergir desta skill, vale o README), `perfil/jarvis.md`, a sua página em `bots/` (`dr-eggbot.md`, `veredito.md`, `product-idea-stress-test.md`) e a do projeto em `projetos/` (ex.: `projetos/dramamuse.md`). Leia o diário mais recente em `diario/` se a tarefa continua algo.
2. Se a tarefa toca o dramaMuse:
   ```sh
   cd /root/hermes-work/dramaMuse && git fetch -q origin
   git show origin/main:docs/HANDOFF.md 2>/dev/null || git show origin/docs/handoff-agentes:docs/HANDOFF.md
   git show origin/main:AGENTS.md 2>/dev/null || git show origin/docs/handoff-agentes:AGENTS.md
   ```
   Não faça `git pull` num working tree sujo: pode ser trabalho em andamento de outro bot. Use `git status --short` antes.
3. Procure na memória (supermemory, containers `projetos` e `compartilhado`) fatos do assunto. É atalho: se contradisser o segundo-cerebro, vale o segundo-cerebro.

Fim:
4. Diário do dia, em `segundo-cerebro/diario/AAAA-MM-DD.md` (data em BRT: `TZ=America/Sao_Paulo date +%F`; crie se não existir). Uma linha por tarefa, acrescentada (nunca reescreva nem apague a de outro), na seção `## Hermes (VPS)` (crie no fim se faltar):
   ```markdown
   - HH:MM BRT · [hermes] · <bot>: o que fez; medido vs estimado; pendente · links (PR, commit, arquivo)
   ```
5. Atualize "Estado atual"/"Próximos passos" em `projetos/<projeto>.md`. Decisão do Jarvis vai em `decisoes.md` (data, decisão, contexto curto) e na página do projeto.
6. Checagem anti-segredo, commit pequeno e push:
   ```sh
   cd /root/hermes-work/segundo-cerebro && bash scripts/checar-segredos.sh && git add -A && git commit -q -m "[hermes] <bot>: <assunto>" && git push -q
   ```
   Push rejeitado: `git pull --rebase` **só** nos seus commits locais ainda não publicados, depois push de novo. Nunca `--force`.
7. dramaMuse com estado técnico novo: atualize `docs/HANDOFF.md` numa branch `docs/handoff` a partir de `origin/main`, commit em português, `git push -u origin docs/handoff` e `gh pr create` (ou comente no PR existente). Sem merge.
8. Opcional: fato curto e estável (ex.: "Veredito: ferramenta X = IGNORAR, 25/09/2026, sem evidência") vai também para a memória.

## Pitfalls
- Nunca escreva segredo (chave, token, senha, e-mail de terceiros) no segundo-cerebro nem no HANDOFF.
- `/root/hermes-work/*` é dos bots. `/projetos/*` é produção: não clone, não escreva lá.
- Dois bots podem registrar no mesmo dia: sempre acrescente uma seção nova, nunca apague a de outro.
- Se não conseguiu registrar (sem clone, sem permissão), diga isso na resposta final.

## Verification
- `git -C /root/hermes-work/segundo-cerebro log -1 --format='%h %s'` mostra o seu commit `[hermes] ...`.
- A resposta final ao Jarvis diz onde registrou.
