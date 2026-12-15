# AGENTS.md — dramaMuse

- Branches permanentes: `staging` (PRs) e `main` (produção).
- Exigem ok explícito do Marcos: deploy, cron (`dramamuse-job-2030-en.sh`, 18:00 BRT), publicação, APIs pagas e alterações na VPS (janela proibida 17h50–18h40 BRT).
- Trabalhe em clone próprio, nunca em `/projetos/*`.
- Rode `pytest -q` e reporte o número medido; diferencie medido de estimado. Commits em pt-BR no imperativo; sem force-push.

## Templates de vídeo

| template | status | onde | escolha |
|---|---|---|---|
| `dossie` (T1 Dossiê) | ativo | `src/dramamuse/templates/registro.py` (render Remotion/ffmpeg atual) | padrão; `DRAMAMUSE_TEMPLATE` fixa, `DRAMAMUSE_TEMPLATES_ROTACAO` alterna (só templates `ativo`); roteiro: `DRAMAMUSE_ROTEIRO` fixa, `DRAMAMUSE_ROTEIROS_ROTACAO` alterna, `DRAMAMUSE_ROTEIROS_PILOTO=1` libera piloto no fixo |
| `animado` (T2 Animado) | ativo | `src/dramamuse/templates/animado.py` + `scripts/piloto_recortes.py` | entra na rotação como `dossie`; mesmas variáveis (`DRAMAMUSE_TEMPLATE`/`DRAMAMUSE_TEMPLATES_ROTACAO`) |
| `ficha` (T3 Ficha) | ativo | `src/dramamuse/templates/ilustrado.py` | R1 com pergunta |
| `atlas` (T4 Atlas) | ativo | `src/dramamuse/templates/ilustrado.py` | R5 com ordem de sobrevivência |
| `roleta` (T5 Roleta) | ativo | `src/dramamuse/templates/animado.py` | R1 com pergunta e criatura do roteiro |

`template.json` na pasta do episódio guarda a escolha (retomada mantém).
Com dois ou mais candidatos ativos, a rotação prioriza o template menos escolhido no turno
nos últimos 14 dias. Em empate, usa a contagem global e depois a ordem da variável.
A seção “Por template” do relatório usa as escolhas com origem `rotacao` em `template.json`.
Os grupos gerais usam o campo `template` do `manifesto.json`.

## Templates de roteiro

O catálogo `src/dramamuse/roteiros/catalogo.json` guarda os roteiros (R0 Espelho do Viral,
R1 Você Sobreviveria?, R2 Top 5 Lendas, R3 Duelo de Lendas, R4 Pesadelo Vivido). R5 é a combinação de R1 com `gancho=atlas` e `fecho=ordem`. O padrão é
`espelho`; `DRAMAMUSE_ROTEIRO` fixa, `DRAMAMUSE_ROTEIROS_ROTACAO` alterna e
`DRAMAMUSE_ROTEIROS_PILOTO=1` libera um piloto no fixo. A escolha fica em
`roteiro_template.json` (retomada mantém) e a seção “Por roteiro” do relatório cruza as
escolhas de `origem == "rotacao"` com o espelho de base.
