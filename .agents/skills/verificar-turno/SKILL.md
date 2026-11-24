---
name: verificar-turno
description: Use ao mudar scripts/dramamuse-job-en.sh, dramamuse.turno ou os valores de resumo do journal
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, turno, formal, modelo]
    requires_toolsets: [terminal]
---

# Verificar o turno diário (modelo formal)

- **Propriedade**: todo valor de `journal_publicacao.Resumo` tem uma decisão explícita em `dramamuse.turno` (`GERAR`, `REVERIFICAR`, `AGENDAR`, `NADA` ou `FALHA`), o shell só executa essa decisão e o modelo formal prova que o turno não paga geração duas vezes, não agenda sem prova, não transforma publicação conhecida em falha, não trava e nunca regera histórico ambíguo (`T1`–`T5`).
- **Dano**: um `resumo` novo cai no `*)` do shell e o job em produção erra: episódio no ar vira `FALHA` (`85685c4`), `preparado` trava sem agendar (`4c897b1`), `retirado` vira falha (`8e51c3a`) ou um `short.mp4` com verificação vencida é gerado de novo, pagando Runware/TTS (`eab4f72`).

## When to Use
Antes e depois de alterar `scripts/dramamuse-job-en.sh`, `src/dramamuse/turno.py`, `journal_publicacao._summary`/`Resumo` ou `publicar.estado_publicacao`/`_post_result` (o mapa `estado_editorial`).

## Procedure
1. Confira se o modelo ainda espelha o código antes de avançar:
   ```sh
   git diff <sha> -- src/dramamuse/turno.py src/dramamuse/journal_publicacao.py src/dramamuse/publicar.py scripts/dramamuse-job-en.sh
   ```
   Mudou `por_resumo`, `decidir`, `_summary`, `Resumo`/`RESUMOS`, `estado_publicacao` ou o `case "$ACAO"` do wrapper? Atualize o modelo e o `case` no mesmo PR. As mutações leem o código real: se um trecho sumir, o `assert` do mutante falha e manda sincronizar.
2. Rode o comando único:
   ```sh
   .venv/bin/python -m pytest -q tests/formal/test_modelo_turno.py
   ```
   Leia cada resultado com a skill `/statechart`.

## Bounds e o que não cobre
- **Bounds**: `MAX_EVENTOS = 4`, `MAX_ESTADOS = 200`, `MAX_EXPANSOES = 2000`, `MIN_ESTADOS = 30` (canário). Medido: 36 estados, 63 expansões, 2,7 s para o arquivo inteiro (16 testes, incluindo 6 execuções reais do shell e 4 do script histórico). Profundidade 5 não acrescenta estado novo (o espaço abstrato é finito: `journal` × `short.mp4` × `recibo` × `verificar_passa`), por isso 4.
- **Cenário**: cada estado é materializado numa pasta real (`out/<ident>/publicacao.json` escrito pelo `Journal.save` real, `short.mp4` e marcador `recibo.json`); `artifacts.verified` é substituído pelo marcador porque o recibo real custa `verifier_policy()` + bundle a cada estado — o caminho com recibo real (e o `--verificar`/`--modelar` de verdade, com dublês) é `tests/test_wrapper_2030.py`.
- **Não cobre**: o miolo do `auto_agendar`/Buffer (coberto em `tests/test_auto_agendar.py` e `tests/formal/test_modelo_publicacao.py`), o texto do `--verificar` real, o conteúdo de `verificacao.json` (não só "válido ou não"), falha do `--modelar` (o turno só lê o rc) e `DRAMAMUSE_EN_DRY` (os testes de dry-run do wrapper cobrem).

## Bug real vs erro do modelo
- **Bug real**: a sequência usa `turno.decidir`/`Journal.save`/o shell reais e viola `T1`–`T5` sem enfraquecer a invariante. Relate o contraexemplo; não mude o produto neste PR. Se for problema conhecido, isole com `xfail(strict=True, raises=...)` e mantenha o achado.
- **Erro do modelo**: evento com pré-condição impossível no fluxo real, materialização que produz um `publicacao.json` que o `_summary` nunca devolveria (`test_resumos_sao_exatamente_os_que_o_summary_produz` pega), efeito do `executar` que não espelha o shell, ou mutação textual que não encontra mais o trecho (`assert fonte.count(antigo) == 1`). Corrija o modelo; não relaxe a invariante.

## Cobertura (arquivos/funções)
- `src/dramamuse/turno.py`: `Acao`, `Decisao`, `por_resumo` (um ramo por `Resumo` + `assert_never`), `decidir` (journal → recibo → `short.mp4` → gerar), `main`.
- `src/dramamuse/journal_publicacao.py`: `Resumo`, `RESUMOS`, `_summary`.
- `src/dramamuse/publicar.py`: `estado_publicacao`, `_post_result` (mapa `estado_editorial`).
- `scripts/dramamuse-job-en.sh`: `case "$ACAO"` com um ramo por `turno.Acao`, `REVERIFICAR` → `--verificar` → `REVERIFICADO` → agenda, `se_dry` antes de `--verificar`/`--modelar`, `AGENDAR` propagando o rc do `auto_agendar`.
- `tests/test_regras_repo.py`: `test_case_do_turno_cobre_exatamente_turno_acao` (rótulos do `case` iguais a `{a.value for a in turno.Acao}`) e `test_job_nao_decide_resumo_no_shell` (proíbe `PUBLICACAO_`, `publicacao.json` e `estado_publicacao` no wrapper).
- `tests/test_wrapper_2030.py`: fixture `job_isolado` (python falso trata `-m dramamuse.turno` com `runpy`), parametrize derivado de `RESUMOS` para `NADA`.

## Mutações (formas anteriores)
Cada uma reexecuta a função real com um trecho trocado e exige um contraexemplo com a sequência de eventos e a decisão:
- `85685c4^`: `por_resumo` com `no_ar` → `FALHA` → `T3` falha (`journal no_ar decidiu FALHA em vez de NADA`).
- `4c897b1^`: `por_resumo` com `preparado` → `FALHA` → `T4` falha (`journal 'preparado' ... não é agendado no próximo turno`).
- `8e51c3a^`: `por_resumo` com `retirado` → `FALHA` → `T3` falha.
- `eab4f72^`: `decidir` sem o ramo `REVERIFICAR` (short.mp4 sem recibo → `GERAR`) → `T1` falha (`GERAR com ... short.mp4 no disco`).
- **Prova contra a história**: `test_script_antigo_comete_o_erro_que_o_modelo_acusa` extrai `git show <sha>:scripts/dramamuse-job-en.sh` e roda o script ANTIGO no estado do contraexemplo: os três primeiros saem 1 sem gerar/agendar; o `eab4f72^` gera e agenda (`rc 0`), enquanto `turno.decidir` hoje devolve `REVERIFICAR`. Sem histórico no clone, `pytest.skip` com motivo.

sincronizado em: 61f119c5 (base origin/staging; o SHA final é o do commit deste PR)
