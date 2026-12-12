# Relatório de custos (`scripts/relatorio_custos.py`)

CLI **offline e somente leitura** de um diretório `out`. Não chama API, não
renderiza, não executa `ffmpeg`/`ffprobe` e não altera nada dentro do `out`.
A única escrita opcional é o arquivo de `--saida`.

## Uso

```bash
.venv/bin/python scripts/relatorio_custos.py /projetos/dramaMuse-dados/out
.venv/bin/python scripts/relatorio_custos.py /projetos/dramaMuse-dados/out \
    --desde 2026-12-01 --ate 2026-12-11
.venv/bin/python scripts/relatorio_custos.py /projetos/dramaMuse-dados/out \
    --saida /tmp/custos.json
```

O JSON sai no `stdout` (indentação `--indent`, padrão 2). `--desde`/`--ate`
filtram pelo slug do avulso (`avulso-AAAA-MM-DD...`, inclusive tentativas
`.avulso-...staging-...` e sidecars `.custo-runware.json`). Slugs sem data
ficam fora quando o filtro é usado; a contagem aparece em
`filtro_datas.ignorados_fora_do_filtro`.

## Fontes lidas por episódio

| arquivo | uso |
|---|---|
| `gastos.jsonl` | recibos futuros; dedupe pelo `id`, a última linha de cada id vence |
| `manifesto.json` | `custo_runware.{real_usd,estimado_usd}`, `custo_m4_usd`, `m4_usage`, `render_duracao_s` |
| `recuperacao.json` | `custo_runware` de tentativa preservada sem manifesto |
| `<tentativa>.custo-runware.json` | sidecar legado do Runware (quando o diretório da tentativa não existe) |
| `verificacao.json` | aprovação local e métrica `ocupacao_palco` já medida |
| `prechecagem_visual.json` | `ocupacao_mediana` dos stills |

Tentativas com `gastos.jsonl` e sem `manifesto.json` entram no relatório e
aparecem em `resumo.tentativas_com_recibo_sem_manifesto`. Sidecars legados são
anexados só quando não há diretório com o mesmo nome, para não somar duas vezes.

## Regras de dinheiro

- **Recibos vencem o manifesto por provedor** quando trazem custo conhecido.
  Assim `gastos.jsonl` não é somado a `custo_runware`/`custo_m4_usd`.
- **Runware legado não se perde**: se não existe recibo de Runware com custo
  conhecido, o `custo_runware` do manifesto (ou da recuperação) é usado.
- Se um provedor só tem recibos com custo desconhecido, o manifesto daquele
  provedor ainda pode preencher o valor; nunca há soma das duas fontes.
- **Desconhecido não vira zero**: campo ausente, `null` ou inválido resulta em
  `null` e conta em `desconhecido`; o total de moeda soma só valores medidos.
  O relatório deixa explícito que valores desconhecidos não foram somados.
- `custo_por_aprovado` usa **todo** o custo identificado no numerador
  (inclusive episódios reprovados/falhos) e divide pelo número de episódios
  aprovados. `custo_por_aprovado_usd` repete o valor real para leitura rápida e
  `custo_dos_aprovados_usd` mostra o recorte só dos aprovados.

## Aprovação, M4 e pré-checagem

- `aprovacao.status`:
  - `aprovado`: `verificacao.json` com `state == "approved"`, `ok is True`,
    `schema == 2` (quando presente), `short_sha256` hexadecimal de 64 dígitos
    **igual** ao SHA-256 recalculado do `short.mp4`.
  - `reprovado`: `state == "rejected"`; `falhas` lista só os nomes das
    checagens reprovadas.
  - `verificacao_invalida`: recibo presente, mas sem vínculo válido com o short.
  - `sem_verificacao`: arquivo ausente.
- `m4`: com recibos `minimax`, usa chamadas/correções/truncamentos deles; sem
  recibos, usa `m4_usage` do manifesto. `taxa_correcao` é
  `etapas de correção / chamadas M4` (`correcao`, `plano_visual_correcao` etc.).
- `truncamentos`: `status == "truncado"` ou `finish_reason` em
  `length`/`max_tokens`/`truncated`/`incomplete`; no `m4_usage`, também conta
  `revisao_rejeitada == "finish_reason_length"`.
- `prechecagem`: compara `prechecagem_visual.json.ocupacao_mediana` com o valor
  da checagem `ocupacao_palco` do `verificacao.json` (limiar 0,30). Não remede
  o MP4; se a verificação não trouxer a métrica, o campo fica `null`.

## Tempos

`tempos.por_etapa` e `tempos.por_provedor` somam `duracao_s` dos recibos.
Sem recibo de M4, `m4_usage[].elapsed_sec` entra como provedor `minimax`.
`render_duracao_s` do manifesto entra como etapa `render` e provedor igual ao
`renderer`, desde que não exista recibo de etapa `render`.

## Segurança e erros

- Nada de prompt, resposta, URL, chave, token, caminho interno ou texto livre
  de erro é copiado para a saída. Só nomes de arquivo, campos e categorias.
- Linhas inválidas de `gastos.jsonl`, JSON inválido, tipos errados e campos
  numéricos inválidos aparecem em `erros`/`resumo.total_erros`; o restante do
  relatório continua sendo gerado.
- Os testes de regressão ficam em `tests/test_relatorio_custos.py`, com
  fixtures em `tests/fixtures/relatorio_custos/`, sem rede e sem render.
