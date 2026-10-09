# Journal de publicação por destino

## Decisão e escopo

Issue #38. Proposta, não implementação. Este item não altera `src/`, não cria posts nem consulta serviços externos. Recomenda-se um snapshot versionado em `publicacao.json`, com operações por destino, intenção durável antes do envio, lock por episódio e substituição atômica. Antes de qualquer retry, reconciliar os destinos envolvidos. Resultado incerto bloqueia nova criação até existir evidência suficiente.

O operador passa a distinguir rascunho, agendado e no ar de uma resposta perdida. O mantenedor herda uma única máquina de estados, não regras de retry espalhadas pela CLI e pelo cliente HTTP. Essa mudança é futura. Hoje o risco de duplicação continua presente.

Não se promete exactly-once entre disco local e Buffer. Sem chave idempotente remota comprovada ou consulta capaz de identificar a tentativa, segurança significa parar, não tentar adivinhar se o post existe. Não foram confirmados nesta tarefa o schema remoto para consulta de posts, filtros, paginação, consistência, retenção ou suporte a idempotência. As interfaces remotas abaixo são requisitos de um adaptador futuro, não APIs existentes do Buffer.

## Uso pelo chamador primeiro

A assinatura pública atual de `publicar_episodio` pode permanecer. A CLI continua separando geração de publicação e preserva a autorização humana exigida. Pseudocódigo da futura coordenação:

```python
with JournalPublicacao(pasta).exclusivo() as sessao:
    exigir_verificacao(pasta)
    intencao = preparar_intencao(args, sessao.ler())
    # Reutiliza horario e destino persistidos; divergencias nao viram retry.
    plano = sessao.reconciliar_e_planejar(intencao, consulta)
    for acao in plano.acoes:
        if isinstance(acao, Criar):
            em_envio = sessao.preparar_envio(acao.operacao)
            try:
                resposta = criador.criar(em_envio)
            except Exception:
                sessao.registrar_incerto(em_envio, "resultado remoto desconhecido")
            else:
                sessao.registrar_resultado(em_envio, resposta)
    resumo = sessao.resumir(intencao)
    # Incerto/recusado implica saida nao zero; outros destinos podem ter sucesso.
```

A sessão só entrega `EmEnvio` depois de persistir e sincronizar a intenção. Falha de persistência impede a chamada remota. Se a escrita do resultado falhar, abortar a execução; não iniciar outros envios nem mascarar a falha como recusa remota. A intenção anterior permanece recuperável e a próxima execução reconcilia.

## Caminho atual e reprodução

Referências ao código da base desta worktree:

1. `src/dramamuse/cli.py:15` verifica um episódio existente e chama `publicar_episodio`; não chama o gerador nesse caminho.
2. `src/dramamuse/publicar.py:245` exige relatório aprovado e SHA-256 do vídeo exato. `:261` exige perfil explícito e serviços dentro dele.
3. `:303` resolve os canais por ID; `:305` lê o snapshot. `:306` descarta os posts anteriores se o SHA mudar. `:307` recusa mudança de canal para posts conhecidos do mesmo SHA.
4. `:319` considera pendente todo serviço sem post salvo. `:324` faz upload se necessário. `:329` envia `createPost`; `:332` trata qualquer exceção como falha e continua com os outros destinos.
5. Só depois da resposta com ID, `:336` atualiza memória e `:339` abre `publicacao.json` com `w`. Não há intenção antes do envio, lock ou escrita atômica.
6. `:205` solicita apenas `id`, `text`, `dueAt`. `dueAt` não prova publicação nativa e o arquivo não registra rascunho. `_graphql` em `:44` não reconcilia nem faz retry explícito.
7. `src/dramamuse/capa.py:316` bloqueia alteração do vídeo pela existência de `publicacao.json`. Preservar essa integração na implementação futura.

O teste rápido existente `tests/test_publicar.py:192` cobre recusa explícita de um destino e retry dos restantes, não uma aceitação cuja resposta se perdeu. O novo `tests/test_journal_publicacao_contrato.py` chama a função pública real em `tmp_path`, bloqueia transporte HTTP, consulta e upload, e troca apenas as fronteiras por falsos locais. Resultado medido antes do desenho:

