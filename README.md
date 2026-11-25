# DramaMuse — vídeos independentes de terror

O padrão é um vídeo avulso por dia: cada história tem começo, desenvolvimento e
fecho próprios, sem temporada, narrador recorrente ou callback. O visual padrão é
**xilogravura sombria, preto e off-white com acento vermelho**.

Hydrogen medium escreve; regras locais e Jev avaliam; até duas correções; crédito
da trilha; voz medida; imagens Runware; render; verificação. Publicação é manual.
O perfil técnico mantém o nome `en_folclore`: 6–8 cenas, duas imagens por cena,
270–290 palavras e cerca de 60 segundos como referências flexíveis. Não acelerar
nem reprovar uma história coerente somente pela duração.

## Setup (ambiente dentro do projeto)

```
python3 -m venv .venv  # ou: uv venv && uv pip install -e ".[test]"
source .venv/bin/activate
pip install -e ".[test]"
cp .env.example .env   # preencha RUNWARE_API_KEY, TYPESAFE_API_KEY e GEMINI_API_KEY
```

A CI do GitHub Actions roda no Instabox com `instabox-medium`.
Consulte [CI no Instabox](DEPLOY.md#ci-no-instabox) para conferir os checks e o runner.

## Uso

```
source .venv/bin/activate
# sem gastar nada (placeholders offline): uma história independente
dramamuse --out out --dry-run
# valendo (Hydrogen + Jev + Gemini/edge TTS + Runware):
dramamuse --out out
# premissa escolhida, sem consultar temporada:
dramamuse --tema "A ferry carrying a forbidden passenger at midnight" --out out
# publicar um episodio ja gerado e verificado (comando separado):
dramamuse --publicar --episodio out/<slug>
```

Variáveis: `RUNWARE_API_KEY`, `RUNWARE_MODEL`, `RUNWARE_FALLBACK_MODEL`,
`RUNWARE_BASE`, `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`GEMINI_API_KEY` para o roteirista principal **Gemini 4 Hydrogen**, com raciocínio
**medium** e saída JSON pela API nativa Google. A chave é a mesma variável já usada
pelo TTS Gemini. Se o Hydrogen falhar por crédito ou esgotar as tentativas
transitórias, a cadeia usa o fallback **GPT-6.2-Sol** (`gpt-6.2-sol`, raciocínio
**medium**) pelo backend Codex do ChatGPT, com o login que o Codex CLI guarda em
`~/.codex/auth.json` (ou `CODEX_HOME/auth.json`). O app só lê esse token: expirado ou
recusado com 401, o elo falha com "token do Codex expirado; quem renova e o Codex
CLI", e a renovação é do `codex login`.
`DRAMAMUSE_LLM_BASE` e `DRAMAMUSE_LLM_MODEL` selecionam um único provedor/modelo,
sem a cadeia automática. Os padrões são a base nativa Google e `gemini-4-hydrogen`.
`DRAMAMUSE_LLM_EFFORT` aceita off/low/medium/high/max e sobrescreve o padrão dos
dois elos (medium no Hydrogen, medium no Codex); no Gemini esses valores
correspondem a LOW/LOW/MEDIUM/HIGH/XHIGH, pois o modelo não desliga o raciocínio.
`DRAMAMUSE_LLM_MAX_TOKENS` mantém o padrão 32000, incluindo raciocínio e resposta.
Sem as chaves necessárias o CLI aborta; só `--dry-run` usa roteiro modelo e placeholders
(bom para testar o pipeline antes de gastar, mas nunca publicável).

A imagem padrão usa Runware `runware:400@2`, 768×1344, estilo e seed definidos
em `estilo_xilogravura.py`. A geração normal não busca fichas ou referências do
elenco da temporada. MiniMax e Pixabay permanecem em ferramentas históricas,
sem fallback automático neste caminho de xilogravura.

Sem `--tema`, o identificador diário é `avulso-AAAA-MM-DD` no fuso de Brasília,
e o modelo inventa uma premissa original. O job versionado não lê temporada nem
fila de temas, não chama o painel de três juízes e não agenda publicação.
`--avulso caminho/ep01.md` importa um roteiro já escrito. `--teto-usd 0.02`
limita o custo estimado das imagens, não os custos de roteiro, Jev ou voz.

A narração sai depois do roteiro aprovado, antes das imagens. No perfil EN,
cerca de 60 segundos é uma meta editorial flexível. O app mede o áudio e registra
o tempo, mas não reescreve, acelera ou reprova uma história coerente apenas para
caber numa faixa de segundos. `manifesto.json` guarda a duração e o provedor de voz.

## Verificação (`--verificar`)

```
dramamuse --verificar out/<slug>   # codigo 1 se reprovar
```

Mede o episódio pronto contra o contrato do perfil (`src/dramamuse/contrato.py`,
a mesma tabela que valida o roteiro): `short.mp4` 1080x1920, 30fps, h264+aac LC
48 kHz com moov antes do mdat, duração e loudness da tabela; roteiro com as
cenas, palavras e `titulo_post` do perfil; uma imagem e um `fala-*.mp3` por cena
(EN: duas imagens por cena, `imagem-*.png`); imagens da Runware ou do MiniMax (nada de
placeholder ou Pixabay); legenda de fato queimada; trilha audível nas pausas e
crédito CC-BY no `post.md` quando a faixa exige; fim do `.srt` a até 0,5s do fim
do vídeo. Grava `verificacao.json` e `prova.jpg` (1 quadro por cena com a fala).
`--publicar` valida o recibo atual antes e o Buffer só recebe o `short.mp4` exato
que passou (sha256 no `verificacao.json`).

O episódio EN exige recibo Jev vigente para o roteiro, contrato, design e contexto.
O painel de três juízes fica para calibração. Título/capa só no frame 0 é conferido
nos eventos do ASS. Por decisão do Marcos, não há leitura OCR no fluxo. Os arquivos
de legenda e seus tempos continuam verificados; texto e legibilidade nos pixels
ficam registrados como não medidos. O
molde dos concorrentes usado para escrever a temporada é conferido por
`dramamuse --conferir-molde <arquivo>`: sem a transcrição de cada vídeo baixado,
recusa. Para gerar o arquivo validado, acrescente `--saida <destino.md>`;
a recusa preserva qualquer molde anterior. Os links precisam resolver no destino
(use `--raiz-transcricoes` quando a pasta mudar).

## Trilha de fundo

O Pixabay não tem API pública de música (só imagens/vídeo), então nenhuma
chave automatiza isso. Coloque mp3 na pasta `musica/`. Fontes gratuitas:
pixabay.com/music (Content License, sem atribuição) e incompetech.com (CC-BY,
exige crédito — acompanhe com um `<faixa>.credito.txt` ao lado do mp3, que o
`post.md` puxa sozinho). Pasta vazia = episódio só com narração.

**Casamento com o roteiro**: cada faixa pode ter um sidecar
`<faixa>.humor.txt` com `relato_sobrenatural`, `caso_estranho`,
`terror_psicologico` ou `noturno_neutro`. O Jev classifica a narracao do
episodio no mesmo vocabulario (1 chamada de centavos) e a faixa sai da rotacao
dentro do humor — sem sidecar a faixa e neutra e serve para qualquer episodio.

**Biblioteca automatica (incompetech)**: quando um humor fica com menos de 2
faixas, o pipeline baixa sozinho do catalogo oficial do incompetech
(`pieces.json`, ~1.4k faixas com `feel`/`description`, CC-BY) na pasta
`musica/`, gravando `<faixa>.credito.txt` (credito no `post.md`) e
`<faixa>.humor.txt` (rotulo do Jev, feito 1x). A biblioteca e persistente: o
que ja foi baixado e reaproveitado pela rotacao e nunca e baixado de novo
(dedupe por arquivo); o cache do catalogo vence em 7 dias
(`musica/.catalogo.json`, fora do git). `--dry-run` nao acessa a rede.

**Mix**: a trilha entra com fade e **ducking suave** (`sidechaincompress` com a
voz no sidechain): cede ~12 dB enquanto a narracao fala e respira nas pausas de
~0,9s entre cenas, terminando com `loudnorm` em -14 LUFS. Medido em episodio
real: trilha a -32 dB sob a fala e -25 dB nas pausas. Descansos da faixa abaixo de -45 dB por mais de 0,25 s sao removidos antes do loop, para a pausa da voz nao cair num trecho mudo.

## Publicação (Buffer)

`--publicar` nao gera. Ele so publica a pasta `--episodio` se ela ja tem
`short.mp4` que passou na verificacao. Sem esse arquivo o comando recusa e nao
chama o gerador. A geracao do proximo capitulo (`--out`) e o outro comando. A publicacao
em si manda o episodio pronto ao Buffer — YouTube (título/categoria),
Instagram Reels e TikTok, um `createPost` por canal com os metadados da rede.
`--agendar` aceita data ISO 8601 e agenda de verdade (`customScheduled`+`dueAt`);
`--rascunho` salva sem agendar (validação); `--canais` restringe os alvos a um
subconjunto dos serviços do perfil.

O job diario do canal EN usa esse mesmo caminho sozinho, num passo a mais: em dois
turnos (`manha` e `noite`), depois do `--verificar` ok ele chama
`dramamuse.auto_agendar`, que agenda o episodio no **proximo horario livre**
(padrao 08:30/21:00 BRT via `DRAMAMUSE_AUTO_AGENDAR_SLOTS`; nunca dois no mesmo
horario, nunca E11–E16 nem id com historico de publicacao). Qualquer outra
publicacao continua manual.

Os canais são escolhidos só por ID: `DRAMAMUSE_PERFIL` explícito,
`BUFFER_CHANNEL_YOUTUBE`/`_INSTAGRAM`/`_TIKTOK` e `BUFFER_ORG` quando a conta tem
mais de uma org. Antes de subir o vídeo, cada ID é conferido na org (existe, é do
serviço certo, está conectado); qualquer divergência aborta sem publicar nada. Se
uma plataforma falhar no `createPost`, as outras seguem, os posts criados ficam
em `publicacao.json` e o comando sai com código 1; rodar de novo com o mesmo
`short.mp4` só cria o que faltou.

```
dramamuse --out out
dramamuse --publicar --episodio out/<slug> --agendar 2026-09-24T21:00:00-03:00
dramamuse --publicar --episodio out/<slug> --rascunho --canais youtube
```

Variáveis: `BUFFER_API_KEY`, `DRAMAMUSE_PERFIL`, `BUFFER_CHANNEL_*` (obrigatórias),
`BUFFER_ORG` e `CLOUDINARY_CLOUD_NAME`/
`CLOUDINARY_API_KEY`/`CLOUDINARY_API_SECRET`. O Buffer **não tem upload**: ele
baixa a mídia de uma URL pública e estável no momento de publicar (por isso o
upload ao Cloudinary) — `--video-url` pula o upload quando o mp4 já está
hospedado.

## Seriado: o proximo capitulo

A geracao diaria le a pasta da temporada no segundo cerebro e escreve **so o
proximo capitulo** (`Status: proximo`), com o anterior como fato de continuidade.
Nao existe mais fila avulsa: `--abastecer-temas` e `temas.txt` foram removidos da
porta de entrada e saem com "forma legada removida". A geracao de tema solto
(`temas.abastecer`, candidatos do Muse Spark) tambem foi apagada; o contrato
`pt_40s` continua no codigo para os testes, mas nao ha comando de CLI para gerar
tema solto.

O capitulo novo passa por dois portoes antes do Jev: abertura (primeiros 5s) e
coesao do seriado (`seriado.checar_coesao`: `abre_do_anterior` com tokens da
cauda do anterior, `fio_que_avanca` e `gancho_proximo` com tokens da ultima
fala). Cada portao tem ate 3 tentativas; roteiro aprovado no arquivo do episodio
e `--dry-run` nao passam por eles.

O `scripts/job_diario.sh` antigo nao roda mais: ele sai com `exit 1` e aponta
para o job vivo `/root/hermes-work/dramamuse-job-2030-en.sh` (cron `0 21 * * *`,
18:00 BRT), alias do turno `noite` de `/root/hermes-work/dramamuse-job-en.sh`.
Os dois turnos (`manha` as 05:30 BRT e `noite` as 18:00 BRT) geram, verificam e
agendam o episodio no proximo horario livre (`dramamuse.auto_agendar`, padrao
08:30/21:00 BRT; `DRAMAMUSE_AUTO_AGENDAR=0` desliga). A coleta diaria roda as
04:40 BRT; as linhas do cron estao em `scripts/cron-dramamuse.txt`.

## Lane local no desktop

`dramamuse-lane` prepara um sandbox Ubuntu no PC e roda o job EN do pin da VPS, com dados e temporada privados. Não publica e não mexe na VPS. O uso, os exits e as credenciais que ainda faltam estão em `docs/LANE_LOCAL.md`.

## Testes

```
source .venv/bin/activate
pytest -q
```

As legendas inferiores são repartidas pela largura medida da fonte, com até duas
linhas e quatro palavras por linha. SRT e ASS compartilham as mesmas linhas e
preservam as marcas das palavras. Token maior que a largura útil é recusado.
A medição e o render usam DejaVu Sans Mono Bold 84. A fonte
`DejaVuSansMono-Bold.ttf` precisa estar instalada. Sem ela, a geração aborta.
