# Deploy: checkout de produção separado

O job diário roda de um checkout só de produção (`/projetos/dramaMuse-prod`,
sempre num commit de `origin/main` que passou no pytest). Os dados que o job
lê e escreve moram fora de qualquer checkout, em `/projetos/dramaMuse-dados`:

| Dado | Quem escreve |
|---|---|
| `temas.txt`, `temas_historico.txt` | job (consome a fila), `--abastecer-temas` |
| `out/` (episódios, `job.log`) | pipeline, `--verificar`, cron |
| `musica/` (faixas, sidecars, `.catalogo.json`) | biblioteca automática |
| `.env`, `chaves` | você |

`scripts/job_diario.sh` usa o código do checkout onde está e roda dentro de
`DRAMAMUSE_DADOS` (sem a variável, o próprio checkout, como antes). O
`/projetos/dramaMuse` continua sendo o checkout de desenvolvimento.

## Migração (uma vez, na VPS)

Com os dois PRs no `main`, fora da janela do job (20h20-21h10 BRT):

```sh
pgrep -f job_diario.sh || echo "job parado"

# 1. dados compartilhados (cópia: o checkout antigo fica intacto para rollback)
mkdir -p /projetos/dramaMuse-dados
cd /projetos/dramaMuse
cp -a .env chaves temas.txt temas_historico.txt musica out /projetos/dramaMuse-dados/
# o publicar exige perfil e ID de cada canal: acrescente ao .env de dados
# DRAMAMUSE_PERFIL, BUFFER_CHANNEL_YOUTUBE, BUFFER_CHANNEL_INSTAGRAM,
# BUFFER_CHANNEL_TIKTOK (e BUFFER_ORG se a conta tiver mais de uma org)

# 2. checkout de produção, venv e pytest
git clone https://github.com/marcoscoelhov/dramaMuse.git /projetos/dramaMuse-prod
/projetos/dramaMuse-prod/scripts/deploy.sh

# 3. produção enxerga os dados: deve imprimir REPROVADO (33s < 38s), código 1
cd /projetos/dramaMuse-dados
/projetos/dramaMuse-prod/.venv/bin/dramamuse --verificar out/a-baba-atendeu-o-interfone-as-3-da-manha-e-ouviu-a

# 4. cron aponta para produção
crontab -l > /root/crontab.antes-prod
crontab -l | sed 's#^30 23 \* \* \* /projetos/dramaMuse/scripts/job_diario.sh >> /projetos/dramaMuse/out/job.log 2>&1$#30 23 * * * DRAMAMUSE_DADOS=/projetos/dramaMuse-dados /projetos/dramaMuse-prod/scripts/job_diario.sh >> /projetos/dramaMuse-dados/out/job.log 2>\&1#' | crontab -
crontab -l | grep job_diario
```

Depois disso a fila é `/projetos/dramaMuse-dados/temas.txt`, o log é
`/projetos/dramaMuse-dados/out/job.log` e os previews da tailnet apontam
`--directory` para `/projetos/dramaMuse-dados/out/<slug>`. O `temas.txt` e o
`out/` do checkout de desenvolvimento deixam de ser usados pelo job.

Rollback: `crontab /root/crontab.antes-prod`.

## Deploys seguintes

Depois de cada merge no `main`:

```sh
/projetos/dramaMuse-prod/scripts/deploy.sh
```

Sem commit novo, não faz nada. Com commit novo, troca de versão, instala e
roda o pytest; se falhar, volta para o commit anterior e sai com código 1.
Recusa rodar enquanto o job diário roda, e o job espera até 15 min por um
deploy em andamento (lock em `/tmp/dramamuse.lock`).
