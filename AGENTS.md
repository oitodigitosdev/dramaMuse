# AGENTS.md — dramaMuse

Instruções para qualquer agente (Hermes, Grok Bot, Cursor, Claude) que trabalhe neste repo.
Estado, decisões e próximos passos: **fonte única no segundo-cérebro** (`projetos/dramamuse.md`
e `projetos/dramamuse-pendencias.md`); como retomar: **`docs/HANDOFF.md`**.
Continuidade entre projetos: repo privado `marcoscoelhov/segundo-cerebro` (protocolo no fim deste arquivo).

## Formato editorial

A referência aprovada está em `docs/formato-roteiro.md`: tamanho da pesquisa de
10/11, confirmado pelo Jarvis em 14/11/2026. Template, rubrica, prompt e Jev devem
seguir a mesma versão. Os limites executados continuam em `contrato.py` até a
migração ser implementada e validada; atualizar docs não altera o pipeline.
A spec antiga em `docs/historico/` é só histórico.

## O que é

App de serie em Python (`dramamuse`): gera **um capitulo por dia** de *The Night
Road Tapes*, o proximo da temporada, com continuidade real do anterior (roteiro LLM →
voz → imagens MiniMax → legenda karaokê → trilha → render ffmpeg → `--verificar`;
Buffer só num passo separado). O cron EN das 18:00 BRT gera e verifica o episódio.
O job vivo está com `DRAMAMUSE_AUTO_AGENDAR=0`; sem o flag, o `auto_agendar` agenda
no próximo dia livre. O primeiro "pode ir" de episódio novo continua com o Jarvis.
O perfil `en_folclore` tem a spec em `docs/spec-ingles-folclore.md`. A implantação vigente
não é inferida do estado deste checkout.

## Mapa do repo

| Onde | O quê |
|---|---|
| `FEATURE_MAP.md` | o que cada etapa faz, arquivos, artefatos em `out/<slug>/`, como conferir |
| `src/dramamuse/contrato.py` | `CONTRATO`: a tabela única de limites (duração, cenas, palavras, título). Roteiro e `--verificar` usam a mesma |
| `src/dramamuse/verificar.py` | portão de qualidade: mede o episódio pronto, grava `verificacao.json` + `prova.jpg` |
| `src/dramamuse/publicar.py` | Cloudinary + Buffer; recusa sem `verificacao.json` ok com sha256 igual ao `short.mp4` |
| `src/dramamuse/pipeline.py`, `llm.py`, `temporada.py`, `seriado.py`, `abertura.py`, `tts.py`, `minimax.py`, `render.py`, `subs.py`, `musica.py`, `temas.py` | etapas do pipeline, continuidade do seriado e portões de abertura/coesão |
| `scripts/job_diario.sh` | forma legada: sai com `exit 1` e "forma legada removida"; o job vivo é `dramamuse-job-2030-en.sh` |
| `scripts/deploy.sh` | prepara release e venv isoladas, recusa checkout sujo, mantém versão anterior em falhas |
| `DEPLOY.md` | checkout de produção, pasta de dados, migração e rollback |
| `docs/HANDOFF.md` | como retomar e o que é estável; o estado vigente mora no segundo-cérebro (não duplicar aqui) |
| `docs/spec-ingles-folclore.md` | spec do canal EN (cópia versionada; a original muda fora do repo) |
| `.agents/skills/` | skills do projeto (formato SKILL.md, agentskills.io); Hermes carrega depois de `hermes skills trust` |
| `tests/` | pytest, tudo offline; os testes do verificar geram mídia real com ffmpeg |

## Comandos

```sh
# setup (uv já instalado na VPS e no box)
uv venv .venv && uv pip install --python .venv/bin/python -e ".[test]"

# testes: sempre antes de dizer "pronto"
.venv/bin/pytest -q

# gerar sem gastar nada (placeholders; NUNCA publicável e sempre REPROVA no verificar, é esperado)
.venv/bin/dramamuse --out out --dry-run

# gerar o proximo capitulo da serie (um por dia; sem DRAMAMUSE_PERFIL usa en_folclore)
.venv/bin/dramamuse --out out

# verificar um episódio pronto (código 1 = reprovado)
.venv/bin/dramamuse --verificar out/<slug>

# publicar um episódio já verificado (comando separado; exige autorização)
.venv/bin/dramamuse --publicar --episodio out/<slug>
```

A fila avulsa (`temas.txt`, `--abastecer-temas`) foi removida da porta de entrada:
o CLI sai com "forma legada removida". `DRAMAMUSE_PERFIL=pt_40s` explícito na
geração também é forma legada; o contrato `pt_40s` e o pipeline interno seguem no
código para os testes.

