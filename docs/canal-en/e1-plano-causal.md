# E1 · Plano causal antes da prosa

Vale só para **geração nova inventada EN** (`en_folclore`, todos os templates
compatíveis) na via real do pipeline. Não muda transcrição modelada, avulso
legado/retomada, PT, dry-run offline, recibos/cache antigos nem orçamento:
a mesma chamada de autoria devolve o plano e o mesmo limite de correções
(2) é reutilizado — nenhuma chamada paga extra, nenhum retry extra do Jev.

## Contrato (`plano_causal` no mesmo JSON da autoria)

Mini-esquema literal do prompt (nomes de campo exatos, inclusive os
aninhados):

```text
plano_causal={fato_central, ameaca, regra, virada, preco,
  ganchos:[{tipo, texto, prova_visivel,
            notas:{especificidade, prova_visivel, viabilidade, vinculo_fecho}} x3],
  escolha:{tipo, texto, justificativa},
  continuacao:{prova_frase, preco_frase},
  cenas:[{agente, objetivo, informacao_conhecida, informacao_oculta,
          acao, mudanca, consequencia, ancora_fala}],
  promessas:[{texto, ancora_fala, cena_pagamento, ancora_pagamento}]}
```

- 3 ganchos curtos (≤10 palavras) do mesmo fato central: `consequencia`,
  `contradicao`, `escolha_urgente`. `ganchos[].prova_visivel` é **texto**
  (a prova visível); `ganchos[].notas.prova_visivel` é a **nota** 1–5.
- `escolha` rastreável: `escolha.tipo` + `escolha.texto` exatos do candidato
  vencedor pela soma das notas (empate no topo aceito) + `justificativa`.
  `escolha.texto`, normalizado, é **igual** à 1ª frase falada inteira da
  cena 1 — parte do meio da frase não vale.
- Ritmo de abertura como **alvo editorial** (0–2 s acontecimento concreto,
  2–5 s prova, 5–10 s preço/escolha), nunca segundos medidos nem motivo
  para esticar fala: `continuacao.prova_frase`/`preco_frase` são frases
  literais de ≥3 palavras inteiras, nessa ordem, depois do gancho, sem
  sobreposição entre si nem embutidas no hook (na roleta, só após o giro,
  cena 2; repetição posterior do trecho vale como ocorrência).
- 1 registro por cena: `ancora_fala` é frase literal de ≥3 palavras
  inteiras da fala da cena. Mesma `acao` só com `mudanca` **e**
  `consequencia` novas; repetir par ação+mudança, o registro inteiro
  (adjacente ou posterior) ou a fala adjacente idêntica — mesmo com
  metadados diferentes — é estagnação.
- `promessas[]`: `promessas[].texto` nomeia a promessa; toda promessa
  aberta (a da cena 1 inclusive) tem `ancora_fala` (≥3 palavras),
  `cena_pagamento` posterior e `ancora_pagamento` literal (≥3 palavras)
  naquela cena.
- Fechos por formato: `fecho=pergunta` termina em `?`; `fecho=ordem` (R5/
  Atlas) declara a ordem em caixa alta na cena 1, repete na **penúltima**
  e deixa a consequência na última (sem exigir a ordem uma terceira vez);
  R2/R3 fecham em pergunta; R4 fecha sem pergunta, em frase curta de
  ameaça presente. Roleta: `escolha.texto` é a frase de perigo físico sem
  `?`, a pergunta curta vem em seguida na cena 1 (≤10 palavras antes do
  `?`) e prova/preço só na cena 2, após o giro.

## Validação local e Jev

`plano_causal.validar_plano_causal` roda no portão local do pipeline,
**antes** de Jev/TTS/imagem: retorno inválido volta como pedido de
reescrita pontual na mesma conversa e é revalidado a cada versão, dentro
do limite corrente de correções (o histórico de cópia é carregado uma vez
e reutilizado nas correções). Sem plano válido, não há gasto de
Jev/mídia. Chamadas genéricas de `llm` sem o pipeline não são cobradas.

O Jev continua sendo a mesma chamada já existente (sem retry extra), mas
só para roteiro novo com plano ele ganha a pergunta
`reconstrucao_causal`: reconstruir ameaça, regra, virada e preço **só
pelas falas**, com evidência por batida, penalizando lacunas/contradições
de causalidade, tempo, objetos, narrador e genericidade. O plano, a
justificativa do autor e as pistas de autor (`continuity`/`desfecho`,
`structure`, `creature`, título, contexto de continuidade) **nunca**
entram no estado enviado ao Jev para roteiro E1. O mesmo pacote, porém,
contém o `hook_pieces` **integral** (primeira frase falada, texto de tela
e as imagens de abertura — frame zero e primeira cena) para a pergunta
`gancho` avaliar a abertura nos primeiros dois segundos; a instrução de
`reconstrucao_causal` manda usar **apenas** `scenes[].speech` como
evidência e ignorar `hook_pieces` e todos os outros campos do estado.
O contrato efetivo (`ct` de `_pacote_jev`) é repassado a
`montar_estado_roteiro`, então um roteiro PT com plano inesperado não é
tratado como E1 — o estado legado fica intacto, como o de sempre.
Reconstrução baixa reprova com motivo específico (ameaça, regra,
virada e preço evidenciados por falas concretas) e o feedback de reescrita
nomeia essas quatro batidas, dentro do mesmo limite de correções.

O vínculo do recibo (`temas.vinculo_jev`) inclui as regras E1
(`dramamuse.plano_causal.v1` + pergunta de reconstrução) **só** para
roteiro com plano; o roteiro em si já entra no `roteiro_sha256`. Recibos
v1/v2, contratos, escala reais e o estado de roteiros sem plano ficam
intactos byte a byte para todo o resto.

## Cópia estrutural

`plano_causal.assinatura_estrutural` resume cada cena **sem nomes
próprios** (capitalizadas no meio da frase, no início da cena e após
pontuação). A comparação é like-with-like: **falas × falas sempre**
(inclusive irmão pré-E1 sem plano, com nomes trocados) e **plano × plano**
quando ambos têm plano. O pipeline compara com roteiros irmãos aprovados
dos últimos 14 dias em `out_dir`, excluindo o próprio episódio (pasta e
slug, staging incluso) e qualquer entrada por symlink (pasta ou
`roteiro.json`); JSON inválido é ignorado. Similaridade média por cena
≥ 0,6 com nº de cenas próximo é reprodução com nomes trocados: o
mecanismo precisa mudar, não os nomes (o limiar alto evita falso positivo
pelas frases obrigatórias do formato). Sem dependência de nomes de lendas.
