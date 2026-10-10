# Limites da geração

A geração real valida MiniMax, Muse e Jev antes de chamar provedores. Um cache cuja identidade editorial e duração continuam válidas dispensa Muse e o julgamento Jev; MiniMax continua obrigatório para a geração real. Cache inválido é recusado antes de criar reservas ou alterar seus arquivos. Gemini é opcional porque o perfil EN permite fallback Edge. Dry-run não precisa dessas chaves. As mensagens mostram somente nomes de variáveis.

`DRAMAMUSE_MAX_REQUESTS` limita as reservas de requests por geração. O padrão é 100 e aceita somente inteiro positivo. É um teto operacional não calibrado. Não estima preço, créditos ou dólares e não constitui orçamento financeiro verificado.

Cada tentativa HTTP reserva antes da rede. Retries, falhas e downloads contam. Uma solicitação Edge também reserva antes de abrir a síntese. Os contadores não confundem sete cenas Gemini com uma síntese do episódio. Esgotamento encerra a execução e não abre um novo provedor de fallback.

O registro fica em `.budgets/<identidade-do-destino>/run.json`, ao lado das pastas de episódios. O lock fica no mesmo registro e não é removido. A reserva usa escrita atômica e fsync. Falhas e reinícios preservam as reservas. Uma nova geração depois de uma execução concluída abre outro run. Alterar staging ou elevar a variável de ambiente não repõe o limite de um run incompleto. Recuperação de orçamento esgotado exige decisão operacional explícita; não há reset automático.

A montagem MP4 compartilha um prazo total. `DRAMAMUSE_RENDER_TIMEOUT_S` aceita segundos positivos finitos e tem padrão 1200. O processo e seus filhos são terminados quando o prazo acaba. Segmentos e saídas parciais são removidos. O prazo não é uma medição de capacidade nem foi calibrado em episódios de produção.

Downloads novos de música só promovem o áudio depois de ffprobe válido e preparação dos créditos e do humor. MiniMax e Pixabay escrevem e validam imagens temporárias antes de substituir o destino. Nenhum desses mecanismos transforma uma biblioteca legada em evidência de licença ou qualidade.

As sentenças de narração registram a origem dos tempos. WordBoundary identifica marcações do provedor; distribuição por frase, duração e dry-run são estimativas explícitas. Isso não prova o alinhamento das palavras no MP4 final.

O abastecimento da fila tem um escopo operacional persistente vinculado ao caminho do arquivo de fila. A geração isolada de candidatos usa `DRAMAMUSE_OPERATION_STATE_DIR/temas-candidatos`; o diretório padrão é `.operations` no diretório de execução. Ambas exigem Muse fora do dry-run e compartilham o mesmo limite de requests. Requests de geração e julgamento de candidatos, retries e downloads mantêm um único dono quando uma operação chama outra. Sucesso fecha o run; falha não repõe reservas. Dry-run não cria journal de orçamento.

Os adaptadores de baixo nível são componentes internos: as entradas públicas de geração de episódio, abastecimento e candidatos abrem o escopo. Usar um adaptador isoladamente exige um escopo explícito `custo.execucao`; não existe um teto financeiro global implícito.
