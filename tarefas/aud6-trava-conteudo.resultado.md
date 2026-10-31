# Resultado — aud6-trava-conteudo

Branch: `worker/aud6-trava-conteudo`. Push/PR ficam com o script do worker,
conforme a instrução desta execução. Sem merge, deploy, publicação ou chamada paga.

## Mudança

Continuação do checkout parcial, preservando a integração de `trava-juizes-agendar`,
`protege-congelados` e da capa no frame 0. O verificador consulta
`juizo_roteiro.aprovacao_juizes`; o agendador chama o mesmo verificador antes de
qualquer upload e recusa E11–E16/E20 também no dry-run. Nenhum artefato desses
episódios foi lido ou alterado.

A aprovação exige três modelos identificados e distintos, três notas válidas,
média calculada ≥ 8,5 e zero contradição. Tabela sem identificação, registros
duplicados, contradições ambíguas, ausência do ID EN e tentativa de desligar a
trava por ambiente reprovam. O arredondamento não eleva uma média abaixo do piso.

O título é conferido nos eventos ASS (inclusive estilos genéricos quando o texto
coincide) e por OCR do texto efetivo da capa, com fallback para `titulo`.
O OCR é amostral: frame seguinte, 0,5 s, 1,5 s, 3 s, a cada 2 s e último frame;
não garante ausência em todos os frames nem reconhecimento perfeito. O ASS é
inspecionado integralmente. Karaoke da fala continua permitido.

`molde.gerar` exige transcrições antes de substituir o destino. A CLI expõe esse
caminho com `--conferir-molde rascunho.md --saida molde.md`. Cada linha exige um
link para transcrição existente, com marcas de tempo e texto; isso verifica a
evidência local, não autentica a origem do download.

## Contexto consultado

Consulta somente de leitura pelo GitHub à auditoria
`segundo-cerebro/projetos/auditoria-fluxo-2026-10-31.md` (achado 5 e proposta 6),
aos três `tarefas/*.resultado.md` pedidos no plano e a
`scripts/checar_juizes_s01.py`. Este último pertence ao cérebro, não ao pacote do
app: suas regras de tabela e piso foram consideradas na função compartilhada
`juizo_roteiro.aprovacao_juizes`, já integrada pelo trabalho parcial. Números com
formatação Markdown são aceitos como no script; registros repetidos reprovam.
Não foi criado outro checker de temporada neste repo.

## Prova reproduzível

```sh
uv lock --check
uv sync --frozen --extra test
.venv/bin/pytest -q
.venv/bin/pytest -q tests/test_juizes.py tests/test_auto_agendar.py tests/test_molde.py
.venv/bin/pytest -q -m slow tests/test_verificar.py -k 'ass_com_gancho or ocr_acha_o_titulo or titulo_da_capa or ocr_cobre or estilo_generico'
.venv/bin/python tarefas/aud6-trava-conteudo.prova.py
```

A prova cria somente mídia sintética em `out/aud6-prova`, compara o verificador
da base fixa com o atual, no mesmo MP4 com título até 6,66 s e sem registro de
juízes. Usa os helpers de mídia dos testes e ffmpeg/tesseract reais.

Dry-run executado com uma cópia de `tests/fixtures/s01-teste` dentro do checkout:

```sh
DRAMAMUSE_TEMPORADA="$PWD/out/aud6-prova/temporada" \
RV_CEREBRO="$PWD/out/aud6-prova/cerebro" \
.venv/bin/dramamuse --out out/aud6-prova/dry --dry-run
RV_CEREBRO="$PWD/out/aud6-prova/cerebro" \
.venv/bin/dramamuse --verificar out/aud6-prova/dry/s01e02-season-outline
```

O primeiro comando terminou com código 0 e gerou E02 sintético:

```text
Tomadas: 15 em 14 imagens
juiz_visual: dry-run, pulando
OK  s01e02 season outline
titulos(shadow): dry-run, sem rede
Concluido.
```

A reprovação do artefato dry-run é esperada: placeholders e ausência de aprovação
real não são publicáveis. Logs e artefatos completos ficam em `out/aud6-prova/`
(ignorados pelo Git). Os resumos medidos são anexados abaixo.

## Auditoria de dependências

