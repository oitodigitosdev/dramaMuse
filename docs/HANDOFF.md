# HANDOFF — dramaMuse

Última atualização: 25/09/2026, ~17h BRT. Quem atualizar este arquivo troca a data e diz o que mudou
no fim (seção "Histórico"). Regras de trabalho e comandos: `AGENTS.md`. Continuidade geral dos projetos
do Jarvis: repo `marcoscoelhov/segundo-cerebro` (este arquivo é o detalhe técnico do dramaMuse).

## Como continuar (cole no Hermes)

```text
Projeto dramaMuse (github.com/marcoscoelhov/dramaMuse). Antes de tudo: git pull no segundo-cerebro e leia README, perfil/ e projetos/ do dramaMuse; depois git fetch no repo e leia AGENTS.md e docs/HANDOFF.md.
Trabalhe no clone /root/hermes-work/dramaMuse, nunca em /projetos/*. Siga as regras do AGENTS.md: uma coisa por PR, commits em português, pytest + dramamuse --verificar antes de dizer pronto.
Nada de merge, deploy, cron, publicação, chamada paga ou mensagem externa sem meu ok. Não leia nem copie chaves. Diga o que foi medido e o que é estimativa.
Próximo passo: o primeiro item pendente de "Próximos passos" no HANDOFF. Me mostre o plano em 5 linhas antes de mexer.
No fim: atualize o HANDOFF numa branch docs/handoff (PR, sem merge) e registre o dia no diario/ do segundo-cerebro.
```

## Estado em 25/09/2026

| Onde | Commit / estado | O que roda |
|---|---|---|
| **Produção (VPS)** | `/projetos/dramaMuse` em `65766cb` (23/09, *trilha que encaixa no roteiro*), **antes do PR 1**; `temas.txt` e `temas_historico.txt` modificados localmente (é a fila viva, não mexer) | cron `30 23 * * * /projetos/dramaMuse/scripts/job_diario.sh >> /projetos/dramaMuse/out/job.log 2>&1` (20h30 BRT), publica PT às 21h via Cloudinary + Buffer. **Sem** o portão `--verificar` (ele só existe do PR 1 em diante) |
| **main** | `4fdf8d6` = PR 1 + PR 2 mergeados em 25/09 (~16h40 BRT) | pytest: **69 passed** (medido em 25/09 num clone limpo) |
| **PR 3** aberto | `feat/perfil-en-folclore` (último commit visto: `25fc4a7`), outro trabalho está mexendo (não edite) | perfis `pt_40s`/`en_folclore`, `--verificar` por perfil com tomadas, Buffer só por ID nas 3 plataformas com falha dura |
| `/projetos/dramaMuse-prod` e `/projetos/dramaMuse-dados` | **não existem** (migração do PR 2 não feita) | — |

PRs:
- #1 `feat/verificar-contrato-40s`: `CONTRATO` 38–42s, `--verificar`, `manifesto.json`, `FEATURE_MAP.md`, portão antes do Buffer. Mergeado.
- #2 `feat/checkout-producao`: `scripts/deploy.sh`, checkout de produção separado, pasta de dados, `DEPLOY.md`. Mergeado.
- #3 `feat/perfil-en-folclore`: https://github.com/marcoscoelhov/dramaMuse/pull/3 (aberto). **Atenção**: com o PR 3 no main, o `.env` de dados precisa de `DRAMAMUSE_PERFIL` e dos três `BUFFER_CHANNEL_YOUTUBE/INSTAGRAM/TIKTOK`, senão o job falha (de propósito) ao publicar.

## Decisões do Jarvis (todas de 25/09/2026)

