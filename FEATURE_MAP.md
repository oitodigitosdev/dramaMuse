# Mapa do fluxo atual — avulsos em xilogravura

`dramamuse --out out` cria uma história independente com identificador diário.
`--tema "premissa"` escolhe a ideia; `--avulso arquivo.md` importa um roteiro pronto.
Nenhuma dessas entradas consulta a temporada. O perfil técnico é `en_folclore`.

| Etapa | Dono | Artefato / prova |
|---|---|---|
| Identidade independente | `avulsos.py`, `cli.py` | `avulso-AAAA-MM-DD`, sem campos de temporada |
| Autoria Hydrogen medium | `llm.py`, `gasto_gemini.py`, `llm_prompt.py`, `contrato.py` | `roteiro.json`; template de beats, prosa e anti-IA; uso de tokens em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` |
| Regras locais e Jev, até duas correções | `pipeline.py`, `temas.py` | recibo vinculado ao roteiro, regras e design |
| Crédito antes de gastar mídia | `musica.py` | crédito completo e prova de direitos |
| Voz medida antes das imagens | `tts.py`, `tts_gemini.py` | áudio, marcas e duração flexível |
| Xilogravura preto/off-white/vermelho | `estilo_xilogravura.py`, `pipeline.py`, `minimax.py` | 12–16 imagens Runware; sem elenco da série automático |
| Karaokê, movimento e capa no frame 0 | `subs.py`, `render.py`, `capa.py` | `short.mp4`, SRT/ASS |
| Verificação offline, sem OCR | `verificar.py`, `audiovisual.py`, `artifacts.py` | recibo e prova; avisos NOT_MEASURED explícitos |
| Retomada sem refazer mídia compatível | `recuperacao.py`, `custo.py` | hashes e orçamento acumulado |
| Job diário em dois turnos | `scripts/dramamuse-job-en.sh` (`manha`/`noite`), alias `dramamuse-job-2030-en.sh` no turno `noite` | gera/verifica, sem temporada, e agenda o avulso do turno |
| Coleta diária | `scripts/dramamuse-coleta.sh` | `--coletar-virais --limite 6`, lock próprio |
| Publicação | `publicar.py`, `auto_agendar.py` | exige recibo vigente; o job agenda o avulso do turno, o resto é manual |

Temporada, cânone e fábrica permanecem como ferramentas históricas/calibração.
Não selecionam os vídeos novos. Detalhe ativo: [fluxo-editorial.md](docs/fluxo-editorial.md).

---

## Mapa histórico da série e ferramentas de acervo

As seções abaixo descrevem versões anteriores e ferramentas de acervo. Não
substituem as entradas e o padrão atuais acima.

# Mapa de features

Referência rápida: o que cada parte faz, onde mora, o que deixa na pasta do
episódio (`out/<slug>/`) e como conferir. Variáveis de ambiente só por nome;
os valores ficam no `.env` e em `chaves`, fora do git.

## Pipeline de um episódio

`dramamuse --out out` gera o proximo capitulo da serie (um por execucao; a fila
avulsa nao existe mais) e roda em ordem:

| Etapa | Arquivos | Artefatos | Fallback | Como conferir |
|---|---|---|---|---|
| Roteiro (Gemini 4 Hydrogen medium; fallback GPT-6.2-Sol medium via login do Codex CLI) | `llm.py`, `gasto_gemini.py`, `llm_prompt.py`, `contrato.py`, `temporada.py`, `seriado.py` | `roteiro.json`; uso do Gemini em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` | roteiro modelo EN: **só `--dry-run`** | `--verificar`: cenas, palavras, `titulo_post`; coesao do seriado no pipeline |
| Voz (EN: Gemini com fallback edge; PT interno: edge-tts, `pt-BR-AntonioNeural`), logo após o roteiro | `tts.py`, `tts_gemini.py`, `pipeline.narrar` | `fala-NN.mp3`/`fala-NN.wav`, `narracao.mp3`; duração no `manifesto.json` | EN mede a voz antes das imagens, com duração orientativa e sem reescrita só por tempo; silêncio estimado: **só `--dry-run`** | `--verificar`: arquivos, duracao |
| Imagens (Runware/MiniMax) | `minimax.py`, `pixabay.py` | `cena-NN.png` / `imagem-NN.png` (Runware 768x1344; MiniMax 720x1280) | Runware 9B → 4B → MiniMax; Pixabay gera, mas **não publica**; placeholder escuro: **só `--dry-run`** | `--verificar`: imagens |
| Legendas por largura medida, até duas linhas e quatro palavras por linha | `subs.py` | `legendas.srt`, `legendas.ass` (karaokê) | nenhum | `--verificar`: legendas_queimadas, fim_legenda |
| Trilha (humor do roteiro e biblioteca preparada separadamente) | `musica.py`, `musica/` | faixa no mix, crédito no `post.md` | sem faixa: gera só narração, mas **não publica** | crédito (autor + fonte + licença) validado **antes** de TTS/imagem; `--verificar`: trilha, credito; a biblioteca versionada é coberta por teste |
| Render (Ken Burns, ducking, legenda queimada, loudnorm -14, capa no frame 0) | `render.py`, `capa.py` | `short.mp4` 1080x1920 30fps; `capa.jpg` 1080x1920 | nenhum: falha do libass aborta | `--verificar`: resolucao, fps, codecs, audio_hz (48000), faststart, loudness |
| Post | `pipeline.py` | `post.md`, `manifesto.json` (origem das imagens, humor, faixa, crédito) | nenhum | abrir `post.md` |
| Verificação | `verificar.py`, `contrato.py`, `temas.py` | `verificacao.json`, `prova.jpg` | nenhum | `dramamuse --verificar out/<slug>` (código 1 = reprovado); episódio EN exige recibo Jev vigente, aprovado no corte (inclusive modelado), e id `s01eNN` (`recibo_jev`, `modo_episodio`). O painel de 3 juízes não substitui o recibo. Título/capa só no frame 0 (`titulo_fora_do_frame0`, `gancho_tela`). Sem OCR; texto nos pixels não é medido. Recibo igual reutiliza a verificação |
| Publicação (Cloudinary/S3 + Buffer) | `publicar.py`, `host_cloudinary.py`, `host_s3.py` | posts no YouTube/Instagram/TikTok, `publicacao.json` | nenhum: ID ausente, não listado, de outro serviço ou desconectado aborta; plataforma que falha dá código 1 | log `Buffer[<servico>] canal <nome> (<id>) post <id>` |
| Agenda automática do job | `auto_agendar.py`, `aviso.py` | `publicacao.json` com `dueAt` no próximo horário livre (padrão 08:30/21:00 BRT) | nenhum: horário ocupado, E11–E16, E20, histórico, journal ilegível ou `--verificar` reprovado não agenda (aviso + FALHA); o `--verificar` roda de novo dentro do `agendar` | `python -m dramamuse.auto_agendar --dry-run --episodio <id>` imprime `AGENDARIA <id> <ISO>` (ou recusa congelado/E20) |

