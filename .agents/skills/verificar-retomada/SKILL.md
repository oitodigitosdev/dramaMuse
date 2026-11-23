---
name: verificar-retomada
description: Use ao mudar recuperacao, etapas pagas do pipeline ou custo de imagem e TTS (retomada por etapa, sidecar e staging órfão).
version: 1.1.0
metadata:
  hermes:
    tags: [dramamuse, recuperacao, formal, modelo]
    requires_toolsets: [terminal]
---

# Verificar retomada por etapa

- **Propriedade**: Nenhuma etapa paga (`tts`, `imagens`) é paga duas vezes para o mesmo hash de insumos enquanto o artefato válido existe — inclusive depois de queda sem `except` —, tentativas respeitam `TETO`, falha antes das etapas pagas não trava rodadas futuras e mudar um insumo invalida exatamente ele e os dependentes (`R1`–`R6`).
- **Dano**: Um erro aqui gasta TTS/Runware em dobro, reutiliza mídia alterada, entra em laço além do teto ou deixa um `recuperacao.json` que bloqueia todos os turnos seguintes.

## When to Use
Antes e depois de alterar `src/dramamuse/recuperacao.py`, as etapas pagas/retomada em `src/dramamuse/pipeline.py`, ou qualquer lógica ligada a custo e recibos de imagem/TTS.

## Procedure
1. Confira se o modelo ainda espelha o código antes de avançar:
   ```sh
   git diff 40ff573d61e2c854e3dc892e461031f31eeb51b8 -- src/dramamuse/recuperacao.py src/dramamuse/pipeline.py
   ```
   Mudou `executar`/`registrar_falha`/`pode_pular`/`atualizar_insumos`/`adotar_orfao`, o portão `origem_imagem` de `_gerar_episodio` ou a condição do `except` em `rodar_tema`? Atualize o modelo e só avance depois de revisar. As mutações leem o código real: se um trecho sumir, o `assert` do mutante falha e manda sincronizar.
2. Rode o comando único:
   ```sh
   .venv/bin/python -m pytest -q tests/formal/test_modelo_retomada.py
   ```
