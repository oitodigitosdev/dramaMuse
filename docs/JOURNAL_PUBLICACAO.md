# Journal de publicação implementado

`publicacao.json` v2 é a única autoridade de execução. A mesma lease externa do artefato cobre preparo, consulta, hospedagem, create/edit e gravação. Snapshot inteiro é persistido com arquivo e diretório fsync antes da mutação. Não há retry HTTP automático de mutações.

Uma operação congela bundle, recibo, SHA do vídeo, perfil, organização, conjunto exato de canais, horário padrão resolvido uma vez e templates completos. Cada destino conserva tentativas, payload exato e hash, estado preparado/tentando/confirmado/incerto, ID conhecido e histórico da intenção anterior. Subsets não apagam outros destinos. Alteração de horário, canal, mídia ou recibo não autoriza create novo.

Uma chamada confirmada repetida devolve o mesmo ID. Exceção, resposta sem identidade ou processo interrompido depois do fsync tornam o destino incerto. Falha de persistência anterior impede envio; posterior deixa tentando recuperável como incerto. Destinos ainda não enviados continuam preparados, e podem ser selecionados separadamente. Não se promete exactly-once distribuído.

V1 e o marcador antigo são migrados conservadoramente, com backup V1 por hash, dados/IDs/SHA preservados, destinos ausentes incertos. Esquema desconhecido ou journal corrompido bloqueia envio. Não implantar writers antigos sobre v2.

`estado_publicacao` e o wrapper usam o resumo observado: rascunho, agendado e no_ar exigem status remoto draft, scheduled ou sent. ID sem status significa aceito. dueAt e relógio nunca provam no_ar. Um destino concluído não torna o conjunto completo: resumo parcial ou incerto mantém os demais visíveis.

`publicar_episodio(..., agendar=horario)` após um rascunho confirmado edita seu ID existente, consultando antes identidade/canal/serviço/status. O payload de editPost é durável antes do envio. A edição mantém mídia/texto existentes; não recria o post. Timeout conserva o ID e bloqueia nova edição até `reconciliar_publicacao` consultar o mesmo ID. Essa consulta também permite observar agendado→no_ar, sem inferir publicação pelo tempo.

A [referência oficial do Buffer](https://developers.buffer.com/reference.html), consultada em 2026-10-09, documenta Query.post(PostInput.id), Post.channelId/channelService/status/dueAt e Mutation.editPost(EditPostInput.id/mode/dueAt/saveToDraft/schedulingType). Os adaptadores seguem esses campos e têm contratos de wire offline. A resposta pública PostActionSuccess é usada para confirmar identidade e estado; erros não liberam create novo. Não foi realizada chamada à conta real.

Sem ID conhecido depois de timeout de create, a documentação consultada não estabelece chave idempotente ou identificador causal fornecido pelo cliente. Busca vazia, similaridade, paginação ou tempo não provam não criação. Nesse caso a reconciliação permanece bloqueada; nenhum dado fornecido pelo chamador é aceito como prova. Esse é um gate operacional explícito, não uma capacidade implementada por mock.

A hospedagem imutável continua sendo a fronteira R3: sem adaptador comprovado, `_host_verified` recusa criação no Buffer. Os testes trocam essa fronteira por uma fixture tipada, sem fingir validação real do Cloudinary.

Geração recusa journal pendente antes de renderizar e novamente antes de promover. História confirmada acompanha o diretório anterior preservado; capa não altera mídia com qualquer histórico. Seletor/wrapper só aceitam JA_GERADO após validade integral do recibo atual; temporada.json e ok legado isolados não bastam.

As provas publicam apenas em adaptadores offline. Incluem processos concorrentes, publicação disputando lease com geração/promoção, fsync antes/depois do aceite, perda de resposta de create e edit, subsets, migração, mídia alterada, status observado e wrapper sem MP4/recibo antigo. Suíte completa e validação independente cabem ao gate de integração final do coordenador.

A observação histórica usa uma capacidade diferente da autorização de mutação atual. `reconciliar_publicacao` deriva do journal validado o ID causal conhecido, perfil, organização, canal, mídia hospedada, texto e último wire de create ou edit. Hashes da intenção, hospedagem e tentativa continuam obrigatórios. O wire de create deve corresponder ao template com a mídia congelada. O wire de edit deve corresponder ao ID já confirmado e ao agendamento persistido. Conta, organização, perfil e canal ativos precisam corresponder antes da consulta desse ID.

Uma atualização do verificador, recibo novo, recibo ausente ou vídeo local alterado não impede essa consulta somente de leitura. Ela observa a intenção histórica e conserva seu recibo original, hashes e tentativas. Só resposta com conteúdo, identidade, estado e horário correspondentes encerra a incerteza. Isso não aprova o episódio atual, não envia create/edit, não hospeda outra mídia e não substitui a aprovação atual exigida por `publicar_episodio` ou `agendar_rascunho`. Journal legado sem intenção completa e create sem ID causal continuam bloqueados.
