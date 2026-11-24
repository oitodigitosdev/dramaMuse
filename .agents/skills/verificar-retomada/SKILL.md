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
   git diff 8bdb25fc9790e502e5ae6c837af4527f422bc140 -- src/dramamuse/recuperacao.py src/dramamuse/pipeline.py
   ```
   Mudou `executar`/`registrar_falha`/`pode_pular`/`atualizar_insumos`/`adotar_orfao`/`_escolher_orfao_para_retomada`/`pasta_retomada`, o portão `origem_imagem` de `_gerar_episodio`, `_carregar_checkpoint_staging` ou a condição do `except` em `rodar_tema`? Atualize o modelo e só avance depois de revisar. As mutações leem o código real: se um trecho sumir, o `assert` do mutante falha e manda sincronizar.
2. Rode o comando único:
   ```sh
   .venv/bin/python -m pytest -q tests/formal/test_modelo_retomada.py
   ```
3. Confirme que o BFS passa dentro dos limites de estados/expansões, explora o caso `destino_com_orfao_mais_avancado` e `dois_orfaos_insumos_diferentes` com R1–R6 verdes (sem `achados`), e que cada mutação (#131, `adotar_orfao`, `rodar_tema` sem adotar órfão, `_carregar_checkpoint_staging` retomando destino sem olhar órfão, `_escolher_orfao_para_retomada` comparando só `candidatos[0]`, `bea7934` falha passageira, `registrar_falha` esgotada/sem gravar/contagem, `pode_pular` sem hash mantendo `durs`, `png_apagado`, 30584d2) falha com contraexemplo legível, além do reprodutor real `test_destino_com_checkpoint_adota_o_orfao_mais_avancado` verde (zero imagens pagas na rodada 3).

## Bounds e o que não cobre
- **Bounds**: `MAX_EVENTOS = 4`, `MAX_ESTADOS = 1500`, `MAX_EXPANSOES = 2500`, `MIN_ESTADOS = 300` (canário), sem limite rígido de tempo de relógio (tempo não é invariante sob concorrência). Medido: 638 estados, 1022 expansões, ~3,4 s de BFS (incluindo `destino_com_orfao_mais_avancado` e `dois_orfaos_insumos_diferentes`). `falha_passageira` só com `tentativas < 2`; `falha_continua` vai até `TETO` completo e exige `esgotada` gravada no checkpoint; eventos de alteração/apagamento/corrupção, `queda_meio_imagens` e `dois_orfaos_insumos_diferentes` até 1 vez por caminho. Um caminho fixo de 9 eventos (`test_caminho_longo_...`) cobre além do bound: completa, sidecar sem hash, muda roteiro e refaz por hash novo. Subir o BFS para 5 eventos custa ~2 257 estados/14 s (medido) e não achou violação nova — não usar no padrão para manter margem na CI.
- **Cenário**: produtores falsos com 1 áudio e 2 imagens (`IMAGENS_ESPERADAS`); `rec._dormir`, `rec.ESPERA_S` e `os.fsync` neutralizados só no teste; diretório de trabalho único restaurado de snapshots em memória (dedup por assinatura canônica), nunca um clone por estado.
- **Não cobre**: orçamento/teto em dólar da Runware (`custo_runware`, `teto_usd` — cobertos em `tests/test_recuperacao.py`), migração de sidecar `v1 -> v2`, disputa entre dois processos (`os.fork` + `fcntl.flock` — coberto em `tests/test_recuperacao.py`), contrato/reescrita de duração no TTS, normalização EN/Jev, publicação/Buffer/Cloudinary e o texto das mensagens de erro.

## Bug real vs erro do modelo
- **Bug real**: a sequência usa as funções reais de `recuperacao`/`pipeline` e viola `R1`–`R6` sem que a invariante seja enfraquecida. Relate o contraexemplo; não mude o produto neste PR. Se for um problema conhecido, isole com `xfail(strict=True, raises=...)` num teste que reproduza o caminho real e mantenha o achado na lista do teste de BFS.
- **Erro do modelo**: produtor falso com assinatura diferente da real, evento com pré-condição impossível no fluxo real, citação de linha que já não aponta para o trecho, ou mutação textual que não encontra mais o trecho (`assert fonte.count(antigo) == 1`). Corrija o modelo/citação; não relaxe a invariante.

## Cobertura (arquivos/funções)
- `src/dramamuse/recuperacao.py`: `executar`, `registrar_falha`, `marcar_ok`, `pode_pular`, `atualizar_insumos`, `invalidar_dependentes`, `origem_imagem`, `registrar_imagem` (com `custo`), `travar_staging`, `_staging_vivo`, `_progresso_checkpoint`, `_candidatos_orfaos`, `_insumos_compativeis`, `_insumos_divergentes`, `_selecionar_checkpoint`, `_orfao_tem_midia_exclusiva`, `_escolher_orfao_para_retomada`, `_limpar_orfaos`, `limpar_orfaos_pos_promocao`, `pasta_retomada`, `adotar_orfao`, `retomar`, `preservar`, `_hashes_audio`, `artefatos_presentes`, `carregar`, `salvar`, `ARTEFATOS`, `DEPENDENTES`, `TETO`.
- `src/dramamuse/pipeline.py`: `_carregar_checkpoint_staging` (usada diretamente por `rodar_tema` e `Modelo.abrir_rodada`), `rodar_tema` (restauração de `.custo-runware.json`, limpeza de órfãos pós-promoção e guarda do `except` antes das etapas pagas) e o portão de `origem_imagem` no início de `_imagens` em `_gerar_episodio` (replicado sobre `IMAGENS_ESPERADAS` no modelo; a prova no pipeline real é `tests/test_recuperacao.py::test_entrada_diaria_refaz_png_alterado_antes_do_render`).
- **Achado corrigido (2026-11-24)**: antes deste fix, `_carregar_checkpoint_staging` só chamava `adotar_orfao` quando `retomar(destino, staging)` devolvia `None`; com checkpoint anterior no destino, o órfão mais avançado era ignorado (`R5-destino-com-checkpoint`). Agora `_escolher_orfao_para_retomada` avalia `{destino} ∪ candidatos` num seletor único (`_selecionar_checkpoint`: insumos do checkpoint mais recente com igualdade estrita em `_insumos_compativeis` — `None` não é coringa — e, entre os compatíveis, maior `(len(concluidas), len(imagens_parciais), mtime)`), passa `origem=orfao` para `adotar_orfao` (trazendo mídia e `.custo-runware.json` e preservando qualquer órfão sem divergência comprovada que guarde mídia paga válida ausente no vencedor), `rodar_tema` limpa órfãos restantes (não travados por processo vivo) e seus relatórios após a promoção bem-sucedida, e `registrar_imagem` persiste `custo_runware` no ramo Runware para quedas `SIGKILL`. Reprodutor real em `tests/formal/test_modelo_retomada.py::test_destino_com_checkpoint_adota_o_orfao_mais_avancado` (sem `xfail`, exigindo zero imagens pagas na rodada 3) + cobertura de dois órfãos de insumos diferentes, sidecar sem hash sem coringa (1A/1B), preservação de órfão com mídia exclusiva, limpeza pós-promoção sem tocar staging vivo, empate por `imagens_parciais`, custo/teto, trava viva e falha de cópia em `tests/test_recuperacao.py`.

## Mutações (formas anteriores)
Cada uma reexecuta a função real com um trecho trocado e exige um contraexemplo com os passos do modelo:
- `#131`: `atualizar_insumos` com `if anterior != hash_roteiro:` (sem o `is not None`, guarda já presente em `d9cbc4d`) invalida as etapas concluídas e prova TTS (`narracao.mp3`) pago 2x → R1 falha.
- `adotar_orfao` devolvendo `None` → R5 falha.
- `rodar_tema` sem adotar órfão (`_carregar_checkpoint_staging` sem `adotar_orfao`) → R5 falha.
- `_carregar_checkpoint_staging` na forma anterior (retoma `destino` e só chama `adotar_orfao` se `estado is None`, sem comparar com `_candidatos_orfaos`) → na sequência `["avancar", "falha_permanente", "queda"]`, R5 falha perdendo `imagem-01.png` e `imagem-02.png`.
- `_escolher_orfao_para_retomada` comparando só `candidatos[0]` com o destino → na sequência `["avancar", "avancar", "dois_orfaos_insumos_diferentes"]`, R5 falha perdendo `narracao.mp3`.
- `bea7934`: `executar` propagando a 1ª falha passageira sem retentar na mesma chamada → R3 falha.
- `registrar_falha` sem o bloco de `esgotada` → R3 falha; levantando `Esgotada` sem `salvar` o checkpoint → R3 falha; sem incrementar `tentativas` → R3 falha.
- `pode_pular` sem comparar `hash_artefatos_tts` com o disco (mantendo a guarda de `durs` anterior a `3207a42`) → R2 falha.
- `png_apagado` com portão que percorre só os PNGs restantes no disco → R2 falha.
- `rodar_tema` do 30584d2 (grava o sidecar no `except` sem a condição) → a rodada seguinte para; R4 falha.

