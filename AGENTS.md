# AGENTS.md — dramaMuse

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
no `--verificar` publica sozinho); `DRAMAMUSE_AUTO_AGENDAR=0` no ambiente volta a só gerar
e verificar.
A implantação vigente não é inferida do estado deste checkout.

## Mapa do repo

| Onde | O quê |
|---|---|
| `FEATURE_MAP.md` | o que cada etapa faz, arquivos, artefatos em `out/<slug>/`, como conferir |
| `src/dramamuse/contrato.py` | `CONTRATO`: a tabela única de limites (duração, cenas, palavras, título). Roteiro e `--verificar` usam a mesma |
| `src/dramamuse/verificar.py` | portão de qualidade: mede o episódio pronto, grava `verificacao.json` + `prova.jpg` |
| `src/dramamuse/publicar.py` | Cloudinary + Buffer; recusa sem `verificacao.json` ok com sha256 igual ao `short.mp4` |
| `src/dramamuse/pipeline.py`, `llm.py`, `abertura.py`, `tts.py`, `minimax.py`, `render.py`, `subs.py`, `musica.py`, `temas.py` | etapas do pipeline do avulso (inventado e modelado) |
| `src/dramamuse/gasto_gemini.py` | uso de tokens de cada resposta válida do Gemini em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl`; falha ao registrar vira aviso e nunca derruba a geração |
| `scripts/dramamuse-job-en.sh <turno>` | o job vivo: gera, verifica e agenda o avulso do turno (`manha`/`noite`); `dramamuse-job-2030-en.sh` é o alias do turno `noite` |
| `scripts/dramamuse-coleta.sh` | coleta diária dos virais (`--coletar-virais`), lock próprio; ocupado sai 0 |
| `scripts/cron-dramamuse.txt` | documentação versionada do cron de produção (coleta + dois turnos); não instala nada |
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

# gerar um vídeo independente (o job roda dois turnos por dia; perfil técnico en_folclore)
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
Desenvolvimento e PRs entram em `staging`. Merge em `staging`, promoção `staging` → `main` e
deploy seguem sem ok novo quando o PR tem revisão do Neon com `veredito=ok` para o head,
nenhum achado aberto e a CI verde (ok durável do Marcos, 23/11 e 29/11/2026); o deploy
respeita a janela proibida. Cloud Agents do Cursor fazem o trabalho; não criar worktrees locais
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
   nem Buffer** salvo ok explícito do Marcos naquela conversa (ver skill `validar-sem-gastar`).
5. **Relate o que foi medido vs estimado.** Número medido vem com o comando que o mediu. Estimativa é
   marcada como estimativa.
6. **Não invente dados nem fontes.** Sem fonte, diga "não confirmei".
7. **Nunca force-push nem rebase** de branch já publicada. Correção vira commit novo.
8. **Chaves**: nunca leia, imprima, copie nem comite valores de chave (`.env`, `chaves`, tokens).
   Pode citar o **nome** da variável.
9. **Não edite** a branch de um PR aberto que outro trabalho está tocando, nem a spec original fora do repo.
10. Fale com o Marcos em **pt-BR casual, direto, frases completas**. Sem enrolação, sem elogio.
11. **Trilha só entra com crédito completo** (autor + fonte + licença) e a checagem roda
    **antes** de TTS/imagem (`musica.credito_para_uso`); a biblioteca `musica/` é coberta
    por teste na CI.
12. **Retomada e reuso de roteiro são validados com a forma real do artefato**: o recibo
    Jev vincula o roteiro como o app grava (cenas EN com `imagens`/`estilo_voz`); não
    reconstrua a forma "canônica" com perdas.
13. **Abertura e roteiro EN são julgados pela qualidade da história**: gancho autossuficiente, risco, manifestação, escalada, piora, virada, resolução e fecho com ameaça nova ou ambiguidade. A contagem de palavras e a duração não decidem a aprovação. O Jev avalia o gancho separadamente; recibo vincula roteiro e rubrica.
14. **Vídeos novos são independentes**: não ler temporada para gerar, não exigir
callback, não reaproveitar elenco canônico. O identificador diário é avulso;
`--tema` permite informar uma premissa. Xilogravura é padrão para imagens e capa.
Os arquivos e ferramentas da série ficam para leitura e calibração histórica.

## Regras e o que as aplica

Cada regra acima precisa de algo que a aplique sem depender de julgamento; o que ainda
não tem automação fica com a revisão do PR. Erro repetido: conserte na origem (não só na
doc) e atualize esta tabela no mesmo PR.

| Regra | O que aplica |
|---|---|
| Avulsos e xilogravura como padrão, sem consulta à temporada ou elenco canônico | `avulsos`, `llm.gerar_roteiro`, `pipeline`, job versionado + `tests/test_padrao_avulso.py`/`tests/test_wrapper_2030.py` |
| Autora EN recebe a rubrica do contrato sem estrutura mecânica paralela | llm_prompt usa ct.regras.rubrica; test_autora_en_usa_a_rubrica_sem_estrutura_mecanica_paralela detecta as instruções históricas conflitantes |
| Qualidade e gancho do Jev só aceitam score na escala declarada 0–9 | temas._escala_nota na fronteira + tests/test_qualidade_brief9.py (noul, número solto, sem tipo e escala 0–100 não aprovam)/`tests/propriedades/test_temas_jev.py` |
| Cada artefato do episódio tem um dono (`artifacts.DONOS`) | `artifacts.DONOS` + `tests/test_regras_repo.py::test_cada_artefato_tem_um_dono` (pega `a8fd7e2^`/`post.md` e `3c2f2a5^`/`manifesto.json`) + `tests/test_post_preservado.py` na CI |
| pytest verde + `--verificar` no afetado antes de dizer "pronto" | CI `offline.yml` no Instabox (`instabox-medium`) roda a suíte inteira (ffmpeg, `unshare --net`) em todo PR, inclusive `tests/propriedades` (hypothesis com o perfil `ci` determinístico, sem rede); relate o `N passed` medido |
| Nada de API paga, publicação, cron ou serviço sem ok; validação real só em `/tmp` | CI sem rede durante os testes; skill `validar-sem-gastar` (procedimento) |
| Crédito da trilha completo antes de gastar (11) | `musica.credito_para_uso` no pipeline, que também recusa faixa ausente/ilegível; `render._exigir_bgm` recusa a faixa apagada depois da escolha + `tests/test_credito_trilha.py`/`tests/test_render.py` na CI |
| Sem trilha não há geração: recusa antes de TTS/imagem (o `--verificar` reprova episódio sem trilha) | `pipeline._escolher_trilha` levanta `Permanente` + `tests/test_credito_trilha.py` na CI |
| Reserva Runware não dispara fallback; retomada preserva imagens pagas e custo/teto | `minimax.RunwareOcupada` (3 tentativas, 5s/15s) + recibos SHA-256 e custo em `recuperacao.json`; `tests/test_runware_imagem.py`, `tests/test_recuperacao.py`, `tests/test_avulso_pipeline.py`, `tests/formal/test_modelo_retomada.py`, `tests/formal/test_modelo_dinheiro.py` (BFS D1–D4: sidecar/adoção/invalidação de imagens em `real_usd`, sem `roteiro_avulso`, `estimado_usd`, queda entre `gerar_imagem` e `registrar_imagem` nem `recuperacao.executar`) |
| Retomada/reuso na forma real do artefato (12); queda sem `except` adota o staging órfão mais avançado (e o relatório de custo) mesmo quando o destino já tem checkpoint, sem reusar mídia de insumos diferentes nem dobrar custo; o desempate entre órfãos compatíveis conta as falas pagas válidas (wav no disco com sha256 igual) e, antes de apagar um órfão, as falas pagas dele e do destino canônico entram na área de candidatas do vencedor indexadas pelo insumo (`falas_candidatas/<insumo_sha>.wav`), então a limpeza não descarta a versão certa só porque outro checkpoint tem outra versão da mesma cena, e a poda dos candidatos só acontece quando o TTS conclui (`marcar_ok('tts')`); forma nova do modelado não invalida o recibo do roteiro salvo; troca de modo/referência na retomada julga o roteiro novo do zero e invalida a mídia antiga sem copiar o recibo anterior; episódio já promovido (`short.mp4`) que reprova no `--verificar` não é retomado pelo `recuperacao.json` promovido, herda o `custo_runware` no teto e preserva o staging órfão em etapa paga, esgotamento ou custo; PNG alterado no avulso inventado é refeito antes do render; a garantia de reuso da fala paga começa no recibo persistido em `recuperacao.json` e vale para wav íntegro (sha256 do recibo confere) com insumo igual — texto, `estilo_voz`, voz efetiva, modelo, base normalizada do endpoint, `primeira` e a versão da política de cortes (`politica` no recibo); um wav gravado sem recibo (queda entre gravar e `registrar_fala`) é refeito, e isso é aceito | `recuperacao.adotar_orfao`/`_escolher_orfao_para_retomada`/`pasta_retomada`/`_destino_concluido`/`_progresso_checkpoint`/`guardar_candidatas`/`podar_candidatas`/`registrar_imagem`/`registrar_fala`/`fala_reaproveitavel`/`recibo_fala`, `tts._insumo_fala`/`_sintetizar_gemini`/`tts_gemini.base_ativa`, `pipeline._carregar_checkpoint_staging`/`_mesma_referencia_modelada`/`_mudou_modo_ou_referencia`/`_referencia_do_roteiro`/`_insumos_roteiro`, `cli._modelar` e `tests/test_recuperacao.py` (retomada EN com recibo real, duas quedas por `os._exit`, destino com checkpoint + órfão, PNG alterado na entrada diária, queda no meio do TTS que refaz só as cenas que faltam, texto novo na cena 2, `estilo_voz` novo em uma cena refazendo só ela, base do endpoint nova refazendo as cenas, `fala-02.wav` alterado, roteiro encurtado removendo recibo e wav da cena que saiu, dois órfãos compatíveis em que o que tem falas pagas vence o mais recente sem wav, checkpoint legado sem base no hash da etapa continuando a pular o TTS, dois órfãos com versões diferentes da mesma cena sem pagar a cena de novo, cena paga que só existe no destino adotada junto com o órfão, queda na instalação do edge que não perde a fala paga, órfão de roteiro antigo sem perder a fala da cena que não mudou, tudo pronto sem chamada ao provedor e staging órfão adotado) + `tests/test_pauta_retomada.py` (troca de modo/referência na retomada, REVERIFICAR reprovado, staging esgotado/teto herdado e ordenação numérica de imagens) + `tests/test_modelado.py::test_retomada_modelado_usa_o_roteiro_salvo_quando_a_forma_muda` + `tests/formal/test_modelo_retomada.py` (`test_destino_com_checkpoint_adota_o_orfao_mais_avancado` e mutação R5) + `tests/formal/test_modelo_dinheiro.py` (BFS D1–D4: sidecar/adoção/invalidação de imagens, sem `roteiro_avulso`) na CI |
| Mídia paga sobrevive à queda sem `except`: imagem grava recibo e custo na hora; o TTS paga cena a cena e grava recibo de cada `fala-NN.wav` na hora, com o insumo (texto, voz, estilo, modelo, base normalizada do endpoint) e o sha256 do wav — queda entre a síntese e `marcar_ok('tts')` não repaga a cena; `marcar_ok('tts')` não deixa recibo de wav ausente no sidecar (roteiro encurtado) | `recuperacao.registrar_imagem`/`registrar_fala`/`fala_reaproveitavel`/`atualizar_insumos` (BFS D1–D4, sem `recuperacao.executar` nem janela entre `gerar_imagem` e `registrar_imagem`) e `recuperacao.executar` (no contraexemplo `test_queda_antes_do_marcar_ok_nao_repaga_o_tts`, sem xfail) em `tests/formal/test_modelo_dinheiro.py` na CI |
| Fallback edge preserva as falas pagas do Gemini até o checkpoint do edge: o edge sintetiza numa pasta temporária; na instalação, cada wav pago do Gemini vira candidata por insumo com cópia atômica e índice gravado fala a fala antes de apagar os wav, depois os mp3 do edge entram e só então os recibos antigos são esquecidos (`esquecer_falas`); uma instalação interrompida deixa o wav com recibo ou a fala recuperável por `fala_reaproveitavel` (candidata por insumo) em vez de repagar o Gemini | `tts._sintetizar_edge`/`_instalar_edge` + `recuperacao.guardar_candidatas`/`esquecer_falas`/`fala_reaproveitavel` + `tests/test_recuperacao.py::test_edge_que_falha_preserva_o_wav_pago_do_gemini`/`test_instalar_edge_que_falha_no_meio_nao_perde_o_wav_pago` na CI |
| Falha antes das etapas pagas (roteiro/Jev) não deixa `recuperacao.json`: a próxima rodada pede roteiro novo em vez de travar no reprovado | `pipeline.rodar_tema` só grava o sidecar no `except` se ele já existe ou houve custo + `tests/test_recuperacao.py::test_jev_reprovado_nao_trava_a_proxima_tentativa` + `tests/formal/test_modelo_retomada.py` |
| Roteirista padrão Hydrogen medium com GEMINI_API_KEY; fallback GPT-6.2-Sol medium pelo login do Codex CLI (~/.codex/auth.json), só leitura; preservar contexto de correção | `llm.CADEIA_ASSINATURAS` + transporte nativo/SSE; `tests/test_hydrogen_primary.py` e `tests/test_codex_fallback.py` testam prioridade, preflight, JSON, contexto, quota, token expirado e 401 sem rede |
| História EN é avaliada por qualidade; palavras e duração são informativas (13) | `contrato`, `temas.julgar_roteiro` e `tests/test_qualidade_brief9.py` |
| Roteiro modelado (modo=modelado): N imagens por cena, tomadas seguem as âncoras (1–6 s), crianças permitidas; o Jev trava no corte 8.0 como no avulso | `contrato.EN_MODELADO`/`contrato.para_roteiro`, `pipeline._validar_modelado`, `render._partes_modelado`, `abertura`, `temas.recibo_jev_valido` + `tests/test_modelado_estrutura.py` na CI |
| Referência modelada com nota abaixo de 8.0 é recusada antes de TTS/imagem (sem correção de LLM), `recusa.json` fica na pasta dela (exceto em `--dry-run`, que avisa e pula só na memória) e o turno tenta a próxima, até 3; recusa persistente nunca volta a ser escolhida | `pipeline.ReferenciaRecusada` em `_julgar_script`/`_exigir_jev_para_reaproveitar`; `modelado.recusar_referencia`/`recusa_salva`/`escolher_referencia`; `cli._modelar`/`_limpar_recusada`; `verificar._checar_recibo_jev` + `tests/test_modelado.py::test_cli_modelar_recusa_referencia_abaixo_do_corte_e_tenta_a_proxima`/`test_cli_modelar_tres_recusas_caem_no_avulso_inventado`/`test_cli_modelar_dry_run_nao_grava_recusa_persistente`/`test_escolher_referencia_pula_recusa_persistente` e `tests/test_modelado_estrutura.py::test_verificar_recusa_recibo_modelado_abaixo_do_corte`/`test_exigir_jev_para_reaproveitar_recusa_modelado_abaixo_do_corte`/`test_exigir_jev_para_reaproveitar_sem_cache_recusa_modelado_antes_da_midia` na CI |
| Roteiro modelado: fala = história da transcrição do viral, só nomes curtos plausíveis/grafias trocados (`conferir_literal` recusa reescrita arbitrária e alinha aplicação com `montar_roteiro` mesmo com nome partido entre cues/cenas com prefixo ou sufixo colado; `fim_s` usa o maior do grupo), referência nunca reusada (inclusive em staging órfão ou vivo travado de outros episódios, com `slugify(tema)` e critério do pipeline para retomada; `--dry-run` não consome referência; `--referencia` explícita indisponível sai com erro sem fallback; `DURACAO_MAX_S` usa duração efetiva) | `modelado.escolher_referencia`/`_ids_usados_de_outros`/`_escolher_entrada_do_episodio`/`_roteiros_por_episodio`/`_slug_tema`/`_duracao_efetiva`/`trocas_de_nome`/`_aplicar_trocas_grupos`/`_troca_plausivel`/`conferir_literal`/`montar_roteiro`, `cli._modelar`, `pipeline.ler_avulso` + `tests/test_modelado.py::test_escolher_referencia_considera_staging_orfao_como_usado_e_retoma_dono`/`test_escolher_referencia_alinha_retomada_com_pipeline_e_nao_colapsa_usados`/`test_escolher_referencia_conta_staging_vivo_travado_como_usado`/`test_escolher_referencia_e_entidades_recentes_usam_slug_do_tema`/`test_episodio_dry_run_nao_consome_referencia`/`test_escolher_referencia_filtra_duracao_efetiva_string_e_none`/`test_cli_modelar_recusa_referencia_ja_usada`/`test_cli_modelar_referencia_explicita_inexistente_ou_recusada_sai_com_erro`, `tests/test_modelado_nomes.py` e `tests/test_cli_entradas.py` na CI |
| O turno não repete a lenda dos 6 episódios mais recentes (olhando título, falas, descrição da referência e hashtags gravadas, com `slugify(tema)` no `exceto`); se todas as referências repetem, escolhe a melhor e avisa; retomada mantém a referência gravada | `modelado.entidades_recentes`/`_entidade_do_roteiro`/`escolher_referencia` + `tests/test_modelado.py::test_entidades_recentes_inclui_descricao_da_referencia_e_hashtags`/`test_escolher_referencia_e_entidades_recentes_usam_slug_do_tema` (El Silbón recente, La Llorona, janela de 6 e retomada) na CI |
| Fala do episódio não mantém a chamada do criador (comment, follow, part 2, link in bio): a sentença da CTA sai inteira da transcrição, viral só com CTA não entra na pauta e o verificar reprova CTA em episódio EN | `modelado.CHAMADA_DO_CRIADOR`/`frases_da_historia` usados por `escolher_referencia`/`montar_roteiro`/`texto_da_referencia`/`conferir_literal` + `verificar._checar_fala_sem_chamada` + `tests/test_modelado.py::test_escolher_referencia_pula_viral_so_com_chamada_do_criador`/`tests/test_verificar.py`/`tests/propriedades/test_modelado_fala.py` na CI |
| Modelado: a pessoa/criatura tem um nome só na fala com normalização única sem acento/caixa (`_tokens_nome`/`_chave_de_nome`/`_nome_no_texto`); possessivo `'s` não vira variante; mesma grafia normalizada (ex.: `MARIA`/`María`, `WILL`/`Will`) sempre troca; nomes próprios capitalizados aceitos por `_pessoa_plausivel` (inclusive `Will`/`May` em `PALAVRAS_DE_PODA`) são trocáveis sem atingir ocorrências minúsculas; grafias respaldadas por evidência aceitam palavras comuns em `de` e tratamento composto em `para` (`as one->Aswang`, `la your->La Llorona`, `pack boody->Pak Budi`); variante de uma palavra exige ≥ 0,85 com `de` e fora de `base_de_nomes()`/`TRATAMENTOS`/palavras comuns, e multipalavra só compara com `para` em correção de grafia sem palavras comuns nem nomes protegidos; `_pessoa_plausivel` recusa entidades (acentuadas, compostas, hífen) e tratamentos com ponto; `_genero_do_nome` usa primeiro nome sem acento; `cultura_e_trocas` unifica grafias + `nomes_inventados` sem caixa; `trocas_salvas` não grava cache inválido e usa `artifacts.atomic_json`; `para` todo em maiúsculas vira Title Case, inclusive na retomada com `trocas.json` gravado | `modelado.trocas_efetivas`/`_forma_termo_troca`/`_troca_plausivel_direta`/`_troca_plausivel`/`_pessoa_plausivel`/`_genero_do_nome`/`_escolher_substituto`/`cultura_e_trocas`/`trocas_salvas` + `tests/test_modelado.py`/`tests/test_modelado_nomes.py`/`tests/propriedades/test_modelado_nomes.py` na CI |
| Modelado: imagens não-cartela reescritas pela fala numa chamada LLM com cache em `imagens.json` (filho direto de `referencias.pasta_referencias()`, desligado por padrão em `scripts/reescrever_imagens.py`, sem mutar entrada nem quebrar `conferir_literal`); retomada com roteiro salvo no destino ou staging órfão pula a reescrita sem chamar LLM; resposta inválida ou sem descrição aproveitada avisa, aplica fallback seguro só nas que violam travas e não grava cache; travas `problemas_da_descricao` (sem assunto, documentário/fundo vazio, celular/tela, escrita e repetida consecutiva) e checagem `descricoes_de_imagem` no `--verificar` só obrigatória com `politica_imagens` (gravado por `reescrever_imagens` antes do Jev; roteiro anterior vira aviso `NOT_MEASURED` na retomada e no `PREPARADO`) | `modelado.POLITICA_IMAGENS`/`reescrever_imagens`/`problemas_da_descricao`/`_pasta_referencia_do_roteiro`, `pipeline.roteiro_salvo_na_retomada`, `recuperacao.pasta_retomada`, `cli._modelar`, `verificar._checar_descricoes_de_imagem` (`_politica_imagens_ativa`) + `tests/test_modelado_imagens.py` na CI |
| Chaves nunca no git nem na conversa | `tests/test_redacao_segredos.py` na CI + revisão; não há scanner de segredo na CI |
| Estado do projeto não se duplica no repo | `docs/HANDOFF.md` aponta a fonte única; sem estado volátil versionado |
| Crédito de toda trilha em `musica/` no formato validado (CC-BY completo) | `tests/test_regras_repo.py::test_credito_da_biblioteca_no_formato_validado` na CI (erro aponta `musica.CRED_PADRAO`) |
| Nome do canal só via `capa.SERIE_PADRAO` ("Legends in Ink") | `tests/test_regras_repo.py::test_codigo_nao_usa_nome_antigo_do_canal` na CI |
| Nenhuma mutação remota (`createPost`/`editPost`) sem `verificacao.json` aprovado vigente, com o inventário e o sha256 do `short.mp4` que o recibo descreve | `publicar.publicar_episodio`/`_agendar_rascunho_locked` via `artifacts.verified` + `tests/formal/test_modelo_publicacao_recibo.py` (V1) + `tests/test_publicar.py::test_publicar_recusa_video_alterado_depois` na CI |
| Post nunca sem horário explícito (nada cai na fila do Buffer) | `publicar.montar_input` levanta em `addToQueue` fora de rascunho + `tests/test_publicar.py` (c8b9f1f, #81) + `tests/formal/test_modelo_publicacao_recibo.py` (V4: `createPost`/`editPost` sem `dueAt` XOR `saveToDraft`) na CI |
| Duração diária é meta orientativa; história coerente e aprovada não reprova só por tempo | `Contrato.checar_duracao` usado no pipeline e no verificador; `tests/test_contrato.py` e `tests/test_fluxo_editorial.py` cobrem 55–130 s sem bloqueio temporal; `tests/propriedades/test_contrato_duracao.py` prova a meta flexível e o teto de 179 s do modelado |
| OCR removido por decisão explícita do Marcos; texto e legibilidade nos pixels não são medidos | `audiovisual` registra `NOT_MEASURED`, sem exigir OCR; `verificar` confere arquivos de legenda e agenda do título no ASS; regressões de execução sem Tesseract na CI |
| NOT_MEASURED é aviso registrado (`obrigatoria=false`), nunca PASS silencioso | `verificar.py` grava o estado por checagem em `verificacao.json` |
| Wrapper vivo nunca fica atrás da release: `/root/hermes-work/dramamuse-job-en.sh`, `dramamuse-job-2030-en.sh` e `dramamuse-coleta.sh` são links para `/projetos/dramaMuse-prod/scripts/`; cópia ou link para outro alvo faz o deploy recusar antes de clonar | `scripts/deploy.sh` (`DRAMAMUSE_WRAPPERS`, separador `:`) + `tests/test_deploy.py` na CI |
| Prod = commit da main (release nova, sem cópia por cima de HEAD velho) | `scripts/deploy.sh` (clone limpo da main, symlink de release, recusa checkout sujo) + `tests/test_deploy.py` na CI |
| Suíte do deploy roda fora dos caminhos protegidos, sem relaxar o harness | `scripts/deploy.sh` clona o mesmo HEAD em `/tmp`, instala venv isolada, testa sem rede e limpa em falha; `test_healthcheck_valida_clone_temporario_sem_relaxar_guarda` |
| Tarefa interrompida: antes de continuar, confira branch, PR, prod e saídas | revisão (sem automação); `recuperacao.json` por etapa no pipeline |
| Falha passageira de etapa retenta no mesmo job até o teto (`recuperacao.TETO`); etapa esgotada para e diz como destravar, sem repetir gasto | `recuperacao.executar` + `tests/test_recuperacao.py` + `tests/formal/test_modelo_retomada.py` na CI |
| Deploy acha o `uv` sozinho (PATH do cron não tem `~/.local/bin`) | `scripts/deploy.sh` resolve `DRAMAMUSE_UV` → PATH → `~/.local/bin/uv` + `tests/test_deploy.py::test_sem_uv_no_path_usa_o_de_home_local_bin` |
| Coleta de referências virais pelo treg + storyboard Gemini é idempotente, sem publicar e com teto de custo (`custo >= teto`, inclusive após `OSError` pós-captions); cada `aweme_id` é avaliado uma vez por execução, duração real é conferida em `DURACAO_MIN_S..DURACAO_MAX_S` antes do Gemini, idioma usa `output.data.language` (quando presente, decide mantendo razão ASCII no texto limpo; heurística de palavras só roda sem `language` e ignora artigos/partículas de nomes próprios) e texto limpo do VTT (tags antes do unescape), storyboard ignora `thought: true` e aceita booleano `1`, e só pasta com os 4 JSON/VTT legíveis conta como completa em `pasta_completa` e `listar`, que ignora pastas iniciadas por `.` (staging) | `referencias.coletar`/`_processar_candidato`/`_teto_atingido`/`parse_idioma_transcricao`/`_letras_ascii_suficientes`/`texto_em_ingles`/`_texto_limpo`/`_storyboard_da_resposta`/`_booleano`/`_ler_meta_se_completa`/`pasta_completa`/`listar` + `dramamuse --coletar-virais` + `tests/test_referencias.py::test_listar_ignora_staging_com_ponto_e_evita_duplicata`/`tests/propriedades/test_referencias.py` na CI |
| Merge em `staging`, promoção `staging` → `main` e deploy (`scripts/deploy.sh`, fora de 17h50–18h40 BRT) só com Neon `veredito=ok` no head, nenhum achado aberto e CI verde; cron, troca do link do wrapper vivo e rollback com ok explícito | revisão do PR; `scripts/deploy.sh` recusa checkout sujo |
| O turno diário decide em Python, nunca no shell: cada `Resumo` do journal tem um ramo; publicação conhecida não vira falha, `preparado` agenda, `short.mp4` sem recibo é reverificado (não regerado) e `DRAMAMUSE_EN_DRY=1` não agenda em nenhum ramo | `turno.por_resumo` (`assert_never`, mypy do `check_static.sh`), `scripts/dramamuse-job-en.sh` (`se_dry` em `AGENDAR`/`REVERIFICAR`/`GERAR`) + `tests/test_regras_repo.py::test_case_do_turno_cobre_exatamente_turno_acao`/`test_job_nao_decide_resumo_no_shell` + `tests/test_wrapper_2030.py::test_dry_run_nao_agenda_no_ramo_agendar`/`test_dry_run_nao_verifica_nem_agenda_no_ramo_reverificar` + `tests/formal/test_modelo_turno.py` (pega `85685c4^`, `4c897b1^`, `8e51c3a^`, `eab4f72^`) na CI; skill `verificar-turno` |
| Agenda automática só com `DRAMAMUSE_AUTO_AGENDAR=1` explícito; ausente ou outro valor não agenda | `auto_agendar.ligado` + `tests/test_auto_agendar.py`/`tests/propriedades/test_auto_agendar.py` na CI |
| Agenda no próximo horário livre da lista `DRAMAMUSE_AUTO_AGENDAR_SLOTS` (padrão `08:30,21:00`), nunca dois no mesmo horário; valor inválido recusa | `auto_agendar.slots`/`proximo_slot_livre`/`horarios_ocupados` + `tests/test_auto_agendar.py`/`tests/propriedades/test_auto_agendar.py` na CI |
| Journal preparado sem envio retoma (horário congelado se ainda válido, senão próximo slot livre) e re-vincula ao recibo aprovado novo (re-verificação ou deploy com `verifier_policy` nova) quando **nenhum destino saiu** e o `short.mp4` e o inventário são os mesmos da intenção congelada (intenção anterior preservada em `intencoes_anteriores`); recibo reprovado/não vigente, vídeo ou inventário diferente e qualquer destino já enviado — inclusive journal misto — continuam recusando; recusa explícita do Buffer volta o destino a preparado; criação só confirma com status e horário iguais; `incerto` de `edit` da mesma intenção consulta o post (`scheduled` confirma sem reeditar; `draft` repete o `edit` pelo mesmo `post_id` via `('incerto', 'edit') -> 'tentando'`); demais `incerto` exigem reconciliação; transições seguem tabela única; escolha do horário e publicação ficam sob `<out>/.agenda.lock` | `journal_publicacao.TRANSICOES`/`Journal._transitar`/`Journal.rebind`/`edit_tem_origem_confirmada`, `scripts/dramamuse-job-en.sh` (`PUBLICACAO_PREPARADO` chama `agendar`), `auto_agendar._quando_agendar`/`_trava_agenda`/`horarios_ocupados(ignorar=)`, `journal_publicacao.Journal.refused`, `publicar._montar_intencao` (`inventory_sha256`)/`_nada_enviado`/`_recibo_renovavel`/`_validate_active_binding`/`_observed_intention`/`BufferRecusou`/`_agendar_rascunho_locked`/`_incerto_de_edicao_agendamento` + `tests/formal` (BFS limitada + sonda `Journal.rebind` + mutações) + `tests/test_auto_agendar.py::test_journal_preparado_sem_envio_retoma_no_horario_congelado`/`test_journal_preparado_com_horario_passado_vai_para_o_proximo_slot`/`test_cli_nao_imprime_agendado_sem_observacao_conclusiva`/`test_dois_agendadores_nao_escolhem_o_mesmo_horario`, `tests/test_wrapper_2030.py::test_job_retoma_quando_o_host_falhou_depois_do_prepare`/`test_job_retoma_recusa_explicita_do_buffer_e_cria_uma_vez_por_canal`, `tests/test_publicar.py::test_recusa_explicita_do_buffer_volta_a_preparado_e_retoma`/`test_preparado_retoma_recibo_novo_no_horario_congelado`/`test_preparado_recusa_recibo_novo_com_outro_short_mp4`/`test_preparado_recusa_recibo_novo_quando_roteiro_muda`/`test_preparado_sem_inventory_sha256_usa_fallback_bundle_id`/`test_preparado_recusa_recibo_novo_reprovado`/`test_preparado_nao_revincula_destino_ja_enviado`/`test_turno_preparado_agenda_depois_de_deploy_com_politica_nova`/`test_queda_entre_attempting_edit_e_edit_post_retoma_draft_com_um_unico_post`/`test_queda_apos_edit_remoto_antes_de_confirmar_retoma_scheduled_sem_reeditar`/`test_incerto_de_edit_com_outro_horario_ou_falha_remota_continua_recusado`/`test_incerto_de_create_ou_delete_continua_recusado_em_agendar_rascunho`, `tests/test_journal_r4.py::test_journal_rebind_exige_mesmo_perfil_e_organizacao`/`test_journal_rebind_recusa_legado_e_migrado`, `tests/test_publication_expectations.py::test_create_without_conclusive_observation_is_uncertain`/`test_prepared_journal_replaces_intention_keeping_hosted_media`; `tests/formal/test_modelo_publicacao_recibo.py::test_preparado_retoma_depois_de_reverificacao_sem_mudar_o_video` (era xfail strict; agora passa com o re-vínculo) na CI |
| Episódio agendado sai do Buffer só por `dramamuse --retirar` (journal `retirado`, horário liberado, nunca depois de ir ao ar nem republicável) | `journal_publicacao.TRANSICOES`/`Journal.retired`/`delete_refused`/`_summary`/`pending` (mistura terminal pendente; só `preparado` se todos forem `preparado`) + `publicar.publicar_episodio`/`_agendar_rascunho_locked` (recusa `retirado`) + `publicar.retirar_publicacao` (`auto_agendar._trava_agenda` por fora de `artifacts.slot`, `_destination_binding` sem `verificacao.json` conferindo perfil/legacy/`post.canal`, valida org/canais por `_canais_da_conta(exigir_conectado=False)`, `consultar_post` pré-delete recusa `sent`/canal divergente e reconcilia ausência ou `incerto` da retirada, grava `tentando` antes do `deletePost`, `_recusar_retirada_depois_do_horario` bloqueia `no_ar`/sem horário/passado e falha fechado) + `auto_agendar.horarios_ocupados` + `scripts/dramamuse-job-en.sh` (`PUBLICACAO_RETIRADO`) + `tests/formal` + `tests/test_retirar.py` + `tests/formal/test_modelo_publicacao_recibo.py` (V2/V3: nada apaga `sent`/`sending`, `no_ar`, horário passado ou sem horário; `deletePost` que apagou exige journal `retirado`, e `retirado` é terminal para `publicar_episodio`, `agendar_rascunho` e `retirar_publicacao`) na CI |
| Dois turnos por dia: `dramamuse-job-en.sh` recebe `manha` ou `noite` e fixa `avulso-AAAA-MM-DD-<turno>`; turno fora da lista sai 1; `dramamuse-job-2030-en.sh` é o alias do turno `noite` | `scripts/dramamuse-job-en.sh` + `tests/test_wrapper_2030.py` na CI |
| Coleta diária dos virais com lock próprio; coleta já em andamento sai 0 com aviso | `scripts/dramamuse-coleta.sh` (flock `-n`) + `tests/test_wrapper_2030.py` na CI |
| Gates do roteiro não exigem o Marcos; fora o avulso do dia que o job gerou e verificou, publicar é manual; E11–E16 e E20 não se agenda de novo; capa com título nos primeiros 0,5 s (`capa.CAPA_INICIO_S`); a legenda/ASS não emite título | `congelados.eh_congelado` (E11–E16) + `auto_agendar._conferir_congelado` + `pipeline._queimar_capa_no_frame0` chama `capa.queimar_no_frame0` no render final e `subs.escrever_ass` não emite `Gancho` + `tests/test_congelados.py`/`tests/test_gancho_tela.py`/`tests/test_canal_en.py`/`tests/test_capa.py::test_queimar_no_frame0_cobre_os_primeiros_meio_segundo` na CI |
| Frame 0 mostra o episódio: a capa queimada usa `imagem-01.png` de fundo e o selo cabe na faixa | `pipeline._capa_do_frame0` passa `imagem` a `capa.capa_do_gancho` + `tests/test_avulso_pipeline.py::test_capa_avulsa_usa_a_imagem_do_episodio_no_fundo` e `tests/test_capa.py::test_selo_de_cultura_cabe_na_faixa` |
| Capa do post = frame 0 com título (thumbnailOffset 0 no Instagram/TikTok); selo nunca mostra id interno | `pipeline._queimar_capa_no_frame0` grava `capa.json` offset 0 + `capa.texto_do_selo` sem id avulso + `verificar._checar_capa_no_post` + `tests/test_capa.py`/`tests/test_publicar.py`/`tests/test_verificar.py` na CI |
| Post do modelado é próprio do canal: título da chamada LLM (ou 1ª frase da cena 1), descrição da fala e hashtags do canal/entidade; descrição, hashtags, `@handle`, emoji e nome inventado do criador nunca vão ao post nem à capa | `modelado.cultura_e_trocas`/`_titulo_valido`/`_titulo_para_capa`/`_capa_valida`/`texto_da_capa`/`_hashtags`/`entidade` + `verificar._checar_post_proprio` + `tests/test_modelado_post.py`/`tests/test_modelado_nomes.py`/`tests/test_verificar.py` na CI |
| Capa e título reserva sempre em frase inteira e dentro da largura da capa (nunca corta em palavra funcional do gate nem quebra abreviações/aspas/pares coordenados); avulso inventado valida `gancho_tela` antes de Jev/TTS; `capa_frase_inteira` só é obrigatória com `gancho_tela.politica_capa` (gravado antes do Jev), e roteiro anterior à política vira aviso na retomada e no `PREPARADO` | `modelado.POLITICA_CAPA`/`PALAVRAS_QUE_NAO_FECHAM`/`PALAVRAS_DE_PODA`/`problema_capa_frase_inteira`/`_capa_valida`/`_cabe_na_capa`/`texto_da_capa`/`_titulo_da_fala` + `llm_prompt._prompt_avulso` + `pipeline._gerar_episodio` (`_problemas_locais` pré-Jev/TTS, `_julgar_script` grava `politica_capa` e retomada preserva o salvo) + `verificar._checar_capa_frase_inteira` (`_politica_capa_ativa`) + `artifacts.verifier_policy` (`modelado.py`) + `tests/test_modelado.py`/`tests/test_verificar_estados.py`/`tests/test_canal_en.py`/`tests/propriedades/test_modelado_capa.py` na CI |
| Recibo Jev vigente e aprovado no corte no episódio EN, inclusive modelado (7.2 reprova); capa com título nos primeiros 0,5 s (`capa.CAPA_INICIO_S`) e a legenda/ASS não emite título; molde com transcrição | `verificar.py` (`recibo_jev`, `modo_episodio`, `titulo_fora_do_frame0`) + `temas.recibo_jev_valido` + `molde.conferir` + `tests/test_fluxo_editorial.py`/`tests/test_jev_roteiro.py`/`tests/test_molde.py`/`tests/test_modelado_estrutura.py::test_verificar_recusa_recibo_modelado_abaixo_do_corte`/`tests/test_capa.py::test_queimar_no_frame0_cobre_os_primeiros_meio_segundo` na CI |
| Uma coisa por PR; commit pt-BR imperativo; sem force-push/rebase | revisão do PR (sem automação) |
| Remotes permanentes só `main` e `staging`; pin da lane em tag | `tests/test_regras_repo.py::test_agentes_documentam_staging_e_main` na CI |
| Karaokê: pausa vira sílaba `\\kf` sem letra; fala não alonga no silêncio | `subs._grade_karaoke` + `tests/test_subs.py::test_karaoke_comeca_no_centesimo_da_palavra_e_nao_na_soma_da_fala`/`tests/propriedades/test_subs_karaoke.py` |
| Palavra maior que `subs.LARGURA_TEXTO` é quebrada (primeiro nos hífens, mantendo o hífen no fim; depois por caracteres) com tempo proporcional ao comprimento, sem derrubar a etapa `legendas` | `subs._quebrar_palavra`/`_expandir_palavras_longas` + `tests/test_subs_layout.py::test_palavra_hifenizada_maior_que_a_largura_quebra_nos_hifens_com_tempo_proporcional`/`test_palavra_sem_hifen_maior_que_a_largura_quebra_por_caracteres` na CI |
| Âncora longa vira tomadas da mesma imagem (1,8–6 s), sem trocar no meio da fala | `render` (faixa de âncora) + `tests/test_render.py` (E21)/`tests/propriedades/test_render_tomadas.py` |
| Corte na mesma imagem é punch-in (zoom ≥ 15% mais fechado), nunca vai-e-volta | `render.MOVIMENTOS_CONTINUACAO` + `tests/test_corte_mesma_imagem.py` (ffmpeg real) na CI |
| Cartela é estática, em área segura acima da legenda, curta e sem marca do viral; prompts sem celular/tela; celular/tela vão no `negativePrompt` do Runware (`modelado.NEGATIVO_IMAGEM`); a marca `estatico` não isenta os pixels (zoom/pan na cartela reprova) | `render.MOVIMENTO_ESTATICO`/`planejar_tomadas`, `capa.desenhar_cartela`, `modelado._texto_de_cartela`/`_descricao_da_tomada`/`NEGATIVO_IMAGEM`, `minimax._gerar_runware`, `verificar._checar_tomadas`, `audiovisual.medir` (`cartela_parada_no_mp4` com `PoliticaAV.mudanca_pixel_estatico_max`; amostras de cada tomada só depois de `capa.CAPA_INICIO_S` + 1 quadro, tomada sem trecho visível fica NOT_MEASURED) + `tests/test_cartela_estatica.py` (`test_cartela_renderizada_fica_parada_no_mp4`/`test_cartela_com_movimento_forcado_reprova_no_mp4`/`test_cartela_inicial_depois_da_capa_fica_parada_no_mp4`/`test_cartela_inicial_com_zoom_depois_da_capa_reprova_no_mp4`, `-m slow`)/`tests/test_capa.py`/`tests/test_modelado.py`/`tests/test_audiovisual.py`/`tests/test_runware_imagem.py` na CI |
| Câmera não treme: tranco ≤ 3 px por quadro em toda câmera × movimento, medido no vídeo renderizado (não no texto do filtro) | `tests/test_tremor_camera.py` na CI (aponta `render._filtro_tomada`) |
| Legenda legível em fundo claro e escuro: contorno preto opaco, medido com libass num quadro creme e num escuro | `tests/test_legenda_contraste.py` na CI (aponta `subs.escrever_ass`) |
| Virada vem do roteiro (`cena_virada`): fade, boom e drop da trilha caem nela; SFX ligados por padrao no en_folclore, whoosh so em troca de imagem | `render.calcular_eventos_sfx`/`filtro_audio` + testes de render na CI |
| Pausa interna da fala > 0,25 s vira 0,25 s antes das marcas; trilha, SFX e tomadas seguem a linha do tempo nova | `tts.comprimir_pausas` + testes de TTS/render/`tests/propriedades/test_tts_pausas.py` na CI |
| Hook forte no texto e na imagem: 1a frase com a coisa errada (sem aviso generico), frame 0 e 1a imagem com a ameaca; Jev julga as quatro pecas juntas | `abertura` (regra local) + pergunta `gancho` do Jev em `temas` + testes na CI |
| Legenda do caminho Gemini usa tempos medidos pelo Whisper em lote único após os cortes finais de todas as cenas (incluindo `cortar_silencio_inicial` da cena 1), com duração mínima de 40 ms por palavra, validação ASS e cache em `$XDG_CACHE_HOME/whisper`/`~/.cache/whisper` (`--model_dir`, sem rede; `_binario_whisper` resolve `DRAMAMUSE_WHISPER` → PATH → `/usr/local/bin/whisper` → `~/.local/bin/whisper`); sem binário/modelo, com falha ou casamento < 60% cai no estimado acústico sem crash (`DRAMAMUSE_ALINHAR_WHISPER=0` desliga); `pipeline` e `relegendar.py` gravam `alinhamento.json` com origem/fração por cena e SHA-256 dos `fala-NN.wav` e legendas, `audiovisual.medir` só marca `PASS` em `alinhamento_audio_legenda` quando o recibo confere, e `fim_legenda` é assimétrica: com `alinhamento.json` íntegro e última cena alinhada pelo Whisper (fração ≥ 60%, não nula) aceita cauda antes do fim do vídeo até `contrato.folga_fim_legenda_whisper_s` (1,0 s); exceder o vídeo ou operar sem última cena Whisper válida mantém `contrato.folga_fim_legenda_s` (0,5 s) | `alinhamento.alinhar_varias`/`alinhar_palavras`/`gravar_alinhamento`, `tts._sintetizar_gemini`/`_marcas_cena_gemini`, `subs.validar_sentencas`, `pipeline`, `audiovisual.medir`/`ultima_cena_alinhada_whisper`, `contrato.folga_fim_legenda_whisper_s`, `verificar._checar_fim_legenda`, `scripts/relegendar.py` + `tests/test_alinhamento.py`/`tests/test_verificar_estados.py`/`tests/propriedades/test_alinhamento.py` na CI |

## Proibido sem ok explícito do Marcos

- merge de PR sem revisão do Neon `veredito=ok` no head, nenhum achado aberto e CI verde (com isso, `staging` e a promoção para `main` dispensam ok);
- deploy (`scripts/deploy.sh`) fora do caminho acima ou na janela 17h50–18h40 BRT, rollback, troca do link do wrapper vivo, migração para `/projetos/dramaMuse-prod` e qualquer outra mudança na VPS de produção;
- mudança de cron (`crontab`), ligar/desligar serviços (shortsflow incluído);
- publicação (Buffer, `--publicar`, rascunho incluso) e upload ao Cloudinary;
- chamadas pagas: MiniMax, Gemini, Muse Spark em lote, GPT-6.2-Sol do roteiro (backend Codex do ChatGPT), Jev além do teste;
- mensagem externa (e-mail, Telegram para terceiros, post, comentário em rede social);
- mexer no Hermes do PC do Marcos.

Janela proibida para qualquer coisa na VPS de produção: **17h50–18h40 BRT** (job das 18h00; ele gera, verifica e agenda, e publicar um episódio novo exige o sim do Marcos).

## VPS (só leitura sem ok, exceto `scripts/deploy.sh` pelo caminho aprovado)

- Host `69.62.93.146` (root). Produção **hoje** (migração feita em 25/09/2026 ~21h30 BRT):
  código em `/projetos/dramaMuse-prod` (checkout de `origin/main`) + dados e fila em
  `/projetos/dramaMuse-dados`. Cron documentado em `scripts/cron-dramamuse.txt`: coleta
  `40 7 * * *` (04:40 BRT), turno `manha` `30 8 * * *` (05:30 BRT) e turno `noite`
  `0 21 * * *` UTC = 18:00 BRT em `/root/hermes-work/dramamuse-job-2030-en.sh`
  (alias de `dramamuse-job-en.sh noite`).
  Cada turno gera, verifica e agenda no próximo horário livre (08:30/21:00 BRT) via
  `dramamuse.auto_agendar`; o wrapper exporta `DRAMAMUSE_AUTO_AGENDAR=1` por padrão e
  `=0` no ambiente desliga. Fora o avulso do turno, publicar continua manual.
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