`carregar_dotenv()` lê o `.env` do diretório atual ou da raiz do checkout. Numa pasta sem `.env`,
só `--dry-run` e `--verificar` funcionam (os outros abortam sem chave, de propósito).

## Branches permanentes

Só existem duas branches remotas longas: **`staging`** (pré-produção) e **`main`** (produção).
Desenvolvimento e PRs entram em `staging`. Promoção `staging` → `main` + deploy exige ok
explícito do Jarvis. Cloud Agents do Cursor fazem o trabalho; não criar worktrees locais
nem branches remotas permanentes (`feat/...`, `fix/...`, `arquivo-vps/...`). Pin da lane
E21 fica na tag `lane-e21-candidate` (= `30fe251`), não em branch.

## Regras de trabalho (o nível de qualidade)

1. **Uma coisa por PR, base `staging`.** Trabalho novo parte de `origin/staging` (ou commit
   direto nela com ok). Nome curto `feat/...` / `fix/...` / `docs/...` só como branch
   temporária de Cloud Agent; depois do merge em `staging`, apague a branch remota.
2. **Commits em português**, no imperativo curto (`feat(verificar): ...`, `docs: ...`).
3. **Antes de dizer "pronto"**: `pytest -q` verde **e** `dramamuse --verificar` no que a mudança afeta.
   Diga quantos testes passaram (número medido, não "deve passar").
4. **Validação com APIs reais** só num snapshot temporário em `/tmp` na VPS, e **sem MiniMax, Cloudinary
   nem Buffer** salvo ok explícito do Jarvis naquela conversa (ver skill `validar-sem-gastar`).
5. **Relate o que foi medido vs estimado.** Número medido vem com o comando que o mediu. Estimativa é
   marcada como estimativa.
6. **Não invente dados nem fontes.** Sem fonte, diga "não confirmei".
7. **Nunca force-push nem rebase** de branch já publicada. Correção vira commit novo.
8. **Chaves**: nunca leia, imprima, copie nem comite valores de chave (`.env`, `chaves`, tokens).
   Pode citar o **nome** da variável.
9. **Não edite** a branch de um PR aberto que outro trabalho está tocando, nem a spec original fora do repo.
10. Fale com o Jarvis em **pt-BR casual, direto, frases completas**. Sem enrolação, sem elogio.
11. **Trilha só entra com crédito completo** (autor + fonte + licença) e a checagem roda
    **antes** de TTS/imagem (`musica.credito_para_uso`); a biblioteca `musica/` é coberta
    por teste na CI.
12. **Retomada e reuso de roteiro são validados com a forma real do artefato**: o recibo
    Jev vincula o roteiro como o app grava (cenas EN com `imagens`/`estilo_voz`); não
    reconstrua a forma "canônica" com perdas.
13. **A abertura (EN) vale desde o primeiro frame**: 1a frase das duas primeiras cenas com
    até 10 palavras, sem cenário/moldura ("On a", "In the", "I live in", "tape", "recording");
    `gancho_tela` com até 6 palavras; o contexto do roteiro leva as `REGRAS_GANCHO` + o campo
    `gancho_tela`; o roteiro NOVO do LLM passa por `abertura.checar_abertura`
    (`exigir_gancho_tela=True`) antes do Jev, com até 2 reescritas (recusa loga
    `ABERTURA tentativa N recusada`; a 3a para sem TTS/imagem: `abertura reprovada 3x`);
    o `--verificar` reprova (`abertura`) fora disso, sem exigir o campo.
14. **O capítulo novo continua o anterior (EN)**: o roteiro novo passa por
    `seriado.checar_coesao` (tokens da cauda do anterior em `abre_do_anterior`,
    que a primeira fala cobre; `fio_que_avanca` com ≥3 palavras; tokens da última
    fala em `gancho_proximo`, que a última frase da última fala cobre; cada
    cobertura com ≥ `max(2, ceil(0.6 × tokens distintivos do campo))`) antes do
    Jev, com até 3 falhas (`coesao reprovada 3x`); roteiro aprovado literal e
    `--dry-run` não passam por esse portão.

## Regras e o que as aplica

Cada regra acima precisa de algo que a aplique sem depender de julgamento; o que ainda
não tem automação fica com a revisão do PR. Erro repetido: conserte na origem (não só na
doc) e atualize esta tabela no mesmo PR.

