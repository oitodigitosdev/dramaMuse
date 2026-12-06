# AGENTS.md — dramaMuse

Instruções para qualquer agente (Hermes, Grok Bot, Cursor, Claude) que trabalhe neste repo.
Estado, decisões e próximos passos: **fonte única no segundo-cérebro** (`projetos/dramamuse.md`
e `projetos/dramamuse-pendencias.md`); como retomar: **`docs/HANDOFF.md`**.
Continuidade entre projetos: repo privado `marcoscoelhov/segundo-cerebro` (protocolo no fim deste arquivo).

## O que é

App Python (`dramamuse`) de vídeos de terror **avulsos e independentes**. Xilogravura
sombria, preto/off-white com acento vermelho é o padrão, sem temporada, callback
ou narrador recorrente. Hydrogen medium → regras locais + Jev → até duas correções
→ crédito da trilha → voz medida → imagens Runware → legenda → render → verificar
→ agendar no próximo horário livre (08:30 ou 21:00 BRT, Buffer). O nome técnico `en_folclore` não implica série.
O job versionado roda em dois turnos por dia (`manha` e `noite`), exporta
`DRAMAMUSE_AUTO_AGENDAR=1` por padrão (decisão do Marcos em 19/11/2026: o avulso aprovado
no `--verificar` publica sozinho; depois do episódio do turno, até 1 avulso aprovado
pendente dos últimos 7 dias também entra na agenda — `pendentes.py`);
`DRAMAMUSE_AUTO_AGENDAR=0` no ambiente volta a só gerar e verificar.
A implantação vigente não é inferida do estado deste checkout.

## Mapa do repo

| Onde | O quê |
|---|---|
| `FEATURE_MAP.md` | o que cada etapa faz, arquivos, artefatos em `out/<slug>/`, como conferir |
| `src/dramamuse/contrato.py` | `CONTRATO`: a tabela única de limites (duração, cenas, palavras, título). Roteiro e `--verificar` usam a mesma |
| `src/dramamuse/verificar.py` | portão de qualidade: mede o episódio pronto, grava `verificacao.json` + `prova.jpg` |
| `src/dramamuse/publicar.py` | Cloudinary + Buffer; recusa sem `verificacao.json` ok com sha256 igual ao `short.mp4` |
| `src/dramamuse/auto_agendar.py`, `pendentes.py` | próximo horário livre (um episódio por horário); até 1 avulso aprovado pendente por turno (7 dias, sem journal), com verificação local antes de agendar; `espera_marcos.json` segura fallback ffmpeg e remotion até `DRAMAMUSE_LIBERACOES_MIN` liberações (`--liberar`/`--recusar` na CLI) |
| `src/dramamuse/pipeline.py`, `llm.py`, `abertura.py`, `tts.py`, `minimax.py`, `render.py`, `subs.py`, `musica.py`, `temas.py` | etapas do pipeline do avulso (inventado e modelado) |
| `src/dramamuse/gasto_gemini.py` | uso de tokens de cada resposta válida do Gemini em `$DRAMAMUSE_DADOS/out/gasto-gemini.jsonl`; falha ao registrar vira aviso e nunca derruba a geração |
| `scripts/dramamuse-job-en.sh <turno>` | o job vivo: gera, verifica e agenda o avulso do turno e até 1 aprovado pendente (`manha`/`noite`); `dramamuse-job-2030-en.sh` é o alias do turno `noite` |
| `scripts/dramamuse-coleta.sh` | coleta diária dos virais (`--coletar-virais`), lock próprio; ocupado sai 0 |
| `scripts/cron-dramamuse.txt` | documentação versionada do cron de produção (coleta + dois turnos); não instala nada |
| `scripts/conferir_promocao.py` | prova que cada commit do PR de promoção vem de um PR mergeado em `staging` com `veredito=ok` no head final; sai 0 só se tudo ok |
| `scripts/deploy.sh` | prepara release e venv isoladas, recusa checkout sujo, mantém versão anterior em falhas |
| `DEPLOY.md` | checkout de produção, pasta de dados, migração e rollback |
| `docs/HANDOFF.md` | como retomar e o que é estável; o estado vigente mora no segundo-cérebro (não duplicar aqui) |
| `docs/spec-ingles-folclore.md` | spec do canal EN (cópia versionada; a original muda fora do repo) |
| `.agents/skills/` | skills do projeto (formato SKILL.md, agentskills.io); Hermes carrega depois de `hermes skills trust` |
| `tests/` | pytest, tudo offline; os testes do verificar geram mídia real com ffmpeg |

## Comandos

