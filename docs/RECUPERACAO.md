# Recuperação por etapa

`recuperacao.json` no destino incompleto registra tentativas, teto e etapas
concluídas (`recuperacao-por-etapa-v1`). Uma falha de TTS, imagem, legenda ou
render invalida os artefatos dependentes e tenta de novo só aquele estágio, até
o teto (2). Esgotamento levanta `recuperacao.Esgotada` e não publica. Crash
deixa o sidecar; a próxima `rodar_tema` retoma sem repetir etapa concluída.

Isto não calibra qualidade, não chama API paga e não substitui `--verificar`.
Um check obrigatório não medido continua impedindo publicação.
