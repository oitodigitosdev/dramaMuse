---
name: checar-politicas-plataforma
description: Use quando for decidir algo que toca regras de YouTube, Instagram, TikTok ou Buffer (monetização, rótulo de IA, música, duração, metadados) no canal EN do dramaMuse.
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, youtube, tiktok, instagram, buffer, politicas]
---

# Checar políticas de plataforma

## When to Use
Antes de mudar duração, formato visual, música, metadados, rótulo de IA ou cadência do canal EN, e quando o Marcos perguntar "isso pode?".

## Procedure
1. Leia a seção relevante da spec versionada `docs/spec-ingles-folclore.md`:
   - §3.1 YouTube, §3.2 Instagram/Meta, §3.3 TikTok, §3.4 Buffer API, §3.5 riscos cruzados, §3.7 conversão do canal, §3.8 música Pixabay;
   - §4 requisitos P1–P16 (cada um com critério de aceite verificável).
2. Confira na **fonte oficial** se a regra ainda vale (as URLs estão na spec §13). Use busca/fetch da web; datas importam (ex.: YPP mensal a partir de 01/02/2027, preço do Gemini TTS em 01/01/2027).
3. Classifique cada afirmação como [REGRA] (texto oficial, com URL) ou [INTERP] (sua leitura). Nunca apresente [INTERP] como regra.
4. Cruze com o que o código faz hoje (`contrato.py`, `verificar.py`, `publicar.py`) e diga se algum P-requisito fica verde, vermelho ou sem cobertura.
5. Responda ao Marcos: regra (com link), impacto no dramaMuse, o que mudar, o que não dá para saber.

## Pitfalls
- Não invente números de alcance, taxas de retenção ou "o algoritmo prefere X": a spec §3.6 lista mitos de criador. Sem fonte oficial, diga que não há.
- Views de IG e TikTok não contam para os 10 M do YouTube.
- Piso de 61s vem da regra "over 1 minute" do TikTok Creator Rewards; não reduza sem o Marcos.
- Música: só Pixabay sem escudo de Content ID, com prova de licença por faixa; incompetech fora da rotação EN.

## Verification
- Toda regra citada tem URL oficial conferida hoje.
- Se a regra mudou em relação à spec, anote no `docs/HANDOFF.md` (riscos) e avise o Marcos; a spec original é do Marcos, não edite.