```text
Depois do timeout: aceitos=1, journal_existe=False
Depois do retry: aceitos=2
AssertionError: retry de resultado incerto nao pode criar outro post
1 failed in 0.16s
```

O teste fica `xfail(strict=True)` porque este item só desenha o contrato. A marcação não corrige o problema. O vídeo e a verificação usados são fixtures artificiais, não mídia aprovada em produção.

## Duas estruturas completas

### A. Snapshot transacional por episódio

`publicacao.json` v2 contém esquema, revisão, planos de publicação e operações por destino. Cada transição substitui o snapshot inteiro. `publicacao.lock` é um arquivo estável separado. No Linux, usar `fcntl.flock` exclusivo, sem apagar o arquivo de lock e sem travar o inode do JSON que será substituído.

Escrita no mesmo diretório com temporário exclusivo, serialização UTF-8, `flush`, `os.fsync` do arquivo, `os.replace` e `os.fsync` do diretório. Só confirmar a transição após todas essas etapas. JSON inválido, esquema desconhecido ou erro de disco bloqueia envios. Ausência só significa episódio novo após validar que não existe histórico legado pendente de migração. Temporários órfãos não são promovidos automaticamente.

O lock cobre leitura, validação, reconciliação e envio, inclusive espera de rede. A primeira versão serializa todos os destinos de um episódio, mas episódios diferentes são independentes. Disputa de lock retorna erro claro sem API. O processo mantém o descritor até encerrar a sessão. Não habilitar clientes HTTP com retry automático de mutações. Todos os publicadores precisam adotar o protocolo; um executável antigo ignora o lock.

Vantagem principal: leitura direta e integração com a guarda da capa. Desvantagem: reescrita do histórico e exclusão mantida durante chamadas lentas. Guardar tentativas e evidências mínimas, sem payload remoto completo, evita crescimento desnecessário. A substituição é atômica para leitores; durabilidade depende de `fsync` e do filesystem local suportado. NFS e coordenação entre hosts ficam fora desta primeira versão.

### B. Journal append-only e projeção

`publicacao.jsonl` é a fonte autoritativa. Cada linha contém `schema_version`, `seq`, `event_id`, operação, tentativa, instante UTC, tipo de evento e dados tipados. Eventos incluem intenção preparada, envio iniciado, resultado confirmado, resultado incerto, observação remota e decisão humana. Um reducer determinístico deriva o estado atual. O snapshot `publicacao.json` seria apenas projeção compatível com a guarda da capa.

Também exige lock por episódio: append não resolve concorrência, sequência nem a corrida de dois processos enviando a mesma operação. Escrever um evento completo e fazer `fsync` antes do envio. Leitura valida ordem, identidade e formato. Uma linha final incompleta é isolada para recuperação sob lock; nunca autoriza retry, pois o envio pode ter ocorrido. Corrupção intermediária bloqueia tudo. Compaction requer checkpoint durável e troca atômica, sem descartar tentativas incertas.

Vantagem principal: auditoria e reconstrução do histórico. Desvantagem: reducer, replay, cauda truncada, compaction e duas representações. Queda entre append e atualização da projeção exige rebuild, e todos os leitores de `publicacao.json` precisam conhecer essa possibilidade. Um journal recém-criado sem projeção não pode deixar `capa.py` editar o vídeo.

| Critério | A. Snapshot v2 | B. Append-only JSONL |
|---|---|---|
| Resposta perdida | Intenção e estado incerto duráveis | Eventos intenção/envio sem confirmação |
| Destino parcial | Operações independentes no snapshot | Projeção por operação a partir dos eventos |
| Retry sem duplicar | Mesmo reconciliador conservador | Mesmo reconciliador conservador |
| Concorrência | Lock estável e leitura dentro dele | Lock estável para append, replay e envio |
| Queda durante escrita | Snapshot antigo ou novo; recuperar intenção | Cauda possivelmente truncada; replay e bloqueio |
| Auditoria | Tentativas/evidências limitadas no snapshot | Histórico completo de eventos |
| Integração atual | Mantém arquivo reconhecido pela capa | Precisa projeção e alteração da guarda |
| Custo de manutenção | Parser v2 e transições | Parser, reducer, checkpoint, projeção e compaction |

