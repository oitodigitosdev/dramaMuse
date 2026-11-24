# Padrão vigente para vídeos novos

Por decisão do Jarvis, novos vídeos são **avulsos e independentes**, em
**xilogravura sombria preto/off-white/vermelho**. O nome técnico do perfil ainda
é `en_folclore`; ele não seleciona mais capítulo de temporada. Não gerar uma
variante S01 para validar o fluxo atual. Use `--tema "premissa"` ou a seleção
diária avulsa, com Hydrogen medium como roteirista principal. Série, cânone e
roteiros publicados são acervo; não alterar nem regenerar seus artefatos.

O job versionado roda em dois turnos (`manha`/`noite`): gera, verifica e agenda o
avulso do turno no próximo horário livre; `DRAMAMUSE_AUTO_AGENDAR=0` volta a só
gerar e verificar. Merge não instala nada; o deploy troca a release e, com ela, o wrapper vivo (link para `scripts/` da release). Cron não muda. Estado
implantado e próximos passos continuam exclusivamente no segundo cérebro.
Consulte `docs/fluxo-editorial.md`.

---

## Registro histórico do handoff anterior

As seções abaixo descrevem versões anteriores; não substituem o padrão acima.

# HANDOFF — dramaMuse

Como retomar o trabalho neste repo. O **estado vigente** (episódio atual, decisões do
Jarvis, bloqueios, próximos passos, números de produção) tem **fonte única** no
segundo-cérebro: `projetos/dramamuse.md` e `projetos/dramamuse-pendencias.md`; o canal
EN fica em `projetos/canais/arquivo-sombrio/s01` (qual episódio é `proximo`) e
`projetos/dramamuse-s01.md`. Este arquivo não duplica esse estado: quando o estado
muda, atualize a página canônica. Ele só muda quando o *processo* do repo muda.

## Como retomar

1. `git fetch origin`; leia `AGENTS.md` (regras e tabela regra→aplicação) e este arquivo.
2. Leia o segundo-cérebro: `projetos/dramamuse.md`, `projetos/dramamuse-pendencias.md`
   e, para o canal EN, `projetos/canais/arquivo-sombrio/s01` e `projetos/dramamuse-s01.md`.
3. Trabalhe a partir de `origin/staging` (pré-produção). `main` é produção. Remotes
   permanentes: só essas duas. Use Cloud Agent do Cursor; não abra worktree local nem
   deixe branch `feat/`/`fix/` remota depois do merge em `staging`. Nunca em `/projetos/*`.
   Uma coisa por PR, com teste; sem promover `staging`→`main`, deploy, cron, publicação,
   serviço ou chamada paga sem ok explícito do Jarvis (lista completa em `AGENTS.md`).
4. Ao terminar: registre via `scripts/log.py` em `log.md` do segundo-cérebro e atualize
   a página do projeto. Se o processo do repo mudou, atualize este arquivo e
   `AGENTS.md` no mesmo PR para `staging`.

## O que é estável

