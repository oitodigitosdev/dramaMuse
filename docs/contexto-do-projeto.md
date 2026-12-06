# Contexto do projeto (saiu do AGENTS.md em 06/12/2026)
Saiu do AGENTS.md por eval cega (rodada 4, segundo-cerebro analises/2026-12-06-poda-rodada3-dramamuse.md) e continua valendo como referência.

Instruções para qualquer agente (Hermes, Grok Bot, Cursor, Claude) que trabalhe neste repo.
Estado, decisões e próximos passos: **fonte única no segundo-cérebro** (`projetos/dramamuse.md`
e `projetos/dramamuse-pendencias.md`); como retomar: **`docs/HANDOFF.md`**.
Continuidade entre projetos: repo privado `marcoscoelhov/segundo-cerebro` (protocolo no fim deste arquivo).

## O que é

App Python (`dramamuse`) de vídeos de terror **avulsos e independentes**. Xilogravura
sombria, preto/off-white com acento vermelho é o padrão, sem temporada, callback
ou narrador recorrente. Hydrogen medium → regras locais + Jev → até duas correções
→ crédito da trilha → voz medida → imagens Runware → legenda → render → verificar
→ agendar no próximo horário livre (08:30 ou 21:00 BRT, Buffer). O nome técnico `en_folclore` não implica série.
O job versionado roda em dois turnos por dia (`manha` e `noite`), exporta
`DRAMAMUSE_AUTO_AGENDAR=1` por padrão (decisão do Marcos em 19/11/2026: o avulso aprovado
no `--verificar` publica sozinho; depois do episódio do turno, até 1 avulso aprovado
pendente dos últimos 7 dias também entra na agenda — `pendentes.py`);
`DRAMAMUSE_AUTO_AGENDAR=0` no ambiente volta a só gerar e verificar.
A implantação vigente não é inferida do estado deste checkout.

## Mapa do repo