### Síntese e recomendação

Escolher A para a próxima implementação. O fluxo atual já usa um arquivo por episódio e poucos destinos. A causa principal é a janela entre efeito remoto e confirmação local, não a falta de event sourcing. B documenta melhor uma auditoria longa, mas não fecha essa janela e acrescenta recuperação de duas representações. A mantém a interface pequena e permite carregar as tentativas necessárias sem criar um sistema de eventos geral.

As duas alternativas foram desenhadas e revisadas localmente. Não houve arena multimodelo: os runners e as skills citados pelo playbook não estão disponíveis nas ferramentas desta sessão, e a tarefa proíbe rede/LLM pago. Não se apresenta essa comparação como consenso de agentes independentes.

## Identidade, intenção e estados

Um destino é `(organizacao_id, canal_id, servico)`, nunca apenas serviço. Um slot de publicação é `(episodio_id, short_sha256, perfil, destino)`. O SHA sozinho não identifica intenção nem conta. `episodio_id` é UUID persistido, não caminho absoluto. Organização e canal usam IDs validados, não nomes.

Cada slot tem uma intenção ativa, com `operacao_id` UUID estável, hash do payload canônico, modo, horário explícito com timezone e mídia. Mudança de legenda, crédito, capa, URL efetiva, perfil, canal ou horário não abre outra operação silenciosamente. Normalizar JSON com ordem de chaves estável, separadores definidos e UTF-8; incluir texto completo e metadados, não segredos. Upload não equivale a post: guardar referência estável de mídia separadamente; sem intenção enviada, falha de upload não implica aceitação pelo Buffer.

O horário padrão é resolvido uma vez antes do primeiro envio e persistido. Retry em outro dia não recalcula 18h. Rascunho não agenda. Combinar `rascunho=True` com horário é conflito a resolver explicitamente. Converter rascunho em agendado é atualização do mesmo ID, não outro `createPost`, e exige autorização própria. Atualização e republicação ficam fora desta primeira implementação.

Estados por operação:

| Estado | Significado e transições permitidas |
|---|---|
| pendente | Nenhum envio iniciou. Pode preparar uma tentativa. |
| em_envio | Intenção sincronizada antes da mutação. Em retomada vira incerto até reconciliação. |
| recusado | Evidência de não criação para a tentativa. Pode preparar novo envio após planejamento. |
| incerto | Efeito remoto desconhecido, inclusive timeout, desconexão, resposta inválida ou falha ao salvar ID. Só sai com evidência ou intervenção humana registrada. |
| aceito | ID remoto confirmado, mas estado editorial ainda desconhecido. Não recriar. |
| rascunho | Post remoto observado como draft. Não confundir com no ar. |
| agendado | Post remoto observado como scheduled/queue. Horário real observado pode faltar para fila automática. Não confundir prazo vencido com no ar. |
| no_ar | Publicação confirmada por estado remoto documentado; guardar ID/URL nativa se disponível. |

Falha remota após aceitar/agendar mantém o ID e entra em incerto com motivo, não em recusado. Post apagado manualmente também não libera recriação automática. A ausência de ID local não implica ausência remota. HTTP 5xx e erros GraphQL genéricos são incertos, salvo contrato remoto documentado garantindo não criação. Recusa só é segura com evidência desse contrato.

O resumo agrega o conjunto de destinos congelado no plano, não o subconjunto escolhido num retry. `parcial` é propriedade do conjunto, não de um post. Qualquer destino incerto ou em_envio interrompido dá resumo `incerto`, com lista de confirmados ainda visível. Sem incerteza, mistura de estados ou confirmados com pendentes/recusados dá `parcial`. Só todos observados como rascunho/agendado/no_ar dão o respectivo resumo. Sem confirmação, mostrar `pendente` ou `recusado`, nunca anunciar publicação concluída.

## Tipos e assinaturas propostos em Python

Esboço compatível com Python >=3.10 e biblioteca padrão. Nomes novos são propostos, não imports disponíveis. Validação de hashes, timestamps, IDs, relações entre campos e discriminantes ocorre no parser de fronteira. O reducer interno recebe somente tipos validados.

