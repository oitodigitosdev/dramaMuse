---
name: verify-dramamuse
description: Executar provas offline controladas via control-dramamuse antes de abrir PR.
---

# verify-dramamuse

Use `.cursor/skills/verify-dramamuse/control-dramamuse --help` (e `<subcomando> --help`) como fonte única de flags, saídas e códigos de retorno.

Subcomandos: `launch`, `doctor`, `season`, `verificar`, `publish-plan`, `cleanup`.

Regras operacionais:
- `pytest` não substitui evidência de PR quando o fluxo afetado tem subcomando no harness (`scripts/evidencia_pr.sh`).
- Nunca execute contra `/projetos/*`; use cópia/snapshot em `/tmp` e rode `cleanup` ao final.
- Auditorias de rotina vão para fora de `evidence/` para não sujar fixtures versionadas.
