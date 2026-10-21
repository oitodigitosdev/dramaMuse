# Políticas de originalidade e retenção: o que é regra e o que é leitura nossa

Escopo: o canal EN do dramaMuse (*The Night Road Tapes*, folclore brasileiro em inglês,
Shorts). Este documento separa o que está escrito nas políticas oficiais do que é
interpretação do projeto. Serve para justificar os gates da fábrica de roteiro
(`juizes.py`, `originalidade.py`) e o desenho da abertura e do fecho dos episódios.

Conferido por fetch em **2026-10-20**. Marcações:

- **[REGRA]** — texto oficial, conferido na fonte na data acima (paráfrase fiel; trechos
  entre aspas são do documento).
- **[INTERP]** — leitura nossa, decisão de projeto, sem base em número oficial.
- **[CÓDIGO]** — comportamento do nosso `publicar.py`, não política de plataforma.

O que este documento **não** faz: estimar taxa de retenção, percentual de viralização,
"o que o algoritmo prefere". Nenhuma dessas coisas tem fonte oficial conferida aqui.

---

## 1. Fontes oficiais conferidas

### 1.1 YouTube — channel monetization policies (atualização de 15/07/2025)

[REGRA] A categoria "repetitious content" passou a se chamar **"inauthentic content"** e
inclui conteúdo repetitivo ou produzido em massa; a regra de **reused content** não mudou.
O conteúdo precisa ser original e não pode ser mass-produced, genérico, repetitivo nem
manipulativo. Na revisão, o YouTube olha tema, vídeos mais vistos, vídeos mais novos, watch
time, metadados (títulos, thumbnails, descrições) e a página About.

[REGRA] Exemplos de violação citados no documento:

- "minimal variation across videos";
- "characters put in the same situation over and over again with the same outcome";
- "Image slideshows, templated storylines…";
- "AI-generated content made with generic or unoriginal templates".

[REGRA] O que é permitido: a mesma intro/outro, desde que o miolo de cada vídeo seja
diferente; série com personagens recorrentes **se** cada vídeo tem uma storyline distinta.
Também é permitido "using AI to visualize a unique character and narrative you invented".

[REGRA] Conteúdo "unsatisfying" (que também reprova): "repeatedly uses disturbing themes
without building a cohesive narrative", "lacks a clear narrative arc", choque só para
buscar views, visuais realistas que enganam o espectador.

Fonte: <https://support.google.com/youtube/answer/1311392>

### 1.2 YouTube — Shorts monetization

[REGRA] As views elegíveis de Shorts são **"Engaged views"**. Ficam de fora **"Non-original
Shorts"** e compilação sem conteúdo original. **"Shorts over one minute in length that
contain claimed content are blocked"**.

[REGRA] A partir de **01/02/2027**, o requisito de Shorts passa a ser 10 milhões de
qualified Shorts views em 90 dias, com janela até o dia 15 do mês anterior.

Fonte: <https://support.google.com/youtube/answer/12504220>

### 1.3 YouTube — rótulo de IA (blog, 27/05/2026)

[REGRA] O rótulo de conteúdo de IA **fotorrealista** em Shorts passa a aparecer como
overlay no próprio vídeo; há detecção automática desde maio/2026. E, textualmente:
**"a disclosure label alone does not change how a video is recommended or whether it's
eligible to earn money"**.

Fonte: <https://blog.youtube/news-and-events/improving-ai-labels-viewers-creators/>

### 1.4 Instagram — recomendações e originalidade (30/04/2024)

[REGRA] Cópia idêntica é substituída pelo original nas recomendações. Contas que
repetidamente postam conteúdo de outros sem "enhance material" saem das recomendações.
Para ser elegível, o conteúdo precisa ser original e sem watermark visível;
clickbait/engagement bait e **"unoriginal content that is largely repurposed"** ficam fora.

[NAO RECONFIRMADO] A spec antiga do projeto falava em "10+ cópias em 30 dias". O post que
conferimos em 2026-10-20 **não** traz esse número; a descrição oficial é "contas que
repetidamente postam conteúdo de outros sem enhance material". O 10+/30 dias fica como
número não reconfirmado, não como regra citada.

