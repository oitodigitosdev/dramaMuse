---
name: verificar-publicacao
description: Use quando for mudar journal_publicacao, publicar, auto_agendar ou retirar, para validar transicoes e invariantes no modelo formal.
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, publicar, journal, formal]
    requires_toolsets: [terminal]
---

# Verificar publicação (modelo formal)

- **Propriedade**: toda mudança de estado em `publicacao.json` segue exclusivamente `journal_publicacao.TRANSICOES`, nenhum destino cria dois posts no Buffer, confirma sem status/horário observados ou volta de `retirado` sem `prepare`, nenhum estado recuperável trava e dois agendadores não pegam o mesmo horário.
- **Dano**: publicar episódio duplicado no Buffer, travar a fila diária em `incerto` após recusa recuperável (`MutationError`), reativar post `retirado` ou agendar dois episódios no mesmo slot.

## Comando único

```sh
.venv/bin/python -m pytest -q tests/formal
```

## Limites (bounds) e o que não cobre

- **Modelo 1 (`verificar_modelo_journal`)**: BFS limitada a `max_profundidade=6` eventos, com 1 destino (`youtube`) e 2 destinos (`youtube`, `instagram`), 1 episódio por execução, dois horários (`S1`, `S2`) e modos `agendar` e `rascunho`; inclui retirada total e falha do `deletePost` depois de retirar o primeiro destino (estado parcial `retirado`/`incerto`).
- **Modelo 2 (`verificar_modelo_concorrencia`)**: exatamente 2 processos concorrentes de `auto_agendar` (`P1`, `P2`), 5 passos atômicos (`pegar_trava`, `ler_ocupados`, `escolher_slot`, `gravar_intencao`, `soltar_trava`), com detecção real de `_trava_agenda` via AST + duas chamadas concorrentes reais de `auto_agendar.agendar` sobre o mesmo `out` sincronizadas antes da publicação falsa.
- **Não cobre**:
  - 3 destinos simultâneos (`tiktok` junto) ou sequências acima de 6 passos;
  - API GraphQL real do Buffer, Cloudinary ou corrupção parcial de filesystem antes de `os.replace`;
  - Perda causal sem `post_id` no `createPost` (exige reconciliação humana por design).
- **Trava conhecida (fora do I4 por padrão)**: queda antes do `editPost` remoto deixa o post em `draft` e `reconciliar_publicacao` exige `scheduled` conforme o `wire` de `edit`; não há transição de volta a `confirmado(rascunho)`, então o destino fica em `incerto`. O modelo exclui esses estados com `trava_edit_conhecida`; `test_trava_conhecida_do_edit_antes_do_remoto_aparece_quando_nao_excluida` chama `verificar_modelo_journal(excluir_trava_edit=False)` e exige o `I4` com o passo `crash_antes_edit`. Corrigir o produto (reconciliar draft como `confirmado(rascunho)` e permitir novo edit) é pendência separada; ao corrigir, remova a exclusão e o teste.

## Como distinguir bug real de erro do modelo

1. Leia o contraexemplo numerado emitido pelo teste (`I1`–`I5` ou `M2_COLISAO_SLOT`) e trace cada passo nos arquivos reais citados.
2. Se os passos reproduzirem no código real de `journal_publicacao.py`, `publicar.py` ou `auto_agendar.py`, trata-se de **bug real**: corrija o código ou a tabela `TRANSICOES` e mantenha a invariante intacta.
3. Se o contraexemplo depender de resposta impossível do `BufferNaoDeterministico` ou de assinatura alterada em refatoração intencional sem atualizar o adaptador fake, trata-se de **erro/defasagem do modelo**: ajuste `tests/formal/modelo_publicacao.py` para espelhar o código real.
4. Confira os `test_mutacao_*` (recusa explícita, agendador sem trava, tabela relaxada e create sem status observado): se algum passar sem achar contraexemplo, o modelo perdeu cobertura de regressão e precisa ser corrigido antes de aceitar a mudança.

## Registro de cobertura

- `src/dramamuse/journal_publicacao.py`: `TRANSICOES`, `STATES`, `Journal.__init__` (`reload`), `Journal._transitar`, `Journal.prepare`, `Journal.attempting`, `Journal.refused`, `Journal.delete_refused`, `Journal.uncertain`, `Journal.confirmed`, `Journal.retired`, `Journal.observation`, `_validate`, `_summary`
- `src/dramamuse/publicar.py`: `publicar_episodio`, `_agendar_rascunho_locked`, `reconciliar_publicacao`, `retirar_publicacao`, `_observed_intention`, `BufferRecusou`, `BufferPostNaoEncontrado`
- `src/dramamuse/auto_agendar.py`: `agendar`, `_trava_agenda`, `_quando_agendar`, `horarios_ocupados`, `proximo_horario`, `_agendas_do_journal`, `_conferir_sem_historico`

sincronizado em: 513086ee3c02c9bad69e871b3c9ce6226447c387

> Só avance o SHA acima depois de revisar as mudanças nos módulos listados e confirmar que `tests/formal/modelo_publicacao.py` continua descrevendo fielmente o código real.
