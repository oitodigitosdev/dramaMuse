# Gastos por episódio (`dramamuse.gastos`)

Registro central, append-only, em `<pasta do episódio>/gastos.jsonl`. Uma
linha JSON por POST pago. A agregação deduplica pelo `id` (a última linha de
cada id vence) e a escrita não relê o arquivo a cada recibo: as impressões já
gravadas são carregadas uma única vez por contexto, então reprocessar a mesma
linha não cresce o JSONL nem custa leitura quadrática.

Cada POST M4 real recebe um `id` novo — inclusive em retomada e em nova
execução na mesma etapa — porque cada chamada é um gasto distinto. Quando o
parser atualiza o status de uma chamada, reaproveita o mesmo `id` daquela
chamada (`ultimo_id()`), e a agregação continua contando aquele POST uma vez
só. Truncamento do provedor (`finish_reason` de corte) prevalece no status
mesmo que o parser depois recuse a resposta.

## Interface para as etapas

```python
from dramamuse import gastos

with gastos.contexto(pasta, episodio="s01e05"):
    gastos.registrar(
        "imagens", "runware",
        duracao_s=12.3,
        unidades={"imagens": 1},
        custo_real_usd=0.031,
    )
    gastos.registrar_m4("geracao", uso)   # uso de _chamar_m4_api

totais = gastos.agregar(pasta)
```

- `contexto(pasta, episodio=None)`: abre o ledger do episódio. Sem `episodio`,
  usa o nome da pasta. Aninhar a mesma pasta reaproveita; outra pasta levanta
  `RuntimeError`. Sem contexto, `registrar*` é no-op.
- `registrar(...)`: recibo genérico. O `id` é determinístico
  (`id_estavel`) ou vem de `recibo_id`. Custos opcionais; sem nenhum, o recibo
  fica `custo_desconhecido=true`.
- `registrar_m4(etapa, uso, ...)`: traduz `model`, `elapsed_sec`,
  `prompt_tokens`, `completion_tokens`, `finish_reason` e
  `estimated_cost_usd`. Gera um `id` novo por POST; `recibo_id` explícito
  atualiza um POST já gravado. `finish_reason` de corte vira
  `status="truncado"`.
- `registrar_m4_falha(etapa, erro, ...)`: `status="falha"`, custo desconhecido
  e `motivo="erro_api"`. O texto da exceção não é gravado.
- `rotulo(etapa, tentativa, chave=None)`: marca a tentativa corrente para o
  registro automático dentro de `remotion_m4._chamar_m4_api` (antes do parser
  e do fallback).
- `ultimo_id()`: id do último recibo do contexto, usado pelo parser para
  atualizar a mesma chamada em vez de criar outro gasto.
- `novo_id()` / `id_estavel(...)`: id único por POST e id determinístico do
  registro genérico, respectivamente.
- `agregar(pasta)` / `totais(pasta)`: `tentativas`, `real_usd`,
  `estimado_usd`, `desconhecido`, `unidades`, `por_etapa` e `por_provedor`.
- `recibos(pasta)`: linhas válidas deduplicadas pelo `id`.

Usage ausente ou inválido é desconhecido (`custo_estimado_usd=None`,
`custo_desconhecido=true`), nunca zero. `choices` malformado não impede o
recibo: o retorno vira conteúdo vazio e o POST pago continua medido antes de o
parser rodar.

## Segurança e integração

O schema é fixo: não entram prompt, resposta, URL, chave, token, caminho nem
texto de erro/tsc. O `motivo` é uma categoria fechada (`MOTIVOS_VALIDOS`);
qualquer texto livre é descartado. Falha de escrita vira aviso no stderr e
nunca derruba a etapa; linha inválida no JSONL é ignorada na leitura.

O pipeline abre o contexto em `pipeline._gerar_episodio` com o nome da pasta do
episódio (sem `slugify(tema)`). O ledger sobrevive à retomada
(`recuperacao.retomar`) e à invalidação do render (`DIAGNOSTICO_RENDER`).
Depois do fallback, `pipeline._gravar_render` grava `manifesto["gastos"]` com
os totais deduplicados, preservando `m4_usage` e `custo_m4_usd`.
