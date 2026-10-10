# Hospedagem dos bytes aprovados em S3

O adapter fornece uma URL publica que seleciona a versao exata do MP4 aprovado. O codigo nao cria bucket, politica, credenciais ou recursos AWS. Nenhum recurso esta ativado por esta mudanca.

`publicar_episodio` continua exigindo aprovacao atual, bundle, direitos, destino e journal. Na primeira publicacao, configuracao S3 ausente ou invalida recusa antes de qualquer descoberta ou mutacao Buffer. Configuracao S3 nao e exigida para observar historico ou reutilizar binding S3 persistido. O binding e revalidado antes de uma nova mutacao.

## Configuracao local

A dependencia opcional e instalada com `uv sync --frozen --extra s3`. A instalacao nao ativa AWS. O parser exige `DRAMAMUSE_S3_BUCKET`, `DRAMAMUSE_S3_REGION`, `DRAMAMUSE_S3_ACCESS_KEY_ID` e `DRAMAMUSE_S3_SECRET_ACCESS_KEY`. `DRAMAMUSE_S3_SESSION_TOKEN` e opcional. `DRAMAMUSE_S3_PREFIX` tem default `dramamuse`. `DRAMAMUSE_S3_TIMEOUT_S` tem default 120 segundos e exige numero positivo finito.

O adapter nao consulta profiles, credential files, metadata, variaveis AWS genericas ou endpoints customizados. Suporta buckets gerais com nomes DNS sem ponto e regioes comerciais explicitas. Recusa directory buckets, ARN, access points, Object Lambda, CDN, URL presignada e redirecionamentos.

## Prova dos bytes

Cada tentativa completa faz quatro requests fisicas. GET BucketVersioning exige Enabled. PUT simples exige VersionId nao vazio e diferente de null. GET autenticado e GET publico usam exatamente essa versao. Ambos exigem status 200, versao, comprimento, tipo MP4 e SHA dos bytes brutos iguais ao bundle. Nao seguem redirect, descomprimem, repetem requests ou usam proxy ambiental. Botocore faz apenas a assinatura oficial, com credenciais explicitas. Nao existe cliente SDK com retry ou discovery implicito.

A URL unsigned padrao regional inclui `versionId` encoded. O binding canonico guarda bucket, regiao, key e versao. Alterar qualquer campo ou URL recusa uma nova mutacao. Journal fsync guarda o binding antes de Buffer create. Uma falha depois de PUT pode deixar uma versao orfa. O codigo nao a apaga nem afirma que upload ocorre exatamente uma vez.

A selecao de versao preserva identidade dos bytes se a key receber outra versao. Exclusao da versao, mudanca da politica publica ou indisponibilidade podem quebrar acesso. O adapter nao promete retencao nem disponibilidade futura.

## Orçamento e encerramento

`custo.py` continua sendo o unico dono de reservas. O parent grava uma reserva antes de conceder cada send ao worker. Um failed request permanece consumido. Publicacao standalone usa namespace persistente `.publication-operations` fora do episodio e distinto da geracao. A ordem dos leases e orçamento, artefato e reserva curta. Um owner ativo do mesmo episodio e reutilizado.

Retorno de subset nao conclui nem repoe orçamento quando outro destino do journal continua preparado ou incerto. Criacao, observacao e edicao Buffer usam o mesmo owner. Observacao historica continua sem autorizar mutacao de aprovacao antiga.

O runtime suportado e Linux. Um worker privado inclui hash, assinatura, requests e streams no deadline total. Timeout mata e reap o processo antes de retornar. Encerramento pode acrescentar ate 250 ms de espera antes de SIGKILL. Parent death dispara SIGKILL no worker. Nao ha promessa de desfazer um PUT ja recebido pela AWS.

## Limite da validacao

A suite usa assinatura botocore real, transporte HTTP offline, contadores fisicos e processos Linux. Nao prova configuracao, permissao, acesso publico ou retencao de uma conta AWS real. Jarvis informou que nao possui bucket. A criacao e ativacao da infraestrutura permanecem uma etapa operacional separada.

Os contratos de versao e acesso publico sao descritos em [AWS GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html), [AWS PutObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html) e [AWS GetBucketVersioning](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetBucketVersioning.html).
