# Bots do Marcos no Hermes Agent

Versões Hermes dos bots que o Marcos usa no Grok Bot, com a mesma persona e as mesmas regras de trabalho,
ligados pela mesma continuidade (segundo-cerebro + `docs/HANDOFF.md`).

| Bot | Profile | Único trabalho |
|---|---|---|
| dr eggbot | `eggbot` | desenhar e criar bots (profiles) no Hermes |
| Veredito | `veredito` | assistir vídeo de link e dar ADOTAR/TESTAR/IGNORAR |
| Product Idea Stress Test | `stresstest` | testar ideia de produto até achar a suposição que mata |

## Arquivos

- `personas/<profile>/persona.md`: a persona própria. `personas/_comum.md`: regras comuns + protocolo de continuidade.
- `personas/<profile>/SOUL.md`: o que vai para `~/.hermes/profiles/<profile>/SOUL.md` (= `persona.md` + `_comum.md`). Remonte com
  `for p in eggbot veredito stresstest; do cat hermes/personas/$p/persona.md hermes/personas/_comum.md > hermes/personas/$p/SOUL.md; done`.
- `skills/continuidade-jarvis/`: início/fim de toda tarefa (segundo-cerebro, HANDOFF, memória).
- `skills/assistir-video/`: yt-dlp + `video_analyze` (Gemini auxiliar) com plano B de transcrição + quadros ffmpeg.
- `instalar-personas.sh`: instala/atualiza de forma aditiva (não apaga, não reinicia gateway).

## Como o Hermes carrega isso (doc oficial)

- Um "Bot" do Bot Mode **é um profile**: `~/.hermes/profiles/<nome>/` com `config.yaml`, `.env`, `SOUL.md`, memória, skills, cron
  ([Bot Mode](https://hermes-agent.nousresearch.com/docs/user-guide/bot-mode), [Profiles](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)).
- `SOUL.md` do profile = persona/system prompt, carregado em toda sessão; mudança vale em sessão nova
  ([Personality](https://hermes-agent.nousresearch.com/docs/user-guide/features/personality)).
- `AGENTS.md` do repo entra quando a sessão começa dentro do repo (CLI: diretório atual; gateway/cron: `terminal.cwd`)
  ([Context Files](https://hermes-agent.nousresearch.com/docs/user-guide/features/context-files)).
- Skills do profile: `~/.hermes/profiles/<nome>/skills/`; skills do repo (`.agents/skills/`) só depois de `hermes skills trust`
  ([Skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills)).
- Memória na VPS: supermemory local com `container_tag: hermes-{identity}` (cada bot tem a sua) + containers compartilhados
  `compartilhado`, `projetos`, `pesquisa`, `conteudo-social`, `docs-tecnicos` que todos leem/escrevem
  ([Memory Providers](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory-providers)).

## Teste feito em 25/09/2026 (VPS)

- Os 3 bots, rodados com `hermes -p <bot> chat -Q --oneshot -q "Resuma o estado do dramaMuse..."` a partir de `/root/hermes-work/dramaMuse`, leram
  `segundo-cerebro/README.md`, `perfil/jarvis.md`, a própria página em `bots/`, `projetos/dramamuse.md`, o diário do dia, `AGENTS.md` e `docs/HANDOFF.md`, e resumiram o estado certo
  (produção em `65766cb`, main `4fdf8d6`, PR 3 aberto, migração pendente).
- Veredito e vídeo: `video_analyze` deu `400 Invalid input` (o provider `commandcode` do modelo auxiliar `google/gemini-3.8-flash` não aceita vídeo) e
  `vision_analyze` deu `429` (limite semanal do mesmo provider, o mesmo que trava a extração do supermemory). Hoje o Veredito **não vê imagem nem vídeo** na VPS:
  assiste só pela transcrição (yt-dlp) e mede áudio/quadros com ffmpeg. Para voltar a ver: apontar `auxiliary.vision` do profile `veredito` para um provider que aceite
  vídeo (ex.: Gemini direto com chave própria) — decisão e chave do Marcos.

## Como chamar

- VPS, terminal: `hermes -p veredito chat` (ou o alias `veredito chat`). Uma pergunta só: `hermes -p veredito chat -Q --oneshot -q "..."`.
- Hermes Desktop conectado à VPS: aba **Bots** (cada profile aparece como Bot).
- Telegram: cada bot precisa do **próprio** bot do BotFather (um token só pode ter um dono). Passo do Marcos, abaixo.

## Telegram (passo do Marcos)

Opção A, um bot de Telegram por persona (mais simples de usar):
1. No BotFather: `/newbot` três vezes (ex.: `jarvis_veredito_bot`), guardar os tokens.
2. Na VPS, para cada um: `hermes -p veredito gateway setup` → Telegram → token + seu user ID (o mesmo do bot atual).
3. O gateway já roda multiplexado (`gateway.multiplex_profiles: true`); se o bot novo não responder em 1 min, `hermes gateway restart` fora de horário de uso.

Opção B, sem bot novo: um grupo do Telegram por persona com o bot atual dentro e uma rota em
`gateway.profile_routes` (`platform: telegram`, `chat_id: <id do grupo>`, `profile: veredito`) no `config.yaml` do default +
restart do gateway ([Routing shared-bot chats](https://hermes-agent.nousresearch.com/docs/user-guide/multi-profile-gateways#routing-shared-bot-chats-to-profiles-profile_routes)).

## Desfazer

```sh
for p in eggbot veredito stresstest; do hermes profile delete "$p"; done   # pede confirmação
# volta total da config (profiles, config.yaml, memória local, skills):
tar -xzf /root/backup-hermes-AAAA-MM-DD.tgz -C /
```
