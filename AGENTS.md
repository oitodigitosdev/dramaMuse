# AGENTS.md — dramaMuse

- Branches permanentes: `staging` (PRs) e `main` (produção).
- Exigem ok explícito do Marcos: deploy, cron (`dramamuse-job-2030-en.sh`, 18:00 BRT), publicação, APIs pagas e alterações na VPS (janela proibida 17h50–18h40 BRT).
- Trabalhe em clone próprio, nunca em `/projetos/*`.
- Rode `pytest -q` e reporte o número medido; diferencie medido de estimado. Commits em pt-BR no imperativo; sem force-push.

## Templates de vídeo

| template | status | onde | escolha |
|---|---|---|---|
| `dossie` (T1 Dossiê) | ativo | `src/dramamuse/templates/registro.py` (render Remotion/ffmpeg atual) | padrão; `DRAMAMUSE_TEMPLATE` fixa, `DRAMAMUSE_TEMPLATES_ROTACAO` alterna (só templates `ativo`) |
| `animado` (T2 Animado) | piloto | `scripts/piloto_recortes.py` (ainda sem adaptador no pipeline) | fora da rotação até virar `ativo` |

`template.json` na pasta do episódio guarda a escolha (retomada mantém).
Com dois ou mais candidatos ativos, a rotação prioriza o template menos escolhido no turno
nos últimos 14 dias. Em empate, usa a contagem global e depois a ordem da variável.
A seção “Por template” do relatório usa as escolhas com origem `rotacao` em `template.json`.
Os grupos gerais usam o campo `template` do `manifesto.json`.