```sh
# setup (uv já instalado na VPS e no box)
uv venv .venv && uv pip install --python .venv/bin/python -e ".[test]"

# testes: sempre antes de dizer "pronto"
.venv/bin/pytest -q

# gerar sem gastar nada (placeholders; NUNCA publicável e sempre REPROVA no verificar, é esperado)
.venv/bin/dramamuse --out out --dry-run

# gerar um vídeo independente (o job roda dois turnos por dia; perfil técnico en_folclore)
.venv/bin/dramamuse --out out

# verificar um episódio pronto (código 1 = reprovado)
.venv/bin/dramamuse --verificar out/<slug>

# publicar um episódio já verificado (comando separado; exige autorização)
.venv/bin/dramamuse --publicar --episodio out/<slug>

# liberar ou recusar um episódio que o job segurou em espera_marcos.json
.venv/bin/dramamuse --liberar --episodio out/<slug>
.venv/bin/dramamuse --recusar --episodio out/<slug> --motivo "TEXTO"
```

A fila avulsa (`temas.txt`, `--abastecer-temas`) foi removida da porta de entrada:
o CLI sai com "forma legada removida". `DRAMAMUSE_PERFIL=pt_40s` explícito na
geração também é forma legada; o contrato `pt_40s` e o pipeline interno seguem no
código para os testes.

`carregar_dotenv()` lê o `.env` do diretório atual ou da raiz do checkout. Numa pasta sem `.env`,
só `--dry-run` e `--verificar` funcionam (os outros abortam sem chave, de propósito).

## Branches permanentes

Só existem duas branches remotas longas: **`staging`** (pré-produção) e **`main`** (produção).
Desenvolvimento e PRs entram em `staging`. Merge em `staging` segue sem ok novo quando o PR tem
revisão do Neon com `veredito=ok` para o head, nenhum achado aberto e a CI verde (ok durável do
Marcos, 23/11 e 29/11/2026). A promoção `staging` → `main` não pede nova revisão do Neon quando
`scripts/conferir_promocao.py <PR>` sai 0 e a CI está verde: o script exige, para cada commit do
PR, o PR mergeado em `staging` que o trouxe com `veredito=ok` no head final (decisão do Marcos em
06/12/2026); commit sem PR de origem reprova. O deploy roda com o job parado (`scripts/deploy.sh`
recusa se o lock do job estiver preso). O trabalho de código vai pelo T3 Code (em clone próprio
fora de `/projetos/*`); não criar branches remotas permanentes (`feat/...`, `fix/...`,
`arquivo-vps/...`). Pin da lane E21 fica na tag `lane-e21-candidate` (= `30fe251`), não em branch.

## Regras de trabalho (o nível de qualidade)

1. **Uma coisa por PR, base `staging`.** Trabalho novo parte de `origin/staging` (ou commit
   direto nela com ok). Nome curto `feat/...` / `fix/...` / `docs/...` só como branch
   temporária de PR; depois do merge em `staging`, apague a branch remota.
2. **Commits em português**, no imperativo curto (`feat(verificar): ...`, `docs: ...`).
3. **Antes de dizer "pronto"**: `pytest -q` verde **e** `dramamuse --verificar` no que a mudança afeta.
   Diga quantos testes passaram (número medido, não "deve passar").
4. **Validação com APIs reais** só num snapshot temporário em `/tmp` na VPS, e **sem MiniMax, Cloudinary
   nem Buffer** salvo ok explícito do Marcos naquela conversa (ver skill `validar-sem-gastar`).
5. **Relate o que foi medido vs estimado.** Número medido vem com o comando que o mediu. Estimativa é
   marcada como estimativa.
6. **Não invente dados nem fontes.** Sem fonte, diga "não confirmei".
7. **Nunca force-push nem rebase** de branch já publicada. Correção vira commit novo.
8. **Chaves**: nunca leia, imprima, copie nem comite valores de chave (`.env`, `chaves`, tokens).
   Pode citar o **nome** da variável.
9. **Não edite** a branch de um PR aberto que outro trabalho está tocando, nem a spec original fora do repo.
10. Fale com o Marcos em **pt-BR casual, direto, frases completas**. Sem enrolação, sem elogio.
11. **Trilha só entra com crédito completo** (autor + fonte + licença) e a checagem roda
    **antes** de TTS/imagem (`musica.credito_para_uso`); a biblioteca `musica/` é coberta
    por teste na CI.
12. **Retomada e reuso de roteiro são validados com a forma real do artefato**: o recibo
    Jev vincula o roteiro como o app grava (cenas EN com `imagens`/`estilo_voz`); não
    reconstrua a forma "canônica" com perdas.
13. **Abertura e roteiro EN são julgados pela qualidade da história**: gancho autossuficiente, risco, manifestação, escalada, piora, virada, resolução e fecho com ameaça nova ou ambiguidade. A contagem de palavras e a duração não decidem a aprovação. O Jev avalia o gancho separadamente; recibo vincula roteiro e rubrica.
14. **Vídeos novos são independentes**: não ler temporada para gerar, não exigir
callback, não reaproveitar elenco canônico. O identificador diário é avulso;
`--tema` permite informar uma premissa. Xilogravura é padrão para imagens e capa.
Os arquivos e ferramentas da série ficam para leitura e calibração histórica.

