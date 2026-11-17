# Recuperação por etapa

`recuperacao.json` no destino incompleto registra tentativas, teto, etapas
concluídas e custo (`recuperacao-por-etapa-v2`). Uma falha de TTS, imagem,
legenda ou render invalida os artefatos dependentes. A etapa só entra em
`concluidas` quando o artefato é aceito (TTS: duração no contrato, inclusive
após a única reescrita de duração). Cada `rodar_tema` retenta a etapa quebrada
no mesmo job, com espera (`ESPERA_S`: 30 s TTS, 60 s imagens) e teto (2 para
TTS/legendas/render, 6 para imagens). Imagens já pagas ficam com recibo em
`imagens_parciais` e não são geradas de novo na tentativa seguinte; o
orçamento Runware também não zera. Esgotamento levanta
`recuperacao.Esgotada` e não publica; a mensagem diz quantas tentativas
falharam, o último erro e o `recuperacao.json` a editar (zerar `esgotada` e
`tentativas.<etapa>`) para liberar. Crash deixa o sidecar; a próxima
`rodar_tema` retoma sem repetir etapa concluída com `saidas` serializada. Um
destino que já existia sem `recuperacao.json` não é sobrescrito (episódio
canônico, mesmo não verificado).

Isto não calibra qualidade, não chama API paga e não substitui `--verificar`.
Um check obrigatório não medido continua impedindo publicação.
