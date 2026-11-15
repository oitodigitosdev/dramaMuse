> **HISTÓRICO — substituído em 14/11/2026.** Este arquivo preserva a spec
> anterior, inclusive divergências internas e referências a APIs/políticas da época.
> Não é instrução operacional nem comprovação atual de políticas. Consulte
> [a especificação ativa](../spec-ingles-folclore.md) e [o formato editorial](../formato-roteiro.md).

> Cópia versionada da spec do Jarvis. **No repo: v2.4** (episódio longo de ~1:45, ver §0.00000);
> a cópia original era **v2.3.1**, copiada de `/workspace/dramamuse-spec-ingles-folclore-v2.md` (box do Grok Bot) em 25/09/2026 17:02 BRT (mtime do arquivo; sha256 72b1a920741c…). A original continua evoluindo fora do repo: se houver versão mais nova, ela vale; atualize esta cópia num PR `docs/...`. Caminhos `/workspace/dramamuse-en/*` citados abaixo são rascunhos fora do repo.

# dramaMuse → canal em inglês de terror do folclore brasileiro — especificação v2.3.1

Revisão: 25/09/2026 (~16h30 BRT). Base: v1 (`dramamuse-spec-ingles-folclore.md`) + parecer técnico read-only do servidor `69.62.93.146` + código dos PRs abertos em `github.com/marcoscoelhov/dramaMuse` (PR 1 `feat/verificar-contrato-40s`, PR 2 `feat/checkout-producao`) + pesquisa de políticas oficiais (YouTube, Instagram/Meta, TikTok, Buffer API) feita hoje. Nada foi alterado no servidor para escrever este documento.

**v2.1 (25/09/2026 ~16h50 BRT)**: incorpora as respostas do Jarvis às perguntas abertas da v2 (ver §0.0).
**v2.2 (25/09/2026 ~17h00 BRT)**: PRs em merge, decisão dos vídeos PT, música via Pixabay, padrões adotados (ver §0.00).
**v2.3.1 (25/09/2026 ~17h05 BRT)**: alinhada ao PR 3 (commit `25fc4a7`); decisão do backup/`backup-weekly` (ver §0.0000).
**v2.3 (25/09/2026 ~17h30 BRT)**: Telegram, runbook de desligamento do shortsflow, contrato de imagens/tomadas, rascunhos em `/workspace/dramamuse-en/` (ver §0.000).

---

## 0.00000 Changelog v2.3.1 → v2.4 (05/11/2026) — episódio longo de ~1:45

1. **Decisão do Jarvis**: o roteiro aprovado manda no formato. Os roteiros aprovados da
   temporada (E21–E30) têm 237–259 palavras e os juízes cegos deram 8,5+ nesse tamanho; a
   faixa antiga (61–95 s, 106–157 palavras) reprovava todo roteiro aprovado **antes** do TTS
   (`temporada.checar_aprovado_cabe`), e era por isso que o app não saía do lugar.
2. **Contrato `en_folclore` v2.4** (`contrato.py`, fonte única): palavras **(230, 260)**, alvo
   245; duração **(90, 120) s**, alvo 105 s; `palavras_que_cabem()` = **218–276**.
   `juizes.PALAVRAS_MIN/MAX` e `MIN_CENAS/MAX_CENAS` agora **leem o contrato** em vez de
   repetir 106/157.
3. **Taxa da voz medida de novo (05/11/2026)**, com o E21 aprovado (251 palavras): síntese
   Gemini direta **93,2 s** (2,69 palavras/s) e pipeline completo **106,0 s** (2,37
   palavras/s, com as pausas entre cenas). Os **1,66–1,73 palavras/s** de E12/E13 (set/2026)
   não valem mais: com eles o E21 "duraria" 145 s. Por isso a faixa é 90–120 s a
   **2,30–2,42 palavras/s** — o episódio sai com **~1:45–1:50** (acima do piso de 61 s do
   TikTok Creator Rewards).
4. **Tomadas**: a média de 4,5 s continua; em ~106 s isso pede **~24 tomadas**, então a faixa
   vira **(20, 44)** — o teto de 22 tinha sido escrito para 75 s — e `render.planejar_tomadas`
   recebe `tomadas_teto` do contrato. Imagens distintas seguem **12–16** (2 por cena, 6–8
   cenas): o episódio longo reaproveita imagem com outro movimento, não gasta mais MiniMax.
