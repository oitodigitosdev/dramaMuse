> Padrão vigente: histórias avulsas e xilogravura. O perfil técnico conserva o nome `en_folclore`. A série é acervo histórico e não seleciona vídeos novos.

# Fluxo editorial diário

Versão das regras EN: `en-avulso-2026-11-17`, em `contrato.REGRAS_EN`.
`Contrato.palavras`, `palavras_alvo`, `duracao_s` e `duracao_alvo_s` leem esse
objeto. Não existe uma segunda cópia editável.

## O que o job faz

1. A autora escreve o roteiro na cadeia de `llm.py`.
2. Regras locais conferem cenas, metadados, `humor_bgm`, abertura. Cada história precisa funcionar sozinha.
   O Jev julga gancho e beats da rubrica compartilhada em uma única chamada.
   A nota geral e o gancho precisam passar pelo corte 8,0 na casa do log.
3. Problemas locais e Jev compartilham no máximo duas correções.
   A terceira falha para sem TTS e sem imagem. Palavras e duração são referências,
   sem recusa ou reescrita apenas para caber em uma faixa.
4. O crédito da trilha é conferido antes do TTS. `musica.garantir` não roda
   no episódio.
5. O TTS recebe um pedido de leitura ágil por cena. O alvo de 63 s é distribuído
   pela quantidade de palavras de cada cena.
   O áudio pronto não é acelerado.
6. A voz é medida antes das imagens. A faixa 61–65 s e o alvo de 63 s são
   orientativos. Uma história aprovada não para só por sair dessa meta.
7. O `--verificar` exige o recibo Jev vigente, offline. Origem `dry-run` não
   publica. O painel de três juízes não aprova no lugar do recibo.

O job seleciona um identificador avulso por dia, sem ler a temporada.
Não há callback, narrador recorrente ou gancho para outro episódio. Áudio alterado não
é reaproveitado; voz, modelo e regras entram na identidade da síntese.

## Trabalho retirado do caminho diário

O job não pesquisa títulos depois de gerar o episódio e não chama os juízes
visuais de imagens, capa ou frame zero. Essas análises apenas gravavam sugestões
e alertas. Não corrigiam o episódio nem decidiam sua aprovação. As ferramentas
continuam disponíveis para uma análise separada.

O painel de três juízes fica na calibração. O humor da trilha vem do roteiro,
sem outra chamada de modelo. A biblioteca musical é preparada fora da geração.
Uma nova verificação dos mesmos artefatos reutiliza o recibo quando inventário,
contrato e política conferem, inclusive quando o resultado foi uma reprovação.

O ganho de tempo depende das chamadas que estavam habilitadas e da resposta dos
serviços. Retirar chamadas não comprova uma redução percentual na duração total.

## Verificação sem OCR

Por decisão explícita do Jarvis, o fluxo não executa leitura OCR de legendas,
títulos ou imagens. A verificação confere os arquivos ASS/SRT, tempos, regras de
título no ASS, áudio, resolução, movimento e integridade dos artefatos. Texto e
legibilidade nos pixels do MP4 são registrados como `NOT_MEASURED`, sem
obrigatoriedade. Conferir a fonte da legenda não prova que seu texto aparece no
vídeo. O recibo antigo é invalidado pela mudança da política.

## O que não é portão

- 4,5–4,8 palavras/s e cerca de 60 s são referência de pesquisa
  (`referencia_palavras_por_s`, `referencia_duracao_s`).
- A medição antiga 2,30–2,42 palavras/s fica em
  `REGRAS_CORPUS_HISTORICO.evidencia_palavras_por_s`. O corpus E16–E20 não é
  perfil diário e não estima a voz nova.
- O Jev não é determinístico. O recibo amarra a entrada e a resposta daquela
  chamada, não uma nota reproduzível.

## Limitações

O pedido de 63 s no estilo do TTS
não prova a duração nem a naturalidade da narração. O tempo é registrado,
mas sair da meta não reprova uma história coerente e aprovada.

Roteiro literal aprovado preserva as falas. O Jev avalia a qualidade; tamanho
não é motivo de recusa. O registro Jev grava somente `roteiro.json`;
`pipeline.escrever_post` é o único dono do post e preserva os créditos do episódio.

Tomadas do perfil diário: mínimo de 12 e teto ajustado à voz medida, cada uma entre 1,8 s e 6 s. Imagens: 12–16.

## Caminho completo

```mermaid
flowchart TD
    A[Selecionar vídeo avulso do dia] --> B[Hydrogen escreve história independente]
    B --> C{Regras locais e Jev aprovam?}
    C -- Não, com correções restantes --> D[Mesma autora corrige]
    D --> C
    C -- Não, limite atingido --> X[Parar com motivo, sem mídia]
    C -- Sim --> E[Validar crédito da trilha]
    E --> F[Gerar ou reutilizar voz válida]
    F --> G[Medir voz e registrar duração, meta flexível]
    G --> H[Gerar ou reutilizar imagens válidas]
    H --> I[Legendas, trilha e render]
    I --> J{Verificação técnica e recibo Jev válidos?}
    J -- Não --> Z[Guardar reprovação para revisão]
    J -- Sim --> K[Aguardar autorização de publicação]
```
