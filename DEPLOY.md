# Instalar e atualizar uma release isolada

Instale Python 3.10 ou superior, Git, `flock`, FFmpeg com `ffprobe`, e `uv==0.12.24` no ambiente de ferramentas. O lockfile `uv.lock` congela dependências Python. FFmpeg é dependência de sistema e não aparece nesse lockfile. A CI instala FFmpeg antes da suíte.

## Conferir um checkout limpo

Em um clone próprio, execute:

```sh
uv lock --check
uv sync --frozen --extra test
.venv/bin/dramamuse --help
.venv/bin/python -m pytest -q
```

`uv lock --check` recusa um manifesto incompatível com o lockfile. `uv sync --frozen` instala as versões e hashes registrados sem regenerar o lockfile. A primeira instalação baixa os pacotes. Depois, `uv sync --offline --frozen --extra test` usa o cache. A suíte não depende de serviços externos. A CI desliga a rede com `unshare --net` durante os testes, inclusive regressões negativas de deploy e publicação.

## CI nos runners hospedados do GitHub

O workflow [Offline regressions](.github/workflows/offline.yml) roda 100% nos
runners hospedados do GitHub (`ubuntu-24.04`), sem runner próprio, VPS, PC ou
Instabox. Em repositório público não há cota de minutos nos runners hospedados.

- `estatica`: commits do PR no formato do repo, CLI/wrapper e `scripts/check_static.sh`.
- `rapido`: 4 partes paralelas das regressões rápidas (`-m "not slow"`,
  `--shard=I/4` e `-n auto`).
- `slow`: 6 partes paralelas dos renders lentos (`-m slow`, `--shard=I/6` e
  `-n auto`), pulado sozinho quando os renders não são necessários; o junit de
  cada parte sobe como artefato.
- `offline`: check obrigatório do branch, com o mesmo nome `offline`; passa só com
  a `estatica` e todas as partes do `rapido` verdes e o `slow` verde ou pulado.

A divisão em partes é determinística (LPT por `tests/duracoes_slow.json`) e a
união das partes cobre exatamente o conjunto daquele job, sem repetição. As
regressões rodam sem rede com `sudo unshare --net`.
`scripts/atualizar_duracoes_slow.py <junit.xml>` reescreve as durações medidas.

Confira o resultado do commit com `gh pr checks <PR>` ou `gh run view <RUN>`. Um
check pendente ainda não comprova validação. Os segredos operacionais continuam
no GitHub Actions, fora da CI de testes.

Para tornar o repositório público, siga esta ordem.

1. Integre o workflow hospedado em `staging` e conclua a promoção para `main`.
2. Remova os runners próprios `vps-dramamuse` e `pc-dramamuse` do repositório.
3. Só então mude a visibilidade para pública. Exija aprovação para executar
   workflows de PRs de forks e mantenha o secret scanning e a proteção de push
   ativados.

Em um repositório público, o workflow de um PR de fork aprovado pode executar
código em qualquer runner próprio ainda disponível para o repositório.

O Instabox está desligado por padrão como executor do render Remotion desde 10/12/2026, reservado a outros projetos; só entra com `DRAMAMUSE_REMOTION_INSTABOX=1` (ou `DRAMAMUSE_REMOTION_EXECUTOR=instabox`).

O deploy continua na VPS, com lock e testes locais de instalação (dispensa autorização à parte só no caminho aprovado em `AGENTS.md`).
Trocar o executor da CI não instala releases, wrapper ou cron.

## Preparar uma atualização

Execute `scripts/deploy.sh` com o job parado (o próprio script recusa se o lock do job estiver preso) e com ok explícito ou pelo caminho aprovado em `AGENTS.md` (Neon `veredito=ok` no head, nenhum achado aberto e CI verde). Merge sozinho não instala nada nem autoriza troca de wrapper, cron, rollback, publicação, APIs pagas ou alterações de serviço.

O padrão continua `/projetos/dramaMuse-prod`, com dados fora do checkout em `/projetos/dramaMuse-dados`. O script mantém o lock `/tmp/dramamuse.lock` compartilhado com os jobs. Se o lock estiver ocupado, sai com código 1 antes de clonar. Checkout ativo sujo também é recusado antes da instalação. Isso inclui alterações locais em `src/dramamuse/llm.py`. Preserve essas alterações e reconcilie a configuração com autorização antes de tentar novamente. O script nunca executa reset ou sobrescreve o arquivo operacional.

```sh
DRAMAMUSE_UV=/caminho/para/uv scripts/deploy.sh
```

