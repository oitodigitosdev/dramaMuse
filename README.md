# DramaMuse — shorts de terror 100% automatizados

CLI local: `temas.txt` (1 tema por linha) → pasta por episódio com
`short.mp4` 9:16 + `legendas.srt/.ass` + `roteiro.json` + `post.md` + imagens + narração.

Contrato: 38-42s (alvo 40s, ~120 palavras), 5-7 cenas, PT-BR, voz masculina fixa
em ritmo agil, visual MiniMax fotorrealista escuro com continuidade, karaokê
palavra-por-palavra no terço inferior, cada imagem sincronizada com a fala da
cena, zoom Ken Burns suave + trilha baixa.

## Setup (ambiente dentro do projeto)

```
python3 -m venv .venv  # ou: uv venv && uv pip install -e ".[test]"
source .venv/bin/activate
pip install -e ".[test]"
cp .env.example .env   # preencha MINIMAX_API_KEY e a credencial do roteiro (Command Code)
```

## Uso

```
source .venv/bin/activate
# sem gastar nada (placeholders offline):
dramamuse --temas temas.txt --out out --dry-run --limite 1
# valendo (MiniMax + edge-tts + DeepSeek V4.1 no provider Command Code):
dramamuse --temas temas.txt --out out --limite 2
dramamuse --temas temas.txt --out out --musica trilha.mp3
# refazer só voz/legenda/video reaproveitando roteiro+imagens (sem gastar):
dramamuse --temas temas.txt --out out --limite 1 --reaproveitar
```

Variáveis: `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`COMMANDCODE_API_KEY` (ou `COMMAND_CODE_API_KEY`, ou o `apiKey` de
`~/.commandcode/auth.json`) e `DRAMAMUSE_LLM_BASE`, `DRAMAMUSE_LLM_MODEL`
(padrão `deepseek/deepseek-v4.1-flash`), `DRAMAMUSE_LLM_EFFORT` (off/low/high/max,
padrão max) e `DRAMAMUSE_LLM_MAX_TOKENS` (padrão 32000) para o roteiro;
`META_API_KEY`, `META_API_BASE`, `MUSE_SPARK_MODEL` (padrão `muse-spark-1.3`)
só para o `--abastecer-temas`.
Sem as chaves necessárias o CLI aborta; só `--dry-run` usa roteiro modelo e placeholders
(bom para testar o pipeline antes de gastar, mas nunca publicável).

A narração sai logo depois do roteiro, antes de qualquer imagem: fora de
38-42s ela é refeita com o rate do edge-tts calculado da medição (de 0% a +20%,
base +10%); se nem assim couber, a duração medida volta ao DeepSeek na mesma
conversa pedindo ~N palavras (3 tentativas no total) e o episódio falha antes
do MiniMax se nunca couber. `manifesto.json` guarda o rate e a duração finais.

## Verificação (`--verificar`)

```
dramamuse --verificar out/<slug>   # codigo 1 se reprovar
```

Mede o episódio pronto contra o contrato (`src/dramamuse/contrato.py`, a mesma
tabela que valida o roteiro): `short.mp4` 1080x1920, 30fps, h264+aac LC 48 kHz com moov antes do mdat, 38-42s e
-16 a -13 LUFS; roteiro com 5-7 cenas, 90-140 palavras e `titulo_post` até 100
caracteres; um `cena-*.png` e um `fala-*.mp3` por cena; imagens só do MiniMax
(nada de placeholder ou Pixabay); legenda de fato queimada; trilha audível nas
pausas e crédito CC-BY no `post.md` quando a faixa exige; fim do `.srt` a até
0,5s do fim do vídeo. Grava `verificacao.json` e `prova.jpg` (1 quadro por cena
com a fala). `--publicar` roda a verificação antes e o Buffer só recebe o
`short.mp4` exato que passou (sha256 no `verificacao.json`).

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
chama o gerador. O lote (`--temas`) continua sendo o outro comando. A publicacao
em si manda o episodio pronto ao Buffer — YouTube (título/categoria),
Instagram Reels e TikTok, um `createPost` por canal com os metadados da rede.
`--agendar` aceita data ISO 8601 e agenda de verdade (`customScheduled`+`dueAt`);
`--rascunho` salva sem agendar (validação); `--canais` restringe os alvos a um
subconjunto dos serviços do perfil.

Os canais são escolhidos só por ID: `DRAMAMUSE_PERFIL` explícito,
`BUFFER_CHANNEL_YOUTUBE`/`_INSTAGRAM`/`_TIKTOK` e `BUFFER_ORG` quando a conta tem
mais de uma org. Antes de subir o vídeo, cada ID é conferido na org (existe, é do
serviço certo, está conectado); qualquer divergência aborta sem publicar nada. Se
uma plataforma falhar no `createPost`, as outras seguem, os posts criados ficam
em `publicacao.json` e o comando sai com código 1; rodar de novo com o mesmo
`short.mp4` só cria o que faltou.

```
dramamuse --temas temas.txt --out out --limite 1
dramamuse --publicar --episodio out/<slug> --agendar 2026-09-24T21:00:00-03:00
dramamuse --publicar --episodio out/<slug> --rascunho --canais youtube
```

Variáveis: `BUFFER_API_KEY`, `DRAMAMUSE_PERFIL`, `BUFFER_CHANNEL_*` (obrigatórias),
`BUFFER_ORG` e `CLOUDINARY_CLOUD_NAME`/
`CLOUDINARY_API_KEY`/`CLOUDINARY_API_SECRET`. O Buffer **não tem upload**: ele
baixa a mídia de uma URL pública e estável no momento de publicar (por isso o
upload ao Cloudinary) — `--video-url` pula o upload quando o mp4 já está
hospedado.

## Fila de temas (abastecimento automático)

`--abastecer-temas N` repõe a fila `temas.txt` sem fugir do nicho nem do padrão
viral e com mínimo de repetição: o Muse Spark propõe candidatos em lote (regras
virais + histórico no prompt), um piso de similaridade (difflib) corta o que
parece com `temas_historico.txt` ou com a própria fila, e o **Jev** (TypeSafe,
System One) julga cada candidato com decisões tipadas calibradas — nicho
(Choice), gancho de 0-3s e open loop (Score), monetização/repetição/viabilidade
de 40s (Noul) — combinados em nota no código (corte 0.6). Sem
`TYPESAFE_API_KEY` o juiz cai para a heurística local (só o dedup).

```
dramamuse --abastecer-temas 5
```

O `scripts/job_diario.sh` abastece sozinho quando a fila fica com menos de 2
temas e grava o tema consumido em `temas_historico.txt` — a fonte do
anti-repetição entre episódios.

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