Fonte: <https://creators.instagram.com/blog/recommendations-and-originality>

### 1.5 TikTok — Community Guidelines, Integrity and Authenticity

[REGRA] Regras publicadas em **25/08/2026**, em vigor em **24/09/2026**: rótulo obrigatório
quando IA mostra cenas ou pessoas realistas. E: **"Content is also ineligible for the FYF if
it includes unoriginal or reused material without anything new."**

Fonte: <https://www.tiktok.com/community-guidelines/en/integrity-authenticity>

### 1.6 TikTok — "How TikTok recommends videos for you" (post de 18/06/2020, ainda no newsroom)

[REGRA] Sinal forte de interesse: o usuário **termina** um vídeo mais longo. **Replay**
entra nas primeiras interações. "Not Interested" e skip reduzem a distribuição. Também
está escrito: **"we also don't recommend duplicated content"**. Follower count **não** é
fator direto de recomendação.

Este post é de 2020 e continua publicado. **Não** atualizamos pesos nem inventamos números
de "sinal X vale Y": o documento só descreve sinais.

Fonte: <https://newsroom.tiktok.com/en-us/how-tiktok-recommends-videos-for-you>

### 1.7 Buffer e capa de vídeo

[CÓDIGO] `publicar.py` (`_asset_video`) manda o vídeo ao Buffer sem `thumbnailUrl`: o Buffer
recusa `thumbnailUrl` em vídeo; só há `metadata.thumbnailOffset`, e só para
Instagram/TikTok. YouTube Shorts via Buffer não tem campo de capa. Por isso a capa do canal
vai **queimada no frame 0** (`capa.queimar_no_frame0`, opt-in), e não como thumbnail.

Este item é comportamento do nosso código, **não** uma regra de plataforma conferida hoje.

---

## 2. O que NÃO foi confirmado

- **Não existe fonte oficial de "gancho de 3 segundos"** com número. O "gancho de 3 s" é
  nome interno do projeto; o que existe é a nossa regra de abertura (≤10 palavras na
  primeira frase, ~2 s de fala), em `abertura.REGRAS_GANCHO` — regra **do projeto**, não
  claim de plataforma.
- **Não medimos** o nicho "folk horror brasileiro em inglês" no YouTube, TikTok ou
  Instagram. Não há número de views, retenção ou concorrência conferido aqui.
- **Não há taxa de retenção** oficial nem alvo numérico de retenção. Os documentos falam em
  "engaged views", "finish", "replay", sem percentual público.
- Não conferimos hoje a documentação do Buffer além do que já está implementado em
  `publicar.py`.

---

## 3. Regras acionáveis (cada uma com a fonte)

1. **[INTERP, a partir do sinal oficial de finish/replay do TikTok + regra do projeto]** A
   primeira frase tem no máximo 10 palavras, conflito em 1ª pessoa, sem cenário/moldura.
   A maior fraqueza conhecida do canal é abertura lenta — isso é **diagnóstico do projeto**,
   não estatística de plataforma. Aplicado por `abertura.checar_abertura` no juiz
   `julgar_episodio` e no pipeline.
2. **[REGRA YouTube — inauthentic/repetitious]** Cada episódio precisa de storyline
   distinta. Criatura, estrutura e local não podem repetir na janela do `S01.json`
   (criatura/2, estrutura/3, local/5). Série com o mesmo caminhoneiro é permitida, porque
   cada vídeo tem história própria (o próprio documento permite personagens recorrentes
   com storyline distinta). Aplicado por `juizes.julgar_arco`.
3. **[INTERP]** Open loop falado: a última fala é o gancho que o episódio seguinte retoma na
   primeira fala. Não se resolve a temporada no meio; só o E30 fecha (voz do narrador na
   última fita, luz no capim). Aplicado por `juizes.julgar_episodio` (open loop) e
   `juizes.julgar_ligacao` (ligação entre episódios).
