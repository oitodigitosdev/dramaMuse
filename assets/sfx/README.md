# assets/sfx — banco de SFX do render

Dois efeitos sintetizados por nós, deterministas (semente fixa, sem amostra de
terceiro), dedicados ao domínio público (CC0). Não precisam de crédito no post;
o `musica/` continua sendo a única biblioteca com crédito obrigatório.

| Arquivo | Duração | Uso no vídeo |
|---|---|---|
| `whoosh_curto.wav` | 0,22 s | corte que troca de imagem (`volume_db=-18`); punch-in na mesma imagem não leva whoosh |
| `impact_boom.wav` | 0,45 s | entrada da cena declarada em `cena_virada` do roteiro (`volume_db=-14`) |

Formato: WAV PCM 16 bits, mono, 44,1 kHz (o mix reamostra para 48 kHz antes do
`loudnorm`). Os cues são calculados por `render.calcular_eventos_sfx` a partir da
cena da virada do roteiro (sem o campo, vale o padrão de ~70% do episódio). Os SFX
ficam ligados por padrão no perfil `en_folclore`; `DRAMAMUSE_SFX=0` desliga e
`usar_sfx=True` continua aceito nos caminhos `montar`/`montar_tomadas`.

Regenerar (parâmetros no histórico do commit): ruído branco com band-pass em
~1,4 kHz e envelope de whoosh; senoide 90→35 Hz com decaimento exponencial.
