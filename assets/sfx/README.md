# assets/sfx — banco de SFX do render

Dois efeitos sintetizados por nós, deterministas (semente fixa, sem amostra de
terceiro), dedicados ao domínio público (CC0). Não precisam de crédito no post;
o `musica/` continua sendo a única biblioteca com crédito obrigatório.

| Arquivo | Duração | Uso no vídeo |
|---|---|---|
| `whoosh_curto.wav` | 0,22 s | corte interno de tomada/cena (`volume_db=-18`) |
| `impact_boom.wav` | 0,45 s | entrada da cena 5, a reviravolta (`volume_db=-14`) |

Formato: WAV PCM 16 bits, mono, 44,1 kHz (o mix reamostra para 48 kHz antes do
`loudnorm`). Os cues são calculados por `render.calcular_eventos_sfx`; o mix é
opt-in (`usar_sfx=True` em `montar`/`montar_tomadas` ou `DRAMAMUSE_SFX=1`).

Regenerar (parâmetros no histórico do commit): ruído branco com band-pass em
~1,4 kHz e envelope de whoosh; senoide 90→35 Hz com decaimento exponencial.