O script clona `origin/main` em uma pasta nova de `/projetos/dramaMuse-prod.releases`, instala uma venv própria e confere `dramamuse --help`. A suíte inteira roda sem rede em um clone descartável do mesmo commit em `/tmp`, com outra venv, antes da ativação — dispensada quando um check run `offline` do GitHub já concluiu com `success` no próprio commit ou num ancestral com a mesma árvore (por exemplo, o segundo pai de um merge de promoção, enquanto a CI do push na `main` ainda roda), imprimindo `CI verde em <c7> (mesma arvore); suite pulada`; `gh` ausente (`DRAMAMUSE_DEPLOY_GH` vazio desliga), sem autenticação, erro de rede ou JSON inesperado mantêm a suíte, e `DRAMAMUSE_DEPLOY_SUITE=1` a força sempre. O harness continua recusando caminhos de produção e de releases. O clone de testes é removido também em falha ou sinal; sua configuração Python herdada não pode redirecionar a validação à produção. Falha de instalação ou healthcheck remove somente a candidata e mantém código, venv, configuração e link ativo anteriores. O healthcheck roda antes de conectar configuração operacional à candidata.

Na primeira atualização de um checkout limpo, o script retém a pasta original em `previous-*` e substitui o caminho ativo por um link. Em atualizações seguintes, troca o link com `mv -T`. `.env` e `chaves` continuam na release anterior e a nova release recebe links para esses caminhos, sem ler seus valores. Não descarte releases anteriores enquanto contiverem configuração ou forem destino desses links. Dados e cron não são migrados pelo script; o wrapper vivo é link para a release ativa e muda com ela.

HUP, INT e TERM antes da troca final mantêm ou restauram a release anterior; depois da troca retêm a candidata instalada, inclusive se o sinal chega antes de qualquer próximo comando. O exit 130 indica interrupção, não que a release anterior ainda esteja ativa: confira o destino do link e a CLI antes de decidir outro passo.

SIGKILL e queda de energia não executam cleanup. Na primeira conversão de pasta para link, existe um intervalo entre o rename da pasta para `previous-*` e a ativação do link. Uma interrupção não tratável nesse intervalo exige recuperar manualmente a pasta retida sob o mesmo lock, depois de conferir os caminhos. Não execute deploy de novo sobre um caminho ausente sem essa inspeção. A conversão inicial não oferece disponibilidade contínua nem recuperação automática de crash. Atualizações entre links mantêm o link anterior ou novo através do rename atômico; ambos apontam para releases retidas. Não há garantia de durabilidade contra queda de energia.

Sem mudança em `origin/main` e com CLI instalada, imprime `already active` e sai com código 0. O código 0 de deploy comprova instalação e healthcheck. Não comprova geração paga, qualidade editorial, publicação ou execução do cron.

## Restaurar uma release anterior

Com autorização, confirme que o caminho impresso como `previous release retained` é uma release íntegra com venv disponível. Pare se o checkout ativo estiver sujo. Mantenha o mesmo lock durante a troca. Use o caminho absoluto da release retida:

```sh
flock -n /tmp/dramamuse.lock sh -eu -c '
  test -x "$1/.venv/bin/dramamuse"
  test -z "$(git -C "$2" status --porcelain)"
  ln -s "$1" "$2.rollback"
  mv -Tf "$2.rollback" "$2"
' sh /caminho/da/release/anterior /projetos/dramaMuse-prod
```

Essa troca restaura código e venv juntos, e os wrappers linkados em `/root/hermes-work/` acompanham a troca do link `/projetos/dramaMuse-prod`. Voltar a uma release antiga que não contenha esses arquivos em `scripts/` deixa os links dos wrappers quebrados (confira antes da troca). Não altera dados externos, cron, serviços ou configuração. Releases já instaladas também dependem de configuração existente. Não apague a pasta anterior como parte do rollback.

