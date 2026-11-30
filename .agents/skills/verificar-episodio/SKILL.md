---
name: verificar-episodio
description: Use quando precisar conferir se um episódio pronto (out/<slug>) cumpre o contrato antes de publicar ou de dizer que está pronto.
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, verificar, qualidade]
    requires_toolsets: [terminal]
---

# Verificar um episódio

## When to Use
Depois de gerar ou reaproveitar um episódio, antes de qualquer publicação, e quando o Marcos perguntar "esse episódio está bom?".

## Procedure
1. Ache a pasta do episódio (`out/<slug>/` com `short.mp4`, `roteiro.json`, `manifesto.json`). Em produção, hoje: `/projetos/dramaMuse/out/`; depois da migração: `/projetos/dramaMuse-dados/out/`. Em produção **só leia**; para rodar o verificar, copie a pasta para o seu clone ou para `/tmp`.
2. Rode a partir do checkout (qualquer diretório serve; o verificar não precisa de chave):
   ```sh
   .venv/bin/dramamuse --verificar out/<slug>; echo "codigo=$?"
   ```
3. Leia a saída linha a linha: `ok   <checagem>` ou `FALHA <checagem>: <valor> (esperado <faixa>)`, e no fim `APROVADO` ou `REPROVADO` + caminho do `prova.jpg`. Código 1 = reprovado.
4. Abra `out/<slug>/prova.jpg` (1 quadro por cena com a fala) e olhe de verdade: legenda legível, imagem coerente com a fala, nada de placeholder.
5. Relate: checagens que falharam com valor medido vs esperado, e o que você viu no `prova.jpg`.

## Pitfalls
- Episódio de `--dry-run` **sempre** reprova (imagem placeholder, voz estimada). É esperado, não bug.
- O perfil vem do `manifesto.json` (PR 3); episódio antigo sem perfil usa `DRAMAMUSE_PERFIL` (padrão `pt_40s`).
- `verificacao.json` guarda o sha256 do `short.mp4`. Qualquer re-render invalida a aprovação: rode o verificar de novo antes de publicar.
- Episódio PT antigo de ~33s reprova no contrato de 38–42s. Também é esperado.

## Verification
- Existe `out/<slug>/verificacao.json` com `ok` e `sha256` atualizados (mtime depois do `short.mp4`).
- O relatório cita o código de saída e as checagens que falharam.
