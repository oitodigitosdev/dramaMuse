# HANDOFF — dramaMuse

Como retomar o trabalho neste repo. O **estado vigente** (episódio atual, decisões do
Jarvis, bloqueios, próximos passos, números de produção) tem **fonte única** no
segundo-cérebro: `projetos/dramamuse.md` e `projetos/dramamuse-pendencias.md`; o canal
EN fica em `projetos/canais/arquivo-sombrio/s01` (qual episódio é `proximo`) e
`projetos/dramamuse-s01.md`. Este arquivo não duplica esse estado: quando o estado
muda, atualize a página canônica. Ele só muda quando o *processo* do repo muda.

## Como retomar

1. `git fetch origin`; leia `AGENTS.md` (regras e tabela regra→aplicação) e este arquivo.
2. Leia o segundo-cérebro: `projetos/dramamuse.md`, `projetos/dramamuse-pendencias.md`
   e, para o canal EN, `projetos/canais/arquivo-sombrio/s01` e `projetos/dramamuse-s01.md`.
3. Trabalhe em clone próprio (`/root/hermes-work/...`), **nunca** em `/projetos/*` de
   produção. Uma coisa por PR, com teste; sem merge, deploy, cron, publicação, serviço
   ou chamada paga sem ok explícito do Jarvis (lista completa em `AGENTS.md`).
4. Ao terminar: registre o dia em `diario/AAAA-MM-DD.md` do segundo-cérebro e atualize
   a página do projeto. Se o processo do repo mudou, atualize este arquivo e
   `AGENTS.md` no mesmo PR.

## O que é estável

- Pipeline, etapas e artefatos: `FEATURE_MAP.md`; visão geral: `README.md`; limites de
  contrato: `src/dramamuse/contrato.py` (tabela única).
- Operação: `DEPLOY.md` (release isolada, rollback, configuração preservada). O wrapper
  do cron das 20:30 BRT é `scripts/dramamuse-job-2030-en.sh`; a cópia viva e a
  instalação exigem autorização separada e não acompanham merge.
- Qualidade: `dramamuse --verificar` (skill `verificar-episodio`); validação sem gasto:
  skill `validar-sem-gastar`; mudança com PR: skill `fazer-pr-dramamuse`.
- Spec do canal EN: `docs/spec-ingles-folclore.md` (cópia versionada; planejamento
  histórico, não autorização de execução).

## Histórico

O histórico (migração de produção de setembro/2026, decisões do canal EN, incidentes e
números) fica no segundo-cérebro, no diário e nas páginas do projeto. Este arquivo
descreveu estado volátil até 2026-10-10; parou porque duas fontes do mesmo estado
acabam divergindo e a versão errada vira instrução.