## Regras e o que as aplica

A suíte `tests/` é a lista de regras: cada regra mecânica vive num teste, que a CI roda em todo PR.
Este arquivo não a repete. Erro repetido vira teste novo no mesmo PR que o corrige, não linha de doc.
O que ainda depende de julgamento fica com a revisão do PR:

- tarefa interrompida: antes de continuar, confira branch, PR, produção e saídas;
- estado do projeto não se duplica no repo; `docs/HANDOFF.md` aponta a fonte única;
- trabalho pesado no PC do Marcos (CI, `testa`, render) roda dentro de `agentes.slice`
  (teto de memória) e não pode travar o desktop; o render é coberto por teste em
  `tests/test_remotion_m4.py`.

## Proibido sem ok explícito do Marcos

- merge de PR sem revisão do Neon `veredito=ok` no head, nenhum achado aberto e CI verde (merge em `staging` dispensa ok novo; a promoção `staging` → `main` dispensa ok novo quando `scripts/conferir_promocao.py <PR>` sai 0 e a CI está verde);
- deploy (`scripts/deploy.sh`) fora do caminho acima, rollback, troca do link do wrapper vivo, migração para `/projetos/dramaMuse-prod` e qualquer outra mudança na VPS de produção;
- mudança de cron (`crontab`), ligar/desligar serviços (shortsflow incluído);
- publicação (Buffer, `--publicar`, rascunho incluso) e upload ao Cloudinary;
- chamadas pagas: MiniMax, Gemini, Muse Spark em lote, GPT-6.2-Sol do roteiro (backend Codex do ChatGPT), Jev além do teste;
- mensagem externa (e-mail, Telegram para terceiros, post, comentário em rede social);
- mexer no Hermes do PC do Marcos.

## VPS (só leitura sem ok, exceto `scripts/deploy.sh` pelo caminho aprovado)

- Host `69.62.93.146` (root). Produção **hoje** (migração feita em 25/09/2026 ~21h30 BRT):
  código em `/projetos/dramaMuse-prod` (checkout de `origin/main`) + dados e fila em
  `/projetos/dramaMuse-dados`. Cron documentado em `scripts/cron-dramamuse.txt`: coleta
  `40 7 * * *` (04:40 BRT), turno `manha` `30 8 * * *` (05:30 BRT) e turno `noite`
  `0 21 * * *` UTC = 18:00 BRT em `/root/hermes-work/dramamuse-job-2030-en.sh`
  (alias de `dramamuse-job-en.sh noite`).
  Cada turno gera, verifica e agenda no próximo horário livre (08:30/21:00 BRT) via
  `dramamuse.auto_agendar`; depois do episódio do turno (qualquer resultado), o job
  tenta agendar no máximo 1 avulso aprovado dos últimos 7 dias que ainda não tem
  publicação (`python -m dramamuse.pendentes out --exceto <EP>`). O wrapper exporta
  `DRAMAMUSE_AUTO_AGENDAR=1` por padrão e `=0` no ambiente desliga. Fora esses dois
  casos, publicar continua manual.
- Checkout antigo `/projetos/dramaMuse` intacto para rollback; backups em
  `/root/crontab.antes-prod-2026-09-25` e `/root/dramaMuse-antes-prod-2026-09-25.tgz` (só com ok).
- Agentes trabalham em clone próprio (ex.: `/root/hermes-work/dramaMuse`), **nunca** em `/projetos/*`.

## Continuidade (todo agente, toda tarefa)

Início: `git pull` no `segundo-cerebro` e leia `README.md`, `perfil/` e `projetos/dramamuse.md`
(se existir); depois `git fetch` aqui e leia `docs/HANDOFF.md`.
Fim: registre em `segundo-cerebro/log.md` com `scripts/log.py` e atualize o projeto/decisões lá (commit
`[hermes] ...`, nunca segredo, nunca force-push). Se o processo do repo mudou, atualize
`docs/HANDOFF.md` e `AGENTS.md` em `staging` (PR para `staging`; promoção a `main` segue a regra de **Branches permanentes**).

## Instalação e regressões offline

Use `uv lock --check` e `uv sync --frozen --extra test` em venv própria. FFmpeg e ffprobe são dependências de sistema. A CI roda no Instabox (`instabox-medium`), fora da VPS de produção, e desliga a rede durante toda a suíte. Confira os checks no GitHub e o executor com `instabox ci`; procedimento em `DEPLOY.md#ci-no-instabox`. Os testes de deploy usam remoto Git e lock próprios, nunca o lock operacional. Consulte `DEPLOY.md` para transação, configuração preservada e rollback. Merge não instala código, wrapper ou cron.