## Testes que o modelo cobre (não apagar)
Só a forma interna é redundante; o que está marcado segue exclusivo.
- `tests/test_recuperacao.py::test_falha_passageira_de_imagem_retenta_no_mesmo_job` — contagem exata (1 TTS, 7 imagens), lista de esperas e texto da retentativa; R1/R3 cobrem o fundo.
- `tests/test_recuperacao.py::test_imagem_falha_uma_vez_e_so_repete_a_etapa` — contagens e chaves `policy`/`concluidas`/`esgotada`; o "não publica" segue exclusivo.
- `tests/test_recuperacao.py::test_tts_que_sempre_falha_esgota_numa_unica_chamada` — contagem 2 e texto da mensagem; R3 cobre o teto.
- `tests/test_recuperacao.py::test_esgotamento_deixa_estado_explicito_sem_publicar` — `tentativas`/`esgotada` e a contagem `TETO*6`; o "sem publicar" segue exclusivo.
- `tests/test_recuperacao.py::test_teto_novo_esgota_na_sexta_falha_e_nao_reabre` — a sexta falha e o `executar` que não gera de novo; o texto da mensagem segue exclusivo.

sincronizado em: 8bdb25fc9790e502e5ae6c837af4527f422bc140 (SHA base 8bdb25f; o SHA final é o do commit deste PR)
