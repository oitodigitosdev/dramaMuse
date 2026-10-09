# Política editorial automática

## Escopo desta fatia

`tests/fixtures/editorial/corpus.v1.json` é um corpus sintético versionado de contrato. Ele reutiliza `roteiro-forte.json`, uma narrativa inventada para testar o fluxo, e `resposta-invalida.txt`, um JSON truncado de propósito. Nenhuma resposta veio de Jev ou de outro LLM. O nome “roteiro forte” identifica o controle positivo com nota atribuída pela fixture, não uma avaliação editorial medida.

Cada caso informa o modo de entrada, as respostas ou o recibo, o erro esperado, o número de julgamentos e se pode alcançar a fronteira de TTS. IDs existentes devem permanecer estáveis. Mudanças incompatíveis no formato exigem outra versão do manifesto. Acrescentar casos não requer duplicar o roteiro.

## Contrato executável

O caminho testado é `pipeline.rodar_tema` → geração local interceptada → `temas.julgar_roteiro` → registro em `roteiro.json` e `post.md` → fronteira de TTS. O reaproveitamento usa a mesma função pública com `reaproveitar=True`. Todos os artefatos são gravados em `tmp_path`. O transporte HTTP é interceptado e sockets são bloqueados. Os testes param antes de sintetizar áudio; não geram vídeo, não publicam e não chamam serviços externos.

As garantias são estas.

- A nota mínima do Jev permanece 8, na casa decimal exibida no log. O mapeamento existente de score e o arredondamento não mudam. O corpus inclui score 7,2 de uma escala 0–9, convertido em 8,0; 7,94 exibido como 7,9 reprova e 7,96 exibido como 8,0 passa.
- Uma resposta precisa conter `qualidade` com valor numérico finito utilizável e dentro da escala informada. Booleanos, resultado ausente, resposta vazia, lista, JSON inválido ou qualidade sem nota bloqueiam o fluxo. Um `publish_ready` alto nunca substitui a nota ausente.
- A escala de `legend` ou `criteria` vale mesmo sem `type`. Com `score` ausente ou nulo e `noul` preenchido, o tipo inferido é `noul`, com limite 1. Validação e mapeamento usam a mesma inferência.
- `publish_ready` e `needs_rewrite` são sinais diagnósticos opcionais. Se presentes, precisam conter um `noul` numérico finito em [0, 1]. Sua ausência não inventa aprovação nem impede uma nota válida. Não há novo limiar para esses sinais.
- O conflito entre `publish_ready=0,99` e `needs_rewrite=0,99` aparece no motivo, mas a nota válida continua decidindo a geração. O controle com nota 10 alcança TTS interceptado. Isso caracteriza a regra atual; não afirma que o conflito seja editorialmente seguro.
- Um recibo com `aprovado=false` veta o reaproveitamento mesmo com nota 9. Esse é o “veto apesar de nota alta” do corpus. Não é um novo veto calculado a partir dos nouls.
- Recibo aprovado precisa de nota, corte, aprovação explícita e vínculo correspondente ao roteiro e ao contexto. Campo obrigatório ausente ou vínculo inválido não libera reaproveitamento. Sem recibo, o app exige julgamento; sem chave, para antes da mídia.
- Simulação exige `dry_run=True`. Sua nota sintética e vínculo com origem `dry-run` não autorizam reaproveitamento real. `DRAMAMUSE_EN_DRY=1` sem o argumento explícito recusa execução real.
- Três reprovações de qualidade encerram as tentativas antes de TTS ou imagem. O limite não muda. A reescrita adicional por duração é um caminho separado do pipeline, fora desta prova.

A validação da resposta mudou a identidade das regras para `dramamuse.jev.rules.v2`, sem mudar o schema do recibo. Recibos v1 ficam obsoletos, pois podem ter sido aprovados com a nota extraída de um campo auxiliar. Não há migração automática nem novo julgamento pago nesta tarefa.

O vínculo é identidade local, não assinatura criptográfica de autoria do provedor. Estes testes impedem reutilizar a simulação marcada como tal; não detectam um recibo forjado por alguém que controla os arquivos e recalcula todos os campos. Aprovação editorial tampouco substitui o portão de mídia de `--verificar` ou autoriza publicação.

## Rodar somente os contratos rápidos

Na raiz da worktree.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /projetos/dramaMuse-prod/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_editorial_contrato.py -k "not ponta_a_ponta and not dryrun and not dry_run and not reprovado_deixa"
```

A suíte chama funções públicas reais, mas usa respostas sintéticas e intercepta todos os efeitos caros. O resultado prova a decisão e a persistência do gate para estes casos; não mede qualidade de histórias, integração com Jev, duração de áudio ou adequação de um vídeo pronto.

## O que seria calibração real

Calibração exigiria roteiros representativos do canal, rótulos humanos com critérios explícitos, avaliação autorizada do Jev real e separação entre exemplos de ajuste e de validação. Seria preciso medir aprovações indevidas, rejeições indevidas, discordância humana e custo das tentativas. Notas e probabilidades observadas precisariam ser associadas à versão do modelo, prompts, perfil e regras.

Decidir se um conflito de nouls deve vetar, definir novos limiares ou alterar o corte 8 requer essa evidência e aprovação editorial. Os números sintéticos deste corpus não estimam precisão, recall, taxa de erro ou probabilidades calibradas. A primeira fatia da issue #46 apenas fixa contratos de segurança e torna regressões reproduzíveis offline.
