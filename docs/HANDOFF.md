# HANDOFF — dramaMuse

## Validação isolada de layout em 10/10/2026

O layout inferior mede largura antes de serializar e conserva as marcas das palavras.
Eventos usam até duas linhas de quatro palavras. A validação de render deste ajuste
usa assets E13 copiados e timings reconstruídos do ASS como fixture identificada.
Isto não confirma um job novo com TTS/APIs reais nem autoriza produção.

## Continuidade da revisão de 08/10/2026

A revisão R1–R7 separa merge de implantação. Consulte os issues #34–#41 e a análise de 08/10 no segundo cérebro para status de revisão e PRs. Use `git fetch origin` e `gh pr list` para conferir a main e os PRs atuais. Os SHAs e estados abaixo de setembro são histórico, não leitura atual da VPS.

O deploy agora prepara código e venv em release isolada e mantém a versão anterior se instalação ou healthcheck falharem. Checkout sujo é recusado, inclusive `llm.py` operacional. A instalação usa `uv lock --check` e `uv sync --frozen --extra test`. O workflow `offline.yml` inclui FFmpeg e bloqueia a rede durante os testes. O runbook atualizado está em `DEPLOY.md`.

A referência do wrapper EN está versionada e é executável. Instalação do wrapper vivo não acompanha merge ou deploy. Testes e geração de fixtures não confirmam comportamento em produção, calibração editorial real, custos, nem serviços externos. Nenhum episódio aprovado, configuração operacional, cron, serviço ou publicação deve mudar sem autorização específica.

Revalide implantação e dados antes de qualquer ação operacional. Não transforme os passos históricos da conversão EN em autorização atual.

## Registro histórico de setembro de 2026

Última atualização: 26/09/2026. Estado e decisões gerais: `marcoscoelhov/segundo-cerebro`, páginas `projetos/dramamuse.md`, `projetos/dramamuse-pendencias.md` e `projetos/dramamuse-canal-en.md`. Regras de trabalho: `AGENTS.md`. Esta página corrige o estado pré-migração; a spec `docs/spec-ingles-folclore.md` contém planejamento histórico, não autoriza execução.

## Como continuar

Faça `git pull --ff-only` no segundo cérebro, leia `README.md`, `index.md`, `perfil/jarvis.md` e as páginas do dramaMuse; depois `git fetch` no repo e leia `AGENTS.md` e este HANDOFF. Trabalhe numa worktree própria, nunca em `/projetos/*`. Não mexa na branch publicada de outro agente. Sem merge, deploy, cron, publicação, chamada paga, serviço ou mensagem externa sem ok explícito do Jarvis. Não leia nem copie segredos; relate medição separada de estimativa. Registre o trabalho no diário do segundo cérebro.

## Estado observado em 26/09/2026

| Onde | Estado |
|---|---|
| Produção VPS | Migração feita em 25/09 ~21h30 BRT. Código `/projetos/dramaMuse-prod` em `4fdf8d6`; dados e fila em `/projetos/dramaMuse-dados`. Cron das 20:30 BRT (`30 23` UTC) é `/root/hermes-work/dramamuse-job-2030-en.sh`. Não lê `temas.txt`. Não alterar o crontab. Desde 06/10 só gera + `--verificar` (sem `--publicar`, sem Buffer); publicar é passo separado com o sim do Jarvis depois da auditoria PT do vídeo EN. PR #26 (separar publicar de gerar) segue aberto. |
| Checkout antigo | `/projetos/dramaMuse` em `65766cb`, intacto para rollback. Backup do cron `/root/crontab.antes-prod-2026-09-25`; backup de dados `/root/dramaMuse-antes-prod-2026-09-25.tgz`. Não acionar rollback sem autorização. |
| `main` | `4fdf8d6`, PRs #1 (verificação 38–42 s) e #2 (checkout de produção) mergeados. Na migração, 69 testes passaram na produção; episódio antigo de 33,2 s e dry-run com placeholders reprovaram como esperado. Não são medições desta revisão. |
| PR #3 | `feat/perfil-en-folclore`, aberto, sem merge. Perfis e Buffer por ID em revisão; não usar como código de produção. Na revisão de 26/09, foram apontadas duplicação de posts por serviço e lacunas em movimento/duração das tomadas; conferir correções e testes antes de merge. |
| PR #4 | `docs/handoff-agentes`, aberto, sem merge. Versão da spec e `docs/canal-en/` no PR; identidade "The Brazilian Night", bíblia e S01 "The Night Road Tapes" (30 episódios) aprovadas pelo Jarvis em 25/09. Fontes ⚠️ da bíblia ainda não conferidas: não publicar com elas. |
| Preview Telegram | Bot `@hermescoelhobot` criado, token no `.env` de dados; `TELEGRAM_PREVIEW_CHAT_ID` vazio. Aguardando Jarvis mandar `/start` de novo. Nomes corretos: `TELEGRAM_PREVIEW_BOT_TOKEN` e `TELEGRAM_PREVIEW_CHAT_ID`. Não imprimir seus valores. |
| Shortsflow | Ainda ativo após a migração PT. Desligamento com backup final e timers `shortsflow-backup-weekly@*` foi decidido para a conversão EN, não executado em 25/09. Exige autorização explícita antes de executar. Não revogar a chave Gemini. |

