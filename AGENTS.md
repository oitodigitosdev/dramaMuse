# AGENTS.md — dramaMuse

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

## Proibido sem ok explícito do Marcos

- merge de PR sem revisão do Neon `veredito=ok` no head, nenhum achado aberto e CI verde (merge em `staging` dispensa ok novo; a promoção `staging` → `main` dispensa ok novo quando `scripts/conferir_promocao.py <PR>` sai 0 e a CI está verde);
- deploy (`scripts/deploy.sh`) fora do caminho acima, rollback, troca do link do wrapper vivo, migração para `/projetos/dramaMuse-prod` e qualquer outra mudança na VPS de produção;
- mudança de cron (`crontab`), ligar/desligar serviços (shortsflow incluído);
- publicação (Buffer, `--publicar`, rascunho incluso) e upload ao Cloudinary;
- chamadas pagas: MiniMax, Gemini, Muse Spark em lote, GPT-6.2-Sol do roteiro (backend Codex do ChatGPT), Jev além do teste;
- mensagem externa (e-mail, Telegram para terceiros, post, comentário em rede social);
- mexer no Hermes do PC do Marcos.