- CI: GitHub Actions no Instabox (`instabox-medium`), fora da VPS de produção.
  Procedimento e diagnóstico em [CI no Instabox](../DEPLOY.md#ci-no-instabox).
- Pipeline, etapas e artefatos: `FEATURE_MAP.md`; visão geral: `README.md`; limites de
  contrato: `src/dramamuse/contrato.py` (tabela única).
- Roteirista padrão: Gemini 4 Hydrogen `medium`, API nativa e `GEMINI_API_KEY`.
  Fallback GPT-6.2-Sol `medium` pelo backend Codex do ChatGPT, com o login do
  Codex CLI (`~/.codex/auth.json`); o app não renova esse token: quem renova é o
  `codex login`.
  `llm.py` mantém os overrides explícitos. Os prompts, o Jev e o teto de correções
  não mudam quando o provedor do roteiro muda.
- Operação: `DEPLOY.md` (release isolada, rollback, configuração preservada). O job do
  canal EN é `scripts/dramamuse-job-en.sh <turno>` (`manha` às 05:30 BRT, `noite` às
  18:00 BRT); `scripts/dramamuse-job-2030-en.sh` é o alias do turno `noite`, e a coleta
  diária é `scripts/dramamuse-coleta.sh`. `scripts/cron-dramamuse.txt` documenta as
  linhas de cron. Os wrappers vivos em `/root/hermes-work/` são links simbólicos para
  `/projetos/dramaMuse-prod/scripts/` e acompanham o deploy; merge não instala nada, e
  deploy, cron ou troca dos links exigem autorização separada.
- Qualidade: `dramamuse --verificar` (skill `verificar-episodio`); validação sem gasto:
  skill `validar-sem-gastar`; mudança com PR: skill `fazer-pr-dramamuse`.
- Lane local no desktop: `docs/LANE_LOCAL.md` e `dramamuse-lane`. É outro estado, no PC.
  Não substitui o cron nem o checkout de produção.
- Spec do canal EN: `docs/spec-ingles-folclore.md` (cópia versionada; planejamento
  histórico, não autorização de execução).

## Geração diária EN (processo desde 2026-10-20)

O próximo capítulo sai da **pasta da temporada**
(`segundo-cerebro/projetos/canais/arquivo-sombrio/s01`): `README.md` (bíblia),
`canon.md` (personagens, arcos, estado, gancho final) e o `sNNeNN.md` do episódio
(status + esboço/roteiro aprovado). `temas.txt` não escolhe episódio; `--abastecer-temas`
e `DRAMAMUSE_PERFIL=pt_40s` na geração são forma legada e saem na hora com
`forma legada removida`. Sem `DRAMAMUSE_PERFIL`, a geração usa `en_folclore`. O texto
exato do contexto enviado ao LLM fica em `continuidade.txt` na pasta do episódio.

Falha de rede do roteiro só retenta se for transitória (timeout, 5xx ou 429), com
backoff 1s/2s. Contrato fora da faixa, `--verificar` reprovado e recusa da temporada não
retentam nem publicam: viram alerta JSON local em `alertas/` (`alerta.py`, sem rede).

Depois do `--verificar` aprovado, o job agenda o episódio por
`dramamuse.auto_agendar`: próximo horário livre da agenda (lista
`DRAMAMUSE_AUTO_AGENDAR_SLOTS`, padrão `08:30,21:00` BRT), via
`publicar_episodio(agendar=<ISO>)`, um episódio por horário, nunca E11–E16 nem id
com histórico de publicação. `DRAMAMUSE_AUTO_AGENDAR=0` volta a só gerar e
verificar; gate/verificação/journal/Buffer falhando não agenda, avisa em
`dramamuse-avisos` e sai com FALHA.

O capítulo diário pede uma autora, regras locais e um Jev. Abertura, coesão e nota compartilham no máximo duas correções.
Palavras e duração são referências editoriais; a aprovação julga a qualidade dos beats. A voz é medida logo depois
do TTS. A duração é orientativa e não para uma história aprovada. O áudio não é
acelerado para caber numa margem estreita. O alvo prático
pedido ao TTS é 63 s. Cerca de 60 s e 4,5–4,8 palavras/s são referência de pesquisa,
não taxa medida. Não houve teste de voz autorizado, então naturalidade nessa faixa
não está provada.

`RegrasRoteiro` (`en-folclore-2026-11-15`) é a única cópia de palavras (270–290) e
duração. O recibo Jev amarra o roteiro cru, essa versão, o design e a continuidade.
O painel de três juízes não escolhe o capítulo e não substitui o recibo. `auto_proximo.rodar`
marca somente `proximo`, sem juízes nem reescrita. Um `--verificar` repetido com o mesmo inventário,
contrato e política devolve o recibo sem repetir a verificação. O OCR foi retirado
por decisão explícita do Jarvis: texto e legibilidade nos pixels ficam registrados
como não medidos, sem substituir as checagens de ASS/SRT, áudio e integridade. Detalhe em
`docs/fluxo-editorial.md`.

Pesquisa de títulos e juízes visuais de imagens/capas saem do caminho diário.
As ferramentas de análise separada permanecem. A retirada vale para o pipeline e
para o wrapper versionado. Ela só chega à produção pelo deploy.

O pedido pede o callback depois da primeira frase. A medida de `checar_coesao` continua
na primeira cena inteira, para o corpus já escrito não reprovar. Roteiro aprovado
literal preserva suas falas; palavras e duração não bloqueiam a avaliação de qualidade.

### Fábrica e corpus históricos (fora do job diário)

O roteiro passou a ser o **passo 1** da fábrica, com o render como passo 2. A
temporada inteira (o tamanho vem da config; S01 = 30) é escrita e aprovada por
gates determinísticos **antes** de qualquer TTS, imagem ou render:

- `juizes.py`: juiz por episódio (gancho 3 s via `abertura.checar_abertura`,
  reviravolta, open loop, 106–157 palavras, 6–8 cenas, loop fim→início,
  frases-robô proibidas, desvio de tamanho de frase, PROIBIDOS EN), ligação entre
  episódios (`julgar_ligacao`) e arco contra `docs/canal-en/S01.json`
  (`julgar_arco`, com `RevisorLocal`; `RevisorLLM` só levanta `RecusaRede`).
- `originalidade.py`: 8-gramas com conteúdo repetidos entre episódios e QA de
  imagem mensurável (mãos/rostos ficam `NOT_MEASURED` sem modelo de visão).
- `fabrica_roteiros.py`: falas autoradas episódio por episódio (E17–E30), sem molde;
  `fabrica.py` empacota, roda os juízes de lote (`desfecho_repetido`/`esqueleto_repetido`),
  faz a reescrita limitada (3 tentativas), grava o alerta Slack em dry-run
  (`alerta_slack.py`, `enviar` só com `permitir_envio=True`) e tem `buscar_e_planejar`
  (job das 18:00).
- CLI: `--escrever-temporada --dry-run --de N --ate N --saida DIR` grava
  `roteiros/`, `notas-gates.md` e `arco.md`; `--amostra-frame0 DIR` gera um clip de
  ~1 s com a capa queimada no frame 0 e extrai `frame0.png`.

Decisões travadas: E11–E16 são conjunto congelado (não se escreve, regera nem
republica); o lote padrão e o job das 18:00 continuam a partir do E17; classe
`no_ar`/`agendado` é recusada. O
roteiro dos gates mora na seção `## Roteiro dos gates` da pasta da temporada e é
**ignorado** por `temporada.roteiro_aprovado`: aprovação pelos gates não é
aprovação do Jarvis, e publicar continua manual (`--publicar` +
`verificacao.json`), exceto o agendamento do episódio do dia que o próprio job
gerou e verificou. A capa com o texto do gancho é queimada **nos primeiros 0,5 s** (`capa.CAPA_INICIO_S`) do
`short.mp4` (`pipeline._queimar_capa_no_frame0` → `capa.queimar_no_frame0`); nenhuma
cena recebe o Dialogue `Gancho` e a cartela final saiu do fluxo do pipeline. O job
das 18:00 está no repo e **não** está instalado.

## Histórico

O histórico (migração de produção de setembro/2026, decisões do canal EN, incidentes e
números) fica no segundo-cérebro, no diário e nas páginas do projeto. Este arquivo
descreveu estado volátil até 2026-10-10; parou porque duas fontes do mesmo estado
acabam divergindo e a versão errada vira instrução.

## Provedores de imagem

Com `RUNWARE_API_KEY`, `minimax.gerar_imagem` tenta Runware FLUX.2 [klein] 9B
(`runware:400@2`) e 4B (`runware:400@4`), depois MiniMax se configurado.
Sem Runware, mantém MiniMax → Pixabay. `--verificar` aceita `runware` e `minimax`
no manifesto; Pixabay/placeholder continuam reprovados. As requisições Runware
usam o mesmo orçamento e a mesma redação de segredos dos demais provedores.

## Retomar imagens após recusa da Runware

`concurrentRequestLimitExceeded` com HTTP 400 é reserva temporária no provedor:
a inferência espera 5s/15s, no máximo três tentativas com o mesmo UUID/modelo,
e termina sem fallback se a reserva persistir. Não significa saldo total zerado.
O saldo se consulta por `accountManagement/getDetails`; essa resposta não informa
quanto ainda está reservado.

A recuperação registra origem e SHA-256 por imagem concluída em `recuperacao.json`.
A retomada só reutiliza o arquivo quando esse recibo confere; arquivo sem recibo
não é considerado pago/confiável por existir no disco. O custo real e estimado
acumulado também fica no sidecar, incluindo falhas. Retomar não zera o custo nem
aumenta o teto anterior. O recibo Jev válido do avulso também é reutilizado.


### Sobrecarga HTTP 429 e teto de recuperação

`429 serviceOverloaded` permite seis envios da mesma tarefa/modelo, com pausas
5, 15, 30, 60 e 60 segundos. A sexta recusa encerra essa execução sem fallback.
A espera total programada é 170 segundos, além da latência HTTP. Erros de chave,
saldo e outros códigos não entram nessa espera. O limite de concorrência HTTP 400
continua com três envios. Cada envio consome a reserva normal de requests.

A etapa de imagens admite seis falhas acumuladas e as outras etapas duas; a
retentativa acontece no mesmo job (espera de 60 s para imagens e 30 s para TTS),
não só na retomada do dia seguinte. São dois limites distintos: envios por
inferência e falhas da etapa. Na primeira leitura de um sidecar v1, o teto antigo de duas falhas de imagens
passa a seis, preservando as tentativas já usadas e liberando o esgotamento apenas
se ainda houver saldo de tentativas. A política v2 não reabre após a sexta falha.
Tetos personalizados permanecem. Roteiro, voz, imagens comprovadas e custos são
reutilizados pelas mesmas regras anteriores. Tetos de requests e dólares não sobem.
