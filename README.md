# DramaMuse — shorts de terror 100% automatizados

CLI local: `temas.txt` (1 tema por linha) → pasta por episódio com
`short.mp4` 9:16 + `legendas.srt/.ass` + `roteiro.json` + `post.md` + imagens + narração.

Contrato: ~40s, 5-7 cenas, PT-BR, voz masculina fixa em ritmo agil, visual MiniMax
fotorrealista escuro com continuidade, karaokê palavra-por-palavra no terço inferior,
cada imagem sincronizada com a fala da cena, zoom Ken Burns suave + trilha baixa.

## Setup (ambiente dentro do projeto)

```
python3 -m venv .venv  # ou: uv venv && uv pip install -e ".[test]"
source .venv/bin/activate
pip install -e ".[test]"
cp .env.example .env   # preencha MINIMAX_API_KEY e META_API_KEY
```

## Uso

```
source .venv/bin/activate
# sem gastar nada (placeholders offline):
dramamuse --temas temas.txt --out out --dry-run --limite 1
# valendo (MiniMax + edge-tts + Muse Spark contributor):
dramamuse --temas temas.txt --out out --limite 2
dramamuse --temas temas.txt --out out --musica trilha.mp3
# refazer só voz/legenda/video reaproveitando roteiro+imagens (sem gastar):
dramamuse --temas temas.txt --out out --limite 1 --reaproveitar
```

Variáveis: `MINIMAX_API_KEY`, `MINIMAX_BASE`, `MINIMAX_MODEL`,
`META_API_KEY`, `META_API_BASE`, `MUSE_SPARK_MODEL` (padrão `muse-spark-1.3`).
Sem as chaves o CLI roda em modo modelo/placeholder — bom para testar o
pipeline antes de gastar.

## Trilha de fundo

O Pixabay não tem API pública de música (só imagens/vídeo), então nenhuma
chave automatiza isso. Coloque mp3 na pasta `musica/` — o pipeline escolhe um
por episódio em rotação e mistura baixo sob a narração. Pasta vazia = episódio
só com narração. Fontes gratuitas: pixabay.com/music (Content License, sem
atribuição) e incompetech.com (CC-BY, exige crédito — acompanhe com um
`<faixa>.credito.txt` ao lado do mp3, que o `post.md` puxa sozinho).

## Publicação (Buffer)

`--publicar` envia cada episódio gerado ao Buffer — YouTube (título/categoria),
Instagram Reels e TikTok, um `createPost` por canal com os metadados da rede.
`--agendar` aceita data ISO 8601 e agenda de verdade (`customScheduled`+`dueAt`);
`--rascunho` salva sem agendar (validação); `--canais` restringe os alvos.

```
dramamuse --temas temas.txt --out out --limite 1 --publicar --agendar 2026-09-24T21:00:00-03:00
dramamuse --temas temas.txt --out out --reaproveitar --publicar --rascunho --canais youtube
```

Variáveis: `BUFFER_API_KEY` (obrigatória) e `CLOUDINARY_CLOUD_NAME`/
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