`uvx --cache-dir out/aud6-prova/.audit-cache pip-audit --path
.venv/lib/python3.13/site-packages --format json --output out/aud6-prova/audit.json`
retornou código 1: 53 vulnerabilidades conhecidas em cinco pacotes do lock
existente (aiohttp 8, certifi 2, multidict 1, pillow 39, urllib3 3).
Dependências e lock não foram alterados nesta tarefa. Atualização é trabalho
separado. Workflows de CI não foram alterados.

## Comparação medida

A execução da prova com `--usar-existente` terminou com código 0. A base
`5bbce2a7637b7a463dc06b80cbd4c44e66fc46ae` aprovou o MP4; o código atual
reprovou o mesmo arquivo por `titulo_fora_do_frame0`, `gancho_tela` e
`aprovacao_juizes`. JSON completo: [prova](aud6-trava-conteudo.prova.json).

O `--verificar` do dry-run retornou código 1 (esperado), registrando a ausência
de aprovação dos juízes, origem placeholder, áudio mudo e as demais limitações
da mídia sintética. A prova está em `out/aud6-prova/dry/s01e02-season-outline/prova.jpg`.

A primeira suíte final acusou 3 fixtures EN sem ID/juízes; foram completadas com
ID E02 e um registro local sintético, mantendo a trava obrigatória. Um teste
adicional confirma a recusa EN sem ID no caminho completo do verificador.

## Arquivos

- `AGENTS.md`
- `FEATURE_MAP.md`
- `README.md`
- `docs/HANDOFF.md`
- `scripts/dramamuse-job-2030-en.sh`
- `src/dramamuse/audiovisual.py`
- `src/dramamuse/auto_agendar.py`
- `src/dramamuse/auto_proximo.py`
- `src/dramamuse/capa.py`
- `src/dramamuse/cli.py`
- `src/dramamuse/congelados.py`
- `src/dramamuse/fabrica.py`
- `src/dramamuse/juizo_roteiro.py`
- `src/dramamuse/molde.py`
- `src/dramamuse/pipeline.py`
- `src/dramamuse/subs.py`
- `src/dramamuse/temporada.py`
- `src/dramamuse/verificar.py`
- `tarefas/aud6-trava-conteudo.prova.json`
- `tarefas/aud6-trava-conteudo.prova.py`
- `tarefas/aud6-trava-conteudo.resultado.md`
- `tests/test_audiovisual.py`
- `tests/test_auto_agendar.py`
- `tests/test_canal_en.py`
- `tests/test_capa.py`
- `tests/test_congelados.py`
- `tests/test_fabrica_temporada.py`
- `tests/test_gancho_tela.py`
- `tests/test_geracao_staging.py`
- `tests/test_juizes.py`
- `tests/test_molde.py`
- `tests/test_recuperacao.py`
- `tests/test_roteiro_aprovado.py`
- `tests/test_verificar.py`
- `tests/test_verificar_estados.py`

## Resultados finais medidos

- `uv lock --check` e `uv sync --frozen --extra test`: código 0.
- `OMP_THREAD_LIMIT=1 .venv/bin/pytest -q`: **1600 passed, 11 skipped, 38 deselected in 118.27s**.
- `.venv/bin/pytest -q tests/test_juizes.py tests/test_auto_agendar.py tests/test_molde.py`: **64 passed in 25.48s**.
- `.venv/bin/pytest -q tests/test_verificar_estados.py`: **28 passed in 2.77s**.
- Seleção de testes de título com `-m slow` (ASS, fallback, OCR após frame 0 e aos 30 s): **8 passed, 26 deselected in 0.96s**.
- Seleção com `test_ocr_do_titulo_visivel_em_1_5s_reprova` (MP4 real + OCR): **6 passed, 25 deselected in 288.00s**.
- Dry-run completo: código 0; verificação do dry-run: código 1 esperado.
- Comparação da base com o atual no mesmo MP4: código 0; base aprova, atual reprova.
- `git diff --check`: código 0.

## Pendências

Push e abertura do PR pelo script do worker, conforme o limite explícito da
execução. Os 53 alertas de dependências do lock existente ficam registrados
para uma tarefa separada. Não houve push, PR, merge, deploy ou publicação aqui.

## Retomada do worker

O checkout foi retomado limpo no commit `e73de85`, com a implementação e a
prova acima já registradas. Não foi necessário refazer as travas.