```python
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import ContextManager, Literal, Protocol
from uuid import UUID

Servico = Literal["youtube", "instagram", "tiktok"]
EstadoEditorial = Literal["rascunho", "agendado", "no_ar"]

@dataclass(frozen=True)
class Destino:
    organizacao_id: str
    canal_id: str
    servico: Servico

@dataclass(frozen=True)
class Rascunho:
    pass

@dataclass(frozen=True)
class Agendamento:
    horario: datetime  # timezone obrigatorio

@dataclass(frozen=True)
class Operacao:
    operacao_id: UUID
    episodio_id: UUID
    short_sha256: str
    perfil: str
    destino: Destino
    payload_sha256: str
    payload_json: str  # canonico, sem credenciais
    modo: Rascunho | Agendamento

@dataclass(frozen=True)
class Pendente:
    tipo: Literal["pendente"] = "pendente"

@dataclass(frozen=True)
class EmEnvio:
    operacao: Operacao
    tentativa_id: UUID
    iniciada_em: datetime
    tipo: Literal["em_envio"] = "em_envio"

@dataclass(frozen=True)
class Incerto:
    envio: EmEnvio
    motivo: str
    post_id_conhecido: str | None
    tipo: Literal["incerto"] = "incerto"

@dataclass(frozen=True)
class Recusado:
    envio: EmEnvio
    evidencia_nao_criacao: str
    tipo: Literal["recusado"] = "recusado"

@dataclass(frozen=True)
class PostConfirmado:
    post_id: str
    estado: EstadoEditorial | Literal["aceito"]
    observado_em: datetime
    horario_remoto: datetime | None
    url_nativa: str | None
    evidencia: str

Estado = Pendente | EmEnvio | Incerto | Recusado | PostConfirmado

@dataclass(frozen=True)
class Registro:
    operacao: Operacao
    estado: Estado
    tentativas: tuple[EmEnvio, ...]

@dataclass(frozen=True)
class Snapshot:
    schema_version: Literal[2]
    revisao: int
    episodio_id: UUID
    destinos_planejados: tuple[Destino, ...]
    operacoes: tuple[Registro, ...]

@dataclass(frozen=True)
class Intencao:
    operacoes: tuple[Operacao, ...]
    destinos_planejados: tuple[Destino, ...]

@dataclass(frozen=True)
class NaoCriado:
    evidencia: str  # prova de ausencia causal, nao mera busca vazia

@dataclass(frozen=True)
class SemConclusao:
    motivo: str

Reconciliacao = PostConfirmado | NaoCriado | SemConclusao
ResultadoCriacao = PostConfirmado | NaoCriado

class ConsultaPublicacoes(Protocol):
    def reconciliar(self, registro: Registro) -> Reconciliacao: ...

class CriadorPublicacoes(Protocol):
    def criar(self, envio: EmEnvio) -> ResultadoCriacao: ...

@dataclass(frozen=True)
class Criar:
    operacao: Operacao

@dataclass(frozen=True)
class Manter:
    operacao_id: UUID

@dataclass(frozen=True)
class Bloquear:
    operacao_id: UUID
    motivo: str

@dataclass(frozen=True)
class PlanoRetry:
    acoes: tuple[Criar | Manter | Bloquear, ...]

@dataclass(frozen=True)
class Resumo:
    estado: Literal["pendente", "recusado", "rascunho", "agendado",
                    "no_ar", "parcial", "incerto"]
    registros: tuple[Registro, ...]

class SessaoJournal(Protocol):
    def ler(self) -> Snapshot | None: ...
    def reconciliar_e_planejar(
        self, intencao: Intencao, consulta: ConsultaPublicacoes,
    ) -> PlanoRetry: ...
    def preparar_envio(self, operacao: Operacao) -> EmEnvio: ...
    def registrar_incerto(self, envio: EmEnvio, motivo: str) -> None: ...
    def registrar_resultado(
        self, envio: EmEnvio, resultado: ResultadoCriacao,
    ) -> None: ...
    def resumir(self, intencao: Intencao) -> Resumo: ...

class JournalPublicacao:
    def __init__(self, pasta: Path):
        raise NotImplementedError

    def exclusivo(self) -> ContextManager[SessaoJournal]:
        raise NotImplementedError


def preparar_intencao(args, anterior: Snapshot | None) -> Intencao:
    raise NotImplementedError
```