3. Confirme que o BFS passa em < 20 s, que cada mutação (#131, `adotar_orfao`, `registrar_falha` esgotada/contagem, `pode_pular` sem hash, 30584d2) falha com contraexemplo legível e que o único achado é `R5-destino-com-checkpoint` (reprodutor em `xfail` estrito).

## Bounds e o que não cobre
- **Bounds**: `MAX_EVENTOS = 4`, `MAX_ESTADOS = 1200`, `MAX_EXPANSOES = 2000`, `MIN_ESTADOS = 300` (canário). Medido: 539 estados, 857 expansões, ~2,4 s de BFS e ~5 s do arquivo. `falha_passageira` só com `tentativas < 2`; `falha_continua` vai até `TETO` completo; eventos de alteração/corrupção e `queda_meio_imagens` até 1 vez por caminho. Um caminho fixo de 9 eventos (`test_caminho_longo_...`) cobre além do bound: completa, sidecar sem hash, muda roteiro e refaz por hash novo. Subir o BFS para 5 eventos custa ~2 257 estados/14 s (medido) e não achou violação nova — não usar no padrão para manter margem na CI.
- **Cenário**: produtores falsos com 1 áudio e 2 imagens; `rec._dormir`, `rec.ESPERA_S` e `os.fsync` neutralizados só no teste; diretório de trabalho único restaurado de snapshots em memória (dedup por assinatura canônica), nunca um clone por estado.
- **Não cobre**: orçamento/teto em dólar da Runware (`custo_runware`, `teto_usd`), migração de sidecar `v1 -> v2`, disputa entre dois processos (`os.fork` + `fcntl.flock`), contrato/reescrita de duração no TTS, normalização EN/Jev, publicação/Buffer/Cloudinary e o texto das mensagens de erro.

## Bug real vs erro do modelo
- **Bug real**: a sequência usa as funções reais de `recuperacao`/`pipeline` e viola `R1`–`R6` sem que a invariante seja enfraquecida. Relate o contraexemplo; não mude o produto neste PR. Se for um problema conhecido, isole com `xfail(strict=True)` num teste que reproduza o caminho real e mantenha o achado na lista do teste de BFS.
- **Erro do modelo**: produtor falso com assinatura diferente da real, evento com pré-condição impossível no fluxo real, citação de linha que já não aponta para o trecho, ou mutação textual que não encontra mais o trecho (`assert fonte.count(antigo) == 1`). Corrija o modelo/citação; não relaxe a invariante.

## Cobertura (arquivos/funções)
- `src/dramamuse/recuperacao.py`: `executar`, `registrar_falha`, `marcar_ok`, `pode_pular`, `atualizar_insumos`, `invalidar_dependentes`, `origem_imagem`, `registrar_imagem`, `travar_staging`, `_staging_vivo`, `adotar_orfao`, `retomar`, `preservar`, `_hashes_audio`, `artefatos_presentes`, `carregar`, `salvar`, `ARTEFATOS`, `DEPENDENTES`, `TETO`.
- `src/dramamuse/pipeline.py`: `rodar_tema` (abertura/retomada/órfão e a guarda do `except` antes das etapas pagas) e o portão de `origem_imagem` no início de `_imagens` em `_gerar_episodio` (replicado no modelo; a prova no pipeline real é `tests/test_recuperacao.py::test_entrada_diaria_refaz_png_alterado_antes_do_render`).
- **Achado aberto (2026-11-23)**: com um checkpoint anterior no destino, `rodar_tema` só chama `adotar_orfao` se `retomar` devolver `None`; o órfão mais avançado é ignorado e as imagens/TTS pagos depois do último checkpoint são refeitos (`R5-destino-com-checkpoint`, reprodutor real com `os.fork` em `test_achado_destino_com_checkpoint_ignora_o_orfao`, `xfail` estrito).

## Mutações (formas anteriores)
Cada uma reexecuta a função real com um trecho trocado e exige um contraexemplo com os passos do modelo:
- `#131`: `atualizar_insumos` com `if anterior != hash_roteiro:` (sem o `is not None`) apaga mídia paga e R1 falha.
- `adotar_orfao` devolvendo `None` → R5 falha.
- `registrar_falha` sem o bloco de `esgotada` → R3 falha; sem incrementar `tentativas` → R3 falha.
- `pode_pular` sem comparar `hash_artefatos_tts` com o disco → R2 falha.
- `rodar_tema` do 30584d2 (grava o sidecar no `except` sem a condição) → a rodada seguinte para; R4 falha.

## Testes que o modelo cobre (não apagar)
Só a forma interna é redundante; o que está marcado segue exclusivo.
- `tests/test_recuperacao.py::test_falha_passageira_de_imagem_retenta_no_mesmo_job` — contagem exata (1 TTS, 7 imagens), lista de esperas e texto da retentativa; R1/R3 cobrem o fundo.
- `tests/test_recuperacao.py::test_imagem_falha_uma_vez_e_so_repete_a_etapa` — contagens e chaves `policy`/`concluidas`/`esgotada`; o "não publica" segue exclusivo.
- `tests/test_recuperacao.py::test_tts_que_sempre_falha_esgota_numa_unica_chamada` — contagem 2 e texto da mensagem; R3 cobre o teto.
- `tests/test_recuperacao.py::test_esgotamento_deixa_estado_explicito_sem_publicar` — `tentativas`/`esgotada` e a contagem `TETO*6`; o "sem publicar" segue exclusivo.
- `tests/test_recuperacao.py::test_teto_novo_esgota_na_sexta_falha_e_nao_reabre` — a sexta falha e o `executar` que não gera de novo; o texto da mensagem segue exclusivo.

sincronizado em: 40ff573d61e2c854e3dc892e461031f31eeb51b8
