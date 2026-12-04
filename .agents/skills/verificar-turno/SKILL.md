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
- **Propriedade**: `turno.decidir` é total. Journal ilegível, symlink, esquema inválido/desconhecido, `publicacao-tentativa.json` concorrente ou `resumo` ausente/fora de `RESUMOS` viram `FALHA: <ident>/publicacao.json <causa>; confira o arquivo à mão; ...` (uma linha, nunca traceback), e o job sai 1 sem gerar, verificar nem agendar. `estado_publicacao` valida o `resumo` antes do `cast` e nomeia o valor e o arquivo; `decidir` só captura `RuntimeError`/`ValueError`/`OSError` da leitura do journal (`KeyboardInterrupt`/`SystemExit` passam).
- **Dano**: um `resumo` novo cai no `*)` do shell e o job em produção erra: episódio no ar vira `FALHA` (`85685c4`), `preparado` trava sem agendar (`4c897b1`), `retirado` vira falha (`8e51c3a`) ou um `short.mp4` com verificação vencida é gerado de novo, pagando Runware/TTS (`eab4f72`). Tirar o ramo `JA_GERADO` de `decidir` faz o episódio já verificado ser reverificado (e poder regerado) em vez de agendado (#239).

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
   .venv/bin/python -m pytest -q tests/formal/test_modelo_turno.py tests/formal/test_turno_total.py
   ```
   Leia cada resultado com a skill `/statechart`.

## Bounds e o que não cobre
- **Bounds**: `MAX_EVENTOS = 3`, `MAX_ESTADOS = 80`, `MAX_EXPANSOES = 100`, `MIN_ESTADOS = 40` (canário; com 1 evento o BFS vê 38 estados e o BFS da revisão via 36). `MAX_EVENTOS` conta só eventos (ver abaixo); cada evento custa 1 e "turno seguinte sem evento no meio" custa 0.
- **Medido** (BFS do `test_modelo_turno`): **44 estados, 44 expansões, saturação na profundidade 2** — 3, 4, 5 e 6 eventos dão os mesmos 44; 1 evento dá 38. Arquivo inteiro em **3,0 s** (20 testes, incluindo 7 execuções reais do shell e 4 do script histórico). O teste exige `profundidade < MAX_EVENTOS`: se o BFS bater no teto, o espaço abstrato cresceu e o bound sobe junto.
- **Estados iniciais**: os `journal=None` com `short.mp4` e/ou `recibo` (menos recibo sem vídeo, que `artifacts._conferir_vinculo` recusa) + um por `Resumo`. Todo turno pode ser seguido de outro turno (0 evento), e os eventos (`EVENTOS`) são aplicados ao estado **depois** do turno: `agenda_falha` é o `auto_agendar` saindo com rc≠0 depois do `--verificar` aprovado (o shell propaga o rc), que deixa recibo válido e journal ausente. Sem `agenda_falha` o `JA_GERADO` só existiria na lista inicial, não por sequência.
- **Invariantes**: `T1` (não paga duas vezes) e `T2` (não agenda sem prova) olham também o `efeito` executado (`gerou`/`agendou`), não só a `decisao.acao` — um `_gerar` que agendasse sem `--verificar` reprova em `T2`.
- **Cenário**: cada estado é materializado numa pasta real (`out/<ident>/publicacao.json` escrito pelo `Journal.save` real, `short.mp4` e marcador `recibo.json`); `artifacts.verified` é substituído pelo marcador porque o recibo real custa `verifier_policy()` + bundle a cada estado — o caminho com recibo real (e o `--verificar`/`--modelar` de verdade, com dublês) é `tests/test_wrapper_2030.py`.
- **Não cobre**: o miolo do `auto_agendar`/Buffer (coberto em `tests/test_auto_agendar.py` e `tests/formal/test_modelo_publicacao.py`), o texto do `--verificar` real, o conteúdo de `verificacao.json` (não só "válido ou não"), falha do `--modelar` (o turno só lê o rc) e `DRAMAMUSE_EN_DRY` (os testes de dry-run do wrapper cobrem).

## Bug real vs erro do modelo
- **Bug real**: a sequência usa `turno.decidir`/`Journal.save`/o shell reais e viola `T1`–`T5` sem enfraquecer a invariante. Relate o contraexemplo; não mude o produto neste PR. Se for problema conhecido, isole com `xfail(strict=True, raises=...)` e mantenha o achado.
- **Erro do modelo**: evento com pré-condição impossível no fluxo real, materialização que produz um `publicacao.json` que o `_summary` nunca devolveria (`test_resumos_sao_exatamente_os_que_o_summary_produz` pega), efeito do `executar` que não espelha o shell, ou mutação textual que não encontra mais o trecho (`assert fonte.count(antigo) == 1`). Corrija o modelo; não relaxe a invariante.

## Cobertura (arquivos/funções)
- `src/dramamuse/turno.py`: `Acao`, `Decisao`, `por_resumo` (um ramo por `Resumo` + `assert_never`), `decidir` (journal → recibo → `short.mp4` por `is_file()`, a semântica do `[ -f ]` → gerar), `main`.
- `src/dramamuse/journal_publicacao.py`: `Resumo`, `RESUMOS`, `_summary`.
- `src/dramamuse/publicar.py`: `estado_publicacao` (recusa `resumo` ausente ou fora de `RESUMOS` nomeando valor e arquivo), `_post_result` (mapa `estado_editorial`).
- `scripts/dramamuse-job-en.sh`: `case "$ACAO"` com um ramo por `turno.Acao`, `REVERIFICAR` → `--verificar` → `REVERIFICADO` → agenda, `se_dry` antes de `--verificar`/`--modelar`, `AGENDAR` propagando o rc do `auto_agendar`, `FALHA) exit 1` (a linha com o motivo já saiu no `echo "$SEL"`).
- `tests/formal/test_turno_total.py`: gera 304 corrupções determinísticas de um journal válido por `Resumo` (arquivo vazio, JSON truncado, bytes inválidos, lista, nulo, objeto vazio, symlink, `resumo` estranho, cada chave de topo removida, cada valor de topo com tipo errado, `publicacao-tentativa.json` concorrente/nulo/lista/symlink quebrado) e exige decisão, nunca exceção; quando a FALHA é do journal (248 casos), o motivo contém o arquivo afetado (`publicacao.json` ou `publicacao-tentativa.json`) e a causa da exceção.
- `tests/test_regras_repo.py`: `test_case_do_turno_cobre_exatamente_turno_acao` (rótulos do `case` iguais a `{a.value for a in turno.Acao}`) e `test_job_nao_decide_resumo_no_shell` (proíbe `PUBLICACAO_`, `publicacao.json` e `estado_publicacao` no wrapper).
- `tests/test_wrapper_2030.py`: fixture `job_isolado` (python falso trata `-m dramamuse.turno` com `runpy`), parametrize derivado de `RESUMOS` para `NADA` e `test_journal_corrompido_vira_uma_linha_falha_sem_traceback` (rc 1, uma linha, sem gerar/verificar/agendar).

## Mutações (formas anteriores)
Cada uma reexecuta a função real com um trecho trocado e exige um contraexemplo com a sequência de eventos e a decisão:
- `85685c4^`: `por_resumo` com `no_ar` → `FALHA` → `T3` falha (`journal no_ar decidiu FALHA em vez de NADA`).
- `4c897b1^`: `por_resumo` com `preparado` → `FALHA` → `T4` falha (`journal 'preparado' ... não é agendado no próximo turno`).
- `8e51c3a^`: `por_resumo` com `retirado` → `FALHA` → `T3` falha.
- `eab4f72^`: `decidir` sem o ramo `REVERIFICAR` (short.mp4 sem recibo → `GERAR`) → `T1` falha (`GERAR com ... short.mp4 no disco`).
- **revisão do #239** (`test_mutacao_ja_gerado_sem_agendar`): `decidir` sem o ramo `if pronto: ... AGENDAR` → `T4` falha (`journal None com recibo=True não é agendado no próximo turno (decidiu REVERIFICAR)`). Essa é a que o BFS anterior deixava passar, porque o estado gerado+verificado+sem journal nunca era visitado.
- **Prova contra a história**: `test_script_antigo_comete_o_erro_que_o_modelo_acusa` extrai `git show <sha>:scripts/dramamuse-job-en.sh` e roda o script ANTIGO no estado do contraexemplo: os três primeiros saem 1 sem gerar/agendar; o `eab4f72^` gera e agenda (`rc 0`), enquanto `turno.decidir` hoje devolve `REVERIFICAR`. Sem histórico no clone, `pytest.skip` com motivo.
- **Decisão parcial** (`tests/formal/test_turno_total.py::test_mutacao_decidir_parcial`): troca `except (RuntimeError, ValueError, OSError)` por `except (KeyboardInterrupt, SystemExit)` em `decidir` e exige `RuntimeError` em toda corrupção de journal; a base da tarefa (sem o `except`) mostra `Journal._read` levantando `RuntimeError: journal de publicacao ilegivel`. É a prova de que a propriedade "decidir é total" não sobrevive sem o tratamento.
- **Canário de cobertura**: `test_o_bfs_visita_ja_gerado_reverificar_reprovado_e_gerar_aprovado` exige `JA_GERADO` (AGENDAR com journal `None`, alcançado por sequência), `REVERIFICAR` reprovado caindo no gerar e `GERAR` aprovado. Tirar `agenda_falha` faz o canário falhar (e o teste principal acusa o evento sem sequência).

sincronizado em: 9e68a98 (base origin/staging; o SHA final é o do commit deste PR)