**Atenção ao journal de publicação:** uma release anterior ao suporte a `dramamuse --retirar` (PR #222) não reconhece o estado `retirado` em `publicacao.json` e o recusa como `journal de publicacao invalido`. Antes de restaurar uma release mais antiga, confira se há episódios retirados nos dados ativos.

## Configurar fixtures

| Variável | Padrão | Contrato |
|---|---|---|
| `DRAMAMUSE_PROD` | `/projetos/dramaMuse-prod` | Caminho absoluto ativo |
| `DRAMAMUSE_REPO` | URL GitHub do repo | Remoto com branch `main` |
| `DRAMAMUSE_DEPLOY_LOCK` | `/tmp/dramamuse.lock` | Arquivo de lock próprio em fixtures |
| `DRAMAMUSE_WRAPPERS` | `/root/hermes-work/dramamuse-job-en.sh:/root/hermes-work/dramamuse-job-2030-en.sh:/root/hermes-work/dramamuse-coleta.sh` | Lista de wrappers vivos separada por `:`; exige link para `$DRAMAMUSE_PROD/scripts/<nome>` (ausente ignora; vazio `""` desliga, usado nas fixtures) |
| `DRAMAMUSE_UV` | `uv` | Executável para instalação congelada |
| `DRAMAMUSE_INSTALLER` | não definido | Executável recebe a pasta candidata como primeiro argumento |
| `DRAMAMUSE_HEALTHCHECK` | não definido | Executável recebe a pasta candidata como primeiro argumento |
| `DRAMAMUSE_DEPLOY_GH` | `gh` | Executável `gh` para consultar check runs da CI; vazio `""` desliga o atalho |
| `DRAMAMUSE_DEPLOY_SUITE` | `0` | `1` força a execução da suíte local mesmo com CI verde na mesma árvore |

Os dois hooks substituem gates reais para injetar falhas em fixtures. Não os defina em um deploy operacional. Um sucesso com hooks demonstra transação, não instalação Python real. `tests/test_deploy.py` executa o shell real contra remotos Git locais e usa lock próprio.

## Conferir a referência do wrapper

O canal EN roda em dois turnos por dia. A referência executável versionada é
`scripts/dramamuse-job-en.sh`, chamada como `dramamuse-job-en.sh manha` (cron
`30 8 * * *` UTC = 05:30 BRT) ou `dramamuse-job-en.sh noite` (cron `0 21 * * *`
UTC = 18:00 BRT). `/root/hermes-work/dramamuse-job-2030-en.sh` é o alias de duas
linhas do turno `noite`, mantendo o caminho que o cron atual usa. Cada turno gera
e verifica um vídeo independente (`avulso-AAAA-MM-DD-<turno>`) e agenda no
próximo horário livre (08:30 ou 21:00 BRT). A coleta diária fica em
`scripts/dramamuse-coleta.sh` (cron `40 7 * * *` UTC = 04:40 BRT). As linhas
documentadas estão em `scripts/cron-dramamuse.txt`; o arquivo não instala nada.

Os caminhos vivos `/root/hermes-work/dramamuse-job-en.sh`,
`/root/hermes-work/dramamuse-job-2030-en.sh` e
`/root/hermes-work/dramamuse-coleta.sh` são links simbólicos para
`/projetos/dramaMuse-prod/scripts/<nome>` (desde 21/11/2026; antes eram cópias e
ficavam atrás do código a cada deploy). Assim o deploy troca a release e o
wrapper juntos. `scripts/deploy.sh` recusa seguir, antes de clonar, se um caminho
de `DRAMAMUSE_WRAPPERS` existe e não é esse link, e a mensagem traz o `ln -sfn`
que corrige. Nunca instale cópia.

`tests/test_wrapper_2030.py`, `tests/test_auto_agendar.py` e
`tests/test_cron_2030.py` verificam os wrappers e a agenda em fixtures. A
troca do link e o rollback (voltar o link ou restaurar o backup
`*.antes-link-*`) exigem autorização. Não altere o crontab nem execute o wrapper para testar em
dados reais.

## Mascote e SFX do T2 na VPS

As pastas do T2 ficam fora da release e do repo, por isso o deploy não as
troca nem as versiona:

| Conteúdo | Padrão | Conteúdo esperado |
|---|---|---|
| Mascote | `/root/piloto-mascote` | as 9 poses de `MASCOTES_IMAGENS` no piloto: `parado_curioso.png`, `parado_medo.png`, `pavor.png`, `andando.png`, `correndo.png`, `lanterna.png`, `encolhido.png`, `alivio.png`, `grito.png` |
| SFX reais | `/root/piloto-sfx/px` | mp3 do Pixabay; a proveniência vem de `src/dramamuse/templates/sfx_fontes.json` no repo |

`DRAMAMUSE_T2_MASCOTE_DIR` e `DRAMAMUSE_T2_SFX_DIR` sobrescrevem as pastas. Fora
do `--dry-run`, o pipeline valida todas as poses do mascote antes de pedir o
roteiro ao LLM. SFX real sem entrada válida (página, autor, licença) no
sidecar não é usado: o episódio cai no banco sintetizado e a `fontes_audio`
registra o arquivo ignorado.

O T2 usa `--teto-usd` para as imagens Runware quando informado. Sem a opção
(como no job do turno), usa `DRAMAMUSE_T2_TETO_USD`, com padrão de US$ 1.00.
A retomada preserva o gasto acumulado e o menor teto aplicável. Atingir o
orçamento encerra a geração do episódio sem contar tentativa do T2.

O render do T2 usa um workspace temporário dentro de
`DRAMAMUSE_REMOTION_DIR` (padrão `/var/tmp/dramamuse-remotion`) e o remove ao
terminar. Configure essa raiz em disco, fora da pasta de episódios.

Conferir na VPS (só leitura):

```bash
ls /root/piloto-mascote/*.png | wc -l    # >= 9 poses configuradas
ls /root/piloto-sfx/px/*.mp3 | wc -l     # 0 é válido: só banco sintetizado
python3 -c "from dramamuse.templates import animado; print(sorted(animado.carregar_sfx_fontes()))"
```

O `--verificar` do T2 exige `legendas.srt` na pasta do episódio (o adaptador
exporta das marcas do piloto); ausente reprova.

## Hospedagem do vídeo na publicação

O passo de publicar sobe o mp4 pelo host escolhido em `DRAMAMUSE_HOST`: `cloudinary` (padrão) usa `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` e `CLOUDINARY_API_SECRET`; `s3` usa o extra `s3` e as `DRAMAMUSE_S3_*`. Qualquer outro valor aborta antes do upload. `DRAMAMUSE_CLOUDINARY_TIMEOUT_S` (padrão 600) limita o tempo total do upload e da conferência no Cloudinary. Os valores ficam no `.env` e em `chaves`; os nomes, aqui.
