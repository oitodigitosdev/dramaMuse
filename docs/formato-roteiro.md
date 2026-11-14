# Formato editorial do roteiro

Referência aprovada pelo Jarvis em 14/11/2026: usar o tamanho da pesquisa mais
recente do nicho, de 10/11/2026. Esta página reúne a decisão editorial e os pontos
que o app ainda precisa implementar. A atualização documental não muda o pipeline.

## Tamanho e ritmo

- Duração desejada: **cerca de 60 segundos**, medida no vídeo final.
- Texto narrado: **270–290 palavras**, contando somente `cenas[].fala`.
- Referência de locução: **4,5–4,8 palavras por segundo**, com fala natural e
  variação de ritmo. Dividir palavras por essa taxa dá uma estimativa, não uma
  medição do áudio. Pausas e transições também entram no tempo final.
- Estrutura: 6–8 cenas, duas imagens por cena; a montagem acompanha a ação.

A pesquisa anterior de 31/10 usava 55–65 segundos e 220–270 palavras. Esses
valores ficam como histórico, sem substituir a referência mais recente.
A quantidade de palavras não garante duração: o piloto ep01 tem 253 palavras e
104,467 segundos. Não acelerar esse áudio automaticamente para forçar aprovação.
A faixa técnica de aceite e a voz precisam ser calibradas juntas antes de mudar
`contrato.py`. A meta editorial não é uma garantia de monetização nas plataformas.

## História e abertura

O hook é autossuficiente: uma regra impossível, um fato estranho ou perigo
concreto. O bloco inicial do template tem 13–20 palavras; isso não significa
uma única frase nem 13–20 palavras no cartaz. A primeira frase de cada uma das duas primeiras cenas continua limitada
a 10 palavras pelo gate atual. O cartaz `gancho_tela` usa até 6 palavras do
começo literal da fala, sem revelar a virada. A capa aparece só no frame 0.

O protagonista é nomeado cedo, age e enfrenta uma tentativa que falha. A criatura
aparece por ação ou sensação, sem definição enciclopédica. A virada chega perto
de 75–85% da história; o fecho traz ameaça nova ou ambiguidade, sem repetir
mecanicamente o gancho. Na série, a continuidade entra depois do hook. Um roteiro
avulso precisa funcionar sozinho. Regras do cânone continuam valendo para a série.

## Design

No modo avulso, a direção definida é xilogravura sombria, preto e off-white com
acento vermelho. Referências aprovadas de personagem acompanham os prompts de
imagem. A capa e a legenda têm funções diferentes: cartaz só no frame 0, karaokê
sobre a fala. O prompt textual não comprova a aparência da imagem gerada.

## O que o código faz e o que falta alinhar

`src/dramamuse/contrato.py` é a fonte dos limites executados. O perfil atual ainda
aceita **90–120 segundos**, com **230–260 palavras**; o modo avulso admite
**220–270 palavras**. Isso descreve a implementação anterior, não a meta editorial.
Não mudar um limite isoladamente para fazer um vídeo passar.

A migração precisa usar a mesma versão das regras no template, na rubrica, no
prompt da autora, no estado enviado ao Jev e no contrato. A locução precisa ser
medida antes de gerar imagens. Um roteiro ou áudio aprovado em outra versão não
vira aprovação automática no formato novo. Roteiros e pareceres antigos mantêm
seu conteúdo e sua versão histórica.

O Jev atual recebe um resumo estruturado do roteiro. Ele não recebe todos os
prompts de imagem, a referência visual nem o template inteiro; portanto, ainda
não atesta aderência completa ao formato ou ao design. O prompt genérico da série
também precisa de alinhamento; o avulso literal usa o roteiro fornecido.

## Verificação e revisão

O fluxo vigente conserva os três juízes e os gates do app. A proposta discutida
para simplificar a rotina é autora → regras locais → Jev → mídia → verificação,
com uma LLM forte nas exceções e painel de três na calibração. Essa substituição
**não foi implementada nem aprovada como nova regra operacional**.

O OCR confere texto presente em amostras do MP4; o ASS sozinho não prova que a
legenda foi queimada. OCR não confirma áudio sincronizado nem coerência da imagem
com a fala. A auditoria recomenda primeiro eliminar verificações completas
repetidas e chamadas dispensáveis. Reduzir a amostragem ou excluir OCR exige
validar a cobertura contra falhas reais, sem converter ausência de medição em PASS.
A publicação de episódio novo continua dependendo do primeiro sim do Jarvis.

## Fluxo vigente e proposta

As correções de retomada preservam arquivos e recibos válidos. Elas não retiram
os três juízes. O avulso precisa dos pareceres aprovados já registrados; não
chama os três novamente ao retomar. O Jev editorial também pode usar recibo
vinculado ao roteiro exato. Na série, o aprovado literal qualificado já tem
caminho que dispensa nova avaliação Jev. A classificação musical é outra chamada
quando o roteiro não traz `humor_bgm` ou `humor`.

Fluxo vigente, com o comportamento da correção de retomada:

```mermaid
flowchart TD
  A[Roteiro novo ou aprovado] --> B[3 pareceres válidos de modelos distintos]
  B --> C[Regras locais]
  C --> D[Jev quando exigido ou recibo editorial válido]
  D --> E[Crédito, orçamento e voz: gerar ou reutilizar]
  E --> F[Imagens: gerar as faltantes com teto e retries]
  F --> G[Render do MP4]
  G --> H[Verificação técnica e OCR amostral]
  H --> I[Primeiro sim do Jarvis para publicar]
```

O diagrama agrupa etapas para leitura; crédito e orçamento são conferidos antes
de voz e imagens. Os três pareceres podem vir do roteiro aprovado, sem despacho
novo de modelos. Recibo e mídia só são reutilizados quando o vínculo é válido.

Proposta de simplificação editorial, **ainda não implementada**:

```mermaid
flowchart TD
  A[LLM autora] --> B[Regras locais]
  B --> C{Jev aprova com segurança?}
  C -- Sim --> D[Voz e imagens]
  C -- Falha ou dúvida --> E[Uma LLM forte revisa e corrige]
  E --> B
  D --> F[Verificação do MP4]
  F --> G[Primeiro sim do Jarvis para publicar]
```

Na proposta, o painel de três modelos fica para calibração e amostras. Essa troca
precisa substituir também a exigência operacional dos três pareceres. Atualizar
a documentação não desliga esse gate. As voltas continuam limitadas pelo orçamento.

## Fontes

- [Template derivado da pesquisa de 10/11](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/TEMPLATE-ROTEIRO.md).
- [Medições dos concorrentes em 31/10](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/estrutura-concorrentes.md).
- [Rubrica da série](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/rubrica-roteiro.md) e
  [rubrica de avulsos](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/avulsos/rubrica-avulsos.md).
- Decisão do Jarvis nesta conversa em 14/11/2026: “Aquele é o tamanho correto”,
  referindo-se à pesquisa mais recente, seguida do pedido de unificar a documentação.