## Decisões do canal EN

- As contas PT atuais de YouTube, Instagram e TikTok viram um canal EN, não um canal paralelo. Buffer nas três plataformas, com ID obrigatório por serviço, sempre como rascunho. Cron PT deve ser substituído na virada, nunca coexistir com o EN.
- Perfil EN 61–95 s, alvo ~75 s, três episódios por semana; 12–16 imagens distintas, 12–22 tomadas, média ≤4,5 s, máximo 6 s, pelo menos quatro movimentos. O plano prevê revisão humana nos episódios 1–12 e depois, se até uma rejeição, verificação + juiz Jev (até duas chamadas por episódio), com amostra humana a cada quinto episódio.
- Voz pronta do Gemini usando `GEMINI_API_KEY` a ser colocada pelo Jarvis nos dados, sem expor valor. O modelo `gemini-3.8-flash-tts` é [confirmado oficialmente](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash-tts): suporta Interactions e generateContent e retorna WAV por padrão em chamadas unary. A spec mantém essa escolha. A integração e os custos reais não foram testados neste trabalho; chamadas pagas seguem condicionadas a autorização.
- Na virada EN, vídeos PT ficam privados no YouTube, arquivados no Instagram e "Only me" no TikTok, uma vez antes do primeiro EN. Música Pixabay somente sem registro de Content ID, com prova de licença e pré-teste. O pré-teste ficou bloqueado por 403/Cloudflare; falta decisão do Jarvis entre upload privado no YouTube e conferência na página da faixa. Nenhum upload sem ok.
- Lugares reais permitidos; incluir "Original fiction inspired by Brazilian folklore." na descrição. Meta de 10 milhões de views qualificadas em 90 dias é agressiva, não previsão.

## Próximos passos e bloqueios

1. Não usar PR #3 nem #4 como produção antes de revisão, testes e autorização de merge. M0/M1 no PR #3 ainda em revisão; M2 teve prévia offline local sem vídeo. A base PT permanece ativa.
2. M5/M6 usam o modelo TTS confirmado na documentação oficial, mas a integração, custo e voz ainda precisam de validação autorizada. `GEMINI_API_KEY` nos dados é ação do Jarvis. Chamadas pagas exigem autorização na conversa.
3. Para M2/M3 em produção, conferir as fontes ⚠️ da bíblia aprovada; não confundir aprovação editorial com confirmação de fontes. Identidade e S01 já aprovadas. Revisar as fichas de Saci e Curupira antes de uso.
4. Jarvis precisa enviar `/start` ao bot de preview para preencher `TELEGRAM_PREVIEW_CHAT_ID`. Catálogo e pré-teste Pixabay continuam pendentes; não publicar ou enviar vídeo privado por conta própria.
5. Na conversão EN futura: backup final, desligar shortsflow e timers se autorizado, deploy autorizado, substituir cron PT no mesmo passo, privar vídeos PT, pilotos em rascunho somente com ok e depois cron EN seg/qua/sex 20h30 BRT. Seguir a spec §7.1 e §10, revalidando seu estado histórico antes de executar. Janela vedada na VPS: 20h20–21h10 BRT.

## Runbooks e riscos

A migração do PR #2 ocorreu em setembro. O runbook atual de releases isoladas está em `DEPLOY.md` e exige autorização operacional. O backup histórico do cron não autoriza restauração e não substitui o wrapper EN; o checkout antigo não recebeu os episódios novos. `scripts/deploy.sh` tem rollback automático de código se testes falharem.

Riscos: cron PT sobrevivente após a virada EN; posts duplicados/IDs no PR #3; músicas Pixabay com Content ID tardio; mapeamento de `isAiGenerated` do Buffer para rótulos nativos não documentado; juiz Jev com falso negativo; fontes ⚠️; integração e custo do TTS ainda não medidos; disco/swap da VPS observados em 25/09, não medidos nesta revisão. Não transformar números históricos em leitura atual.

## Histórico

- 25/09/2026 ~17h BRT: handoff inicial no PR #4, antes da migração.
- 26/09/2026: alinhado ao segundo cérebro pós-migração e às decisões EN; corrigidos status do shortsflow e Telegram; modelo Gemini TTS confirmado na fonte oficial. Sem mudança em produção.