Flags: `--dry-run` (sem rede, nunca publicável), `--reaproveitar`
(só pipeline interno PT; o EN recusa), `--musica <mp3>`, `--voz`, `--limite N`
(ignorado na geração EN, que sempre gera um capítulo), `--escrever-temporada
--dry-run --de N --ate N --saida DIR` (fábrica de roteiro, passo 1: escreve o
lote e roda os gates, sem LLM, imagem ou publicação) e `--amostra-frame0 DIR`
(clip de ~1 s com a capa queimada no frame 0). `--conferir-molde ARQ
[--raiz-transcricoes DIR]` recusa molde dos concorrentes sem a transcrição de
cada vídeo baixado (`molde.py`; não escreve no segundo-cérebro).

A CI executa as regressões e os renders lentos no Instabox (`instabox-medium`).
Workflow em `.github/workflows/offline.yml`; conferência em
[CI no Instabox](DEPLOY.md#ci-no-instabox).

## Fábrica de roteiro (passo 1, antes do render)

O roteiro é o **passo 1** da temporada: o lote inteiro (o tamanho vem da config; S01
= 30) é escrito e aprovado por gates determinísticos **antes** de qualquer TTS,
imagem ou render. Nada aqui chama LLM de rede, gerador de imagem, Cloudinary ou
Buffer.

| Etapa | Arquivos | Artefatos | Como conferir |
|---|---|---|---|
| Corpus histórico autorado (EN, 1ª pessoa, 7 cenas, 106–157 palavras, 2 imagens/cena, sem molde de frases) | `fabrica_roteiros.py`; `fabrica._escrever_episodio` só empacota | `roteiros/s01eNN.json` e `.md` (`## Roteiro dos gates`) | `--escrever-temporada --dry-run` |
| Juiz por episódio (gancho 3 s, reviravolta, open loop, métricas, sensação humana, narrativa, PROIBIDOS EN) | `juizes.py` (`julgar_episodio`) | `notas-gates.md` | tabela com PASS/FALHA por coluna |
| Ligação entre episódios | `juizes.julgar_ligacao` | idem (`ligacao`) | a 1ª fala de E(n+1) retoma `gancho_proximo` de E(n) |
| Arco contra `docs/canal-en/S01.json` | `juizes.julgar_arco`, `RevisorLocal` | `arco.md` (`revisor: local`) | criatura/estrutura/local por `n`, janelas 2/3/5, fecho só no E30 |
| Anti fábrica-robô | `originalidade.checar_lote` (8-gramas), `originalidade.qa_imagem` | `notas-gates.md` | 8-grama com conteúdo repetido reprova; mãos/rostos = `NOT_MEASURED` |
| Anti molde (desfecho/esqueleto) | `juizes.desfecho_repetido`, `juizes.esqueleto_repetido` | colunas `desfecho`/`esqueleto` em `notas-gates.md` | ≤2 reviravoltas de identidade (voz do narrador só no E30); mesma frase normalizada em 3+ episódios reprova |
| Reescrita limitada | `fabrica._corrigir` | `alertas/slack-s01eNN.json` na 3ª falha | 3 tentativas (2 reescritas locais); falha não avança e não é engolida |
| Juízes LLM (opt-in) | `juizes_llm.py` (gancho/reviravolta/loop/autenticidade + arco; reescrita guiada) | `alertas/slack-*.json` na falha | só com `com_juizes_llm=True` ou `DRAMAMUSE_JUIZES_LLM=1`; desligado não chama modelo |

Decisões travadas: **E11–E16** (no ar) são conjunto congelado — a fábrica recusa
escrever, regerar e republicar; o lote padrão e o job das 18:00 continuam a
partir do E17; qualquer id com classe `no_ar` ou `agendado` também é recusado.

A seção `## Roteiro dos gates` é lida por `fabrica.roteiro_dos_gates` e **ignorada**
por `temporada.roteiro_aprovado` (o título não começa com "roteiro en"): roteiro
aprovado pelos gates não é aprovação do Jarvis. Publicação continua no caminho de
sempre (`publicar.py`, `--publicar`, `verificacao.json`).

Cada episódio tem falas autoradas em `fabrica_roteiros.py` (nada de molde com o nome
trocado): a primeira tentativa já passa nos gates, `_corrigir` só encurta frase longa ou
corta excesso de palavras e nunca recria template.

Anexar a seção num arquivo de episódio (`fabrica.anexar_secao_gates`) só acrescenta
no fim: a linha `Status:` fica byte-idêntica.


## Publicação

`--publicar --episodio <pasta> [--canais <subconjunto do perfil>] [--agendar ISO8601 | --rascunho] [--video-url URL]`.
Nao gera: sem `short.mp4` ja na pasta, recusa e nao chama o gerador. Antes do Buffer, o episodio passa pelo `--verificar`; reprovado imprime
`FALHA verificar: <pasta>: <motivos>` e sai com código 1. `publicar.py` também
recusa sozinho sem `verificacao.json` com `ok=true` e sha256 igual ao do
`short.mp4` atual. Não há flag para pular.

Canal só por ID, conferido na org antes do upload; o mp4 sobe pelo host de
`DRAMAMUSE_HOST` — `cloudinary` (padrão) ou `s3`; qualquer outro valor aborta
antes do upload. `cloudinary` usa `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`,
`CLOUDINARY_API_SECRET` e `DRAMAMUSE_CLOUDINARY_TIMEOUT_S` (padrão 600); `s3`
usa `DRAMAMUSE_S3_BUCKET`, `DRAMAMUSE_S3_REGION`, `DRAMAMUSE_S3_ACCESS_KEY_ID`,
`DRAMAMUSE_S3_SECRET_ACCESS_KEY` (opcionais `DRAMAMUSE_S3_SESSION_TOKEN`,
`DRAMAMUSE_S3_PREFIX`, `DRAMAMUSE_S3_TIMEOUT_S`) e exige o extra `s3`. O upload
confere bytes, versão e SHA-256 da mídia servida antes de qualquer post; posts
criados ficam em `publicacao.json` e uma nova tentativa com o mesmo `short.mp4`
só cria o que faltou. Outras variáveis: `DRAMAMUSE_PERFIL`, `BUFFER_API_KEY`,
`BUFFER_CHANNEL_YOUTUBE`, `BUFFER_CHANNEL_INSTAGRAM`, `BUFFER_CHANNEL_TIKTOK`,
`BUFFER_ORG` (obrigatória com mais de uma org).

## Perfis

`contrato.py` tem `pt_40s` (38-42s, 5-7 cenas, `cena-NN.png`) e `en_folclore`
(duração orientativa próxima de 60s, 6-8 cenas, 270-290 palavras, 12-16 imagens `imagem-NN.png` distintas
por sha256 e 12 tomadas no mínimo, com teto ajustado à voz medida de 1,8-6s com média ≤4,5s e ≥4 movimentos sem repetir
em seguida; uma imagem pode voltar em outra tomada só com outro movimento. As
tomadas `[{imagem, duracao_s, movimento}]` vêm do `manifesto.json`). O
`--verificar` usa o perfil do manifesto (episódios antigos: `DRAMAMUSE_PERFIL`).
Na geração, o CLI usa `en_folclore` quando `DRAMAMUSE_PERFIL` está ausente;
`pt_40s` explícito é forma legada e sai com "forma legada removida". O perfil EN
tem SYSTEM/prompt próprios em `llm.py` (JSON com 2 imagens por cena e PROIBIDOS
EN), TTS Gemini com fallback edge e o portão de coesão do seriado.

### Gancho dos 3 s (EN, opcional por episódio)

Na `### Cena 1` do roteiro aprovado no segundo cérebro, fora da tabela EN | PT, duas
linhas opcionais (lidas por `temporada.roteiro_aprovado`, campos `texto_tela` e
`imagem_frame0` de `RoteiroAprovado`):

```
Texto na tela: `NEVER TAKE A DYING WOMAN'S TAPE`
Imagem do frame 0: `cinematic dark horror, ... (prompt EN da imagem)`
```

- `Imagem do frame 0`: `pipeline._travar_aprovado` põe o prompt como `cenas[0].imagens[0]`
  (vira `imagem-01.png`, a 1ª tomada de `render.planejar_tomadas` = frame 0).
- `Texto na tela`: vira `capa.jpg` (`capa.capa_do_gancho`) e o pipeline queima essa capa
  **só no frame 0** do `short.mp4` (`capa.queimar_no_frame0`). Nenhuma cena recebe o
  Dialogue `Gancho`: do frame 1 em diante a cena 1 fica limpa. `roteiro.json` guarda
  `gancho_tela` (o texto serve à capa). A cartela final (`capa.cartela_final`) não entra
  mais no fluxo do short.
- Sem as linhas: o aprovado manda na tela — um `gancho_tela` que o LLM mandou é
  descartado; a capa cai para o título do episódio.
- Roteiro novo do LLM passa pelos checks locais e Jev antes da mídia.
  Gancho e beats são avaliados pela rubrica compartilhada; abertura e coesão
  entram no mesmo orçamento de até duas correções. Tamanho é referência.
- Sempre no EN: a 1ª fala do Gemini (`fala-01.wav`) perde o silêncio inicial
  (`tts.cortar_silencio_inicial`, fica 50 ms); a trilha entra com fade de 0,15 s.
- `--verificar` (EN): `primeira_fala` ≤ 0,35 s (mede `fala-01`; dry-run não mede);
  `gancho_tela` (só com o campo) **reprova** evento `Gancho` no ASS ou o texto do gancho
  estático depois do frame 0 (o texto grande existe só na capa; a fala em karaokê
  pode coincidir com o título);
  `abertura` confere fala inicial e ausência de moldura; o Jev julga o gancho.
  Os antigos limites de 10/6 palavras não são gates. `brilho_frame0` > 20 é aviso.

### Contexto da temporada (EN)

`temporada.contexto()` monta o contexto do roteiro EN com `SEASON BIBLE`
(o `README.md` da própria pasta da temporada), `EPISODE PLAN` (a ficha `n` do episódio em
`docs/canal-en/S01.json`; `DRAMAMUSE_PLANO_TEMPORADA` aponta outro arquivo), `AIRED SO FAR`
(resumo compacto de tudo com status `no_ar`/`agendado`/`feito`; `em_andamento` só como
"do not repeat"; até 1500 caracteres por episódio), `CONTINUITY FACTS` (arquivo do episódio
anterior), `DRAFT OUTLINE` (arquivo do episódio), `HOOK RULES (first 5 seconds)`
(`abertura.REGRAS_GANCHO`: evento impossível autossuficiente, protagonista,
risco, ameaça sensorial e escalada) e `SERIAL RULES (next chapter of the series)`
(`seriado.REGRAS_SERIADO`: mesmo caminhoneiro/cabine/gravador, primeira fala no
último gancho falado, exatamente um fio aberto avançado, última fala é o gancho
do próximo, sem resolver a temporada nem repetir episódio no ar) + o pedido dos
campos JSON de topo `abre_do_anterior`, `fio_que_avanca` e `gancho_proximo`, e,
no fim, `CHARACTERS AND ARCS (canon.md)` (o canône da pasta: personagens, arcos,
estado e gancho final). Plano, biblia ou canône ausentes viram aviso no próprio
contexto, sem derrubar a geração. O texto exato do pedido fica em
`continuidade.txt` na pasta do episódio; `roteiro.json` ganha
`fonte_continuidade: "temporada"` e, se faltar, um `gancho_tela` curto
do `Gancho final` do canône/anterior.

O próximo episódio EN sai da pasta da temporada (`canon.md` + `sNNeNN.md`);
`temas.txt` não escolhe episódio, e `--abastecer-temas`/`DRAMAMUSE_PERFIL=pt_40s`
na geração saem com `forma legada removida`. A chamada HTTP do roteiro retenta só
falha transitória (timeout, 5xx, 429) com backoff 1s/2s; contrato, `--verificar`
reprovado e recusa da temporada não retentam e não publicam — viram alerta JSON
local em `alertas/` (`alerta.py`, sem rede e sem Buffer/Cloudinary).

## Seriado e formas legadas

A geração diária escreve só o próximo capítulo (`Status: proximo`), com o
anterior como fato de continuidade. O roteiro novo do LLM passa, antes do Jev,
por `abertura.checar_abertura` e `seriado.checar_coesao` (tokens da cauda do
anterior em `abre_do_anterior`, que a primeira fala cobre; `fio_que_avanca` com
≥3 palavras; tokens da última fala em `gancho_proximo`, que a última frase da
última fala cobre; cada cobertura com ≥ `max(2, ceil(0.6 × tokens distintivos
do campo))`). Cada portão tem até 3 tentativas; `--dry-run` e roteiro aprovado
literal não passam por eles.

`--abastecer-temas` e a fila `temas.txt` foram removidos da porta de entrada
(`cli.py` sai com "forma legada removida", sem chamar `temas.abastecer`; com
`DRAMAMUSE_PERFIL=pt_40s` explícito na geração, idem). A geração de tema solto
(`temas.abastecer`, `gerar_candidatos`, `avaliar`) foi apagada do módulo, junto
com o teste que a cobria; não há mais comando de CLI para tema avulso.

## Variáveis de ambiente

`GEMINI_API_KEY` (Hydrogen medium) e o login do Codex CLI em
`~/.codex/auth.json` (ou `CODEX_HOME/auth.json`; GPT-6.2-Sol medium, só leitura),
`DRAMAMUSE_LLM_BASE`, `DRAMAMUSE_LLM_MODEL`,
`DRAMAMUSE_LLM_EFFORT` (off/low/medium/high/max, padrão medium) e `DRAMAMUSE_LLM_MAX_TOKENS`
para o roteiro; `RUNWARE_API_KEY`, `RUNWARE_MODEL`, `RUNWARE_FALLBACK_MODEL`,
`RUNWARE_BASE`, `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`PIXABAY_API_KEY` (ou linha `pixabay=` em `chaves`), `TYPESAFE_API_KEY`,
`TYPESAFE_BASE`, `TYPESAFE_MODELO`, mais as da publicação acima. Sem a credencial
do roteiro ou uma chave de imagens (`RUNWARE_API_KEY` ou `MINIMAX_API_KEY`) fora do `--dry-run`, o episódio aborta.

## Job em dois turnos (VPS)

O canal EN roda `dramamuse-job-en.sh manha` às 05:30 BRT (cron `30 8 * * *` UTC) e
`dramamuse-job-en.sh noite` às 18:00 BRT (cron `0 21 * * *` UTC);
`/root/hermes-work/dramamuse-job-2030-en.sh` é o alias do turno `noite`, mantendo
o caminho que o cron atual usa. A coleta diária roda às 04:40 BRT (cron
`40 7 * * *` UTC). As linhas estão em `scripts/cron-dramamuse.txt`; o arquivo não
instala nada. Não lê `temas.txt`. Não altere o crontab. Deploy e migração em
`DEPLOY.md` (`scripts/deploy.sh`: só troca de versão com pytest verde).

Cada turno fixa `avulso-AAAA-MM-DD-<turno>` no início e, desde 2026-10-06, gera e
verifica; desde a OIT-64 também **agenda** o episódio aprovado: depois do
`--verificar` ok, `dramamuse.auto_agendar` chama
`publicar_episodio(pasta, agendar=<ISO>)` para o próximo horário livre da agenda
(padrão 08:30/21:00 BRT, um episódio por horário). Qualquer outra publicação
(outro episódio, rascunho, `--publicar` à mão) continua sendo passo separado com
o "pode ir para o ar" do Jarvis.

`scripts/job_diario.sh` não é esse slot e não roda mais: ele sai no início com
`exit 1` e "forma legada removida", apontando para
`/root/hermes-work/dramamuse-job-2030-en.sh`. Não lê `temas.txt`.

Conferir: `tail out/job.log`, `tail out/coleta.log` e o `verificacao.json` do
episódio do turno.

### Auto proximo (a fila não para sem humano)

Sem nenhum `Status: proximo` na pasta da temporada, o seletor do job chama
`dramamuse.auto_proximo` antes de desistir (`dramamuse.auto_proximo.rodar`):

- escolhe o **menor** episódio `nao-produzido` depois do último produzido/no ar
  (status terminal em algum arquivo ou geração entregue em `out/`:
  `temporada.json` + `short.mp4`) que tenha roteiro na seção
  `## Roteiro dos gates` do próprio arquivo ou em `DRAMAMUSE_ROTEIROS`
  (padrão `/root/work/prova-temporada/roteiros`);
- E11–E16 (no ar) e qualquer id com `publicacao.json`/`publicacao-tentativa.json`
  nunca são escolhidos;
- marca somente a linha `Status:` como `proximo`, preservando as falas e a seção
  dos gates. Não consulta modelos nem aprova o roteiro;
- a geração normal segue na mesma execução. Autora, regras locais e Jev aplicam
  o contrato atual antes de qualquer mídia. Pareceres antigos não substituem o
  recibo Jev. Roteiro aprovado literal fora do contrato é recusado sem reescrita;
- registra a seleção no cérebro quando o commit está habilitado. A seleção não
  significa aprovação editorial e não publica.

`DRAMAMUSE_AUTO_PROXIMO=0` desliga (volta ao `PULADO … NADA_A_GERAR`). Com
`DRAMAMUSE_EN_DRY=1` o seletor imprime `AUTO_PROXIMO_DRY <id> fonte=…` e sai: sem
LLM, sem escrita, sem geração. O auto próximo em si não publica: sem Buffer, sem
Cloudinary, sem MiniMax e sem `publicacao.json`.

Conferir: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_auto_proximo.py tests/test_sem_retrabalho.py`.

### Auto agendar (o episódio aprovado entra na agenda)

Depois do `--verificar` ok, o job chama `dramamuse.auto_agendar <pasta>`:

- o horário é o **próximo horário livre**: os horários ocupados saem dos journals
  `out/*/publicacao.json` (`intencao.schedule`, `dueAt` dos posts e `agendamento`),
  então **nunca há dois episódios no mesmo horário**; só conta o horário que ainda
  der a margem de 30 min do Buffer a partir de agora (padrão 08:30/21:00 BRT,
  `DRAMAMUSE_AUTO_AGENDAR_SLOTS` troca a lista; formato `HH:MM` separado por
  vírgula, valor inválido recusa);
- o agendamento é `publicar.publicar_episodio(pasta, agendar=<ISO>)`, o mesmo
  caminho da CLI (journal + Cloudinary + Buffer; upload dentro de
  `custo.execucao`, como na CLI);
- o `--verificar` roda **de novo dentro do `agendar`** (mesmo código da CLI):
  reprovou, avisa e não publica; a trava dos juízes é obrigatória e não pode
  ser desligada por variável de ambiente;
- não agenda sem `verificacao.json` aprovado, nem E11–E16 nem E20 (todos no ar),
  nem episódio com `publicacao.json`/`publicacao-tentativa.json` (histórico);
  journal ilegível bloqueia (sem saber os horários, não dá para prometer um por horário);
- falhou (gate, verificação, journal, Buffer): nada é agendado, o job avisa em
  `dramamuse-avisos` (`/root/hermes-work/rotinas-vps/avisar.sh`) e sai com FALHA;
- `DRAMAMUSE_AUTO_AGENDAR=0` desliga (volta a só gerar e verificar);
  `DRAMAMUSE_EN_DRY=1` imprime `AGENDARIA <id> <ISO>` sem LLM, upload ou Buffer.

Conferir: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_auto_agendar.py`.

## Job das 18:00 (proposta no repo, NÃO instalado)

`scripts/dramamuse-job-1800-en.sh` não é cron e não deve ser instalado sem
autorização separada: não mexe em agendador, não renderiza, não publica e não chama
MiniMax/Cloudinary/Buffer. Ele só **busca** o roteiro já aprovado pelos gates na
pasta da temporada (`## Roteiro dos gates`), copia com `aprovado_jarvis: false` e
`aprovado_pelos_gates: true`, grava `plano-imagens.json` (2 prompts por cena, sem
gerar imagem) e a capa local (`capa.jpg`, Pillow) via
`fabrica.buscar_e_planejar`. Não cria `publicacao.json` e recusa destino em
`/projetos` e `/root/dramaMuse`. O render continua sendo o job das 18:00.

Conferir: rodar o script com `DRAMAMUSE_PLANO_DIR` num diretório de trabalho e ver
`roteiro.json`, `plano-imagens.json` e `capa.jpg`.

## Preview na tailnet

`python3 -m http.server <porta> --bind <ip-tailnet> --directory <pasta-do-episodio>`
nas portas 8899 e 8900, só no IP da tailnet (nada público). Conferir: abrir
`http://<ip-tailnet>:8900/short.mp4` e `prova.jpg` do notebook.

## Lane local no desktop

`scripts/dramamuse_lane.py` instala `dramamuse-lane` (`preparar`, `doctor`, `run`, `status`, `abrir`). O processo do job continua sendo o pin da VPS e o wrapper vivo. Estado e mídia ficam fora do repo. Detalhe em `docs/LANE_LOCAL.md`.

## Testes

`pytest -q`: tudo offline. Os testes do `--verificar` geram mídia real com
ffmpeg (sem ffprobe mockado).

## Instalação, deploy e verificação operacional

| Superfície | Artefato | Verificação |
|---|---|---|
| Instalação congelada | `uv.lock`, `.venv` própria | `uv lock --check`, `uv sync --frozen --extra test`, `dramamuse --help` |
| Deploy transacional | `scripts/deploy.sh`, releases isoladas e link ativo | `tests/test_deploy.py`, remoto Git local, falhas de instalação e healthcheck |
| Configuração operacional | `.env`, `chaves`, alterações locais em `llm.py` | fixtures conferem bytes e recusa de checkout sujo antes da instalação |
| Wrappers EN | `scripts/dramamuse-job-en.sh`, `scripts/dramamuse-coleta.sh` e o alias `scripts/dramamuse-job-2030-en.sh`, modo 100755 | `tests/test_wrapper_2030.py`, `tests/test_auto_agendar.py`, `tests/test_cron_2030.py` |
| CI sem rede nos testes | `.github/workflows/offline.yml` | instalação congelada, FFmpeg, CLI real, `unshare --net` e suíte completa |

Provas em fixture não validam cron vivo, mídia real, APIs pagas ou publicação. O runbook operacional está em `DEPLOY.md`.
