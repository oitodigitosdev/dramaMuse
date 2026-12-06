# Mapa do fluxo atual — avulsos em xilogravura

`dramamuse --out out` cria uma história independente com identificador diário.
`--tema "premissa"` escolhe a ideia; `--avulso arquivo.md` importa um roteiro pronto;
`--modelar` gera a partir de um viral coletado. Nenhuma dessas entradas consulta
temporada, cânone ou fila de temas. O perfil técnico é `en_folclore`; o modelado usa
o contrato `en_modelado` e publica pelo canal EN.

| Etapa | Dono | Artefato / prova |
|---|---|---|
| Identidade independente | `avulsos.py`, `cli.py` | `avulso-AAAA-MM-DD`, sem campos de temporada |
| Autoria Hydrogen medium | `llm.py`, `gasto_gemini.py`, `llm_prompt.py`, `contrato.py` | `roteiro.json`; template de beats, prosa e anti-IA; uso de tokens em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` |
| Regras locais e Jev, até duas correções | `pipeline.py`, `temas.py` | recibo vinculado ao roteiro, regras e design |
| Crédito antes de gastar mídia | `musica.py` | crédito completo e prova de direitos |
| Voz medida antes das imagens | `tts.py`, `tts_gemini.py` | áudio, marcas e duração flexível |
| Xilogravura preto/off-white/vermelho | `estilo_xilogravura.py`, `pipeline.py`, `minimax.py` | 12–16 imagens Runware |
| Karaokê, movimento e capa no frame 0 | `subs.py`, `render.py`, `capa.py` | `short.mp4`, SRT/ASS |
| Verificação offline, sem OCR | `verificar.py`, `audiovisual.py`, `artifacts.py` | recibo e prova; avisos NOT_MEASURED explícitos |
| Retomada sem refazer mídia compatível | `recuperacao.py`, `custo.py` | hashes e orçamento acumulado |
| Job diário em dois turnos | `scripts/dramamuse-job-en.sh` (`manha`/`noite`), alias `dramamuse-job-2030-en.sh` no turno `noite` | gera/verifica, sem temporada, agenda o avulso do turno e até 1 avulso aprovado pendente |
| Coleta diária | `scripts/dramamuse-coleta.sh` | `--coletar-virais --limite 6`, lock próprio |
| Publicação | `publicar.py`, `auto_agendar.py`, `pendentes.py` | exige recibo vigente; o job agenda o avulso do turno e até 1 aprovado pendente (`pendentes.py`), o resto é manual |

Detalhe ativo: [fluxo-editorial.md](docs/fluxo-editorial.md).

---

## Pipeline de um episódio

`dramamuse --out out` gera um vídeo independente por execução e roda em ordem:

| Etapa | Arquivos | Artefatos | Fallback | Como conferir |
|---|---|---|---|---|
| Roteiro (Gemini 4 Hydrogen medium; fallback GPT-6.2-Sol medium via login do Codex CLI) | `llm.py`, `gasto_gemini.py`, `llm_prompt.py`, `contrato.py` | `roteiro.json`; uso do Gemini em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl` | roteiro modelo EN: **só `--dry-run`** | `--verificar`: cenas, `titulo_post` |
| Voz (EN: Gemini com fallback edge; PT interno: edge-tts, `pt-BR-AntonioNeural`), logo após o roteiro | `tts.py`, `tts_gemini.py`, `pipeline.narrar` | `fala-NN.mp3`/`fala-NN.wav`, `narracao.mp3`; duração no `manifesto.json` | EN mede a voz antes das imagens, com duração orientativa e sem reescrita só por tempo; silêncio estimado: **só `--dry-run`** | `--verificar`: arquivos, duracao |
| Imagens (Runware/MiniMax) | `minimax.py`, `pixabay.py` | `cena-NN.png` / `imagem-NN.png` (Runware 768x1344; MiniMax 720x1280) | Runware 9B → 4B → MiniMax; Pixabay gera, mas **não publica**; placeholder escuro: **só `--dry-run`** | `--verificar`: imagens |
| Gradação de cor (paleta preto/creme com acento vermelho, aplicada no render e na capa) | `gradacao.py` | cópia graduada em `/tmp`; o `imagem-NN.png` pago e o sha256 de `recuperacao.json` não mudam | `GRADACAO_ATIVA = False` desliga e o render volta à cor crua do provedor | `tests/test_gradacao.py` |
| Legendas por largura medida, até duas linhas e quatro palavras por linha | `subs.py` | `legendas.srt`, `legendas.ass` (karaokê) | nenhum | `--verificar`: legendas_queimadas, fim_legenda |
| Trilha (humor do roteiro e biblioteca preparada separadamente) | `musica.py`, `musica/` | faixa no mix, crédito no `post.md` | sem faixa: gera só narração, mas **não publica** | crédito (autor + fonte + licença) validado **antes** de TTS/imagem; `--verificar`: trilha, credito; a biblioteca versionada é coberta por teste |
| Post | `pipeline.py` | `post.md` | nenhum | abrir `post.md` |
| Render | `remotion_m4.py`, `remotion_executor.py`, `render.py`, `capa.py` | `short.mp4` 1080x1920 30fps, `capa.jpg` 1080x1920, `manifesto.json` | Remotion → ffmpeg após erro de execução ou reprovação do render | `--verificar`: resolucao, fps, codecs, audio_hz (48000), faststart, loudness |
| Verificação | `verificar.py`, `contrato.py`, `temas.py` | `verificacao.json`, `prova.jpg` | nenhum | `dramamuse --verificar out/<slug>` (código 1 = reprovado); episódio EN exige recibo Jev vigente, aprovado no corte (inclusive modelado). Título/capa só no frame 0 (`titulo_fora_do_frame0`, `gancho_tela`); no modelado a imagem 1 (fundo da capa) é cobrada por `ameaca_na_primeira_imagem` (`politica_imagens` 2). Sem OCR; texto nos pixels não é medido. Recibo igual reutiliza a verificação |
| Publicação (Cloudinary/S3 + Buffer) | `publicar.py`, `host_cloudinary.py`, `host_s3.py` | posts no YouTube/Instagram/TikTok, `publicacao.json` | nenhum: ID ausente, não listado, de outro serviço ou desconectado aborta; plataforma que falha dá código 1 | log `Buffer[<servico>] canal <nome> (<id>) post <id>` |
| Agenda automática do job | `auto_agendar.py`, `aviso.py` | `publicacao.json` com `dueAt` no próximo horário livre (padrão 08:30/21:00 BRT); `espera_marcos.json` no episódio segurado | nenhum: horário ocupado, E11–E16, E20, histórico, journal ilegível ou `--verificar` reprovado não agenda (aviso + FALHA); o `--verificar` roda de novo dentro do `agendar`; fallback ffmpeg sempre espera e remotion_m4 espera `DRAMAMUSE_LIBERACOES_MIN` liberações seguidas (padrão 3; 0 desliga) | `python -m dramamuse.auto_agendar --dry-run --episodio <id>` imprime `AGENDARIA <id> <ISO>`; `dramamuse --liberar/--recusar --episodio out/<slug>` atualiza `<out>/liberacoes.json` |
| Pendentes aprovados | `pendentes.py` | no máximo 1 agendamento por turno, do mais recente para o mais antigo | nenhum: janela `DRAMAMUSE_PENDENTES_DIAS` (padrão 7), teto de reverificações `DRAMAMUSE_PENDENTES_MAX_VERIFICAR` (padrão 3, sem contar cache), `--exceto` o episódio do turno, sem `short.mp4`, com journal em qualquer estado, congelado, pasta com `.`, `espera_marcos.json` ou `recusado_marcos.json`; reprovado ou falha na verificação não bloqueia o próximo, erro de Buffer para o turno | `python -m dramamuse.pendentes out --exceto <EP>` imprime `PENDENTE: <id> agendado <ISO>`/`reprovado`/`pulado`/`falha`; nunca muda o rc do turno |

