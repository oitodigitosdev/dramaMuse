# Mapa de features

Referência rápida: o que cada parte faz, onde mora, o que deixa na pasta do
episódio (`out/<slug>/`) e como conferir. Variáveis de ambiente só por nome;
os valores ficam no `.env` e em `chaves`, fora do git.

## Pipeline de um episódio

`dramamuse --temas temas.txt --out out --limite 1` roda em ordem:

| Etapa | Arquivos | Artefatos | Fallback | Como conferir |
|---|---|---|---|---|
| Roteiro (DeepSeek V4.1 no provider Command Code) | `llm.py`, `contrato.py` | `roteiro.json` | roteiro modelo "quarto sete": **só `--dry-run`** | `--verificar`: cenas, palavras, `titulo_post` |
| Voz (edge-tts, `pt-BR-AntonioNeural`, base +10%), logo após o roteiro | `tts.py`, `pipeline.narrar` | `fala-NN.mp3`, `narracao.mp3`; rate e duração no `manifesto.json` | fora de 38-42s: rate de 0% a +20%, depois reescrita pelo LLM (3 tentativas); silêncio estimado: **só `--dry-run`** | `--verificar`: arquivos, duracao |
| Imagens (MiniMax) | `minimax.py`, `pixabay.py` | `cena-NN.png` (720x1280) | Pixabay: gera, mas **não publica**; placeholder escuro: **só `--dry-run`** | `--verificar`: imagens |
| Legendas por largura medida, até duas linhas e quatro palavras por linha | `subs.py` | `legendas.srt`, `legendas.ass` (karaokê) | nenhum | `--verificar`: legendas_queimadas, fim_legenda |
| Trilha (humor via Jev + incompetech) | `musica.py`, `musica/` | faixa no mix, crédito no `post.md` | sem faixa: gera só narração, mas **não publica** | crédito (autor + fonte + licença) validado **antes** de TTS/imagem; `--verificar`: trilha, credito; a biblioteca versionada é coberta por teste |
| Render (Ken Burns, ducking, legenda queimada, loudnorm -14) | `render.py` | `short.mp4` 1080x1920 30fps | nenhum: falha do libass aborta | `--verificar`: resolucao, fps, codecs, audio_hz (48000), faststart, loudness |
| Post | `pipeline.py` | `post.md`, `manifesto.json` (origem das imagens, humor, faixa, crédito) | nenhum | abrir `post.md` |
| Verificação | `verificar.py`, `contrato.py` | `verificacao.json`, `prova.jpg` | nenhum | `dramamuse --verificar out/<slug>` (código 1 = reprovado) |
| Publicação (Cloudinary/S3 + Buffer) | `publicar.py`, `host_cloudinary.py`, `host_s3.py` | posts no YouTube/Instagram/TikTok, `publicacao.json` | nenhum: ID ausente, não listado, de outro serviço ou desconectado aborta; plataforma que falha dá código 1 | log `Buffer[<servico>] canal <nome> (<id>) post <id>` |

Flags do lote: `--dry-run` (sem rede, nunca publicável), `--reaproveitar`
(reusa `roteiro.json` e `cena-*.png`; o roteiro precisa caber no contrato),
`--musica <mp3>`, `--voz`, `--limite N`.

## Publicação

`--publicar --episodio <pasta> [--canais <subconjunto do perfil>] [--agendar ISO8601 | --rascunho] [--video-url URL]`.
Nao gera: sem `short.mp4` ja na pasta, recusa e nao chama o lote. Antes do Buffer, o episodio passa pelo `--verificar`; reprovado imprime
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
(61-95s, 6-8 cenas, 150-230 palavras, 12-16 imagens `imagem-NN.png` distintas
por sha256 e 12-22 tomadas de 1,8-6s com média ≤4,5s e ≥4 movimentos sem repetir
em seguida; uma imagem pode voltar em outra tomada só com outro movimento. As
tomadas `[{imagem, duracao_s, movimento}]` vêm do `manifesto.json`). O
`--verificar` usa o perfil do manifesto (episódios antigos: `DRAMAMUSE_PERFIL`,
padrão `pt_40s`). Com `DRAMAMUSE_PERFIL=en_folclore`, o `--dry-run` gera o episódio
no formato EN (roteiro modelo EN no `llm.py`, voz edge `en-US` de fallback, duas
imagens por cena e tomadas no render) e o `--verificar` confere. O roteiro EN real
(M3) já existe no `llm.py` (SYSTEM/prompt em inglês, JSON com 2 imagens por cena e
PROIBIDOS EN; testes offline em `tests/test_llm.py`), mas o TTS do perfil (M5) ainda
não entrou, então o CLI recusa `en_folclore` fora do `--dry-run`.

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
- `Texto na tela`: `subs.escrever_ass(..., gancho=(texto, fim_cena_1))` grava o estilo
  `Gancho` (Arial 84 bold, topo/centro, MarginV 260 ≈ 13,5% da altura, margens 100 px)
  e um evento de 0 s até o fim da cena 1. `roteiro.json` guarda `gancho_tela`.