| Decisão | Detalhe |
|---|---|
| Contas | as contas atuais de YouTube/Instagram/TikTok **viram** o canal EN (conversão, não canal novo) |
| Publicação | Buffer nas 3 plataformas, ID de canal obrigatório por serviço, falha dura |
| Duração EN | piso **61s** (regra "over 1 minute" do TikTok Creator Rewards); alvo ~75s, teto 95s |
| Visual EN | **12–16 imagens distintas** (`imagem-NN.png`, contadas por sha256), **12–22 tomadas** em `manifesto.tomadas`, média ≤4,5s, máx. 6s, ≥4 movimentos, mesma imagem + mesmo movimento reprova (spec v2.3.1, alinhada ao PR 3 `25fc4a7`) |
| Voz | Gemini TTS, voz pronta; chave reaproveitada do shortsflow (o Jarvis copia o valor para `GEMINI_API_KEY`; agente não toca no valor) |
| Meta | 10 M views qualificadas de Shorts em 90 dias (meta agressiva, registrada como tal na spec §12) |
| Vídeos PT | na virada, **uma vez**: privados no YouTube, arquivados no IG, "Only me" no TikTok. Não apagar |
| Música | Pixabay, só faixas **sem escudo de Content ID**, com prova de licença e pré-teste privado. Sem Epidemic, incompetech fora da rotação EN |
| Revisão | fase 1: episódios 1–12 revisados por humano; fase 2 (se ≤1 rejeição): `verificar` + juiz Jev (máx. 2 chamadas/episódio), amostra a cada 5º |
| Preview | pelo **Telegram**, com bot novo criado pelo Jarvis (Hermes e bots existentes não são tocados) |
| shortsflow | desligado na migração, **sem** revogar a chave Gemini nem mexer no faturamento Google; desliga também os `shortsflow-backup-weekly@*` e faz **backup final** antes (spec v2.3.1, R1 obrigatório) |
| Lugares reais | permitidos, com "Original fiction inspired by Brazilian folklore." na descrição |

## Próximos passos (ordem do MVP, spec §10)

Estado de cada item: ✅ feito · 🔄 em PR · ⏳ pendente · 🙋 depende do Jarvis.

0. Pré-requisitos:
   - ✅ merge dos PRs 1 e 2;
   - 🙋 migração do PR 2 (runbook abaixo), fora de 20h20–21h10 BRT;
   - 🙋 shortsflow desligado (spec §7.1 R2);
   - 🙋 `GEMINI_API_KEY` no `.env` de dados;
   - 🙋 identidade EN aprovada (rascunho `identidade.md`, recomendação *The Brazilian Night*);
   - ⏳ catálogo Pixabay (P11).
1. ⏳ **M6** teste cego de vozes Gemini (chamada paga: pedir ok).
2. 🔄 **M0** perfis + verificar v2 (PR 3).
3. 🔄 **M1** Buffer por ID nas 3 plataformas (PR 3).
4. ⏳ **M2** universo em `DRAMAMUSE_DADOS/universo/` (🙋 bíblia do folclore revisada pelo Jarvis, fontes ⚠️).
5. ⏳ **M3** roteiro v2 → **M4** memória SQLite + variedade.
6. ⏳ **M5** Gemini TTS + fallback edge, teto de chamadas.
7. ⏳ **M8** imagens (12–16, ficha fixa, dHash) → **M9** render lite com tomadas.
8. ⏳ **M10** metadados → **M16** catálogo de música → **M11** duas fases + juiz + aviso Telegram → **M21** métricas.
9. ⏳ **M12/M13** cron/deploy/limpeza: cron PT **substituído** no mesmo passo, cron novo comentado; depois a conversão do canal (spec §3.7).
10. ⏳ **M14** testes + 2 pilotos em rascunho nas 3 contas.
11. ⏳ Ligar o cron novo (seg/qua/sex 20h30 BRT) → fase 1 (ep. 1–12) → fase 2 → até o 30º; checkpoints nos episódios 10 e 20.

Rascunhos para aprovação (fora do repo, no box do Grok Bot, 25/09): `identidade.md`, `biblia-folclore.md`,
`S01.json` em `/workspace/dramamuse-en/`. Se não estiverem acessíveis, peça ao Jarvis para copiá-los.

## Runbook: migração para o checkout de produção (PR 2)

Fonte: `DEPLOY.md` §"Migração" (comandos exatos lá; não copie de outro lugar). Resumo do que importa:

1. **Pedir ok do Jarvis** e confirmar horário fora de 20h20–21h10 BRT. `pgrep -f job_diario.sh` vazio.
2. Copiar dados para `/projetos/dramaMuse-dados` (`cp -a`, o checkout antigo fica intacto para rollback).
3. Clonar `/projetos/dramaMuse-prod` e rodar `scripts/deploy.sh` (pytest verde ou não troca).
4. `dramamuse --verificar` num episódio antigo a partir de `dramaMuse-dados`: **deve** dar REPROVADO (33s < 38s), código 1. Prova que produção lê os dados.
5. `crontab -l > /root/crontab.antes-prod` e trocar a linha do cron (sed do `DEPLOY.md`). Conferir com `crontab -l | grep job_diario`.
6. Previews da tailnet (`http.server` 8899/8900) passam a apontar para `dramaMuse-dados/out/<slug>`.

Se o PR 3 já estiver no main na hora: pôr `DRAMAMUSE_PERFIL=pt_40s` e os três `BUFFER_CHANNEL_*` (IDs das contas atuais) no `.env` de dados **antes** do passo 5. Quem escreve o valor é o Jarvis.

Ordem da virada EN completa (depois da migração): spec §7.1, R0–R7 (pré-checagem, backup opcional, shortsflow, chave Gemini, deploy EN + troca do cron, virada do canal, Telegram, pilotos).

**Rollback**
- Cron: `crontab /root/crontab.antes-prod` (volta a rodar do `/projetos/dramaMuse`, que não foi alterado).
- Código em produção: `scripts/deploy.sh` volta sozinho ao commit anterior se o pytest falhar. Para voltar à mão: `git -C /projetos/dramaMuse-prod checkout --detach <commit-anterior>` + reinstalar (`uv pip install -e ".[test]"`).
- Dados: `/projetos/dramaMuse` continua com a fila e o `out/` de antes da cópia. Episódios gerados depois da migração ficam em `dramaMuse-dados/out/`.
- Cron EN (depois): `crontab /root/crontab.antes-en`.

## Riscos abertos

1. **Produção roda código antigo (`65766cb`) sem portão de verificação** até a migração. Um episódio ruim pode ir ao ar.
2. **Cron PT sobrevivente** depois da virada postaria PT nas contas já convertidas (spec §7). A troca de cron precisa das contagens (`job_diario.sh` = 0, `job_episodio.sh` = 1).
3. Classificação "inauthentic"/"slide video" no YouTube: avaliação é do canal inteiro e subjetiva (spec §3, §11).
4. Música Pixabay com registro tardio no Content ID: bloqueio durante disputa (spec §3.8).
5. Chave Gemini compartilhada com o shortsflow: revogação/fim do faturamento derruba o TTS (fallback edge, com outra voz).
6. Mapeamento `isAiGenerated` do Buffer para os rótulos nativos não documentado: conferir nos pilotos.
7. Requisitos visuais ainda **não implementados** no PR 3 (spec v2.3.1): regras de recorte, imagem "não consecutiva" e dHash entre episódios.
8. VPS: disco ~82%, swap alto por outros serviços; lock `/tmp/dramamuse.lock` compartilhado entre job e deploy.
9. Meta de 10 M em 90 dias é agressiva: não compensar com volume/clickbait.

## Perguntas pendentes (só o Jarvis responde)

Da spec v2.3.1 §0.1:
1. Aprovar identidade EN (nome, handle, About, bios). Handle do Instagram não verificado.
2. Revisar a bíblia do folclore e as fontes marcadas ⚠️ (Câmara Cascudo, carta de Anchieta). Bloqueia M2/M3.
3. Aprovar fichas de Saci e Curupira.
4. Aprovar o arco da S01 ("The Night Road Tapes") ou pedir outro.
5. Ok para pré-teste manual de faixa no YouTube (~10s privado por faixa)?
6. Ação dele: criar o bot de preview no BotFather e pôr `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env` de dados.

Deste pacote:
7. Quando fazer a migração do PR 2 (data/hora fora da janela)?
8. O PR 3 entra antes ou depois da migração? (muda o que precisa estar no `.env` de dados)

## Histórico

- 25/09/2026 ~17h BRT: criado (pacote de continuidade para o Hermes; PR `docs/handoff-agentes`).
