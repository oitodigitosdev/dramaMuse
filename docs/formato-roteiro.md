> Em 15/11/2026, a decisão editorial substituiu os limites de palavras e tempo
> como critérios de aprovação. O Jev avalia a qualidade dos beats de história;
> os números abaixo são referências históricas e não gates de aprovação.

# Formato editorial do roteiro

Referência aprovada pelo Jarvis em 14/11/2026: usar o tamanho da pesquisa mais
recente do nicho, de 10/11/2026. Esta página registra a referência editorial. O fluxo implementado está em
[fluxo-editorial.md](fluxo-editorial.md); a regra executada é `contrato.REGRAS_EN`.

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
Por correção explícita do Jarvis, a duração é uma meta orientativa. Uma história
coerente e aprovada não reprova só por sair da meta de segundos. A meta editorial não é uma garantia de monetização nas plataformas.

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

## Fluxo implementado

Uma autora escreve e corrige. Regras locais e Jev usam a mesma versão de regras,
com no máximo duas correções. O painel de três juízes fica para calibração.
A voz é medida antes das imagens. O tempo é orientativo, sem reescrita nem
aceleração só para caber numa margem estreita. O áudio precisa ter duração válida.

O recibo Jev vincula roteiro completo, regras, design e continuidade. Uma nota
antiga não é aprovação sob a regra nova. O humor da trilha vem do roteiro.
Pesquisa de títulos e análises visuais shadow ficam fora do caminho diário.

O OCR foi retirado por instrução explícita. Texto e legibilidade nos pixels são
NOT_MEASURED não obrigatórios. ASS/SRT, título na fonte, áudio, movimento e
integridade continuam. Verificação repetida reutiliza recibo com vínculo igual,
inclusive quando o resultado foi uma reprovação. Publicação é separada e manual.

A spec anterior está preservada como [histórico](historico/spec-ingles-folclore-v2.4.md).
Ela não altera a regra diária nem exige os três juízes no lugar do Jev.

## Fontes

- [Template derivado da pesquisa de 10/11](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/TEMPLATE-ROTEIRO.md).
- [Medições dos concorrentes em 31/10](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/estrutura-concorrentes.md).
- [Rubrica da série](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/rubrica-roteiro.md) e
  [rubrica de avulsos](https://github.com/marcoscoelhov/segundo-cerebro/blob/main/projetos/canais/arquivo-sombrio/avulsos/rubrica-avulsos.md).
- Decisão do Jarvis nesta conversa em 14/11/2026: “Aquele é o tamanho correto”,
  referindo-se à pesquisa mais recente, seguida do pedido de unificar a documentação.