Wire format v2 usa objetos discriminados para `estado`, com `tipo`; `PostConfirmado` serializa `tipo` como seu estado editorial ou `aceito`. `operacoes` é lista de registros, não dicionário só por serviço. `tentativas` guarda identidade e início; evidências/resultados relevantes de tentativas anteriores ficam em histórico limitado associado à operação. `destinos_planejados` não encolhe quando `--canais` seleciona só um retry. Um plano futuro adicional precisa de identidade própria, não sobrescreve esse conjunto.

Mapa de módulos futuro, sem criar arquivos neste item:

- `journal_publicacao.py` concentra parser/migração, lock, persistência, transições, planejamento e resumo. `exclusivo` é a fronteira pública; chamadores não escrevem JSON diretamente.
- `publicar.py` coordena verificação, mídia, montagem do input e envio. Adaptadores locais traduzem Buffer para `PostConfirmado`, `NaoCriado` ou `SemConclusao` sem inventar semântica remota.
- `cli.py` exibe o resumo e retorna falha em publicação incompleta/incerta. Não cria uma segunda lógica de retry.

## Reconciliação antes de retry

1. Adquirir lock e ler/validar toda a memória do episódio. Checar mídia verificada, perfil, organização, canal e intenção. Divergência impede novas mutações.
2. Para posts com ID, consultar pelo ID e validar destino. Manter o ID mesmo em falha, exclusão ou mudança manual. Atualizar estado editorial apenas a partir de evidência remota. Falha de consulta preserva o último confirmado como histórico, mas marca a situação atual incerta.
3. Para `em_envio` retomado ou `incerto` sem ID, tentar correlação por identidade da operação, se o serviço a suportar. Sem essa capacidade, buscar candidatos com destino, janela temporal, mídia e payload serve para revisão, não para decisão automática por semelhança.
4. Exatamente um resultado só é vinculável automaticamente se a correlação for inequívoca e validada. Vários candidatos dão `SemConclusao`. Paginação incompleta, atraso de indexação, retenção, resposta vazia ou permissão insuficiente nunca viram `NaoCriado`.
5. `NaoCriado` exige evidência causal/documentada que exclua aceitação tardia da tentativa anterior. Sem tal prova, manter incerto indefinidamente e solicitar decisão humana registrada. Esperar um tempo arbitrário não constitui prova.
6. Persistir todas as observações antes de gerar o plano. Só pendente sem envio ou recusado com não criação comprovada recebe `Criar`. Confirmados recebem `Manter`; incertos recebem `Bloquear`.
7. Destino incerto bloqueia a si, não apaga sucessos nem impede um destino independente ainda não enviado. A execução termina não zero com resumo incerto/parcial. Nenhum retry automático muda modo, horário ou canal.

A decisão humana futura pode vincular um ID existente após conferência ou reconhecer risco e autorizar uma nova operação. Isso é republicação autorizada, não retry idempotente. Registrar responsável, motivo, evidência e relação com operação anterior. Não incluir uma opção genérica `--force` neste desenho.

## Tabela de cenários de falha

