# DramaMuse — validação rumo ao padrão "postável no YT Shorts"

Atualizado em 2026-09-08. Objetivo: vídeos 100% confiáveis e de alta qualidade,
modelando canais virais do nicho de terror.

## 1. Validação via computer-use (Orca) — episódio "porteiro / 13º andar"

- `orca-ide status/open`: runtime local OK; `list-apps` enxerga janelas reais.
- Vídeo aberto no player **Celluloid**: janela "short.mp4", tocando
  (`label 00:18/00:32`, slider 18.6s, botão Pause) — playback real confirmado,
  duração 32s bate com o arquivo (32,77s).
- Screenshot capturado (`/tmp/orca-computer-use/...`): pixels amarelos de karaokê
  na faixa inferior durante a reprodução.
- Limitação honesta: players GUI morrem se lançados em background (`&`) — precisam
  rodar em foreground (sessão persistente). Tentativas com Chrome/Firefox em
  background falharam pelo mesmo motivo, não por bug do vídeo.

## 2. Validação quadro-exata (ffmpeg + PIL, sem "achismo")

- `short.mp4`: H.264 **1080x1920 30fps** + AAC, 32,77s, 5,5 MB.
- Legenda refeita: **15 eventos, máx. 2 linhas, 0 sobreposições** (checagem
  automática no SRT), margem inferior 400→**160px**.
- Burn-in com libass: teste quadro-exato (nº do frame, sem `-ss`) sobre fundo
  preto mostra as 2 linhas na posição correta (y≈1660-1758); mesma fonte/layout
  queimados no vídeo final.
- Ritmo: Ken Burns alternado por cena (drift 2.0→2.5s pequeno; troca de cena
  13-32 de distância de cor — cenas distintas de verdade).
- Áudio: narração edge-tts pt-BR + trilha a 12% (`amix`). **Achado: -21,2 LUFS**
  (baixo p/ o padrão do YouTube ≈ -14). **Corrigido**: `loudnorm=I=-14:TP=-1.5:LRA=11`
  no passo final do `render.py` (teste: narração foi a -14,8 LUFS, pico -0,65 dBTP).

## 3. Canais modelados (pesquisa web 2026-09-08)

- **Mr. Nightmare** (7M+ subs): narração em 1ª pessoa, histórias "verdadeiras",
  títulos com gancho + thumbnails de texto. Lição: hook de 0-3s como pergunta
  proibida; payoff inquietante + CTA de comentário (já no nosso SYSTEM prompt).
- **Lazy Masquerade**: letreiros de capítulo + narração calma + SFX. Lição:
  micro-cliffhangers a cada ~8s (já no prompt) e consistência de voz.
- **MrBallen** (9M+): "strange, dark & mysterious", storytelling com open loops.
- **Be. Busta / Llama Arts**: personagens recorrentes, universo próprio, episódios
  em série → retenção entre vídeos. Lição: **universo do prédio/elevador**
  (Seu Naldo) como série — vídeo 4 ("apartamento 402") já é continuação.
- **Crypt TV** (5M+): monstros recorrentes, estética consistente. Lição:
  continuidade visual (prompts MiniMax com mesmos descritores — já fazemos).
- **BR: Magnus Mefisto, Fatos Desconhecidos, Medo Clássico**: títulos em caps com
  emoji + hashtags de nicho + comentário fixado com pergunta (já no `post.md`).

## 4. Nota por critério (porteiro/13º andar)

| Critério | Nota | Evidência / ação |
|---|---|---|
| História/hook 0-3s | 9 | "E se o elevador... parasse num andar que nunca existiu?" |
| Profundidade/open loops | 8 | 6 beats, cliffhanger por cena, CTA final |
| Retenção (formato) | 8 | 32,8s (sweet spot 30-45s p/ Shorts), karaokê, Ken Burns |
| Estética | 8 | 6 MiniMax 1080x1920 com continuidade (Seu Naldo/uniforme/paleta) |
| Música de fundo | 9 | 3 faixas CC-BY (Ghostpocalypse, Bump in the Night + SCP-x2x), rotação testada 11/7/12, crédito automático no post |
| Legenda | 9 | 15 ev, ≤2 linhas, sem overlap, baixa (160px) — pós-correção |

## 5. Música — chave Pixabay (`chaves`: `pixabay=...`)

