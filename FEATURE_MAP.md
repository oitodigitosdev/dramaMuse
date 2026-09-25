# Mapa de features

Referência rápida: o que cada parte faz, onde mora, o que deixa na pasta do
episódio (`out/<slug>/`) e como conferir. Variáveis de ambiente só por nome;
os valores ficam no `.env` e em `chaves`, fora do git.

## Pipeline de um episódio

`dramamuse --temas temas.txt --out out --limite 1` roda em ordem:

| Etapa | Arquivos | Artefatos | Fallback | Como conferir |
|---|---|---|---|---|
| Roteiro (Muse Spark) | `llm.py`, `contrato.py` | `roteiro.json` | roteiro modelo "quarto sete": **só `--dry-run`** | `--verificar`: cenas, palavras, `titulo_post` |
| Voz (edge-tts, `pt-BR-AntonioNeural`, base +10%), logo após o roteiro | `tts.py`, `pipeline.narrar` | `fala-NN.mp3`, `narracao.mp3`; rate e duração no `manifesto.json` | fora de 38-42s: rate de 0% a +20%, depois reescrita pelo LLM (3 tentativas); silêncio estimado: **só `--dry-run`** | `--verificar`: arquivos, duracao |
| Imagens (MiniMax) | `minimax.py`, `pixabay.py` | `cena-NN.png` (720x1280) | Pixabay: gera, mas **não publica**; placeholder escuro: **só `--dry-run`** | `--verificar`: imagens |
| Legendas | `subs.py` | `legendas.srt`, `legendas.ass` (karaokê) | nenhum | `--verificar`: legendas_queimadas, fim_legenda |
| Trilha (humor via Jev + incompetech) | `musica.py`, `musica/` | faixa no mix, crédito no `post.md` | sem faixa: gera só narração, mas **não publica** | `--verificar`: trilha, credito |
| Render (Ken Burns, ducking, legenda queimada, loudnorm -14) | `render.py` | `short.mp4` 1080x1920 30fps | nenhum: falha do libass aborta | `--verificar`: resolucao, fps, codecs, loudness |
| Post | `pipeline.py` | `post.md`, `manifesto.json` (origem das imagens, humor, faixa, crédito) | nenhum | abrir `post.md` |
| Verificação | `verificar.py`, `contrato.py` | `verificacao.json`, `prova.jpg` | nenhum | `dramamuse --verificar out/<slug>` (código 1 = reprovado) |
| Publicação (Cloudinary + Buffer) | `publicar.py` | posts no YouTube/Instagram/TikTok | nenhum | log `Buffer[<canal>] post <id>` |

Flags do lote: `--dry-run` (sem rede, nunca publicável), `--reaproveitar`
(reusa `roteiro.json` e `cena-*.png`; o roteiro precisa caber no contrato),
`--musica <mp3>`, `--voz`, `--limite N`.

## Publicação

`--publicar [--canais youtube,instagram,tiktok] [--agendar ISO8601 | --rascunho] [--video-url URL]`.
Antes do Buffer, cada episódio passa pelo `--verificar`; reprovado imprime
`FALHA verificar: <pasta>: <motivos>` e sai com código 1. `publicar.py` também
recusa sozinho sem `verificacao.json` com `ok=true` e sha256 igual ao do
`short.mp4` atual. Não há flag para pular.

Variáveis: `BUFFER_API_KEY`, `BUFFER_ORG` (opcional), `CLOUDINARY_CLOUD_NAME`,
`CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.

## Fila de temas

`dramamuse --abastecer-temas N` (`temas.py`): Muse Spark propõe, difflib corta
repetição contra `temas_historico.txt` e a fila, Jev julga. Sem
`TYPESAFE_API_KEY` o juiz vira só o dedup. Conferir: `wc -l temas.txt`.

## Variáveis de ambiente

`META_API_KEY` (ou `MUSE`), `META_API_BASE`, `MUSE_SPARK_MODEL`,
`MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`, `PIXABAY_API_KEY` (ou linha
`pixabay=` em `chaves`), `TYPESAFE_API_KEY`, `TYPESAFE_BASE`, `TYPESAFE_MODELO`,
mais as da publicação acima. Sem `META_API_KEY` ou `MINIMAX_API_KEY` fora do
`--dry-run`, o episódio aborta.

## Job diário (VPS)

Cron `30 23 * * *` (20h30 BRT) roda `scripts/job_diario.sh` do checkout de
produção dentro de `DRAMAMUSE_DADOS` (fila, `out/`, `musica/`, `.env`), com
log em `out/job.log`. Deploy e migração em `DEPLOY.md`
(`scripts/deploy.sh`: só troca de versão com pytest verde).

1. fila vazia: sai sem fazer nada;
2. menos de 2 temas: `--abastecer-temas 5`;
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