| Cenário | Estado durável/reconstruído | Reconciliação e ação segura |
|---|---|---|
| Morre antes de preparar envio | pendente | Pode criar após validar intenção; não houve mutação. |
| Morre após fsync da intenção, antes da chamada | em_envio, depois incerto | Conservador: indistinguível de envio aceito. Consultar; sem prova, bloquear. |
| Buffer aceita e resposta se perde | em_envio/incerto | Vincular ID por correlação comprovada ou revisão; nunca recriar às cegas. |
| Resposta tem ID, processo morre antes de salvar | em_envio/incerto | Mesma regra da resposta perdida. |
| Gravar intenção falha por disco cheio | estado anterior | Não chamar o criador. Abortar e corrigir persistência. |
| Gravar resultado falha ou processo cai durante replace | versão anterior ou nova | Se anterior era em_envio, reconciliar. Não assumir recusa. |
| JSON truncado por writer antigo/corrupção | inválido | Bloquear; restaurar evidência confiável ou recuperação humana, nunca `{}`. |
| YouTube confirmado; Instagram recusado; TikTok confirmado | parcial | Reconciliar conhecidos e retry só de recusa comprovada, sem repetir YouTube/TikTok. |
| YouTube confirmado; Instagram incerto; TikTok pendente | incerto | Manter YouTube, bloquear Instagram, permitir TikTok independente; exibir todos. |
| Dois processos tentam o mesmo episódio | um lock exclusivo | Segundo aborta sem rede ou espera segundo política explícita; relê sob lock. |
| Novo dia após tentativa agendada | horário persistido | Não recalcular horário padrão. Prazo expirado não autoriza nova criação. |
| Rascunho conhecido recebe pedido de agendamento | conflito de intenção | Não criar segundo post. Atualização futura do ID com autorização. |
| Hora agendada passou | agendado até observação | Não inferir no_ar pelo relógio. Consultar estado remoto. |
| Busca vazia/timeout/erro de permissão | incerto | Ausência de evidência não libera retry. |
| Dois candidatos semelhantes | incerto | Revisão humana; não escolher primeiro resultado. |
| Post apagado ou falhou remotamente | incerto com ID retido | Não recriar automaticamente; resolução humana/atualização futura. |
| SHA, canal, organização ou payload muda | conflito preservando histórico | Recusar retry. Uma publicação nova exige decisão explícita; não limpar posts antigos. |
| Upload falha antes de envio | pendente | Pode refazer hospedagem; não houve criação de post. |
| JSONL termina em linha incompleta (opção B) | prefixo válido + recuperação pendente | Não descartar a cauda e recriar; resolver sob lock antes de envio. |

## Migração e implantação futuras

V1 `{short_sha256, posts: {servico: {id, canal, dueAt}}}` não tem perfil persistido, organização, modo nem estado editorial. Sob lock, importar IDs como `aceito`, preservando dados originais e marcando origem legada. Não inferir rascunho por `dueAt=None` nem no_ar por data passada. Resolver organização/canal usando consulta validada e bloquear o que não puder ser associado. Serviço ausente em V1 não prova que nunca houve envio: na primeira migração, tratá-lo como pendência de reconciliação/incerto, não pendente pronto para criação.

Criar backup local versionado do V1, sem segredos, antes da substituição. A migração precisa ser atômica e repetível. Se o SHA atual diferir do legado, preservar ambos e bloquear o novo envio até decisão; não repetir o descarte atual. Schema futuro desconhecido bloqueia o writer.

A versão antiga de `publicar.py` não entende v2 e poderia ignorar operações. A futura implantação precisa interromper writers antigos e migrar todos os chamadores numa única entrega; rollback do código antigo sobre v2 não é seguro. A guarda da capa continua conservadora com qualquer `publicacao.json` existente, inclusive uma intenção incerta. Não implantar nem migrar dados nesta issue de desenho.

## Contrato de testes e limites

O xfail executável cobre a resposta perdida pela função pública, sem rede. Seu contrato exige uma aceitação apenas após retry e estado v2 incerto. `strict=True` obriga revisão quando uma implementação futura passar. Outros critérios para a implementação futura, não alegados como testados aqui:

- Retomar em_envio nunca chama criador sem reconciliação conclusiva.
- Recusa comprovada de um destino permite retry sem duplicar os confirmados.
- Busca vazia, múltiplos candidatos e paginação incompleta mantêm incerto.
- Concorrência multiprocesso não produz dois envios; lock separado sobrevive a replace.
- Falha em fsync/replace antes do envio impede mutação; depois do envio preserva incerteza.
- JSON inválido, migração V1 incompleta e esquema desconhecido impedem envio.
- Rascunho, agendado e no_ar dependem de observação, não do pedido ou do relógio.
- Mudança de canal, SHA e intenção preserva histórico e recusa criação silenciosa.

A prova com comandos e saídas antes/depois está em `/root/hermes-work/pstack-fila/logs/r4a-desenho-journal-publicacao.prova.md`. Apenas testes rápidos selecionados foram executados. Não houve ffmpeg, consulta ao Buffer ou teste de durabilidade real do filesystem. Não há implementação de lock, parser v2, reconciliação ou migração neste item.