- Sem as linhas: o aprovado manda na tela — um `gancho_tela` que o LLM mandou é
  descartado e o ASS fica como antes (episódios antigos iguais).
- Roteiro NOVO do LLM (sem aprovado): o contexto pede o campo JSON de topo `gancho_tela`
  (`"<on-screen hook text, max 6 words, uppercase>"`); `pipeline._normalizar_gancho_tela`
  converte string em `{"texto", "imagem_frame0"}` (frame 0 = descrição da 1ª imagem da cena 1)
  e dict fica como veio. Antes do Jev, `abertura.checar_abertura(..., exigir_gancho_tela=True)`
  reprova a abertura: até 2 reescritas (log `ABERTURA tentativa N recusada: ...`) e a 3ª
  falha para o episódio sem TTS nem imagem (`abertura reprovada 3x`).
- Sempre no EN: a 1ª fala do Gemini (`fala-01.wav`) perde o silêncio inicial
  (`tts.cortar_silencio_inicial`, fica 50 ms); a trilha entra com fade de 0,15 s.
- `--verificar` (EN): `primeira_fala` ≤ 0,35 s (mede `fala-01`; dry-run não mede);
  `gancho_tela` (só com o campo) exige o evento Gancho em 0 s com o texto;
  `abertura` exige a 1a frase das duas primeiras cenas ≤10 palavras, sem cenário/moldura
  e sem repetir o título, com `gancho_tela` ≤6 palavras (`abertura.checar_abertura`,
  sem exigir o campo: episódios antigos não quebram); `brilho_frame0` > 20 é só aviso,
  não reprova.

### Contexto da temporada (EN)

`temporada.contexto()` monta o contexto do roteiro EN com `SEASON BIBLE`
(o `README.md` da própria pasta da temporada), `EPISODE PLAN` (a ficha `n` do episódio em
`docs/canal-en/S01.json`; `DRAMAMUSE_PLANO_TEMPORADA` aponta outro arquivo), `AIRED SO FAR`
(resumo compacto de tudo com status `no_ar`/`agendado`/`feito`; `em_andamento` só como
"do not repeat"; até 1500 caracteres por episódio), `CONTINUITY FACTS` (arquivo do episódio
anterior), `DRAFT OUTLINE` (arquivo do episódio), `HOOK RULES (first 5 seconds)`
(`abertura.REGRAS_GANCHO` + o pedido do campo JSON de topo `gancho_tela`: 1a frase
≤10 palavras, conflito em 1a pessoa no momento mais intenso, 2a frase com prova estranha
concreta, lugar/região só depois de ~8 s, frame 0 no objeto/ameaça e texto na tela
≤6 palavras) e, no fim, `CHARACTERS AND ARCS (canon.md)` (o canône da pasta: personagens,
arcos, estado e gancho final). Plano, biblia ou canône ausentes viram aviso no próprio
contexto, sem derrubar a geração. O texto exato do pedido fica em `continuidade.txt` na
pasta do episódio; `roteiro.json` ganha `fonte_continuidade: "temporada"` e, se faltar,
o `gancho_tela` de até 6 palavras do `Gancho final` do canône/anterior.

O próximo episódio EN sai da pasta da temporada (`canon.md` + `sNNeNN.md`); `temas.txt`
não escolhe episódio, e `--abastecer-temas`/`DRAMAMUSE_PERFIL=pt_40s` na geração saem
com `forma legada removida`. A chamada HTTP do roteiro retenta só falha transitória
(timeout, 5xx, 429) com backoff 1s/2s; contrato, `--verificar` reprovado e recusa da
temporada não retentam e não publicam — viram alerta JSON local em `alertas/`
(`alerta.py`, sem rede e sem Buffer/Cloudinary).