5. **Limites de plataforma conferidos hoje** (dentro da faixa): Instagram Reels até 3 min
   (<https://about.instagram.com/blog/tips-and-tricks/how-to-make-instagram-reels>), YouTube
   Shorts até 3 min (<https://support.google.com/youtube/answer/15424877>) e TikTok via API
   até 10 min. **~1:45 cabe nas três.**
6. **E11–E20 não regeram**: foram produzidos no contrato v2.3 (61–95 s). O `--verificar` de um
   episódio novo usa o contrato vigente; re-verificar um episódio v2.3 reprova em `palavras` e
   isso é esperado (o histórico não é reescrito).

---

## 0.0000 Changelog v2.3 → v2.3.1

1. **Alinhado ao PR 3 (commit `25fc4a7`, `feat(verificar): tomadas e imagens distintas no perfil en_folclore`)**:
   - arquivos `imagem-NN.png` (não `shot-NN`/`img-NN`);
   - `manifesto.tomadas = [{imagem, duracao_s, movimento}]`;
   - imagens distintas contadas por **sha256 do conteúdo**;
   - **mesma imagem + mesmo movimento reprova** (`imagem_movimento`); imagem de tomada ausente reprova (`tomadas_imagens`);
   - contrato `imagens=(12,16)`, `tomadas=(12,22)`.
   - Regras de recorte, "não consecutiva" e dHash entre episódios ficam como requisitos **ainda não implementados** no PR 3.
2. **Decidido pelo Jarvis**: desliga também os `shortsflow-backup-weekly@*` e faz **backup final** antes de parar o shortsflow (R1 obrigatório no runbook).
3. "shot(s)" → "tomada(s)" onde se refere a isso.

## 0.000 Changelog v2.2 → v2.3

1. **Preview/checklist pelo Telegram** (não e-mail):
   - `aviso.py` usa a Telegram Bot API com `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` no `.env` de `dramaMuse-dados`;
   - o Jarvis cria um bot **novo** no BotFather;
   - **Hermes e bots existentes não são tocados**;
   - falha do Telegram não bloqueia a geração, mas o episódio fica pendente (P6, M11).
2. **shortsflow: desligamento autorizado na migração**, sem revogar a chave Gemini. Virou o passo R2 do **runbook de migração** (§7.1), com nomes de unidades conferidos read-only no servidor e comando de volta. **Não executado.**
3. **Contrato visual resolvido: imagens ≠ tomadas.**
   - **12–16 imagens distintas** por episódio; cada imagem pode aparecer em mais de uma **tomada**, com enquadramento/movimento diferentes;
   - **tomadas ≤22**, mínimo `ceil(duração/4,5)`, média ≤4,5 s, máx. 6 s, ≥4 movimentos;
   - P7, P8, M0, M3, M8, M9 e critérios de aceite ajustados. O caso do M0 virou **75 s / ≥17 tomadas**.
4. **Rascunhos para aprovação** em `/workspace/dramamuse-en/`: `identidade.md`, `biblia-folclore.md`, `S01.json` (30 episódios, 12 criaturas, 5 estruturas, validado contra as regras P1/P2).
5. **Horas**: Telegram ≈ e-mail (sem mudança); tomadas +0,5 h no M9. MVP **~75–80 h**.
6. Perguntas abertas atualizadas.

## 0.00 Changelog v2.1 → v2.2

1. **PRs 1 e 2**: merge autorizado pelo Jarvis e **em andamento em outro trabalho**. Esta spec assume os dois no `main`, e a migração do PR 2 continua pré-requisito.
2. **Vídeos PT: decisão tomada**: **privados** no YouTube, **arquivados** no IG, **"Only me"** no TikTok. Feito **uma única vez, na virada, antes do 1º vídeo EN** (§3.7).
3. **Música: NÃO ao Epidemic → Pixabay.**
   - §3.8 reescrita com os termos oficiais da Pixabay.
   - P11 e M16 reescritos: só faixas **sem registro em Content ID**, prova de licença por faixa, status de claim por plataforma, fluxo de contestação e pré-teste privado no YouTube.
   - Custo fixo do Epidemic removido.
4. **Padrões adotados sem objeção**:
   - **voz pronta do Gemini** (M6 escolhe entre as vozes prontas; *Voice design* fica fora);
   - **juiz Jev máx. 2 chamadas/episódio**;
   - ~~preview por e-mail~~ → **Telegram** na v2.3;
   - **lugares reais permitidos**, com "Original fiction inspired by Brazilian folklore." na descrição.
5. **Horas**: M16 2 h → 3 h (registro de prova + pré-teste). MVP **~74–79 h**; escopo completo inalterado (~115–135 h).
6. Perguntas abertas: respondidas marcadas como tal; ficaram só as restantes.

## 0.0 Changelog v2 → v2.1 (respostas do Jarvis)

1. **Contas**: YouTube, IG e TikTok existem, estão no Buffer e o plano comporta. Saem a pergunta sobre contas (nº 1 da v2) e o risco "contas não conectadas".
2. **Conversão, não canal novo**: as **mesmas contas do canal PT** viram o canal EN. Não há canal paralelo.
   - Os IDs obrigatórios do perfil EN são os IDs dessas contas.
   - O cron PT antigo é **substituído** (não removido "à parte"): se ele sobreviver, posta PT nas contas já convertidas.
   - Nova seção **§3.7 Conversão do canal** com riscos, passos e opções para os vídeos PT. A decisão final fica como pergunta aberta.
3. **Piso de 61 s aprovado.**
4. **Revisão em duas fases** (P6 e M11 reescritos):
   - **Fase 1**, episódios 1–12 (4 semanas): revisão humana no app do Buffer, com o bot enviando preview e checklist curto.
   - **Fase 2**: se houver ≤1 rejeição nesses 12, agendamento automático com **portão duplo** (`verificar` + **juiz semântico Jev**). Só vai para humano o que o juiz sinalizar, mais **todo 5º episódio** como amostra.
   - **Regras de volta** para a revisão humana.
5. **Gemini**: reaproveita a chave/projeto do shortsflow. No código do shortsflow as variáveis se chamam `SHORTSFLOW_GEMINI_TTS_API_KEY` / `SHORTSFLOW_GEMINI_API_KEY` (só os nomes foram lidos, nunca o valor). O Jarvis copia o valor para `GEMINI_API_KEY` no `.env` de `dramaMuse-dados`.
6. ~~**Música decidida: Epidemic Sound (plano Creator)**~~ (substituído na v2.2 por Pixabay, §3.8). Mantido da v2.1: incompetech fora da rotação EN, P11 como requisito de catálogo, M16 no MVP.
7. **Meta principal: "estourar o teto de 10"** = 10 milhões de views qualificadas de Shorts em 90 dias. Limiares reconferidos na fonte oficial. Nova seção **§12 Meta e métricas** com sinais por episódio, checkpoints nos episódios 10 e 20, e o registro honesto de que é meta agressiva.
8. **Horas**: MVP ~65 → **~73–78 h**; escopo completo **~115–135 h** (+ juiz, modo automático, aviso de preview, catálogo de música, planilha de métricas).
9. ~~**Custo**: + assinatura Epidemic~~ (removido na v2.2).
10. Perguntas abertas atualizadas: as respondidas saíram.

## 0. Changelog v1 → v2 (curto)

1. **Base de código = `main` + PR 1 + PR 2 mergeados** (v1 foi escrita só sobre o `main`). Tudo que a v1 dizia de `llm.py`, `tts.py`, `pipeline.py`, caminhos e cron foi reescrito em cima do `CONTRATO`, `verificar`, `manifesto.json`, `deploy.sh`, `/projetos/dramaMuse-prod` e `/projetos/dramaMuse-dados`.
2. **`CONTRATO` por perfil**: novo perfil `en_folclore` (v2.4: **132,5–165 s** = ~2:20, **230–260 palavras**, 6–8 cenas, 12–16 imagens distintas, até 44 tomadas; v2.3 era 61–95 s, 150–230 palavras, até 22 tomadas). O perfil PT atual (38–42 s) continua intacto. O piso sobe de 58 para 61 s por causa da regra "over 1 minute" do TikTok Creator Rewards (§3.3).
3. **`verificar` aceita imagens + tomadas** (v2.3.1/PR 3: `imagem-NN.png` + `manifesto.tomadas` `[{imagem, duracao_s, movimento}]`) e passa a checar os requisitos de política (§4).
4. **Gemini sem loop de ritmo** (o ajuste de rate do PR 1 é só do edge-tts), no máximo 1 reescrita por duração e um **teto de chamadas pagas por episódio**.
5. **`PROIBIDOS` ajustados ao folclore**: regiões reais permitidas, criaturas liberadas, só menor *humano* barrado, "cena de dia" removida, alegação de "true story" barrada em inglês.
6. **MUDANÇA DO JARVIS: publicação continua pelo Buffer nas 3 plataformas** (YouTube, Instagram, TikTok), sempre como **rascunho**, com **ID de canal obrigatório por serviço** e falha dura (ID ausente, ID não listado, serviço faltando, mais de uma org sem `BUFFER_ORG`). O cron antigo sai **no mesmo passo** do deploy EN.
7. **Nova seção "Políticas de plataforma"** (§3). As proteções viraram requisitos com critério de aceite verificável (§4, P1–P16).
8. **Cron** fora da janela de picos 13:00–14:20 UTC: `30 23 * * 1,3,5` UTC (seg/qua/sex 20:30 BRT, slot medido como calmo).
9. **shortsflow tratado como desligado.** Ele ainda roda hoje, então desligar vira pré-requisito operacional.
10. **Correções de nomes/fatos da v1** (§2.2): 6 faixas (não 7), 11 linhas no histórico, `tiny.en` não existe em cache, `organizacao()` ignorada, `publicar.py:380` pula serviço em silêncio etc.
11. **Estimativas revisadas**: MVP de 30 episódios **~60–65 h**, escopo completo **~105–125 h** (v1: 72 h).
12. **faster-whisper (M7) adiado** no MVP: cortes por posição da palavra dentro da cena (a fronteira de cena é exata porque o áudio é gerado por cena).

---

## 0.1 Perguntas abertas para o Jarvis (v2.2)

**Respondidas**:
- contas/Buffer (existem, conectadas, plano comporta);
- canal paralelo (não: conversão);
- piso 61 s (aprovado);
- revisão (duas fases);
- chave Gemini (reaproveitar a do shortsflow);
- métrica (10 M/90 dias);
- merge dos PRs 1 e 2 (autorizado, em andamento);
- vídeos PT (privados/arquivados/"Only me", uma vez na virada);
- música (Pixabay, sem Epidemic);
- voz (pronta do Gemini);
- juiz Jev (máx. 2 chamadas);
- preview (~~e-mail~~ → Telegram, v2.3);
- lugares reais (permitidos com o rótulo de ficção);
- horário da fase 2 (21:00 UTC do dia seguinte, calibrável).

**Respondidas na v2.3**: canal do preview (Telegram); desligamento do shortsflow (autorizado na migração, sem revogar a chave, runbook §7.1).

**Restantes**:
1. **Identidade EN**: aprovar nome/handle/About/bios em `/workspace/dramamuse-en/identidade.md`. Recomendação: *The Brazilian Night*, `@thebraziliannight`. O handle do Instagram não foi verificado.
2. **Bíblia do folclore**: revisar `/workspace/dramamuse-en/biblia-folclore.md` e **conferir as fontes marcadas ⚠️** (sobretudo os verbetes de Câmara Cascudo e o trecho da carta de Anchieta). É requisito P4 e bloqueia o M2/M3 em produção.
3. **Fichas de Saci e Curupira** (espírito/guardião adulto, sem traço racial ou infantil, termos permitidos/proibidos definidos na bíblia): aprovar.
4. **Arco da S01** (`/workspace/dramamuse-en/S01.json`, "The Night Road Tapes"): aprovar ou pedir outro arco.
5. **Pré-teste de faixa no YouTube** (upload privado de ~10 s por faixa nova, §3.8): ok fazer à mão?
6. ~~Timers `backup-weekly@*` e backup final~~: **decidido (v2.3.1)**. Desliga junto e faz backup final antes (runbook R1/R2).
7. **Bot do Telegram**: criar no BotFather, colocar `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env` de dados e mandar `/start` ao bot. É ação sua, não pergunta; fica registrado para não esquecer.

---

## 1. Premissas e visão geral

- **Meta**: canal único em inglês de terror com folclore brasileiro, narrador fixo e bíblia da série; episódios de **61–95 s** (alvo ~75 s), **3 por semana** (seg/qua/sex); publicação **pelo Buffer em YouTube + Instagram + TikTok**, nas **mesmas contas do canal PT atual, convertidas para inglês** (§3.7). Aprovação humana nos episódios 1–12, depois agendamento automático com portão duplo (P6).
- **Pré-requisitos (antes de qualquer código desta spec entrar em produção)**:
  1. PR 1 e PR 2 mergeados no `main` (**merge autorizado pelo Jarvis, em andamento em outro trabalho**); migração do PR 2 executada (`/projetos/dramaMuse-prod` + `/projetos/dramaMuse-dados`).
  2. **shortsflow desligado**. Hoje ainda roda: uvicorn em 127.0.0.1:8080 (produção, ~19% CPU), :8082 (staging) e :8084 (jarvis); timers `shortsflow-backup@*` (~04:1x UTC) e `shortsflow-analytics-sync@*` (06:00 UTC). Observação: desligá-lo **não** libera o swap (2,8 G em uso vêm de supermemory ~850 MB RSS, hermes e opencode).
  3. Contas atuais (YouTube, Instagram, TikTok) já conectadas ao Buffer (confirmado pelo Jarvis); IDs anotados no `.env` de dados.
  3b. Passos de conversão do canal (§3.7) feitos **antes** do primeiro episódio EN público.
  3c. Catálogo Pixabay montado conforme P11 (≥3 faixas por humor, todas sem escudo de Content ID, com prova de licença e pré-teste privado no YouTube) **antes** do primeiro episódio (§3.8).
  3d. `GEMINI_API_KEY` no `.env` de dados, com o valor copiado pelo Jarvis de `SHORTSFLOW_GEMINI_TTS_API_KEY`.
  4. `http.server` de preview em 100.125.130.88:8900/8899 repontado para `dramaMuse-dados/out` (ou desligado).
- **Fora do escopo do MVP**: faster-whisper, `subject_reference`, xfade/passada única, capa gerada por código, abastecedor automático de premissas, `destroy` no Cloudinary.

---

## 2. Estado atual verificado (código e servidor)

### 2.1 O que a v1 acertou (confirmado)
`/projetos/dramaMuse` = HEAD `65766cb`, idêntico a `/workspace/dramaMuse-study` (md5 dos `.py`). Python 3.13.13; `edge-tts` 7.2.8 com `boundary="SentenceBoundary"` padrão (`edge_tts/communicate.py:335`); `_falar()` não passa `boundary=` (`tts.py:37`); karaokê proporcional por letras (confirmado em `legendas.ass`); MiniMax entrega 720x1280 (os `cena-*.png` são JPEG 720x1280); ffmpeg 6.1.1 com `ass/zoompan/xfade`; "Arial" cai em Liberation Sans; `listar_canais()` devolve dict `{service: id}` (`publicar.py:46-55`); `needsApproval: False` (`publicar.py:93`); cron `30 23 * * *` em UTC.

### 2.2 Correções à v1

| # | v1 dizia | Real | Onde |
|---|---|---|---|
| 1 | 7 faixas (41 MB) | **6** mp3 (41M inclui `.catalogo.json` de ~1 MB) | `musica/` |
| 2 | `temas_historico.txt` 9 linhas | **11** | servidor |
| 3 | `ALINHADOR_MODELO` alternativa `tiny.en` "em cache" | Em formato faster-whisper há `tiny` (multilíngue), `base`, `small.en` (model.bin 483 MB), `medium`, `distil-large-v3`, `large-v3-turbo`. **Não há `tiny.en`**. `/root/.cache/whisper/tiny.en.pt` é do openai-whisper e não serve | `/root/.cache/huggingface/hub` |
| 4 | não citava | `organizacao()` pega `orgs[0]` se `BUFFER_ORG` não existir | `publicar.py:36-43` |
| 5 | não citava | `listar_canais` só consulta `id service` (sem nome do canal) | `publicar.py:49-54` |
| 6 | não citava | Serviço ausente só imprime "pulando" e retorna `[]`: exit 0, tema consumido | `publicar.py:380-385` |
| 7 | "mudar padrão do `--canais` no cli" | Canais também estão fixos no job | `scripts/job_diario.sh:353`, `cli.py:302` |
| 8 | `llm.py` do `main` | PR 1 já tem `CONTRATO`, `_alvos()`, `_feedback()`, `feedback_duracao()`, `gerar_roteiro(..., medir=)` com reescrita na conversa, `_chamar_llm(base, model, chave, mensagens)` → texto, `PROIBIDOS` e `except AssertionError` | PR 1 `llm.py` |
| 9 | `RITMO = "+10%"`, `sintetizar_cenas(falas, pasta, voz, dry_run)` | PR 1: `RITMO_PCT = 10`, `ritmo_para()`, `sintetizar_cenas(..., ritmo)`, retry 3x com erro em vez de silêncio | PR 1 `tts.py` |
| 10 | ordem imagens → voz | PR 1: **voz logo após o roteiro, antes do MiniMax** (`narrar()` via `medir`) | PR 1 `pipeline.py` |
| 11 | `shot-NN.png` (tomadas), apagar `fala-NN` após render | PR 1: `verificar` faz glob de `cena-*.png`, exige `len(pngs)==len(mp3s)==len(cenas)` e lê `fala-*.mp3`. **Resolvido no PR 3**: `imagem-NN.png` + `manifesto.tomadas` | PR 1 `verificar.py:188,193-194,146-150`; PR 3 `25fc4a7` |
| 12 | MiniMax 1080x1920 | `_origem_pelos_pixels` assume MiniMax = 720x1280 (só sem manifesto) | PR 1 `verificar.py:98-106` |
| 13 | "--rascunho foi usado para validação" | `job.log` só mostra `rascunho=False`. Não confirmado | `out/job.log` |
| 14 | cron novo às 13:00 UTC "evita hora ocupada" | Picos de 60–93% de CPU **13:00–14:20 UTC** em 21, 22 e 25/09; 23:30 UTC foi calmo (~40% ocupado) | `sar` |
| 15 | modelos Gemini/endpoint | `/v1beta/interactions` + `gemini-3.8-flash-tts` conferem com a doc oficial; `generateContent` também aceita 3.8. Nomes de voz prontos no `speech_config` a confirmar | ai.google.dev |

### 2.3 Medições (read-only, 25/09 ~15:58 BRT)
- 2 vCPU EPYC 9354P (AVX-512 VNNI), 7,8 G RAM (4,8 G disponível), swap 2,8/4,0 G, load 0,46/0,62/0,55, steal 5–14%, disco 82% (19 G livres).
- Episódios PT (33 s, 6 imagens): roteiro ~13 s; imagens ~2 min (~20 s cada, sequencial); narração ~30 s; **render 2m16–2m25** (inclui chamada ao Jev); job total 5m34–5m42.
- dramaShorts parado (sem processo/cron; dados de 21/09), não usa Buffer; pode dividir conta MiniMax (não verificado; não li segredos).

---

## 3. Políticas de plataforma (pesquisa de 25/09/2026)

Legenda: **[REGRA]** = texto oficial; **[INTERP]** = interpretação minha ou relato de criadores/imprensa, não é regra escrita.

### 3.1 YouTube

**3.1.1 Monetização: "inauthentic content" (ex-"repetitious content")**. Fonte: <https://support.google.com/youtube/answer/1311392>
- [REGRA] Em 15/07/2025 a política "repetitious content" foi renomeada para **"inauthentic content"** e passou a deixar explícito que inclui conteúdo **repetitivo ou produzido em massa**. A política de **reused content** não mudou.
- [REGRA] O conteúdo deve "Be your original creation" e "Not be mass-produced, generic, repetitive, or manipulative".
- [REGRA] Revisores olham o canal como um todo: tema principal, vídeos mais vistos, mais novos, maior parcela de watch time, **metadados (títulos, thumbnails, descrições)** e a seção **"About"**.
- [REGRA] **Generic or Repetitive**: não monetiza "content that looks like it's made with a template, or that may feel repetitive to viewers after watching several videos in a row". Exemplos proibidos:
  - "minimal variation across videos";
  - "characters put in the same situation over and over again with the same outcome";
  - "Image slideshows, templated storylines… with minimal or no narrative";
  - "AI-generated content made with generic or unoriginal templates giving the impression of mass production without adding the creator's original, authentic insights or perspective".
- [REGRA] **Permitido**: "Same intro and outro… but the bulk of your content is different" e "a series following a set of characters across episodes… in which each video has a distinct storyline, focus, or concept".
- [REGRA] **Unsatisfying or Off-putting**: proibido "repeatedly uses disturbing themes (such as violence or loss) without building a cohesive narrative", "lacks a clear narrative arc", "designed to shock… for the sole purpose of getting views", "deceptive… realistic visuals tricking viewers into believing" algo falso. **Permitido**: "using AI to visualize a unique character and narrative you invented" e "creative tools to assist in delivering a unique, well-researched, or creative narrative".
- [REGRA] **AI Personas Related to Sensitive Topics**: persona IA não pode dar conselho de saúde, jurídico, financeiro ou político.
- [REGRA] Não incentivar engajamento em conteúdo não conforme e depois apagá-lo ou ocultá-lo.
- [INTERP] Relatos de criadores e da imprensa falam de canais de "IA + TTS + imagens" desmonetizados depois da mudança. São relatos, não regra; a aplicação é por canal, não por vídeo.

**3.1.2 Reused content**. Mesma URL.
- [REGRA] Proibido reaproveitar conteúdo sem "significant original commentary, substantive modifications". Inclui "Content that exclusively features **readings of other materials you did not originally create**".
- [INTERP] Para nós: **recontar lenda de domínio popular é ok**, mas o roteiro precisa ser história original e a nota de folclore precisa ser escrita por nós. Nunca ler/colar trechos de livros ou da Wikipedia (obras de Câmara Cascudo têm direitos autorais; fatos não).

**3.1.3 Divulgação de IA ("AI use" / altered or synthetic)**. Fontes: <https://support.google.com/youtube/answer/14328491> e <https://blog.youtube/news-and-events/improving-ai-labels-viewers-creators/>
- [REGRA] Obrigatório divulgar IA que "Generates a realistic scene that didn't actually occur" (também: pessoa real, evento/lugar real alterado). Não precisa para conteúdo "not realistic" (ex.: fantasia) nem para ajuda de produção (roteiro, legenda, título, thumbnail).
- [REGRA] Divulgação feita no upload ("Attributes → AI use"). Desde maio/2026 o YouTube **aplica o rótulo automaticamente** quando detecta IA fotorrealista. Em Shorts o rótulo é **overlay no vídeo**.
- [REGRA] "Disclosing AI content won't limit a video's audience or impact its eligibility to earn money." Quem "consistently choose not to disclose" pode sofrer rótulo manual, remoção ou suspensão do YPP.
- [INTERP] Nossas imagens são fotorrealistas (`ESTILO_FIXO = "photorealistic"`) e mostram cenas que não ocorreram em lugares reais → **divulgar sempre**. Criatura fantástica sozinha poderia ser "não realista", mas pessoas e lugares fotorrealistas puxam para "realista". Não vale arriscar.

**3.1.4 Spam/práticas enganosas**: <https://support.google.com/youtube/answer/2801973>. [REGRA] Metadados enganosos, keyword stuffing e clickbait que não entrega são violação. [INTERP] Títulos "impossíveis" precisam ter relação com o vídeo.

**3.1.5 Shorts**. Fonte: <https://support.google.com/youtube/answer/12504220>
- [REGRA] Shorts seguem as políticas do canal (repetitious/reused).
- [REGRA] "**Shorts over one minute in length that contain claimed content are blocked** and not eligible for monetization". Nossos episódios têm mais de 60 s e usam música de biblioteca → **um claim de terceiro numa faixa incompetech bloqueia o Short**.
- [REGRA] Divisão de receita **hoje**: "To be eligible for Shorts ad and YouTube Premium revenue for each month, you will need to have at least 10 million qualified Shorts views in the last 90 days."
- [REGRA] **A partir de 01/02/2027**: "Starting February 1, 2027, to be eligible to earn a share of Shorts ad revenue from the Creator Pool and YouTube Premium revenue for each month, you will need to have at least 10 million qualified Shorts views in the last 90 days. Total views will be measured against this threshold over the 90 day period ending on the 15th day of the calendar month preceding the month for which earnings are being calculated." O número não muda; o que muda é que o limiar passa a ser checado **todo mês** numa janela fixa.
- [REGRA] **Entrada no YPP via Shorts** (<https://support.google.com/youtube/answer/72851>): "1,000 subscribers with 10 million qualified Shorts views in the last 90 days" (ou 1.000 inscritos + 4.000 horas de long-form). Contam só views de Shorts **públicos no Shorts Feed**. **Não contam** Shorts privados, não listados, apagados, campanhas de anúncio e Image Posts. Novos termos do YPP a aceitar até 31/01/2027.
- [REGRA] Views inelegíveis: "Non-original Shorts… compilations with no original content added".

### 3.2 Instagram / Meta
- **Originalidade**. Fonte: <https://creators.instagram.com/blog/recommendations-and-originality> (30/04/2024).
  - [REGRA] Recomendações favorecem conteúdo original; cópias idênticas são **substituídas pelo original** e recebem rótulo com link ao criador original.
  - [REGRA] Contas que postam **10+ vezes em 30 dias** conteúdo de outros sem "enhance in a material way" saem das recomendações.
  - [REGRA] Conteúdo elegível: "original… has **no visible watermarks**".
  - [REGRA] "unoriginal content that is largely repurposed from another source" e **clickbait/engagement bait** podem ficar fora das recomendações.
- **Rótulo "AI info"**. Fontes: <https://about.fb.com/news/2024/02/labeling-ai-generated-images-on-facebook-instagram-and-threads/> e <https://about.fb.com/news/2024/04/metas-approach-to-labeling-ai-generated-content-and-manipulated-media/>.
  - [REGRA] "We'll require people to use this disclosure and label tool when they post organic content with a **photorealistic video or realistic-sounding audio** that was digitally created or altered, and we may apply penalties if they fail to do so."
  - [REGRA] Rótulo "AI info" também é aplicado por detecção de sinais da indústria (C2PA/IPTC).
- [INTERP] Voz Gemini "realistic-sounding" + vídeo fotorrealista → **rotular sempre**. Postar o mesmo mp4 que vai ao YouTube/TikTok é conteúdo **nosso**, não "cópia". O risco é marca d'água de outra plataforma: nunca baixar do TikTok para repostar.

### 3.3 TikTok
- **AIGC**. Fonte: Community Guidelines, versão agosto/2026, vigente desde 24/09/2026 (<https://www.tiktok.com/community-guidelines/en/overview>). [REGRA] "Edited Media and AI-Generated Content (AIGC): We require **clear labeling** when AI or editing is used to **realistically depict people or scenes**."
- **Creator Rewards / For You**. Fontes: Creator Academy <https://www.tiktok.com/creator-academy/en/article/creator-rewards-program> e termos <https://www.tiktok.com/legal/page/global/tiktok-creator-rewards-program-eea/en>.
  - [REGRA] "original, high-quality content **over 1 minute long**" (termos: "one minute or longer"), 1.000+ views qualificadas no For You.
  - [REGRA] Conteúdo inelegível ao For You é inelegível ao programa. Lista:
    - "**Unoriginal**: … copied from others or has minimal original input or edits";
    - "**Low quality**: … split screens, meaningless reactions, low-quality images, or **slide videos**";
    - "**Clickbait**".
  - [REGRA] 5 violações de vídeo em 30 dias → conta inelegível.
- [INTERP] **"slide videos" é o maior risco de formato para nós**: imagens estáticas com Ken Burns podem ser lidas como slideshow. Mitigação: cortes curtos no ritmo da fala, movimento em toda tomada, legendas animadas, narração autoral e muitas imagens distintas (P7/P8). Não há critério objetivo publicado de onde termina "slide video".

### 3.4 Buffer API: o que dá para setar por plataforma
Fontes: <https://developers.buffer.com/types/YoutubePostMetadataInput.html>, <https://developers.buffer.com/types/InstagramPostMetadataInput.html>, <https://developers.buffer.com/types/TikTokPostMetadataInput.html>, <https://developers.buffer.com/types/CreatePostInput.html>.

| Campo | YouTube | Instagram | TikTok | Código atual |
|---|---|---|---|---|
| `isAiGenerated` | sim | sim | sim ("TikTok video only") | já `True` nos 3 (`publicar.py:65-73`) |
| `madeForKids` | sim (padrão false) | — | — | `False` (`publicar.py:67`) |
| `categoryId` | sim, **obrigatório no create** | — | — | `"24"` Entertainment (`publicar.py:19`) |
| `privacy`, `notifySubscribers`, `license`, `embeddable`, `title` | sim | — | `title` | parcialmente |
| `firstComment`, `shouldShareToFeed`, `type` | — | sim | — | `type reel`, `shouldShareToFeed` |
| `saveToDraft` (topo) | "The post will **not be published until explicitly scheduled**" | | | só com `--rascunho` |
| `needsApproval` (topo) | "Only valid when your posting policy on the target channel requires approval" | | | `False` |
| `aiAssisted` (topo) | "If this post was created with the help of AI" | | | `True` |

- [INTERP] A doc do Buffer **não diz** para qual campo nativo `isAiGenerated` é mapeado (YouTube `containsSyntheticMedia`/"AI use", IG "AI info", TikTok "AI-generated"). **Tem que ser conferido nos pilotos** (P9). Se algum não aparecer, vira passo manual no checklist de aprovação.

### 3.5 Cruzamento com o que o dramaMuse gera: riscos concretos

| Elemento | Risco | Política atingida | Gravidade |
|---|---|---|---|
| Imagens IA fotorrealistas + zoom/pan | "Image slideshows" (YT) / "slide videos", "low-quality images" (TikTok) | YT generic/repetitive; TikTok FYF/CRP | **alta** |
| Estrutura/template fixo (hook → cliffhangers → payoff → CTA) | "templated storylines", "same situation… same outcome" | YT generic/repetitive, unsatisfying | **alta** |
| Narração TTS | sozinha não é violação; vira problema se o texto for genérico | YT "AI… generic templates"; Meta rótulo de áudio realista | média |
| Narrador fixo com abertura/fechamento | permitido ("same intro and outro"), desde que o miolo varie | — | baixa |
| Música de biblioteca (hoje incompetech, 6 faixas) | repetição audível; **claim bloqueia Short >1 min**. O próprio incompetech registrou as músicas no Content ID, então o claim vem se a atribuição não for lida (§3.8) | YT Shorts claimed content | média/alta → média-baixa com Pixabay sem Content ID + pré-teste (§3.8) |
| Histórico PT no mesmo canal | revisão do YPP olha o canal inteiro; vídeos PT de 33 s com 6 imagens são exatamente o formato “slideshow” | YT inauthentic (canal inteiro) | **alta** até decidir §3.7 |
| Cadência seg/qua/sex | nenhuma regra escrita contra frequência | — | baixa |
| Mesmo mp4 nas 3 plataformas | ok (conteúdo próprio); risco só com marca d'água | IG originalidade | baixa |
| Terror "que parece relato real" | "deceptive… tricking viewers into believing" se alegar real | YT unsatisfying/deceptive; TikTok misinformation | média |
| Metadados repetidos (títulos no mesmo molde, hashtags iguais) | revisor do YPP olha metadados | YT generic/repetitive, spam | média |
| Folclore contado com erro / leitura de fonte | "readings of other materials"; rejeição do público | YT reused; reputação | média |
| Duração 58–60 s | inelegível ao CRP do TikTok | TikTok CRP | média |
| Não rotular IA | penalidade/remoção; rótulo automático mesmo assim | YT/Meta/TikTok | **alta** (fácil de evitar) |

### 3.6 O que NÃO vale a pena (mito/folclore de criador)
- **Alterar hash, pitch ou metadados do arquivo** para "escapar de detecção de repetição". A revisão do YPP é humana e por canal, sobre substância. Não protege e parece evasão.
- **Evitar o rótulo de IA com medo de perder alcance/monetização.** O YouTube diz por escrito que não afeta; não rotular é que gera penalidade (e o rótulo automático pega fotorrealismo).
- **"Precisa aparecer rosto/voz humana."** Não há essa regra para conteúdo original. "Creator visible" é só um exemplo de reuso permitido.
- **Trocar a intro/outro a cada vídeo.** A regra explicitamente permite intro/outro iguais; o que precisa variar é o miolo.
- **Limitar frequência para "não parecer fábrica".** Não há regra; 3/semana é baixo.
- **Colocar "#fiction"/disclaimer na narração.** Quebra a imersão, e o PR 1 já proíbe. O lugar certo é a **descrição**.
- **Apagar vídeos fracos para "limpar o canal"** depois de terem engajamento. A política de YPP cita isso como comportamento a evitar. Melhor não publicar (gate humano).
- **Ruído, grão ou zoom extra para "enganar o detector de slideshow".** O que conta é narrativa, ritmo e variedade reais.

### 3.7 Conversão do canal PT → EN (mesmas contas)

**O que as fontes oficiais dizem (e só isso)**
- [REGRA] Na revisão de monetização, os revisores olham o **canal como um todo**: tema principal, vídeos mais vistos, mais novos, com maior parcela de watch time, metadados e "About". "If you have videos that violate our guidelines… monetization may be removed from your **entire channel**" (<https://support.google.com/youtube/answer/1311392>).
- [REGRA] "Creators should not encourage organic engagement on non-compliant content **before deleting or obfuscating** that content" pode levar a remoção do YPP (mesma URL).
- [REGRA] Para os limiares do YPP só contam views de Shorts **públicos**; privados, não listados e apagados não contam (<https://support.google.com/youtube/answer/72851>). "Changes to your video privacy settings or deletion of video might impact the status of your application" (mesma URL; vale **durante** uma candidatura).
- [REGRA] Inscritos existentes contam para o requisito de 1.000 inscritos (72851 não distingue a origem).

**Riscos**
1. **Histórico PT pesa na avaliação do canal inteiro.**
   - [INTERP] Os vídeos PT atuais (≈33 s, 6 imagens com zoom, TTS, template fixo, sem série) são o caso típico de "image slideshow / templated storyline".
   - [INTERP] Se continuarem públicos e entre os "mais vistos" ou com mais watch time, provavelmente representam o canal na revisão, mesmo com os EN corretos.
2. **Audiência BR vs público EN.**
   - [INTERP] Os inscritos atuais escolheram conteúdo em PT. Parte deve não se interessar por EN.
   - O YouTube não publica como a base de inscritos influencia a distribuição inicial de um Short, então **não assumo** nem ganho nem perda de alcance. É para medir: no Studio, "Subscribers vs non-subscribers" e geografia de audiência nos episódios 1–10.
3. **Identidade inconsistente**: nome/handle/About em PT com vídeos em EN confunde espectador e revisor (metadados e About entram na revisão, [REGRA] acima).
4. **"Obfuscar" depois de engajar** ([REGRA] acima): ocultar vídeos EN que foram mal ou ficar alternando privacidade.
   - [INTERP] Ocultar os PT **uma vez, antes do lançamento EN e antes de qualquer candidatura ao YPP**, é uma mudança de direção do canal, não o padrão descrito. Mesmo assim: fazer uma vez, registrar a data e não repetir.

**Passos (checklist da conversão, antes do 1º episódio EN público)**
1. **YouTube**:
   - novo nome e handle (respeitar os limites de troca exibidos no Studio);
   - "About" em inglês descrevendo o processo: folclore pesquisado com fontes, bíblia da série, roteiro autoral, revisão humana, IA declarada;
   - banner/foto;
   - país do canal;
   - Studio → Settings → Upload defaults: idioma do vídeo = English, categoria 24.
   - [INTERP] Não está documentado se os upload defaults se aplicam a uploads via Buffer/API; conferir no piloto. `YoutubePostMetadataInput` do Buffer não tem campo de idioma.
2. **Instagram e TikTok**: nome, @, bio em inglês com a mesma linha editorial; link.
3. **Vídeos PT**: aplicar a decisão (abaixo).
4. **Buffer**: IDs das 3 contas no `.env` de dados (perfil EN); a linha de cron PT antiga é **substituída** no mesmo passo do deploy (§7).
5. **Música**: catálogo Pixabay pronto e pré-testado (§3.8).
6. **Comunicação (opcional)**: um post/Community post avisando a mudança de idioma. Não há efeito algorítmico documentado; é só cortesia com a audiência.

**Opções para os vídeos PT**

| Opção | YouTube | IG / TikTok | Efeito documentado | Efeito provável [INTERP] |
|---|---|---|---|---|
| A. Deixar públicos | nada | nada | views PT recentes continuam contando para os 10 M | PT de template continua representando o canal na revisão |
| B. Playlist "Arquivo PT" (públicos) | playlist | — | idem A | organiza, mas **não tira** os vídeos da revisão |
| C. Não listados | privacidade | IG: arquivar; TikTok: "Only me"/"Friends" | views deixam de contar para limiares | somem do canal/busca; acessíveis por link |
| D. **Privados (recomendado)** | privacidade | IG: **arquivar** (reversível); TikTok: **"Only me"** | idem C | somem para público e buscas; reversível; nada apagado |
| E. Apagar | — | — | irreversível; perde dados | não recomendado |

**DECISÃO (Jarvis, v2.2): D.** Vídeos PT ficam **privados** no YouTube, **arquivados** no IG e em **"Only me"** no TikTok, feito **uma única vez, na virada, antes do 1º vídeo EN**. Não apagar.
- Registrar data/hora da virada em `DRAMAMUSE_DADOS/estado/conversao.md`.
- Não reverter nem repetir. Isso atende ao cuidado com "deleting or obfuscating" citado acima.
- Fundamentos: a revisão é do canal inteiro e o formato PT é o que a política cita. Não listados e privados custam o mesmo em views para os limiares, e D é reversível. Que isso reduz o peso do PT na revisão é [INTERP].

### 3.8 Música: Pixabay (decisão do Jarvis, v2.2)

**O que a Pixabay diz (fontes oficiais)**
- **Licença**. Content License Summary, <https://pixabay.com/service/license-summary/>, e Terms, <https://pixabay.com/service/terms/>:
  - [REGRA] "Use Content for free", "without having to attribute the author", "Modify or adapt Content into new works".
  - [REGRA] Proibido vender/distribuir **"on a Standalone basis"** (sem esforço criativo) e usar "in a misleading or deceptive way".
  - [REGRA] "only the full Content License is legally binding".
  - [REGRA] "certain Content may be subject to additional intellectual property rights… It is your responsibility to check".
- **Atribuição**. Terms §6: [REGRA] "You do not need to credit Pixabay or the contributor… You can provide credit in the following format: 'by [Contributor] via Pixabay'."
- **Uso em vídeo**. FAQ <https://pixabay.com/service/faq/> (seção Music): [REGRA] "You may use Pixabay music in commercial video projects… as long as the music is part of a larger creative work and not distributed as a standalone file." A licença não restringe plataforma: YouTube, IG e TikTok entram como "larger creative work".
- **Content ID (FAQ)**:
  - [REGRA] "some contributors or their distributors may choose to register their tracks with Content ID. This can result in automated claims even when the track is used legally."
  - [REGRA] "**Tracks displaying a shield icon are registered with Content ID** and may trigger claims"; "If you want to reduce the likelihood of automated claims, you may prefer tracks not registered with Content ID".
  - [REGRA] Claim ≠ strike: "A Content ID claim is not a copyright strike… May affect monetisation, visibility, or regional availability."
- **Certificado / prova (FAQ)**: [REGRA] "License certificates are available for tracks registered with YouTube's Content ID. **For other tracks, users should keep the download link, file name, and the Pixabay Content License summary as proof of permitted use.**" E: "Keep records of your downloads (file name, screenshots, or project files)"; "Only download music directly from the official Pixabay site".
- **Filtro**. [INTERP/observado] A busca de música da Pixabay aceita `?contentid=false` na URL (aparece nos links da página de busca). A documentação oficial só cita o **ícone de escudo**, então o critério do catálogo é o escudo, conferido na página da faixa.
- **Contestação no YouTube (FAQ)**: [REGRA] Studio → Content → "See Details" → "Dispute" → "I have permission or a license to use the content", informando título da faixa, **URL da faixa na Pixabay**, link <https://pixabay.com/service/license-summary/> e uma explicação curta do uso.
  - [REGRA] Se rejeitado, o recurso de 2º nível "could escalate to a copyright strike. Only proceed if you're confident".
- **IG/TikTok/Facebook (FAQ)**: [REGRA] "These platforms also use automated detection systems that may **mute or block** content." Contestar com a mesma informação (link da faixa + license summary) e, se preciso, "direct the platform to contact info@pixabay.com".
- **Cláusula de reclamação de infração (Terms §11)**: [REGRA] se houver "a claim relating to any Content and Pixabay might be liable, you have to **stop using the Content immediately**… delete or remove the Content… and let Pixabay know… info@pixabay.com". Aplicação prática: reclamação de infração de terceiro sobre a faixa → faixa sai do catálogo, os vídeos afetados são tratados (abaixo) e a Pixabay é avisada.
- **Shorts >1 min (YouTube)**: [REGRA] "Shorts over one minute in length that contain claimed content are blocked" (<https://support.google.com/youtube/answer/12504220>). Contestação da Pixabay/Studio: o reclamante tem até 30 dias para responder a uma disputa (<https://support.google.com/youtube/answer/2797454>). Para Content ID que **bloqueia**, existe "Escalate to Appeal" com 7 dias de resposta, mas com risco de strike se rejeitado.

**Como usamos com segurança (decisão)**
1. **Só faixas SEM escudo de Content ID**, baixadas direto de pixabay.com. Faixa com escudo **nunca** entra, mesmo com certificado: um certificado resolve uma disputa, não evita o bloqueio do Short >1 min enquanto ela corre.
2. **Prova de licença por faixa** (a Pixabay não emite certificado para faixa sem Content ID):
   - URL da faixa, nome do arquivo e data do download;
   - **screenshot da página da faixa** mostrando ausência de escudo e o autor;
   - cópia datada do License Summary (HTML/PDF);
   - `sha256` do arquivo.
   - Tudo em `DRAMAMUSE_DADOS/musica/provas/<id>/`.
3. **Atribuição**: não exigida, mas **adotada** na descrição do YouTube e na legenda do IG/TikTok ("Music: <título> by <autor> via Pixabay"). É barato, a Pixabay recomenda e deixa a origem visível numa disputa. A parte de "visível numa disputa" é [INTERP].
4. **Pré-teste privado no YouTube** antes de a faixa virar `ok`: upload **privado** manual de ~10 s com a faixa e conferência de claims no Studio após ~1 h.
   - [INTERP] Assumo que o Content ID também analisa uploads privados. Se o pré-teste não mostrar nada em uploads privados, trocar por upload não listado.
   - Não existe pré-teste equivalente para IG/TikTok: começam `desconhecido`.
5. **Status de claim por plataforma** atualizado após cada publicação. Na fase 1 é item do checklist; depois vem da amostra e das notificações.
6. **Faixa com claim em qualquer plataforma sai do catálogo** (`status_claim=claim`) na hora.

**Fluxo quando aparece claim num episódio publicado**
1. **Registrar**: `dramamuse --claim <episodio> --plataforma youtube|instagram|tiktok --tipo content_id|mute|block|infracao`. Marca a faixa como `claim`, retira do catálogo e força a volta para a fase 1 (P6).
2. **YouTube**:
   - contestar no Studio com o roteiro da Pixabay (título, URL, license summary, explicação);
   - **não** escalar ao 2º nível sem confiança, por causa do risco de strike;
   - se o Short >1 min estiver **bloqueado**: [INTERP] usar as opções do Studio de remover o conteúdo reivindicado (trocar/silenciar a música), se disponíveis para o vídeo, **ou** aguardar a disputa.
   - Não apagar nem re-subir o vídeo para "fugir" do claim.
3. **IG/TikTok**: contestar pelo fluxo do app com link da faixa + license summary; se preciso, indicar info@pixabay.com.
4. **Reclamação de infração de terceiro** (não só Content ID do autor): seguir a Terms §11 (parar de usar, avisar a Pixabay).

**Risco residual**: um autor pode registrar a faixa no Content ID **depois** que a baixamos, ou o match pode vir de terceiro.
- Nesse caso o Short >1 min fica **bloqueado no YouTube** durante a disputa (até 30 dias) e pode ser silenciado ou bloqueado no IG/TikTok.
- A fase 1 **não** impede isso: o claim só nasce no upload. O que ela faz é detectar cedo, pelo checklist pós-publicação.
- Mitigações: pré-teste privado, só faixas sem escudo, prova guardada, saída imediata da faixa do catálogo, volta para a fase 1, rotação ampla (≥3 por humor, nunca a mesma faixa em episódios seguidos).
- Isso reduz a exposição, mas não zera.

**Descartados**: Epidemic (vetado pelo Jarvis); incompetech (autor pré-registrou tudo no Content ID); YouTube Audio Library (sem permissão oficial documentada fora do YouTube).

---

## 4. Requisitos de política (proteções verificáveis)

Cada requisito vira código e checagem. "No `verificar`" = reprova o episódio antes de criar rascunho. "Na memória" = checado no SQLite antes de gastar TTS e imagens.

| ID | Requisito | Implementação | Critério de aceite |
|---|---|---|---|
| **P1** | Variedade real de estrutura | `estruturas.py` (MVP: 5 estruturas; LATER: 8); memória | `estrutura` não repete nos últimos 3 e ≤6 vezes em 30; em qualquer janela de 10 episódios, ≥4 estruturas distintas. Teste com 30 registros sintéticos; `dramamuse --relatorio-variedade` lista a distribuição |
| **P2** | Não repetir situação/desfecho | memória: `criatura` (não nos últimos 2; ≤6/30), `tipo_twist` (não nos últimos 4), `local` (não nos últimos 5), `desfecho` e `gancho` com difflib ratio <0,6 contra 30 | Roteiro que viola é regenerado (máx. 2 vezes, dentro do teto P16); o log mostra os motivos. Teste unitário por regra |
| **P3** | Arco de série (série com episódios distintos, permitida pela regra) | `universo/series/SXX.json` em `DRAMAMUSE_DADOS`; cada episódio tem `serie`, `n`, `premissa` única e campo `continuidade` (personagem/local recorrente da bíblia) | Todo episódio publicado tem `serie`/`n`, e o `continuidade` referencia um id existente na bíblia; premissas da série têm ratio <0,6 entre si |
| **P4** | Valor de folclore (pesquisa, contexto) | ficha de criatura na `biblia.md` com `regras` e **`fontes` (≥1 bibliográfica)**; roteiro gera `folklore_note` (2–3 frases escritas pelo modelo a partir da ficha, não copiadas) | `verificar` reprova se a criatura não tiver `fontes` na bíblia ou se `folklore_note` faltar na descrição; n-gram 8 sem coincidência com o texto das `fontes` citadas (quando houver trecho) |
| **P5** | Voz autoral / narrador | abertura e fechamento com 3–4 variantes aprovadas; persona **não dá conselho** (health/legal/finance/politics) | Assinatura ≤15% das palavras da narração; regex barra imperativos de conselho ("you should invest/take/see a doctor…"); variante de abertura não repete no episódio seguinte |
| **P6** | Revisão em duas fases + portão duplo | **Fase 1 (ep. 1–12)**: `saveToDraft=True`, sem `dueAt`; bot envia preview + checklist (≤8 itens) **pelo Telegram** (`aviso.py`); se o Telegram falhar, o episódio fica `pendente_aviso` (não publica, reenvia no próximo job); Jarvis aprova/agenda no app do Buffer e registra `dramamuse --marcar <id> aprovado\|rejeitado --motivo`. **Fase 2** (liberada se ≤1 rejeição nos 12): `verificar` + **juiz Jev** (rubrica JSON: coerência/arco, fidelidade à ficha da bíblia, não-enganoso/sem alegação de real, menor/gore, parecença com os 10 últimos resumos, metadados honestos). Sem flags → `customScheduled` com `dueAt` = próximo horário de publicação (janela de veto ≥12 h). Com flag **ou** episódio nº múltiplo de 5 → rascunho + aviso humano. **Volta para fase 1**: 2 rejeições humanas em qualquer janela de 10, qualquer claim/aviso de plataforma/strike, falha do juiz (erro/timeout) ou `DRAMAMUSE_MODO=humano` | Testes de `decidir_modo()` com históricos sintéticos (0, 1, 2 rejeições; claim; múltiplo de 5; juiz com flag; juiz com erro → rascunho). Nenhum post sai sem `verificar` aprovado. Em fase 1, 0 posts não-draft (teste de `montar_input`). SQLite registra `modo`, `veredito_juiz_json`, `amostra` e `aprovado_por/em` por episódio. Contagem de rejeições só com `--marcar` explícito; episódio sem marcação após 72 h bloqueia a transição |
| **P7** | Diversidade visual | **12–16 imagens distintas** `imagem-NN.png` (2 por cena), distintas por **sha256 do conteúdo** (PR 3). Uma imagem pode voltar em outra tomada **só com outro movimento**. Prompt com ficha fixa da bíblia + enquadramento variado. **Ainda não no PR 3**: dHash contra os últimos 30 episódios; recorte diferente e tomada não consecutiva na repetição (regra do render, M9) | PR 3 (`verificar`): nº de imagens distintas por sha256 em 12–16 (14 arquivos com 3 duplicados = 11 → reprova); mesma imagem + mesmo movimento → reprova (`imagem_movimento`); imagem citada em tomada e ausente → reprova (`tomadas_imagens`). Pendente: nenhuma imagem com Hamming <6 contra os últimos 30 episódios |
| **P8** | Anti-"slide video" | toda tomada com movimento; nunca o mesmo movimento 2x seguidas; ≥4 movimentos distintos; tomada 1,8–6 s; média ≤4,5 s; `tomadas=(12,22)` no contrato (a média ≤4,5 s já força ≥`ceil(duração/4,5)`: 61 s → ≥14; 75 s → ≥17; 95 s → 22); legenda karaokê | PR 3 (`verificar`, lendo `manifesto.tomadas`): 75 s com 17 tomadas e 14 imagens passa; 23 tomadas, tomada de 7 s, média alta ou movimento repetido em seguida reprovam |
| **P9** | Rótulo de IA nas 3 plataformas | `isAiGenerated=True` em `metadata.youtube/instagram/tiktok` + `aiAssisted=True` | Teste unitário de `montar_input` para os 3 serviços; **nos 2 pilotos**, conferir no YouTube Studio ("AI use: Yes"/altered content), no IG ("AI info") e no TikTok ("AI-generated"). Se algum faltar, item obrigatório no checklist de aprovação |
| **P10** | Metadados variados e honestos | formato de título sorteado (pergunta, afirmação impossível, citação, "lugar + criatura", regra numerada), sem repetir nos últimos 3; descrição por template com partes variáveis | título ratio <0,6 contra 30; 3 primeiras palavras distintas dos últimos 10; sem CAPS integral; ≤1 emoji; hashtags 3–5, conjunto não idêntico ao episódio anterior; descrição contém **"Original fiction inspired by Brazilian folklore."**, `folklore_note`, crédito da música e "AI-assisted visuals and voice." |
| **P11** | Catálogo de música Pixabay sem Content ID | `DRAMAMUSE_DADOS/musica/catalogo.json` por faixa: `id`, `arquivo`, `sha256`, `titulo`, `autor`, `url_pixabay`, `baixado_em`, `content_id_registrada` (**deve ser false**; conferido pelo escudo), `prova` (pasta com screenshot + License Summary datado), `licenca` = "Pixabay Content License" + URL, `atribuicao_exigida=false`, `texto_atribuicao` ("Music: … by … via Pixabay"), `pre_teste_youtube` (data + resultado), `status_claim` {youtube, instagram, tiktok} ∈ `ok`\|`claim`\|`desconhecido`, `humor`, `duracao_s`, `usos`. Comandos `dramamuse --musica-adicionar <url> <arquivo>` (calcula sha256 e cria a pasta de prova) e `dramamuse --claim …` | `verificar` reprova: faixa fora do catálogo; `sha256` diferente; `content_id_registrada != false`; pasta de prova sem screenshot ou sem License Summary; `pre_teste_youtube` ausente ou com claim; `status_claim=claim` em qualquer plataforma; descrição/legendas sem `texto_atribuicao`; mesma faixa do episódio anterior. ≥3 faixas `ok` por humor (senão o job aborta **antes** de gastar API). Teste: `--claim` retira a faixa e seta modo fase 1 |
| **P12** | Não alegar fato real / não enganar | `PROIBIDOS` en_folclore (§5 M3): "true story", "real story", "based on true events", "this really happened", "actual case"; anos explícitos `\b(19|20)\d{2}\b`; nenhum nome de pessoa real/pública | Regex nas falas + metadados; teste com casos positivos e negativos |
| **P13** | Sem menor humano, sem gore | regex EN/PT para menor humano em falas **e** prompts (child, kid(s), teen(ager), minor, little/young girl/boy, baby, toddler, criança, menino/a, adolescente); gore (gore, dismember, mutilat, decapitat, blood-soaked); nomes de criaturas liberados | Testes: "Saci"/"Curupira" passam; "a little boy" reprova; "headless mule" passa; "decapitated" reprova |
| **P14** | Duração elegível | CONTRATO en_folclore 61–95 s | `verificar` reprova <61 s ou >95 s |
| **P15** | Sem marca d'água / mesmo arquivo próprio | mp4 renderizado localmente, único arquivo para as 3 | Checagem trivial: mesmo `short_sha256` no manifesto para os 3 posts |
| **P16** | Teto de chamadas pagas | contador por episódio no manifesto (`chamadas_pagas`) | LLM ≤6; Gemini TTS ≤2 sínteses completas (+2 retries de cena); MiniMax ≤24 imagens; Jev ≤2 (humor da música) + ≤2 (juiz). Estourou → episódio `rejeitado`, nada publicado, tema mantido |

---

## 5. Mudanças numeradas (MVP = teste de 30 episódios; LATER = depois)

### M0 — Perfis de CONTRATO e `verificar` v2 — MVP, 6 h
- `contrato.py`: `PERFIS = {"pt_40s": Contrato(...atual...), "en_folclore": Contrato(cenas=(6,8), palavras=(150,230), duracao_s=(61.0,95.0), duracao_alvo_s=75.0, ajuste_ritmo_max_pct=0, imagens=(12,16), tomadas=(12,22), tomada 1,8–6,0 s, média ≤4,5 s, movimentos_distintos_min=4 (nomes como no PR 3), lufs=(-16,-13), ...)}`; perfil escolhido por `DRAMAMUSE_PERFIL` (no `.env` de `DRAMAMUSE_DADOS`); `CONTRATO` = perfil ativo.
- `verificar.py`:
  - perfis com tomadas leem `imagem-NN.png` e `manifesto.tomadas` `[{imagem, duracao_s, movimento}]` (**implementado no PR 3, `25fc4a7`**);
  - `arquivos`: nº de cenas = nº de durações de cena; nº de imagens dentro de `imagens`; nº de tomadas em `tomadas` (12–22);
  - durações de cena lidas do **manifesto** (`duracoes_cenas`) quando `fala-*.mp3` não existir mais;
  - `_origem_pelos_pixels` só sem manifesto, aceitando 720x1280 **e** 1080x1920 como MiniMax quando o manifesto disser;
  - novas checagens P4, P8, P9, P10, P11, P12–P14.
- **Aceite**: `--verificar` de um episódio PT antigo continua dando o mesmo resultado (REPROVADO 33 s < 38 s); episódio EN sintético de **75 s com 14 imagens e 17 tomadas** (média 4,41 s) passa; com 16 tomadas (média 4,69 s) reprova; com 58 s, tomada de 7 s, 11 imagens distintas por sha256, 23 tomadas, mesma imagem + mesmo movimento, movimento repetido em seguida ou só 3 movimentos reprova (casos cobertos pelos testes do PR 3, salvo 58 s e 3 movimentos, que vêm do contrato).

### M1 — Buffer por ID nas 3 plataformas + falha dura — MVP, 5 h
Ver §6. Os IDs são os das **contas atuais** (convertidas para EN). Arquivos: `publicar.py` (`organizacao`, `listar_canais`, `publicar_episodio`, `montar_input`), `cli.py` (padrão de `--canais` vem do perfil), job.

### M2 — Universo mínimo (em `DRAMAMUSE_DADOS`, não no repo) — MVP, 3 h + tempo do Jarvis
- `DRAMAMUSE_DADOS/universo/narrador.md`, `biblia.md` (criaturas com `regras`, `fontes`, **ficha visual** sem termos de menor humano, locais permitidos, nomes), `series/S01.json` (status mutável pelo job, por isso **fora do checkout**: o `deploy.sh` faz `git checkout --detach` e não pode encontrar arquivo versionado sujo).
- Exemplos versionados só em `universo.exemplo/` no repo.
- `src/dramamuse/universo.py`: `carregar_narrador()`, `carregar_biblia()`, `proximo_episodio()`, `marcar_episodio()`.
- **Aceite**: `dramamuse --dry-run --limite 1` com `DRAMAMUSE_DADOS` apontando para uma pasta de teste gera `S01E01` com abertura/fechamento e ≥1 local e ≥1 nome da bíblia.

### M3 — Roteiro v2 enxuto (sobre o `llm.py` do PR 1) — MVP, 9 h
- `SYSTEM` do perfil EN: roteirista do canal, voz do narrador, bíblia no contexto, sem gore, história original sem alegação de real, "Brazilian specificity".
- `_prompt_usuario(episodio, estrutura, restricoes)`, mantendo o mecanismo de `_feedback` / reescrita na conversa do PR 1.
- JSON: `titulo`, `estrutura`, `criatura`, `local`, `gancho`, `tipo_twist`, `desfecho`, `continuidade`, `cenas` 6–8 (cada uma com `fala`, `estilo_voz`, `imagens` = **exatamente 2** por cena no MVP, cada uma com `ancora`, `descricao`, `personagens`, `enquadramento`; as **tomadas** não vêm do roteiro, são derivadas no render, M9), `metadados` (+ `formato_titulo`, `folklore_note`).
- `PROIBIDOS` por perfil (`en_folclore`): metalinguagem EN+PT ("fictional", "made up", "not a true story", "this is fiction", "just a story"), alegação de real (P12), menor humano (P13), gore (P13). **Remover** para EN: "sem lugares reais" (regiões da bíblia permitidas) e "cena de dia".
- Manter `assert`/`AssertionError`, porque o `gerar_roteiro` do PR 1 depende disso. Trocar por exceção própria só junto com o `except` (LATER).
- `max_tokens` 4000 → 8000.
- **Aceite**: `test_llm.py` com modelo local EN passando; casos de reprovação por palavras/cenas/imagens/âncora/regex; 5 roteiros reais com ≥4 estruturas.

### M4 — Memória SQLite + regras de variedade — MVP, 6 h
- `DRAMAMUSE_DADOS/estado/episodios.db` (stdlib `sqlite3`). Tabela `episodios` (v1 M4) + `post_ids_json` (id por serviço), `aprovado_por`, `aprovado_em`, `formato_titulo`, `hashes_imagens`, `faixa`, `chamadas_pagas_json`.
- `checar_repeticao()` implementa P1, P2, P10 (título) e P11 (faixa).
- Regenera no máximo 2 vezes, dentro do teto P16; depois → `rejeitado`.
- **Aceite**: testes da v1 M4 + P1/P2/P10.

### M5 — Gemini TTS + fallback edge, sem loop de ritmo — MVP, 7 h
- `tts.py` vira fachada por perfil. No perfil PT fica o comportamento do PR 1 (edge + `ritmo_para`). No EN: `tts_gemini.py` (REST `/v1beta/interactions` ou `generateContent`; o provider do shortsflow em `/opt/shortsflow/production/current/app/providers/tts.py` serve de referência de SDK), uma chamada **por cena** com `speech_metadata.style` = `estilo_voz`.
- Fallback **por episódio inteiro** para edge (`en-US-…`, com `boundary="WordBoundary"`), nunca mistura vozes; registra `provedor_tts`.
- **Duração**:
  1. mede com ffprobe;
  2. dentro de 61–95 s → segue;
  3. fora → **1** reescrita via `feedback_duracao` (alvo em palavras pela taxa medida) + **1** nova síntese;
  4. ainda fora → `rejeitado`.
  - Não há ajuste de rate: o Gemini não tem rate e `ajuste_ritmo_max_pct=0` no perfil.
- Voz antes das imagens (fluxo do PR 1): não se paga MiniMax por roteiro que não fecha a duração.
- **Aceite**: sem chave, o dry-run funciona; com erro HTTP simulado, episódio inteiro sai em edge; duração fora → no máximo 2 sínteses pagas registradas no manifesto.

### M6 — Teste cego de vozes — MVP, 1,5 h
Como na v1 (script `scripts/amostras_voz.py`). Rodar já: só usa a chave Gemini, não mexe no pipeline.

### M7 — Alinhamento faster-whisper — LATER (5–8 h)
- No MVP os cortes e o karaokê usam **posição da palavra dentro da cena** (a fronteira de cena é exata porque o áudio é gerado por cena), com distribuição proporcional por letras.
- Ligar o M7 se os pilotos mostrarem legenda fora de sincronia. Nesse caso:
  - medir `tiny` vs `small.en` (já em cache);
  - instalar via extra `[align]`;
  - **ajustar o `deploy.sh`** para `pip install -e ".[test,align]"` (hoje só `.[test]`), senão produção cai no fallback para sempre.

### M8 — Imagens: 2 por cena, ficha fixa, dHash — MVP, 4 h
- Loop por imagem (`imagem-NN.png`); `montar_prompt(imagem, biblia)` injeta a ficha fixa; sequencial (12–16 × ~20 s ≈ 4–5,5 min, aceitável 3x/semana).
- dHash para P7.
- Fallback: 2 retries → reusar outra imagem da **mesma cena** (conta como repetição e respeita P7; se cair abaixo de 12 distintas, o episódio reprova) → Pixabay só para paisagem.
- LATER: paralelismo 3 workers com throttle de 10 RPM, `width/height` 1080x1920, seed, `subject_reference`.

### M9 — Render lite — MVP, 8,5 h
- `montar(imagens, audio, ass, saida, bgm)`; `planejar_tomadas()`: primeiro corte de cada imagem na sua âncora (posição proporcional na cena). Quando uma cena precisa de mais tomadas para ficar em ≤4,5 s de média/≤6 s de máximo, divide a janela de uma imagem em 2 tomadas **não consecutivas** (intercalando com a outra imagem da cena) com recorte e movimento diferentes. Tomada 1,8–6 s; total 12–22 (média ≤4,5 s). O `verificar` do PR 3 checa movimento diferente; o recorte diferente e a tomada não consecutiva são garantidos pelo render e ainda não verificados.
- Catálogo `zoom_in`, `zoom_out`, `pan_left/right`, `pan_up/down`, `hold_drift` (`shake` só se `intensidade≥2`); `random.Random(id_episodio)`; P8.
- Cortes secos; pipeline atual de 2 passadas (segmentos + final); upscale 1,5x (1620x2880) em vez de 2x.
- Manifesto grava `tomadas` `[{imagem, duracao_s, movimento}]` (formato do PR 3) e `duracoes_cenas`. Recorte, se registrado, é campo extra opcional.
- LATER: xfade + passada única, capa overlay.

### M10 — Metadados, descrição, About — MVP, 3 h
- Implementa P10. Descrição por template.
- Texto do "About" do canal (manual, feito pelo Jarvis; rascunho meu em `universo.exemplo/about.md`) descrevendo o processo humano: escolha do folclore, bíblia com fontes, revisão dos episódios, IA declarada. Faz parte da conversão (§3.7).
- `post.md` em inglês com checklist de revisão.

### M11 — Revisão em duas fases + juiz Jev + aviso — MVP, 8 h
- `REVISAR.md` por episódio: estrutura, criatura, twist, provedor TTS, fallbacks, duração, tomada média, faixa, `folklore_note`, veredito do juiz, checklist de rótulo IA e claim.
- `aviso.py` (**Telegram Bot API**, bot **novo** criado pelo Jarvis no BotFather; **não tocar no Hermes nem em bots existentes**):
  - variáveis `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` no `.env` de `dramaMuse-dados`;
  - envia `sendVideo` com o `short.mp4` quando ≤48 MB (o limite de upload de bots é 50 MB), senão `sendMessage` com o **link de preview Tailscale**;
  - legenda/mensagem com título, id, duração, modo (fase 1/amostra/flag do juiz), veredito do juiz e **checklist curto** (≤8 itens: gancho nos 2 primeiros segundos, fidelidade ao folclore, nada que alegue fato real, sem menor/gore, legenda sincronizada, música ok, rótulo IA nos 3, metadados honestos), respeitando o limite de legenda de mídia (1.024 caracteres; excedente vai numa segunda mensagem);
  - o token nunca vai para log.
  - **Falha** (sem variável, HTTP ≠ 200, timeout 20 s, 2 tentativas): **não bloqueia a geração**. O rascunho é criado normalmente no Buffer, o episódio fica `pendente_aviso` no SQLite e **nunca** é agendado automaticamente (nem na fase 2). O próximo job reenvia os avisos pendentes antes de gerar o novo. `dramamuse --reenviar-aviso <id>` à mão.
  - **Aceite**: teste com mock de HTTP 500/timeout → episódio `pendente_aviso`, rascunho criado, 0 posts agendados; vídeo de 60 MB → cai para link; token ausente → aviso registrado e job segue.
- `juiz.py`: 1 chamada ao Jev (máx. 2 com retry) com rubrica fixa, resposta JSON `{aprovado, flags[], notas}`. Flags possíveis: `incoerente`, `fora_da_biblia`, `alega_real`, `menor_ou_gore`, `parecido_com_recentes`, `metadados_enganosos`, `baixa_qualidade`. Entradas: roteiro, metadados, ficha da bíblia e resumos dos 10 últimos episódios. Erro ou timeout → **rascunho** (nunca aprova por omissão).
- `decidir_modo()`: fase 1 até 12 episódios **marcados**. Fase 2 se ≤1 rejeição nos 12. Amostra = `n % 5 == 0`. Regras de volta conforme P6.
- Fase 2 publica com `mode=customScheduled` + `dueAt` = próximo `DRAMAMUSE_PUBLICAR_UTC` (padrão 21:00 UTC do dia seguinte, calibrável), o que deixa janela de veto no app do Buffer.
- `dramamuse --marcar <id> aprovado|rejeitado --motivo`, que grava no SQLite (o Buffer não devolve a aprovação).
- LATER: consultar status do post via GraphQL do Buffer para marcar automaticamente.
- **Aceite**: testes de P6; piloto com juiz forçado a sinalizar gera rascunho + aviso; episódio nº 5 da fase 2 sempre vira rascunho.

### M12 — Cron, deploy e lock — MVP, 2,5 h
Ver §7.

### M13 — Limpeza e guarda de disco — MVP, 1 h
- Guarda `df` livre <5 GB → aborta antes de gastar API.
- Intermediários (`fala-*`, WAVs) só apagados **depois** do `verificar` e com `duracoes_cenas` no manifesto.
- `imagem-*.png`/`short.mp4` locais apagados 7 dias após `publicado`/`rejeitado`.
- Cloudinary `destroy`: LATER, só após os 3 serviços publicados + 3 dias.

### M14 — Testes + 2 pilotos — MVP, 6 h
- `pytest` verde (perfis PT e EN).
- 2 episódios reais como rascunho nas **3 contas convertidas**, com conferência de P9 (rótulos) e P11 (claims) após publicação manual.
- Só então ligar o cron.

### M16 — Catálogo de música Pixabay — MVP, 3 h
- Jarvis (ou agente com browser) seleciona ~30–40 faixas instrumentais de tensão/terror **sem escudo de Content ID** em pixabay.com (≥3 por humor), baixa, tira screenshot e roda `--musica-adicionar`. Pré-teste privado no YouTube por faixa.
- `musica.py` escolhe pelo humor (Jev atual) filtrando `ok` + não repetida; injeta `texto_atribuicao` na descrição e nas legendas.
- `dramamuse --claim` conforme §3.8.
- **Aceite**: testes de P11; os 2 pilotos sem claim nas 3 plataformas.

### M21 — Métricas e checkpoints — MVP, 1,5 h
- `DRAMAMUSE_DADOS/metricas/episodios.csv`, preenchido manualmente a partir do Studio/IG/TikTok em D+2 e D+7 (a YouTube Analytics API exige OAuth próprio: LATER).
- `dramamuse --relatorio-metricas` calcula medianas, tercis e projeção de 90 dias (§12).

### LATER (pós-teste)
M7 whisper; M8 paralelo/resolução/`subject_reference`; xfade/passada única/capa (M9/M10); M15 abastecedor de premissas EN; M16+ (mais faixas); M18 opção B do gate + custos; sincronização de status com o Buffer; `destroy` no Cloudinary; 8 estruturas; M20 pronúncia.

---

## 6. Publicação pelo Buffer nas 3 plataformas (perfil EN)

- **Configuração** (`DRAMAMUSE_DADOS/.env`): `DRAMAMUSE_PERFIL=en_folclore`, `BUFFER_API_KEY`, `BUFFER_ORG` (obrigatória se a conta tiver >1 org), `BUFFER_CHANNEL_YOUTUBE`, `BUFFER_CHANNEL_INSTAGRAM`, `BUFFER_CHANNEL_TIKTOK`.
- **Serviços do perfil**: `("youtube", "instagram", "tiktok")`. O job não passa mais `--canais` fixo (`job_diario.sh:353`).
- **Validação antes de subir ao Cloudinary** (`RuntimeError`, exit 1, tema/episódio mantido):
  1. `organizacao()`: >1 org e sem `BUFFER_ORG` → erro;
  2. para cada serviço do perfil: variável de ID ausente → erro;
  3. ID configurado **não aparece** em `listar_canais()` → erro;
  4. ID aparece, mas com `service` diferente → erro;
  5. **nunca** escolher canal pelo tipo de serviço. `listar_canais()` passa a devolver lista `[{id, service, name}]` (confirmar o nome do campo de nome no tipo `Channel` do Buffer) e o log imprime o nome do canal-alvo.
- **`montar_input` no perfil EN**: conforme `decidir_modo()` (P6). Fase 1, amostra ou flag → `saveToDraft=True`, sem `dueAt`. Fase 2 aprovada → `customScheduled` + `dueAt`. Sempre `needsApproval=False`, `aiAssisted=True`, `metadata` por serviço (§3.4) com `isAiGenerated=True`; YouTube `categoryId "24"`, `madeForKids False`; IG `firstComment` = comentário fixado; TikTok `title`.
- **Parcial**: se o 2º ou 3º `createPost` falhar, grava os IDs já criados no SQLite e sai com erro. `dramamuse --republicar <id> --servico tiktok` completa sem duplicar.
- **Travas do PR 1 mantidas**: `exigir_verificacao` roda antes de qualquer rascunho, com o mesmo `short.mp4` (P15).
- **Contas = as do canal PT atual, convertidas** (confirmado: existem, estão no Buffer, o plano comporta). A falha dura continua valendo: protege contra ID trocado, canal desconectado, conta de outro projeto na mesma org ou org errada.
- **Perfil PT**: continua no código (testes), mas **sem cron**. Rodar o perfil PT à mão contra essas contas publicaria PT no canal convertido, então o `.env` de dados só tem o perfil EN e o PT exige `--perfil pt_40s` explícito com confirmação.

---

## 7. Operação: caminhos, deploy, cron, lock

- **Código**: `/projetos/dramaMuse-prod` (checkout do PR 2, só `origin/main` que passou no pytest). **Dados**: `/projetos/dramaMuse-dados` (`.env`, `chaves`, `musica/`, `out/`, `universo/`, `estado/episodios.db`). `/projetos/dramaMuse` fica como checkout de desenvolvimento.
- **Job**: `scripts/job_episodio.sh` (derivado do `job_diario.sh` do PR 2):
  - `cd "$DRAMAMUSE_DADOS"`;
  - `exec 9>/tmp/dramamuse.lock; flock -w 900 9`, mesmo lock e mesma semântica do `deploy.sh`;
  - guarda de disco;
  - `universo.proximo_episodio()` em vez de `head -1 temas.txt`/`sed -i '1d'`;
  - falha → `exit 1` e episódio continua `pendente`.
- **deploy.sh**: instala `.[test]` (MVP); `.[test,align]` quando o M7 entrar.
- **Cron novo** (UTC): `30 23 * * 1,3,5 DRAMAMUSE_DADOS=/projetos/dramaMuse-dados /projetos/dramaMuse-prod/scripts/job_episodio.sh >> /projetos/dramaMuse-dados/out/job.log 2>&1` (seg/qua/sex 20:30 BRT). É o slot medido como calmo, fora dos picos de 13:00–14:20 UTC; rascunhos ficam prontos para revisão na manhã seguinte. Alternativa: `30 10 * * 1,3,5`.
- **Substituição do cron PT antigo no mesmo passo do deploy EN** (uma sessão, na ordem):
  1. `crontab -l > /root/crontab.antes-en`;
  2. substituir a linha `30 23 * * * /projetos/dramaMuse/scripts/job_diario.sh …` (ou a do PR 2) pela linha nova num único `crontab -`;
  3. conferir `crontab -l | grep -c 'job_diario.sh'` = **0** e `grep -c job_episodio.sh` = **1**.
  - **Aceite**: essas duas contagens + `crontab -l` anexado ao log do deploy.
  - Motivo: a linha antiga roda o código PT do checkout de dev e posta **nas mesmas 3 contas que agora são EN**. Se sobrar, o canal convertido recebe vídeos PT de template, que é o pior caso para a revisão de canal inteiro (§3.7), e há duas execuções concorrentes.
  - Ordem relativa à conversão: substituir o cron **antes** de tornar os PT privados e trocar a identidade, para nenhum PT novo sair depois disso.
### 7.1 Runbook de migração (a executar pelo Jarvis/agente na janela de migração; **nada disto foi executado**)

Nomes das unidades conferidos read-only em 25/09 ~17h20 BRT:
- `ss` mapeia 8080 → `shortsflow-production.service`, 8082 → `shortsflow-staging.service`, 8084 → `shortsflow-jarvis.service`;
- timers `shortsflow-backup@{production,staging,jarvis}.timer`, `shortsflow-analytics-sync@{production,jarvis}.timer`, e também `shortsflow-backup-weekly@{production,staging,jarvis}.timer` (desligar junto: **decidido pelo Jarvis**).

- **R0. Pré-checagem (read-only)**: `systemctl list-units --all 'shortsflow*'`, `systemctl list-timers --all 'shortsflow*'`, `ss -ltnp | grep -E ':(8080|8082|8084)'`, `crontab -l`. Conferir se algum proxy (nginx/caddy) aponta para 8080/8082/8084: vai passar a responder 502.
- **R1. Backup final (obrigatório, decidido pelo Jarvis), antes do R2**: `systemctl start shortsflow-backup@production.service` (idem staging/jarvis) e checar o status.
- **R2. Desligar o shortsflow (autorizado pelo Jarvis; NÃO revogar a chave Gemini, NÃO mexer no projeto/faturamento Google, NÃO apagar `/opt/shortsflow`, NÃO tocar no Hermes)**:
  ```
  systemctl disable --now shortsflow-production.service shortsflow-staging.service shortsflow-jarvis.service
  systemctl disable --now shortsflow-backup@production.timer shortsflow-backup@staging.timer shortsflow-backup@jarvis.timer
  systemctl disable --now shortsflow-analytics-sync@production.timer shortsflow-analytics-sync@jarvis.timer
  systemctl disable --now shortsflow-backup-weekly@production.timer shortsflow-backup-weekly@staging.timer shortsflow-backup-weekly@jarvis.timer   # decidido pelo Jarvis (v2.3.1)
  ```
  - **Aceite**: `ss -ltn | grep -cE ':(8080|8082|8084) '` = 0; `systemctl list-timers 'shortsflow*'` sem linhas ativas; `systemctl is-enabled shortsflow-production.service` = disabled.
  - **Volta** (mesmas unidades):
    ```
    systemctl enable --now shortsflow-production.service shortsflow-staging.service shortsflow-jarvis.service
    systemctl enable --now shortsflow-backup@production.timer shortsflow-backup@staging.timer shortsflow-backup@jarvis.timer
    systemctl enable --now shortsflow-analytics-sync@production.timer shortsflow-analytics-sync@jarvis.timer
    systemctl enable --now shortsflow-backup-weekly@production.timer shortsflow-backup-weekly@staging.timer shortsflow-backup-weekly@jarvis.timer
    ```
- **R3. Chave Gemini**: o Jarvis copia o valor de `SHORTSFLOW_GEMINI_TTS_API_KEY` para `GEMINI_API_KEY` no `.env` de `dramaMuse-dados`. Agentes não leem nem copiam o valor. Teste: `dramamuse --dry-run` com a amostra de voz (M6).
- **R4. Deploy EN + substituição do cron PT** (§7 acima, no mesmo passo, com as contagens).
- **R5. Virada do canal** (§3.7): identidade EN, About, upload defaults, vídeos PT privados/arquivados/"Only me", registro em `estado/conversao.md`.
- **R6. Telegram**: `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env` de dados; `dramamuse --testar-aviso` envia mensagem de teste.
- **R7. Pilotos** (M14) e só então descomentar o cron novo.

- **DEPLOY.md**: atualizar a janela de deploy (hoje "20h20–21h10 BRT") para seg/qua/sex 20h20–21h10 BRT; mencionar o perfil.

---

## 8. Custos (marginal por episódio)

Premissas: 75 s, 14 imagens, até 1 reescrita, US$ 1 = R$ 5,40.

| Item | Base | R$ |
|---|---|---|
| Roteiro Muse Spark | assinatura (marginal ~0; limites desconhecidos) | ~0 |
| Jev/TypeSafe (humor da música) | 1–2 chamadas, preço não está no código | ~0,05–0,20 (desconhecido) |
| MiniMax image-01 | 14 × US$ 0,0035 (+retries; teto 24) | 0,26–0,45 |
| Gemini 3.8 Flash TTS | 75 s, 1–2 sínteses (teto P16), preço promocional até 31/12/2026 | 0,09–0,28 (2027: ×2) |
| Juiz Jev (fase 2) | 1–2 chamadas, preço desconhecido | ~0,05–0,20 (desconhecido) |
| Render, edge-tts, Buffer, Cloudinary | local / planos existentes | 0 marginal |
| **Total variável** | | **≈ R$ 0,45–1,10** por episódio; ~13/mês ≈ **R$ 6–14/mês** |
| Música Pixabay | grátis (Pixabay Content License) | 0 |

---

## 9. Estimativas revisadas

### 9.1 Render e CPU (medido vs estimado)
- **Medido**: render PT 33 s / 6 imagens = 2m16–2m25 (≈4,1–4,4 s de relógio por s de vídeo); job total ~5,6 min; slot 23:30 UTC calmo.
- **Estimado**:
  - render 75 s com 17 tomadas (14 imagens) em upscale 2x ≈ 5–5,5 min; com **1,5x ≈ 3,5–4 min** (−30–40% no zoompan, a medir); 95 s ≈ 6,5 min (2x);
  - imagens sequenciais 14 × 20 s ≈ 4,5 min;
  - TTS Gemini ~1–2 min;
  - **episódio completo ≈ 10–14 min**; RAM de pico < 1,5 G (ffmpeg); sem concorrência relevante com o shortsflow desligado.
  - Whisper, se ligado: `small.en` int8 2 threads ~0,5–0,8x tempo real (40–70 s), ~0,6–1 G; `tiny` ~10–20 s.

### 9.2 Horas
| Bloco | h |
|---|---|
| M0 perfis + verificar v2 | 6 |
| M1 Buffer 3 plataformas por ID | 5 |
| M6 vozes | 1,5 |
| M2 universo mínimo | 3 |
| M3 roteiro v2 + PROIBIDOS EN | 9 |
| M4 memória + variedade | 6 |
| M5 Gemini + fallback + teto | 7 |
| M8 imagens 2/cena + dHash | 4 |
| M9 render lite + tomadas + P8 | 8,5 |
| M10 metadados/descrição | 3 |
| M11 duas fases + juiz + aviso Telegram + `--marcar` | 8 |
| M16 catálogo de música Pixabay (prova + pré-teste + `--claim`) | 3 |
| M21 métricas | 1,5 |
| M12 + M13 cron/deploy/lock/limpeza | 3,5 |
| M14 testes + 2 pilotos (3 plataformas) | 6 |
| **MVP** | **~75–80 h** (soma 75; v2.2 ~74–79 h; v2 ~65 h) |
| LATER (M7, M8+, xfade/capa, M15, M16+, M18, sync Buffer, Analytics API, Cloudinary, 8 estruturas, M20) | +42–57 h |
| **Escopo completo** | **~115–135 h** |

Não inclui o tempo do Jarvis: bíblia com fontes, narrador, S01, revisão dos episódios 1–12 + amostras, conversão do canal (§3.7), seleção/download/prova/pré-teste de ~30–40 faixas Pixabay (~2–3 h), métricas em D+2/D+7.

---

## 10. Ordem sugerida para o teste de 30 episódios

0. **Pré-requisitos**: merge dos PRs 1 e 2 + migração do PR 2; shortsflow desligado **sem revogar a chave Gemini compartilhada**; `GEMINI_API_KEY` no `.env` de dados; identidade EN definida (pergunta 1); catálogo Pixabay pronto (P11). A virada dos vídeos PT para privado/arquivado/"Only me" fica no passo 9.
1. **M6** vozes (em paralelo com tudo; o Jarvis escuta enquanto o resto é feito).
2. **M0** perfis + verificar v2.
3. **M1** Buffer por ID nas 3 plataformas (bloqueador de segurança).
4. **M2** universo (Jarvis escreve a bíblia com fontes em paralelo).
5. **M3** roteiro v2 → **M4** memória/variedade.
6. **M5** Gemini (voz escolhida) com teto de chamadas.
7. **M8** imagens → **M9** render lite.
8. **M10** metadados → **M16** catálogo de música → **M11** duas fases/juiz/aviso → **M21** planilha de métricas.
9. **M12/M13** cron/deploy/limpeza: o cron PT antigo é **substituído** no mesmo passo, com o cron novo ainda **comentado**. Logo depois, **conversão do canal** (§3.7: identidade, About, upload defaults, vídeos PT conforme decisão).
10. **M14** testes + 2 pilotos em rascunho nas 3 contas convertidas; conferir rótulos IA, claims, idioma do vídeo e upload defaults; ajustar.
11. Ligar o cron novo → episódios 1–12 em fase 1 (4 semanas) → fase 2 se ≤1 rejeição → até o 30º (~10 semanas). `--relatorio-variedade` e `--relatorio-metricas` nos **checkpoints 10 e 20** (§12).
12. Revisão do teste → decidir o LATER (M7 primeiro se a legenda estiver fora de sincronia; xfade/capa se retenção inicial for fraca).

---

## 11. Riscos (atualizados v2.3)
1. **Classificação como "inauthentic"/"slide video"** continua possível, porque a avaliação é por canal e subjetiva. P1–P10 reduzem, não garantem.
2. **Histórico PT no canal convertido** pesa na revisão de canal inteiro (§3.7). Mitigação decidida: PT privados/arquivados/"Only me" uma vez, na virada.
3. **Cron PT sobrevivente** posta PT nas contas convertidas. Mitigação: substituição com contagem no mesmo passo do deploy (§7).
4. **Mapeamento do `isAiGenerated` do Buffer** para os rótulos nativos não é documentado (P9, conferir nos pilotos).
5. **Juiz Jev** pode deixar passar erro (falso negativo) na fase 2. Mitigação: amostra a cada 5º, janela de veto, volta automática para fase 1.
6. **Música (Pixabay)**: registro tardio no Content ID ou match de terceiro → Short >1 min bloqueado durante a disputa (até 30 dias), ou mudo/bloqueado no IG/TikTok. Mitigações em §3.8 e P11; risco residual não zera.
7. **Chave Gemini compartilhada com o shortsflow**: rotação/revogação ou fim do faturamento daquele projeto derruba o TTS (fallback edge segura, com outra voz).
8. **Gemini 3.8 TTS**: preço dobra em 01/01/2027; nomes de voz e formato de resposta a confirmar na primeira chamada.
9. **Folclore/representação** (Saci, Curupira; lendas deturpadas): bíblia revisada pelo Jarvis.
10. **Meta de 10 M views em 90 dias é agressiva** (§12). Risco de decisão: forçar volume ou clickbait para perseguir a meta aumenta o risco de "inauthentic"/spam.
11. **Telegram** fora do ar ou token inválido: episódios ficam `pendente_aviso`, o que atrasa o calendário mas não publica sem aviso.
12. **Operacional**: disco 82%; swap alto por outros serviços; lock compartilhado com o deploy.

---

## 12. Meta e métricas de sucesso

**Meta principal (Jarvis): "estourar o teto de 10"** = **≥10 milhões de views qualificadas de Shorts em 90 dias** no YouTube. Tecnicamente é um **piso de elegibilidade**, não um teto:
- **hoje**, é o limiar para entrar no YPP via Shorts (com 1.000 inscritos) e para receber a divisão de receita de Shorts;
- **a partir de 01/02/2027**, passa a ser checado **todo mês**, na janela de 90 dias que termina no dia 15 do mês anterior ao mês pago. Fontes: <https://support.google.com/youtube/answer/12504220> e <https://support.google.com/youtube/answer/72851>.
- Contam só views de Shorts **públicos no Shorts Feed** do YouTube. Views de IG e TikTok **não** contam.

**Aritmética (sem benchmark)**: 10 M / 90 dias ≈ **111 mil views qualificadas por dia**. Com 30 episódios em ~70 dias, todos dentro da mesma janela de 90 dias, isso é uma média de **≈333 mil views qualificadas por Short** (ou poucos vídeos muito acima disso).

**Registro honesto**: para um canal recém-convertido de PT para EN, com audiência de outro idioma e ~10 semanas de histórico, **é uma meta agressiva**. Não encontrei fonte oficial com taxas típicas de views de Shorts, então não dá para dizer quão provável é. O teste mede se o formato tem tração; bater 10 M dentro dele é o cenário otimista.

**Sinais por episódio** (definições oficiais em <https://support.google.com/youtube/answer/12220281>), coletados em D+2 e D+7 no `metricas/episodios.csv`:

| Sinal | Onde | Para que serve |
|---|---|---|
| Views (Shorts) | Studio → Content → Shorts | contagem bruta, ritmo para a meta |
| **Stayed to watch** (%) = viewed vs swiped away | Studio → Shorts → "How viewers engaged" | força do gancho/2 primeiros segundos |
| Engaged views | idem | views que passaram dos segundos iniciais |
| Average percentage viewed / Average view duration | idem | retenção de quem ficou (pode passar de 100% com loops) |
| Subscribers gained (por vídeo) | Studio → Analytics do vídeo | conversão; normalizar por 1.000 views |
| Fonte de tráfego (% Shorts feed) e inscritos vs não inscritos | Studio | se a distribuição vem do feed e o peso da base PT |
| IG plays / TikTok views e % For You | apps | secundário (não conta para os 10 M) |

**Metas por episódio: sem números inventados.** No checkpoint 10 calculam-se as **medianas próprias** (stayed to watch, % viewed, inscritos/1.000 views) e elas viram a linha de base. Do episódio 11 em diante, a meta é superar a mediana dos 10 primeiros.

**Checkpoints** (`dramamuse --relatorio-metricas`):
- **Projeção de 90 dias** = views qualificadas acumuladas + (média diária dos últimos 7 dias × dias restantes da janela contada a partir do 1º EN).
- **Episódio 10 (~dia 23)**:
  - 🟢 **Projeção ≥10 M**: manter formato e cadência, sem mudar o que funciona. Aumentar volume só se P1–P10 continuarem verdes (volume sem variedade é o risco "inauthentic").
  - 🟡 **Abaixo de 10 M, mas o ritmo semanal está subindo**: iterar no que os dados apontam. Comparar o tercil superior e o inferior de *stayed to watch*: gancho e primeiros 2 s, formato de título, criatura/tema, faixa de duração (61–70 s vs 80–95 s). Só mudar 1–2 variáveis por vez.
  - 🔴 **Abaixo de 10 M e ritmo estável ou caindo**: revisar o formato (abertura visual, narrador, ritmo de cortes) e checar a audiência (geografia, inscritos PT vs não inscritos). Considerar antecipar o M9 completo (xfade/capa).
- **Episódio 20 (~dia 46)**: repetir o cálculo.
  - 🟢: seguir e preparar a candidatura ao YPP quando houver 1.000 inscritos + 10 M.
  - 🟡: seguir até o 30º com as mudanças que melhoraram a mediana.
  - 🔴: declarar a meta de 10 M **inalcançável neste teste**. Decidir se continua por crescimento (meta ajustada pelos próprios dados) ou pausa, **sem** recorrer a clickbait, repost ou aumento de volume que fira P1–P10.
- Faixas numéricas de 🟡/🔴 para *stayed to watch* etc.: **calibrar com os próprios dados** no episódio 10 (sem fonte oficial de referência).

## 13. Referências oficiais
- YouTube monetization policies (inauthentic, reused, unsatisfying, AI personas): <https://support.google.com/youtube/answer/1311392>
- YouTube disclosing GenAI content: <https://support.google.com/youtube/answer/14328491>
- YouTube blog — AI labels (maio/2026): <https://blog.youtube/news-and-events/improving-ai-labels-viewers-creators/>
- YouTube Shorts monetization policies: <https://support.google.com/youtube/answer/12504220>
- YouTube spam, deceptive practices & scams: <https://support.google.com/youtube/answer/2801973>
- Instagram — recommendations and originality: <https://creators.instagram.com/blog/recommendations-and-originality>
- Meta — labeling AI-generated content (fev/2024): <https://about.fb.com/news/2024/02/labeling-ai-generated-images-on-facebook-instagram-and-threads/>
- Meta — approach to labeling / "AI info" (abr/2024, atualizado): <https://about.fb.com/news/2024/04/metas-approach-to-labeling-ai-generated-content-and-manipulated-media/>
- TikTok Community Guidelines (ago/2026, vigente 24/09/2026): <https://www.tiktok.com/community-guidelines/en/overview>
- TikTok Creator Rewards (Creator Academy): <https://www.tiktok.com/creator-academy/en/article/creator-rewards-program>
- TikTok Creator Rewards Program Terms: <https://www.tiktok.com/legal/page/global/tiktok-creator-rewards-program-eea/en>
- Buffer API — CreatePostInput / YouTube / Instagram / TikTok metadata: <https://developers.buffer.com/types/CreatePostInput.html>, <https://developers.buffer.com/types/YoutubePostMetadataInput.html>, <https://developers.buffer.com/types/InstagramPostMetadataInput.html>, <https://developers.buffer.com/types/TikTokPostMetadataInput.html>
- YouTube Partner Program — eligibility (limiares 1.000 inscritos + 10 M views de Shorts/90 dias; views qualificadas): <https://support.google.com/youtube/answer/72851>
- YouTube content performance metrics (Stayed to watch, Engaged views, APV): <https://support.google.com/youtube/answer/12220281>
- YouTube Audio Library: <https://support.google.com/youtube/answer/3376882>
- incompetech licenses / Content ID: <https://incompetech.com/music/royalty-free/licenses/>, <https://incompetech.com/music/royalty-free/youtube-contentid.html>
- Pixabay: Content License Summary <https://pixabay.com/service/license-summary/>, Terms of Service <https://pixabay.com/service/terms/>, FAQ (Music / Content ID / certificados) <https://pixabay.com/service/faq/>
- YouTube — dispute a copyright claim: <https://support.google.com/youtube/answer/2797454>
- Gemini API (TTS / interactions): <https://ai.google.dev/gemini-api/docs> (endpoint e modelo `gemini-3.8-flash-tts` conferidos na doc oficial no parecer anterior)
