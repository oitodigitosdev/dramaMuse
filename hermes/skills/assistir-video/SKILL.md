---
name: assistir-video
description: Use quando precisar assistir de verdade um vídeo de link (YouTube ou X) para analisar o conteúdo, com minutos.
version: 1.0.0
metadata:
  hermes:
    tags: [video, yt-dlp, ffmpeg, veredito]
    requires_toolsets: [terminal]
---

# Assistir vídeo

## When to Use
O Jarvis mandou um link de vídeo e a resposta depende do que o vídeo mostra e fala (não do título).

## Procedure
1. Pasta de trabalho e metadados:
   ```sh
   ID=$(yt-dlp --get-id "<URL>" | head -1); D=/root/hermes-work/veredito/$ID; mkdir -p "$D" && cd "$D"
   yt-dlp --skip-download --print "%(title)s | %(uploader)s | %(duration_string)s | %(upload_date)s" "<URL>"
   ```
2. Legenda (manual ou automática, inglês ou português) para citar minutos:
   ```sh
   yt-dlp --skip-download --write-subs --write-auto-subs --sub-langs "en.*,pt.*" --convert-subs srt -o "legenda.%(ext)s" "<URL>"
   ```
3. Vídeo pequeno:
   ```sh
   yt-dlp -f "bv*[height<=480]+ba/b[height<=480]/b" --merge-output-format mp4 -o video.mp4 "<URL>"
   ls -lh video.mp4
   ```
   Acima de ~45 MB: `ffmpeg -i video.mp4 -vf scale=-2:360 -c:v libx264 -crf 32 -c:a aac -b:a 48k menor.mp4`. Vídeo longo (> ~20 min): corte trechos com `-ss`/`-to`.
4. **Caminho A (preferido)**: `video_analyze` com `video_url` = caminho local do mp4 e uma pergunta específica ("o que é ensinado, em que minuto, qual ferramenta, que evidência é mostrada"). Ele envia o vídeo inteiro (imagem e áudio) ao modelo de visão auxiliar.
5. **Caminho B (se A falhar ou não existir)**: quadros + transcrição.
   ```sh
   mkdir -p quadros && ffmpeg -loglevel error -i video.mp4 -vf "fps=1/15,scale=640:-2" quadros/q-%03d.jpg
   ```
   O quadro `q-NNN.jpg` fica em ~`(NNN-1)*15` s. Analise com `vision_analyze` os quadros dos minutos que a legenda cita (tela de código, demo, gráfico). Sem legenda, extraia o áudio (`ffmpeg -i video.mp4 -vn -ac 1 -ar 16000 audio.wav`) e diga que não há transcrição automática disponível, a menos que haja uma ferramenta de transcrição configurada.
6. Diga na resposta qual caminho usou. No B: "assisti por transcrição + quadros a cada 15 s", porque movimento, tom de voz e detalhes entre quadros se perdem.
7. Limpe no fim: `rm -f "$D"/video.mp4 "$D"/menor.mp4` (guarde só legenda e quadros usados, se forem úteis).

## Pitfalls
- Estado medido em 25/09/2026 na VPS: `video_analyze` falhou com `400 Invalid input` (o provider `commandcode` do modelo auxiliar não aceita vídeo) e `vision_analyze` falhou com `429` (limite semanal do mesmo provider). Tente assim mesmo (pode ter mudado), mas se os dois falharem, o veredito sai **só pela transcrição** (legenda do yt-dlp com minutos) e a resposta começa com: "Assisti só pela transcrição; não vi a imagem." Sem legenda também: diga que não conseguiu assistir e pare.
- Link do X: `yt-dlp` baixa vídeo de post público na maioria dos casos. Se pedir login ou falhar, diga que não conseguiu abrir; não faça login em conta nenhuma nem peça senha ou token.
- `video_analyze` tem limite de ~50 MB em base64 (arquivo ~37 MB). Reduza antes.
- Vídeo privado/removido: diga isso. Nunca preencha com o título ou a descrição.
- Disco da VPS está apertado: não acumule vídeos.

## Verification
- A resposta cita pelo menos 2 minutos do vídeo com o que acontece neles.
- `du -sh /root/hermes-work/veredito` pequeno depois da limpeza.