A revisão encontrou que a fixture `sem_avisar_de_verdade` apagava o caminho do
script de aviso e permitia o fallback para o script externo padrão. Agora a
fixture aponta para um caminho inexistente em `tmp_path`; somente os testes de
envio substituem esse caminho por seus scripts falsos locais. Também elimina a
dependência do flag de aviso herdado do ambiente. Nenhum script externo de aviso
foi chamado nesta retomada.

Validação repetida nesta retomada:

- `OMP_THREAD_LIMIT=1 .venv/bin/pytest -q tests/test_auto_agendar.py`:
  **33 passed in 11.89s**.
- `OMP_THREAD_LIMIT=1 DRAMAMUSE_AVISO=0 .venv/bin/pytest -q`:
  **1600 passed, 11 skipped, 38 deselected in 136.49s**.
- `OMP_THREAD_LIMIT=1 DRAMAMUSE_AVISO=0 .venv/bin/python
  tarefas/aud6-trava-conteudo.prova.py --usar-existente`: código 0;
  base aprova o MP4 sintético, atual reprova por título depois do frame 0 e
  falta dos juízes, reproduzindo o JSON anexado.
- `git diff --check`: código 0.

A primeira rodada desta retomada, com avisos desligados por ambiente e a fixture
antiga, apresentou duas falhas nos testes que esperam o envio ao script falso;
foi interrompida e substituída pela execução completa verde acima depois da
correção da fixture. O dry-run já concluído foi preservado, sem gerar novamente.

## Retomada final — amostra do último frame

Checkout recebido limpo em `776f4c3`; auditoria e resultados anteriores foram
consultados nas cópias locais de `out/aud6-prova/`, sem acessar outros checkouts.
A comparação da base com o atual foi repetida com `--usar-existente`: código 0,
base aprova e atual reprova o mesmo MP4 por título após frame 0 e falta dos juízes.
O dry-run anterior foi preservado; sua `prova.jpg` foi inspecionada e mostra
placeholders, legendas e as reprovações esperadas da mídia sintética.

A suíte padrão passou inicialmente com **1600 passed, 11 skipped, 38 deselected
in 160.20s**. A execução adicional dos testes lentos encontrou uma falha real em
`test_episodio_bom_aprovado_com_prova`: o seek para `duracao - 1/fps`, arredondado
a quatro casas pelo extrator, podia ultrapassar o PTS do último frame. O ffmpeg
não retornava imagem e a checagem de título reprovava o vídeo válido. Essa rodada
foi interrompida após a primeira falha para corrigir a causa.

O novo teste `test_ocr_consegue_extrair_o_ultimo_frame_real` reproduziu a mesma
falha com MP4 real de um segundo (**1 failed in 0.90s**, antes da correção).
A amostra final agora busca entre os dois últimos frames, permitindo ao ffmpeg
retornar o último frame sem ultrapassá-lo por arredondamento. O OCR continua
obrigatório e erros de extração continuam reprovando.

Validação após a correção:

- `OMP_THREAD_LIMIT=1 DRAMAMUSE_AVISO=0 .venv/bin/pytest -q`:
  **1600 passed, 11 skipped, 39 deselected in 108.24s**.
- `OMP_THREAD_LIMIT=1 DRAMAMUSE_AVISO=0 .venv/bin/pytest -m slow -q
  tests/test_verificar.py -k 'ocr_consegue or ass_com_gancho or ocr_acha_o_titulo
  or titulo_da_capa or ocr_cobre or estilo_generico'`:
  **9 passed, 26 deselected in 0.47s**.
- `OMP_THREAD_LIMIT=1 DRAMAMUSE_AVISO=0 .venv/bin/pytest -m slow -q
  tests/test_verificar.py -k 'episodio_bom_aprovado_com_prova or
  ocr_do_titulo_visivel_em_1_5s_reprova'`:
  **2 passed, 33 deselected in 109.77s**. Verificador completo com MP4/OCR reais:
  vídeo válido aprovado; título queimado em 1,5 s reprovado.
- `uv lock --check` e `git diff --check`: código 0.

Não foi concluída uma nova rodada de toda a seleção `slow`; os testes afetados
acima foram executados após o conserto. Nenhuma mudança de CI, dependência,
produção ou credencial. Push e PR continuam a cargo do script do worker.