Flags: `--dry-run` (sem rede, nunca publicável), `--reaproveitar`
(só pipeline interno PT; o EN recusa), `--musica <mp3>`, `--voz`, `--limite N`
(ignorado na geração EN, que sempre gera um capítulo), `--teto-usd` e
`--amostra-frame0 DIR` (clip de ~1 s com a capa queimada no frame 0).
`--conferir-molde ARQ [--raiz-transcricoes DIR]` recusa molde dos concorrentes sem a
transcrição de cada vídeo baixado (`molde.py`; não escreve no segundo-cérebro).

A CI divide os renders lentos em partes paralelas entre Instabox e runners
hospedados do GitHub (o PC só pode rodar o job rápido); o job final se chama
`offline`. Workflow em
`.github/workflows/offline.yml`; conferência em [CI no Instabox](DEPLOY.md#ci-no-instabox).

## Render do vídeo

O Remotion tenta renderizar no PC ligado (mesmo em uso), no Instabox e na VPS. Só a VPS
reutiliza as dependências npm instaladas no workspace. O PC cria e remove um
workspace por tentativa, e o Instabox usa uma sandbox efêmera.

O pipeline mede o candidato Remotion com as checagens de `--verificar`. Se
todas as falhas forem do render, tenta ffmpeg uma vez com os mesmos insumos e
registra `renderer=ffmpeg` e `renderer_fallback` no manifesto. O job roda
`--verificar` no vídeo final antes de agendar.

## Gancho de tela e capa (EN)

O roteiro carrega `gancho_tela` (`texto` e `imagem_frame0`). O texto não vai para o
ASS: ele existe só na capa, que o render (`capa=` em `render.montar`/
`montar_tomadas`) sobrepõe aos primeiros `capa.CAPA_INICIO_S` s do `short.mp4` na
mesma passada final da legenda; do frame 1 em diante a cena 1 fica limpa.
A capa usa `imagem-01.png` de fundo e o selo da cultura (`capa.texto_do_selo`), nunca
o id interno do avulso.

- O `--verificar` confere `capa_no_post` (offset 0 no `capa.json`), `titulo_fora_do_frame0`
  (evento de título/capa só dentro do frame 0, lido na fonte ASS) e, quando o roteiro
  traz `gancho_tela.politica_capa`, `capa_frase_inteira`. Roteiro anterior à política
  vira aviso `NOT_MEASURED` na retomada e no `PREPARADO`.
- `primeira_fala` mede até 0,35 s de silêncio inicial (dry-run não mede); `brilho_frame0`
  acima de 20 é aviso.
- A cartela final (`capa.cartela_final`) não entra no fluxo do short.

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

`contrato.py` tem `en_folclore` (duração orientativa próxima de 60s, 6-8 cenas,
270-290 palavras, 12-16 imagens `imagem-NN.png` distintas por sha256 e 12 tomadas no
mínimo, com teto ajustado à voz medida de 1,8-4s (alvo ~3,5s) com média ≤4,5s e ≥4
movimentos sem repetir em seguida; uma imagem pode voltar em outra tomada só com outro
movimento, e o gancho corta a imagem que abre o vídeo em punch-in a 2,0s e 3,8s
no EN (3,5s no modelado, piso de 1,0s)) e
`en_modelado` (fala literal do viral, N imagens por cena, âncoras de 1-4s).
`pt_40s` fica como contrato histórico de leitura: o `--verificar` e o `--publicar`
usam o perfil do manifesto (episódios antigos: `DRAMAMUSE_PERFIL`, padrão `pt_40s`),
e `--reaproveitar` continua sendo o caminho interno dele.
Na geração, o CLI usa `en_folclore` quando `DRAMAMUSE_PERFIL` está ausente;
`pt_40s` explícito é forma legada e sai com "forma legada removida".
O perfil EN tem SYSTEM/prompt próprios em `llm.py` (JSON com 2 imagens por cena e
PROIBIDOS EN) e TTS Gemini com fallback edge.

`--abastecer-temas` e a fila `temas.txt` também saíram da porta de entrada (`cli.py`
sai com "forma legada removida", sem chamar `temas.abastecer`). A chamada HTTP do
roteiro retenta só falha transitória (timeout, 5xx, 429) com backoff 1s/2s; contrato
e `--verificar` reprovado não retentam e não publicam — viram alerta JSON local em
`alertas/` (`alerta.py`, sem rede e sem Buffer/Cloudinary).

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
(padrão 08:30/21:00 BRT, um episódio por horário). Um avulso aprovado nos últimos
7 dias que ficou sem publicação também é agendado sozinho, no máximo 1 por turno
(`pendentes.py`). Rascunho, `--publicar` à mão e episódio fora da janela continuam
sendo passo separado com o "pode ir para o ar" do Marcos.

Conferir: `tail out/job.log`, `tail out/coleta.log` e o `verificacao.json` do
episódio do turno.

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
- aprovado, mas em espera pelo Marcos, nada sobe ao Cloudinary/Buffer: o
  `manifesto.json` com `renderer` diferente de `remotion_m4` (fallback ffmpeg)
  sempre espera; o `remotion_m4` espera até `DRAMAMUSE_LIBERACOES_MIN` liberações
  seguidas (padrão 3; 0 desliga só esta regra). A pasta ganha
  `espera_marcos.json`, o aviso sai uma vez e o `main` devolve o código 3, que o
  wrapper trata como sucesso do turno; `dramamuse --liberar|--recusar --episodio`
  registra a decisão em `<out>/liberacoes.json`;
- não agenda sem `verificacao.json` aprovado, nem E11–E16 nem E20 (todos no ar),
  nem episódio com `publicacao.json`/`publicacao-tentativa.json` (histórico);
  journal ilegível bloqueia (sem saber os horários, não dá para prometer um por horário);
- falhou (gate, verificação, journal, Buffer): nada é agendado, o job avisa em
  `dramamuse-avisos` (`/root/hermes-work/rotinas-vps/avisar.sh`) e sai com FALHA;
- `DRAMAMUSE_AUTO_AGENDAR=0` desliga (volta a só gerar e verificar);
  `DRAMAMUSE_EN_DRY=1` imprime `AGENDARIA <id> <ISO>` sem LLM, upload ou Buffer.

Conferir: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_auto_agendar.py`.

### Pendentes (até 1 por turno)

Depois do episódio do turno — gerado e agendado, já publicado, nada a fazer ou
reprovado — o job chama `python -m dramamuse.pendentes out --exceto <EP>`:

- candidatos são `out/avulso-AAAA-MM-DD-(manha|noite)` dos últimos 7 dias
  (`DRAMAMUSE_PENDENTES_DIAS`), com `short.mp4` e sem `publicacao.json`/
  `publicacao-tentativa.json` em nenhum estado; congelados, `--exceto`, pasta
  iniciada por `.`, `espera_marcos.json` e `recusado_marcos.json` ficam de fora
  (journal ilegível também pula);
- recibo aprovado e vigente para o `short.mp4` atual (`artifacts.verified`) agenda
  direto; senão roda a verificação local da CLI (`--verificar`, sem TTS, imagem,
  LLM ou Jev e sem mexer no `roteiro.json`), até `DRAMAMUSE_PENDENTES_MAX_VERIFICAR`
  reverificações por turno (padrão 3, só contando verificações sem cache), e só
  agenda se aprovar;
- agenda pelo mesmo caminho do job (`auto_agendar.agendar`), no máximo 1 por turno,
  do mais recente para o mais antigo; um reprovado ou erro na verificação não
  bloqueia o próximo, mas erro de Buffer/host para o turno (mensagens de exceção
  passam por `utils.redigir`);
- só age com `DRAMAMUSE_AUTO_AGENDAR=1`; `DRAMAMUSE_EN_DRY=1` não verifica nem
  agenda; uma falha no pendentes nunca muda o rc do turno (o shell só chama e
  ignora o rc).

Conferir: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_pendentes.py`.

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
| Wrappers EN | `scripts/dramamuse-job-en.sh`, `scripts/dramamuse-coleta.sh` e o alias `scripts/dramamuse-job-2030-en.sh`, modo 100755 | `tests/test_wrapper_2030.py`, `tests/test_auto_agendar.py`, `tests/test_cron_2030.py` |
| CI sem rede nos testes | `.github/workflows/offline.yml` | instalação congelada, FFmpeg, CLI real, `unshare --net` e suíte completa |

Provas em fixture não validam cron vivo, mídia real, APIs pagas ou publicação. O runbook operacional está em `DEPLOY.md`.