| Regra | O que aplica |
|---|---|
| pytest verde + `--verificar` no afetado antes de dizer "pronto" | CI `offline.yml` no Instabox (`instabox-medium`) roda a suíte inteira (ffmpeg + tesseract, `unshare --net`) em todo PR; relate o `N passed` medido |
| Nada de API paga, publicação, cron ou serviço sem ok; validação real só em `/tmp` | CI sem rede durante os testes; skill `validar-sem-gastar` (procedimento) |
| Crédito da trilha completo antes de gastar (11) | `musica.credito_para_uso` no pipeline + `tests/test_credito_trilha.py` na CI |
| Retomada/reuso na forma real do artefato (12) | `tests/test_recuperacao.py` (retomada EN com recibo real) na CI |
| Abertura (EN) de até 10 palavras, sem cenário, `gancho_tela` ≤ 6 (13) | `abertura.checar_abertura` com `exigir_gancho_tela` no pipeline (antes do Jev/TTS, máx. 2 reescritas) e sem exigir no `--verificar` + `tests/test_abertura.py`/`tests/test_canal_en.py` na CI |
| Chaves nunca no git nem na conversa | `tests/test_redacao_segredos.py` na CI + revisão; não há scanner de segredo na CI |
| Estado do projeto não se duplica no repo | `docs/HANDOFF.md` aponta a fonte única; sem estado volátil versionado |
| Crédito de toda trilha em `musica/` no formato validado (CC-BY completo) | `tests/test_regras_repo.py::test_credito_da_biblioteca_no_formato_validado` na CI (erro aponta `musica.CRED_PADRAO`) |
| Nome do canal só via `capa.SERIE_PADRAO` ("The Night Road Tapes") | `tests/test_regras_repo.py::test_codigo_nao_usa_nome_antigo_do_canal` na CI |
| Post nunca sem horário explícito (nada cai na fila do Buffer) | `publicar.montar_input` levanta em `addToQueue` fora de rascunho + `tests/test_publicar.py` (c8b9f1f, #81) |
| OCR de legenda não reprova por fundo ruidoso; texto ausente continua reprovando | `audiovisual._mascara_legenda` + `tests/test_ocr_mascara.py` (#83) |
| OCR de legenda tolera confusões típicas do tesseract (`1`↔`i`, edit ≤2 em palavra ≥8); texto ausente continua reprovando | `audiovisual._token_compativel` + `tests/test_ocr_mascara.py::test_ocr_confusable_*` |
| Checagem diária olha o cérebro/fixture, nunca a fila viva | `scripts/checar_s01.py --verificacao` + fixture `tests/fixtures/s01-teste` (#78) |
| NOT_MEASURED é aviso registrado (`obrigatoria=false`), nunca PASS silencioso | `verificar.py` grava o estado por checagem em `verificacao.json` |
| Prod = commit da main (release nova, sem cópia por cima de HEAD velho) | `scripts/deploy.sh` (clone limpo da main, symlink de release, recusa checkout sujo) + `tests/test_deploy.py` na CI |
| Tarefa interrompida: antes de continuar, confira branch, PR, prod e saídas | revisão (sem automação); `recuperacao.json` por etapa no pipeline |
| `manifesto.json` só muda por `dramamuse.manifesto` (`criar` no render, `atualizar` depois) | `tests/test_regras_repo.py::test_so_o_modulo_manifesto_grava_manifesto_json` na CI (OIT-37) |
| Deploy acha o `uv` sozinho (PATH do cron não tem `~/.local/bin`) | `scripts/deploy.sh` resolve `DRAMAMUSE_UV` → PATH → `~/.local/bin/uv` + `tests/test_deploy.py::test_sem_uv_no_path_usa_o_de_home_local_bin` |
| Juiz em shadow só registra; nunca regera imagem nem gasta o orçamento do gate | `pipeline` chama o juiz visual com `regenerar=None` + `tests/test_juiz_visual.py` (OIT-39) |
| Merge, deploy, cron, wrapper vivo e rollback com ok explícito | revisão do PR; `scripts/deploy.sh` recusa checkout sujo |
| Gates do roteiro não exigem o Jarvis; publicar continua manual; E11–E16 não se regera; capa com título só no frame 0 | `juizes`/`originalidade`/`fabrica._motivo_recusa`/`congelados.eh_congelado` (E11–E16 congelados) + `pipeline._queimar_capa_no_frame0` chama `capa.queimar_no_frame0` no render final e `subs.escrever_ass` não emite `Gancho` + `tests/test_congelados.py`/`tests/test_gancho_tela.py`/`tests/test_canal_en.py` na CI |
| Piso 8,5 com 3 juízes de modelos distintos, 0 contradição de cânone, título só no frame 0 e molde com transcrição | `verificar.py` (`aprovacao_juizes`, `titulo_fora_do_frame0`) + `juizo_roteiro.aprovacao_juizes` (lê `juizes-s01.md`/`juizes/<ep>.json`) + `molde.conferir`/`--conferir-molde` + `tests/test_juizes.py`/`tests/test_verificar.py`/`tests/test_molde.py` na CI |
| Juízes: `pasta_s01` usa path que existe (`RV_CEREBRO` → `DRAMAMUSE_TEMPORADA` → padrao); path fantasma da VPS não mascara a temporada da lane | `juizo_roteiro.pasta_s01` + `tests/test_juizes.py::test_rv_cerebro_inexistente_cai_na_temporada_montada` |
| Uma coisa por PR; commit pt-BR imperativo; sem force-push/rebase | revisão do PR (sem automação) |
| Remotes permanentes só `main` e `staging`; pin da lane em tag | `tests/test_regras_repo.py::test_agentes_documentam_staging_e_main` na CI |
| Lane: `preparar --raiz X` grava launcher em `~/.local/bin/<nome-de-X>` com `DRAMAMUSE_LANE_RAIZ/BIN`; não sobrescreve a lane principal | `dramamuse_lane.bin_padrao`/`instalar_launcher` + `tests/test_lane_local.py::test_bin_padrao_segue_o_nome_da_raiz` |
| Karaokê: pausa vira sílaba `\\kf` sem letra; fala não alonga no silêncio | `subs._grade_karaoke` + `tests/test_subs.py::test_karaoke_comeca_no_centesimo_da_palavra_e_nao_na_soma_da_fala` |
| Âncora longa vira tomadas da mesma imagem (1,8–6 s), sem trocar no meio da fala | `render` (faixa de âncora) + `tests/test_render.py` (E21) |

## Proibido sem ok explícito do Jarvis

- merge de PR (em qualquer branch base);
- deploy (`scripts/deploy.sh`), migração para `/projetos/dramaMuse-prod`, qualquer mudança na VPS de produção;
- mudança de cron (`crontab`), ligar/desligar serviços (shortsflow incluído);
- publicação (Buffer, `--publicar`, rascunho incluso) e upload ao Cloudinary;
- chamadas pagas: MiniMax, Gemini, Muse Spark em lote, DeepSeek do roteiro (provider Command Code), Jev além do teste;
- mensagem externa (e-mail, Telegram para terceiros, post, comentário em rede social);
- mexer no Hermes do PC do Jarvis.

Janela proibida para qualquer coisa na VPS de produção: **17h50–18h40 BRT** (job das 18h00; ele gera, verifica e agenda, e publicar um episódio novo exige o sim do Jarvis).

## VPS (só leitura sem ok)

- Host `69.62.93.146` (root). Produção **hoje** (migração feita em 25/09/2026 ~21h30 BRT):
  código em `/projetos/dramaMuse-prod` (checkout de `origin/main`) + dados e fila em
  `/projetos/dramaMuse-dados`, cron `0 21 * * *` UTC = 18:00 BRT:
  `/root/hermes-work/dramamuse-job-2030-en.sh`. Não é `scripts/job_diario.sh`.
  Gera e verifica. O job vivo está com `DRAMAMUSE_AUTO_AGENDAR=0`; sem o flag, agenda via `auto_agendar` (Cloudinary e Buffer). Publicar um episódio novo exige um sim novo do Jarvis.
- Checkout antigo `/projetos/dramaMuse` intacto para rollback; backups em
  `/root/crontab.antes-prod-2026-09-25` e `/root/dramaMuse-antes-prod-2026-09-25.tgz` (só com ok).
- Agentes trabalham em clone próprio (ex.: `/root/hermes-work/dramaMuse`), **nunca** em `/projetos/*`.

## Continuidade (todo agente, toda tarefa)

Início: `git pull` no `segundo-cerebro` e leia `README.md`, `perfil/` e `projetos/dramamuse.md`
(se existir); depois `git fetch` aqui e leia `docs/HANDOFF.md`.
Fim: registre em `segundo-cerebro/log.md` com `scripts/log.py` e atualize o projeto/decisões lá (commit
`[hermes] ...`, nunca segredo, nunca force-push). Se o processo do repo mudou, atualize
`docs/HANDOFF.md` e `AGENTS.md` em `staging` (PR para `staging`, sem promover a `main` sem ok).

## Instalação e regressões offline

Use `uv lock --check` e `uv sync --frozen --extra test` em venv própria. FFmpeg e ffprobe são dependências de sistema. A CI roda no Instabox (`instabox-medium`), fora da VPS de produção, e desliga a rede durante toda a suíte. Confira os checks no GitHub e o executor com `instabox ci`; procedimento em `DEPLOY.md#ci-no-instabox`. Os testes de deploy usam remoto Git e lock próprios, nunca o lock operacional. Consulte `DEPLOY.md` para transação, configuração preservada e rollback. Merge não instala código, wrapper ou cron.