4. **[INTERP, a partir de replay como sinal de interesse no TikTok]** Loop fim→início: um
   objeto/ameaça da última frase já está na primeira, para o replay não parecer outro
   vídeo. Aplicado pelo campo `loop_fim_inicio` e pela checagem homônima no juiz.
5. **[INTERP + CÓDIGO do nosso Buffer]** Cover no frame 0, texto com no máximo 6 palavras,
   dentro da zona segura que `capa.py` já usa (x 130–950, y 420–1500). Isto **não** é regra
   de plataforma: o Buffer recusa `thumbnailUrl` em vídeo e não tem capa para Shorts
   (`publicar._asset_video`), então a capa vai queimada. A única regra de plataforma
   envolvida é a do Instagram, que exige conteúdo original **sem watermark visível**.
   Aplicado por `capa.capa_do_gancho` + `capa.queimar_no_frame0` (opt-in).
6. **[REGRA YouTube inauthentic + TikTok unoriginal + Instagram watermark]** Anti
   fábrica-robô: 8-grama único entre episódios, sem frase-robô ("in this video", "true
   story"…), sem slideshow sem narrativa (mínimo de frases faladas) e QA de imagem
   honesto — mãos/rostos ficam `NOT_MEASURED` enquanto não houver modelo de visão.
   Aplicado por `originalidade.checar_lote` e `originalidade.qa_imagem`.
7. **[REGRA YouTube — "unsatisfying": disturbing themes sem arco coeso, "lacks a clear
   narrative arc"]** O arco S01 (fitas sem remetente a partir do E15, assobio chegando no
   narrador no E28, voz do narrador na última fita no E30) tem de continuar reconhecível no
   lote, sem resolver antes do E30. Aplicado por `julgar_arco` (`FECHO_ANTECIPADO` e o
   fecho do E30).
7b. **[REGRA YouTube inauthentic — "characters put in the same situation over and over
   again with the same outcome" e "templated storylines"]** O lote não pode repetir
   desfecho nem esqueleto de frase: `juizes.desfecho_repetido` limita a 2 episódios a
   reviravolta da família "identidade roubada" (e a voz do narrador só no E30, que é fecho
   do arco) e `juizes.esqueleto_repetido` reprova a mesma frase (4+ palavras, sem criatura,
   local e objeto/chave) em 3+ episódios. Aplicado por `fabrica.escrever_lote`.

8. **[INTERP da spec §3.1.2 do canal]** Folclore: recontar lenda de domínio popular como
   ficção original, nunca colar fonte na narração e nunca dizer "true story". O documento de
   **reused content** do YouTube é a base da regra de não reutilizar material de terceiros
   sem acréscimo: <https://support.google.com/youtube/answer/1311392>.

---

## 4. Como isso vira portão no repo

| Regra | Onde é aplicada |
|---|---|
| Abertura ≤10 palavras, sem cenário, `gancho_tela` ≤6 | `abertura.checar_abertura` chamado por `juizes.julgar_episodio` |
| Storyline distinta, janelas de repetição, fecho só no E30 | `juizes.julgar_arco` contra `docs/canal-en/S01.json` |
| Open loop e ligação entre episódios | `juizes.julgar_episodio`, `juizes.julgar_ligacao` |
| Loop fim→início | `loop_fim_inicio` no juiz |
| Mesmo desfecho / storyline de molde | `juizes.desfecho_repetido` e `juizes.esqueleto_repetido` em `fabrica.escrever_lote` |
| 8-grama único, sem frase-robô, sem slideshow | `originalidade.checar_lote` + juiz |
| QA de imagem honesto | `originalidade.qa_imagem` (`NOT_MEASURED` para mãos/rostos) |
| Cover no frame 0 | `capa.capa_do_gancho`, `capa.queimar_no_frame0` (chamada explícita) |

O revisor de arco em produção é o determinístico (`juizes.RevisorLocal`, `revisor: "local"`).
`juizes.RevisorLLM` existe apenas para deixar claro que uma revisão por LLM **não** roda em
dry-run: ela levanta `RecusaRede` sem abrir socket. Não se declara revisão por LLM quando
ela não aconteceu.