- Testado: `GET pixabay.com/api/` **funciona** (20081 hits p/ "dark ambient horror").
- **Não existe endpoint de música** (`/api/music/` retorna 404/HTML) — a API oficial
  cobre só imagens/vídeo. O `musica.py` já documentava isso corretamente.
- Decisão: manter pasta local `musica/` (licença Pixabay Content License, offline,
  confiável) + rotação por slug. A chave fica reservada p/ fallback de imagens.
- TODO: curar 2-3 faixas dark-ambient adicionais (download manual em
  pixabay.com/music + sidecar `.credito.txt`) p/ variar entre episódios.

## 6. Confiabilidade do pipeline (repetibilidade)

- LLM (Muse Spark): JSON falha ~1/3 das vezes → **retry 4x** no roteiro (v4 passou
  de 1ª). Considerar validação/reparo de JSON no `llm.py` (TODO).
- MiniMax: 30-60s/imagem, 6 por episódio; stalls contornados com timeout 180s.
- TTS edge-tts + ffmpeg: 100% até aqui. Suite rápida: 8 passed; `test_subs.py`: 6.
- Comando padrão p/ refazer sem custo: `dramamuse --temas temas.txt --out out --reaproveitar`
- **Fallback MiniMax→Pixabay** (`pixabay.py`): se o MiniMax falhar, baixa foto
  vertical real de horror via API oficial (chave `pixabay=` em `chaves`) e
  enquadra em 1080x1920 — testado de verdade (foto id 2857908, 2,1 MB).
- **Retry interno do LLM** (`llm.py`): 3 tentativas antes de abortar o episódio.
- Suite: 15 passed (`test_subs` 6 + `test_confiabilidade` 4 + demais).
- Vídeo 4 (apartamento 402, 36,1s): loudness **-14,77 LUFS**; validado no player via Orca (00:06/00:36 tocando).
- Música: `pieces.json` do incompetech (1442 faixas) filtrado p/ Dark/Eerie; 2 faixas baixadas + `.credito.txt`; `PREFERIDAS` ampliada; rotação 11/7/12 em 30 slugs.
- Vídeo 5 (lápide, 36,4s, 7 cenas): **-14,82 LUFS**; legenda 16ev/<=2linhas/0 overlap. 3/3 runs verdes no pipeline novo. filtrado p/ Dark/Eerie; 2 faixas baixadas + `.credito.txt`; `PREFERIDAS` ampliada.
- **Música/Pixabay.com**: página bloqueada por Cloudflare challenge p/ curl —
  automação de download do site inviável; mantido fluxo manual `musica/`.

## 7. Biblioteca final (auditoria 2026-09-08 ~22:30)

| Episódio | Duração | Loudness | Legenda | Trilha |
|---|---|---|---|---|
| enfermeira quarto 7 | 35,3s | -15,15 | 15ev/2linhas/0ov | ghostpocalypse |
| porteiro 13º andar | 32,8s | -14,79 | 15ev/2linhas/0ov | ghostpocalypse |
| moradora 402 | 36,1s | -14,77 | 17ev/2linhas/0ov | dark-ambient |
| vigia lápide | 36,4s | -14,82 | 16ev/2linhas/0ov | dark-ambient |
| poço (fragmento) | 9,9s | -16,04 | 5ev/1linha/0ov | bump-in-the-night |

Todos 1080x1920 H.264+AAC com `post.md`. Playback validado via Orca em 3 vídeos. Backups dos originais em `/tmp/backup_antigos/`.

## 8. Correções pós-feedback (2026-09-09)

- **Metalinguagem removida**: 'História inventada para arrepiar' (enfermeira) e
  'Neste conto inventado' (402) + descrições; grep em todos os roteiros/legendas/posts = 0.
- **Ban no prompt** (`llm.py` SYSTEM + assert em `_normalizar` com retry) + teste.
- **Pipeline**: `_normalizar_roteiro` agora sincroniza `narracao` com as falas no reaproveitar.
- **Legenda duplicada**: queimada é única (0 overlaps, SRT==ASS nos tempos); duplicação vista no player vem do autoload do `legendas.srt` (mpv/Celluloid) — no YouTube (só mp4) não acontece.
- **Áudio**: fala desde 0s, pausas de ~0,9s nas trocas de cena (6 blocos = 6 cenas).
