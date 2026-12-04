# AGENTS.md — dramaMuse

dramaMuse faz vídeos curtos de terror, avulsos e independentes, em xilogravura sombria (preto, off-white, acento vermelho). Não há temporada, callback nem narrador recorrente. Cada episódio nasce, é medido e só então vai ao ar.

Estado e decisões: segundo-cérebro, `projetos/dramamuse.md` e `projetos/dramamuse-pendencias.md` (fonte única). Como retomar: `docs/HANDOFF.md`. O que cada etapa faz: `FEATURE_MAP.md`. Deploy e rollback: `DEPLOY.md`. Procedimentos: `.agents/skills/`.

## Ideias que não mudam

1. **O portão é o `verificar`.** Nada vai ao ar sem `verificacao.json` ok para aquele arquivo. Se uma regra de qualidade pode ser medida, ela vive em `src/dramamuse/verificar.py` e `contrato.py`, não em prosa.
2. **A lista de regras é a suíte.** `tests/` (offline) descreve o que o sistema garante; a CI roda tudo. Regra nova entra como teste. Este arquivo não a repete.
3. **Gasto pago é decisão do Marcos.** Prova com API real só num snapshot temporário e sem publicar, salvo ok dele naquela conversa.
4. **Medido não é estimado.** Todo número vem com o comando que o mediu; o resto se marca como estimativa. Sem fonte, "não confirmei".
5. **História antes de contagem.** Abertura e roteiro se julgam pela qualidade da história (gancho, ameaça, escalada, virada, fecho), não por palavras ou duração.
6. **Credenciais**: só o nome da variável, nunca o valor.
7. **Produção é do Marcos.** Deploy, cron, publicação, chamadas pagas além do teste, mensagens externas e mexer no Hermes do PC dele só com ok explícito. Exceção durável (ok do Marcos, 23/11 e 29/11/2026): merge em `staging`, promoção a `main` e deploy seguem sem ok novo quando o PR tem revisão do Neon com `veredito=ok` para o head, nenhum achado aberto e CI verde. O deploy nunca roda na janela do job (17h50–18h40 BRT); `scripts/deploy.sh` recusa.

## Branches

Só duas branches longas: `staging` (pré-produção, onde entram os PRs) e `main` (produção). Pin da lane E21: tag `lane-e21-candidate`, não branch.

## Julgamento (sem automação)

- Uma coisa por PR, base `staging`; commits em português; histórico publicado nunca é reescrito.
- Tarefa interrompida: confira branch, PR, produção e saídas antes de continuar.
- Retomada e reuso de roteiro usam a forma real do artefato, sem reconstruí-la com perdas.
- Quem implementa não aprova o próprio PR.

## Quem faz o quê

Código se escreve no T3 Code, em clone próprio fora de `/projetos/*`. Agentes Grok Bot, Claude e Hermes orquestram, revisam e relatam; não são o ambiente de codificação. A VPS de produção é só leitura sem ok.

Continuidade: ao começar, leia `docs/HANDOFF.md`; ao terminar, registre no segundo-cérebro (bloco compartilhado de ponteiros). Se o processo do repo mudar, ajuste `docs/HANDOFF.md` e estas ideias em `staging`.