## Fila de temas

Forma legada: `--abastecer-temas N` e a fila `temas.txt` não escolhem mais episódio;
o CLI sai na hora com `forma legada removida`. `temas.py` continua no repo para a
suíte que chama `temas.abastecer()` direto, mas o job não usa.

## Variáveis de ambiente

`COMMANDCODE_API_KEY` (ou `COMMAND_CODE_API_KEY`, ou o `apiKey` de
`~/.commandcode/auth.json`), `DRAMAMUSE_LLM_BASE`, `DRAMAMUSE_LLM_MODEL`,
`DRAMAMUSE_LLM_EFFORT` (off/low/high/max, padrão max) e `DRAMAMUSE_LLM_MAX_TOKENS`
para o roteiro; `META_API_KEY` (ou `MUSE`), `META_API_BASE`, `MUSE_SPARK_MODEL`
para o `--abastecer-temas`; `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`PIXABAY_API_KEY` (ou linha `pixabay=` em `chaves`), `TYPESAFE_API_KEY`,
`TYPESAFE_BASE`, `TYPESAFE_MODELO`, mais as da publicação acima. Sem a credencial
do roteiro ou `MINIMAX_API_KEY` fora do `--dry-run`, o episódio aborta.

## Job das 20:30 (VPS)

O cron `30 23 * * *` (20:30 BRT) roda `/root/hermes-work/dramamuse-job-2030-en.sh`.
Não lê `temas.txt`. Não altere o crontab. Deploy e migração em `DEPLOY.md`
(`scripts/deploy.sh`: só troca de versão com pytest verde).

Desde 2026-10-06 esse job **só gera**: roda o `dramamuse` sem `--publicar` e confere com `--verificar`; não toca Buffer nem cria `publicacao.json`. Publicar é passo separado, à mão, depois do "pode ir para o ar" do Jarvis (o vídeo EN passa por auditoria em PT antes). O PR #26 (separar publicar de gerar) segue aberto.

`scripts/job_diario.sh` não é esse slot. O que esse script antigo ainda faz, se alguém o chamar à mão:

1. fila vazia: sai sem fazer nada;
2. menos de 2 temas: chamava `--abastecer-temas 5`, forma removida (o CLI sai com
   `forma legada removida`);
3. gera 1 episódio, verifica e agenda no Buffer para 21h BRT;
4. só com sucesso move o tema para `temas_historico.txt` e tira da fila. Falha
   loga `FALHA: episodio nao publicado; tema mantido na fila` e o mesmo tema
   volta no dia seguinte.

Conferir: `tail out/job.log` e o `verificacao.json` do episódio do dia.

## Preview na tailnet

`python3 -m http.server <porta> --bind <ip-tailnet> --directory <pasta-do-episodio>`
nas portas 8899 e 8900, só no IP da tailnet (nada público). Conferir: abrir
`http://<ip-tailnet>:8900/short.mp4` e `prova.jpg` do notebook.

## Testes

`pytest -q`: tudo offline. Os testes do `--verificar` geram mídia real com
ffmpeg (sem ffprobe mockado).

## Instalação, deploy e verificação operacional

| Superfície | Artefato | Verificação |
|---|---|---|
| Instalação congelada | `uv.lock`, `.venv` própria | `uv lock --check`, `uv sync --frozen --extra test`, `dramamuse --help` |
| Deploy transacional | `scripts/deploy.sh`, releases isoladas e link ativo | `tests/test_deploy.py`, remoto Git local, falhas de instalação e healthcheck |
| Configuração operacional | `.env`, `chaves`, alterações locais em `llm.py` | fixtures conferem bytes e recusa de checkout sujo antes da instalação |
| Wrapper EN | `scripts/dramamuse-job-2030-en.sh`, modo 100755 | `tests/test_wrapper_2030.py`, `tests/test_cron_2030.py` |
| CI sem rede nos testes | `.github/workflows/offline.yml` | instalação congelada, FFmpeg, CLI real, `unshare --net` e suíte completa |

Provas em fixture não validam cron vivo, mídia real, APIs pagas ou publicação. O runbook operacional está em `DEPLOY.md`.