| Onde | O quê |
|---|---|
| `FEATURE_MAP.md` | o que cada etapa faz, arquivos, artefatos em `out/<slug>/`, como conferir |
| `src/dramamuse/contrato.py` | `CONTRATO`: a tabela única de limites (duração, cenas, palavras, título). Roteiro e `--verificar` usam a mesma |
| `src/dramamuse/verificar.py` | portão de qualidade: mede o episódio pronto, grava `verificacao.json` + `prova.jpg` |
| `src/dramamuse/publicar.py` | Cloudinary + Buffer; recusa sem `verificacao.json` ok com sha256 igual ao `short.mp4` |
| `src/dramamuse/auto_agendar.py`, `pendentes.py` | próximo horário livre (um episódio por horário); até 1 avulso aprovado pendente por turno (7 dias, sem journal), com verificação local antes de agendar |
| `src/dramamuse/pipeline.py`, `llm.py`, `abertura.py`, `tts.py`, `minimax.py`, `render.py`, `subs.py`, `musica.py`, `temas.py` | etapas do pipeline do avulso (inventado e modelado) |
| `src/dramamuse/gasto_gemini.py` | uso de tokens de cada resposta válida do Gemini em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl`; falha ao registrar vira aviso e nunca derruba a geração |
| `scripts/dramamuse-job-en.sh <turno>` | o job vivo: gera, verifica e agenda o avulso do turno e até 1 aprovado pendente (`manha`/`noite`); `dramamuse-job-2030-en.sh` é o alias do turno `noite` |
| `scripts/dramamuse-coleta.sh` | coleta diária dos virais (`--coletar-virais`), lock próprio; ocupado sai 0 |
| `scripts/cron-dramamuse.txt` | documentação versionada do cron de produção (coleta + dois turnos); não instala nada |
| `scripts/conferir_promocao.py` | prova que cada commit do PR de promoção vem de um PR mergeado em `staging` com `veredito=ok` no head final; sai 0 só se tudo ok |
| `scripts/deploy.sh` | prepara release e venv isoladas, recusa checkout sujo, mantém versão anterior em falhas |
| `DEPLOY.md` | checkout de produção, pasta de dados, migração e rollback |
| `docs/HANDOFF.md` | como retomar e o que é estável; o estado vigente mora no segundo-cérebro (não duplicar aqui) |
| `docs/spec-ingles-folclore.md` | spec do canal EN (cópia versionada; a original muda fora do repo) |
| `.agents/skills/` | skills do projeto (formato SKILL.md, agentskills.io); Hermes carrega depois de `hermes skills trust` |
| `tests/` | pytest, tudo offline; os testes do verificar geram mídia real com ffmpeg |

## Regras e o que as aplica

A suíte `tests/` é a lista de regras: cada regra mecânica vive num teste, que a CI roda em todo PR.
Este arquivo não a repete. Erro repetido vira teste novo no mesmo PR que o corrige, não linha de doc.
O que ainda depende de julgamento fica com a revisão do PR:

- tarefa interrompida: antes de continuar, confira branch, PR, produção e saídas;
- estado do projeto não se duplica no repo; `docs/HANDOFF.md` aponta a fonte única;
- trabalho pesado no PC do Marcos (CI, `testa`, render) roda dentro de `agentes.slice`
  (teto de memória) e não pode travar o desktop; o render é coberto por teste em
  `tests/test_remotion_m4.py`.

## VPS (só leitura sem ok, exceto `scripts/deploy.sh` pelo caminho aprovado)

- Host `69.62.93.146` (root). Produção **hoje** (migração feita em 25/09/2026 ~21h30 BRT):
  código em `/projetos/dramaMuse-prod` (checkout de `origin/main`) + dados e fila em
  `/projetos/dramaMuse-dados`. Cron documentado em `scripts/cron-dramamuse.txt`: coleta
  `40 7 * * *` (04:40 BRT), turno `manha` `30 8 * * *` (05:30 BRT) e turno `noite`
  `0 21 * * *` UTC = 18:00 BRT em `/root/hermes-work/dramamuse-job-2030-en.sh`
  (alias de `dramamuse-job-en.sh noite`).
  Cada turno gera, verifica e agenda no próximo horário livre (08:30/21:00 BRT) via
  `dramamuse.auto_agendar`; depois do episódio do turno (qualquer resultado), o job
  tenta agendar no máximo 1 avulso aprovado dos últimos 7 dias que ainda não tem
  publicação (`python -m dramamuse.pendentes out --exceto <EP>`). O wrapper exporta
  `DRAMAMUSE_AUTO_AGENDAR=1` por padrão e `=0` no ambiente desliga. Fora esses dois
  casos, publicar continua manual.
- Checkout antigo `/projetos/dramaMuse` intacto para rollback; backups em
  `/root/crontab.antes-prod-2026-09-25` e `/root/dramaMuse-antes-prod-2026-09-25.tgz` (só com ok).
- Agentes trabalham em clone próprio (ex.: `/root/hermes-work/dramaMuse`), **nunca** em `/projetos/*`.

## Continuidade (todo agente, toda tarefa)

Início: `git pull` no `segundo-cerebro` e leia `README.md`, `perfil/` e `projetos/dramamuse.md`
(se existir); depois `git fetch` aqui e leia `docs/HANDOFF.md`.
Fim: registre em `segundo-cerebro/log.md` com `scripts/log.py` e atualize o projeto/decisões lá (commit
`[hermes] ...`, nunca segredo, nunca force-push). Se o processo do repo mudou, atualize
`docs/HANDOFF.md` e `AGENTS.md` em `staging` (PR para `staging`; promoção a `main` segue a regra de **Branches permanentes**).

## Instalação e regressões offline

Use `uv lock --check` e `uv sync --frozen --extra test` em venv própria. FFmpeg e ffprobe são dependências de sistema. A CI roda no Instabox (`instabox-medium`), fora da VPS de produção, e desliga a rede durante toda a suíte. Confira os checks no GitHub e o executor com `instabox ci`; procedimento em `DEPLOY.md#ci-no-instabox`. Os testes de deploy usam remoto Git e lock próprios, nunca o lock operacional. Consulte `DEPLOY.md` para transação, configuração preservada e rollback. Merge não instala código, wrapper ou cron.
