# Especificação do canal EN — dramaMuse

Revisão documental: 14/11/2026. A fonte do formato editorial aprovado é
[Formato editorial do roteiro](formato-roteiro.md). O tamanho segue a pesquisa
mais recente do nicho: cerca de 60 segundos e 270–290 palavras. Os limites
executados ainda são os de `src/dramamuse/contrato.py`, pendentes de migração.

## Escopo e roteiro

O app produz *The Night Road Tapes*, terror em inglês inspirado no folclore
brasileiro. A série continua o episódio anterior; o modo `--avulso` usa um roteiro
independente fornecido. Roteiro literal aprovado não é reescrito silenciosamente.
Cânone, variedade e abertura continuam sob os gates descritos em
[Mapa de features](../FEATURE_MAP.md). A atualização do formato não manda
regenerar episódios existentes.

Template, rubrica, prompt e Jev precisam compartilhar as regras da mesma versão.
A migração de código, locução e verificador ainda precisa ser implementada e
validada em conjunto. Não anunciar o formato novo como já implantado.

## Produção e design

A narração é gerada e medida antes das imagens. O avulso usa a direção de
xilogravura sombria definida no formato editorial e referências aprovadas quando
existirem. O render final entrega 1080×1920, 30 fps, h264+aac, karaokê e trilha
creditada. A capa com texto aparece só no frame 0. O áudio e a montagem precisam
respeitar o roteiro, sem acelerar a voz automaticamente para satisfazer uma meta.

O código vigente usa Gemini TTS com fallback edge por episódio inteiro e registra
o provedor. Limites, retries e orçamento são os do contrato e do pipeline, sem
nova autorização de gasto implícita nesta documentação. Consulte
[README](../README.md) e [Mapa de features](../FEATURE_MAP.md).

## Qualidade e aprovação

O fluxo vigente mantém três juízes de modelos distintos, média mínima 8,5 e zero
contradição de cânone, além dos gates do app. Simplificar esse fluxo é uma proposta
documentada no formato editorial, não uma alteração aplicada.

`--verificar` mede o arquivo final e grava o recibo vinculado aos artefatos.
OCR é amostral; não substitui escuta nem revisão da relação entre imagem e fala.
Aprovação técnica não comprova revisão audiovisual integral. Crédito da trilha,
orçamento, recuperação e integridade dos arquivos continuam obrigatórios.

## Operação e publicação

A geração e a publicação são passos separados. O primeiro sim para publicar um
episódio novo continua com o Jarvis. Rascunho, upload, cron, serviço e deploy
seguem as autorizações de [AGENTS.md](../AGENTS.md). Merge não instala a release,
o wrapper nem o cron. Consulte [DEPLOY.md](../DEPLOY.md) para operação e
[HANDOFF.md](HANDOFF.md) para retomada e localização do estado vigente.

## Histórico e políticas

A [spec anterior v2.4](historico/spec-ingles-folclore-v2.4.md) fica congelada como
histórico. Ela contém metas antigas e planos que não descrevem necessariamente
o app atual. Não copiar seus limites para prompts, testes ou contratos.

A meta de duração é editorial. Requisitos de monetização, rótulo de IA, música,
metadados e limites das plataformas precisam de consulta às fontes oficiais na
ocasião da decisão, conforme a skill `checar-politicas-plataforma`. Esta revisão
não reconfirma políticas antigas nem promete elegibilidade com cerca de 60 s.
