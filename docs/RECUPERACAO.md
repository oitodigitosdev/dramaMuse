# Recuperação por etapa

`recuperacao.json` no destino incompleto registra tentativas, teto e etapas
concluídas (`recuperacao-por-etapa-v1`). Uma falha de TTS, imagem, legenda ou
render invalida os artefatos dependentes. A etapa só entra em `concluidas`
quando o artefato é aceito (TTS: duração no contrato, inclusive após a única
reescrita de duração). Cada `rodar_tema` tenta o estágio quebrado uma vez; o
teto é 2. Esgotamento levanta `recuperacao.Esgotada` e não publica. Crash deixa
o sidecar; a próxima `rodar_tema` retoma sem repetir etapa concluída com
`saidas` serializada. Um destino que já existia sem `recuperacao.json` não é
sobrescrito (episódio canônico, mesmo não verificado). Para limpar um episódio esgotado, apague `recuperacao.json`
(e os artefatos da etapa) no destino.

Isto não calibra qualidade, não chama API paga e não substitui `--verificar`.
Um check obrigatório não medido continua impedindo publicação.
