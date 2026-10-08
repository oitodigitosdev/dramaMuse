# Deploy: checkout de produção separado

O slot das 20:30 BRT na VPS é `/root/hermes-work/dramamuse-job-2030-en.sh`.
Não aponte esse horário para `scripts/job_diario.sh` e não edite o crontab vivo.
Desde 2026-10-06 esse job **só gera**: roda o `dramamuse` sem `--publicar` e confere com `--verificar`; não toca Buffer nem cria `publicacao.json`. Publicar é passo separado, à mão, depois do "pode ir para o ar" do Jarvis (o vídeo EN passa por auditoria em PT antes). Desde o PR #26 (2026-10-08) `--publicar` não gera: publica só a pasta `--episodio` já verificada; sem `--agendar`, agenda às 18:00 BRT nas 3 redes (PR #48).

## Referência versionada do wrapper

`scripts/dramamuse-job-2030-en.sh` é a referência do job das 20:30 BRT no repo,
com modo executável. O cron continua usando a cópia viva em
`/root/hermes-work/dramamuse-job-2030-en.sh`. Atualizar o repo ou executar
`scripts/deploy.sh` não instala esse wrapper.

A instalação é manual, apenas com autorização do Jarvis, fora da janela
20h20–21h10 BRT e sem job em execução. Compare a referência revisada com o vivo,
guarde uma cópia para rollback e instale com modo 755 no mesmo caminho vivo.
Não altere o crontab. Para rollback, restaure a cópia guardada nesse caminho,
também apenas com autorização. Não execute o wrapper para testar em dados reais.

`tests/test_wrapper_2030.py` confere geração sem publicação, lock compartilhado
em `/tmp/dramamuse.lock`, recusa de perfil diferente de `en_folclore`, saídas
`JA_PUBLICADO`/`JA_GERADO`/`PULADO`, exportação de `DRAMAMUSE_CAPA` e sintaxe
com `sh -n`. Os testes usam fixtures isoladas, sem APIs ou dados de produção.

O checkout de produção continua `/projetos/dramaMuse-prod` (commit de `origin/main`
que passou no pytest). Os dados que um job lê e escreve moram fora de qualquer
checkout, em `/projetos/dramaMuse-dados`:

| Dado | Quem escreve |
|---|---|
| `temas.txt`, `temas_historico.txt` | job (consome a fila), `--abastecer-temas` |
| `out/` (episódios, `job.log`) | pipeline, `--verificar`, cron |
| `musica/` (faixas, sidecars, `.catalogo.json`) | biblioteca automática |
| `.env`, `chaves` | você |

`scripts/job_diario.sh` é a fila PT antiga. Usa o código do checkout onde está
e roda dentro de `DRAMAMUSE_DADOS` (sem a variável, o próprio checkout). Não é
o cron das 20:30: esse é `/root/hermes-work/dramamuse-job-2030-en.sh`.
`/projetos/dramaMuse` continua sendo o checkout de desenvolvimento.

## Migração (uma vez, na VPS)

Com os dois PRs no `main`, fora da janela do job (20h20-21h10 BRT):

```sh
pgrep -f dramamuse-job-2030-en.sh || echo "job das 20:30 parado"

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

# 4. nao edite o crontab. O slot 30 23 UTC (20:30 BRT) ja roda
# /root/hermes-work/dramamuse-job-2030-en.sh
# Nao aponte esse horario para temas.txt.
```

Depois disso a fila é `/projetos/dramaMuse-dados/temas.txt`, o log é
`/projetos/dramaMuse-dados/out/job.log` e os previews da tailnet apontam
`--directory` para `/projetos/dramaMuse-dados/out/<slug>`. O `temas.txt` e o
`out/` do checkout de desenvolvimento deixam de ser usados pelo job.

Não restaure um crontab antigo por cima de `/root/hermes-work/dramamuse-job-2030-en.sh`.

## Deploys seguintes

Depois de cada merge no `main`:

```sh
/projetos/dramaMuse-prod/scripts/deploy.sh
```

Sem commit novo, não faz nada. Com commit novo, troca de versão, instala e
roda o pytest; se falhar, volta para o commit anterior e sai com código 1.
Recusa rodar enquanto o job diário roda, e o job espera até 15 min por um
deploy em andamento (lock em `/tmp/dramamuse.lock`).
