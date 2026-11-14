# DramaMuse — serie de terror diaria

App de serie: gera **um capitulo por dia** de *The Night Road Tapes*, o proximo
da temporada. Cada capitulo continua o anterior (mesmo caminhoneiro, mesma
cabine noturna, mesmo gravador; a primeira fala continua o gancho falado do
capitulo anterior e a ultima fala e o gancho que o proximo abre). Saida: pasta
por episodio com `short.mp4` 9:16 + `legendas.srt/.ass` + `roteiro.json` +
`post.md` + imagens + narracao.

Formato editorial aprovado: **cerca de 60 segundos e 270–290 palavras**, conforme
a pesquisa de 10/11. [Formato do roteiro](docs/formato-roteiro.md) reúne as regras
e a diferença para o código vigente. Os limites executados vêm de
`src/dramamuse/contrato.py`; a migração para o formato aprovado está pendente.
O contrato `pt_40s` (38-42s, 5-7 cenas, ~120 palavras)
continua no codigo para o pipeline interno e os testes, mas a geracao diaria e
a serie EN.

## Setup (ambiente dentro do projeto)

```
python3 -m venv .venv  # ou: uv venv && uv pip install -e ".[test]"
source .venv/bin/activate
pip install -e ".[test]"
cp .env.example .env   # preencha RUNWARE_API_KEY (ou MINIMAX_API_KEY) e a credencial do roteiro (Command Code)
```

A CI do GitHub Actions roda no Instabox com `instabox-medium`.
Consulte [CI no Instabox](DEPLOY.md#ci-no-instabox) para conferir os checks e o runner.

## Uso

```
source .venv/bin/activate
# sem gastar nada (placeholders offline): o proximo capitulo da serie
dramamuse --out out --dry-run
# valendo (Runware/MiniMax + edge-tts/Gemini + DeepSeek V4.1 no provider Command Code):
dramamuse --out out
# publicar um episodio ja gerado e verificado (comando separado):
dramamuse --publicar --episodio out/<slug>
```

Variáveis: `RUNWARE_API_KEY`, `RUNWARE_MODEL`, `RUNWARE_FALLBACK_MODEL`,
`RUNWARE_BASE`, `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`COMMANDCODE_API_KEY` (ou `COMMAND_CODE_API_KEY`, ou o `apiKey` de
`~/.commandcode/auth.json`) e `DRAMAMUSE_LLM_BASE`, `DRAMAMUSE_LLM_MODEL`
(padrão `deepseek/deepseek-v4.1-flash`), `DRAMAMUSE_LLM_EFFORT` (off/low/high/max,
padrão max) e `DRAMAMUSE_LLM_MAX_TOKENS` (padrão 32000) para o roteiro.
Sem as chaves necessárias o CLI aborta; só `--dry-run` usa roteiro modelo e placeholders
(bom para testar o pipeline antes de gastar, mas nunca publicável).

Com `RUNWARE_API_KEY`, imagens usam a API oficial Runware: FLUX.2 [klein] 9B
(`runware:400@2`), depois 4B (`runware:400@4`) em caso de falha, em 768×1344.
`RUNWARE_MODEL`, `RUNWARE_FALLBACK_MODEL` e `RUNWARE_BASE` permitem ajustes.
Se ambos falharem, usa MiniMax `image-01` quando `MINIMAX_API_KEY` estiver presente.
Sem chave Runware, mantém o fluxo MiniMax → Pixabay; Pixabay continua não publicável.
O manifesto registra `runware` ou `minimax` conforme o provedor que gerou cada imagem.

Para um episódio independente com roteiro e julgamentos já registrados, use
`dramamuse --avulso caminho/ep01.md --out out --dry-run`. O modo real usa
xilogravura com Runware `runware:400@2`, incluindo referências aprovadas do
acervo quando houver. `--teto-usd 0.02` limita o custo **estimado** das imagens
(US$ 0,0008 por tomada), conferido antes de gerar; não limita TTS ou outros custos.
O dry-run usa placeholders locais e não gera mídia publicável.

A narração sai logo depois do roteiro, antes de qualquer imagem. No perfil EN a
duração estimada é conferida antes do Jev/TTS e, se a primeira síntese ficar
fora da faixa executada de `contrato.py`, há no máximo uma reescrita de duração.
Se ainda não couber, o
episódio falha antes do MiniMax. `manifesto.json` guarda a duração e o provedor
de voz finais.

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
`--publicar` roda a verificação antes e o Buffer só recebe o `short.mp4` exato
que passou (sha256 no `verificacao.json`).

Quando a pasta tem id `s01eNN`, o `--verificar` também reprova sem o registro
dos 3 juízes cegos de modelos distintos (`juizes-s01.md` ou
`juizes/<ep>.json`, média ≥ 8,5 e 0 contradição de cânone) e sem o título/capa
só no frame 0 (eventos do ASS e OCR do texto depois do frame 0). O OCR é
amostral: frame seguinte, 0,5 s, 1,5 s, 3 s, a cada 2 s e último frame; não
prova ausência em todos os quadros. O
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

O job diario do canal EN usa esse mesmo caminho sozinho, num passo a mais: depois
do `--verificar` ok ele chama `dramamuse.auto_agendar`, que agenda o episodio no
**proximo dia livre** (slot 21:00 BRT; nunca dois no mesmo dia, nunca E11–E16 nem
id com historico de publicacao). Qualquer outra publicacao continua manual.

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
18:00 BRT), que gera, verifica e agenda o episodio no proximo dia livre
(`dramamuse.auto_agendar`, 21:00 BRT, um por dia; `DRAMAMUSE_AUTO_AGENDAR=0`
desliga).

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
