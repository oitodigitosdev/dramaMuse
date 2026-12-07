# AGENTS.md — dramaMuse

Fonte única de estado, decisões e pendências: `segundo-cerebro` (`projetos/dramamuse.md`).
A implantação vigente nunca é inferida do checkout local.

## Governança e limites humanos (não aplicáveis por CI)

- **Branches permanentes:** apenas `staging` (base de PRs) e `main` (produção). Pin da lane: tag `lane-e21-candidate`.
- **Autorização explícita do Jarvis obrigatória para:** merge/promoção `staging` → `main`, deploy (`scripts/deploy.sh`), cron (`dramamuse-job-2030-en.sh`, 18:00 BRT), publicação (`--publicar`/Buffer/Cloudinary), chamadas pagas (MiniMax, Gemini, DeepSeek/LLM, Jev além de teste), mensagem externa e alterações na VPS de produção.
- **Janela proibida na VPS de produção:** 17h50–18h40 BRT.
- **Isolamento:** trabalhe sempre em clone próprio, nunca em `/projetos/*`. Não edite PR aberto de outro agente.
- **Critério de pronto:** reporte o número medido de testes (`pytest -q`) e a verificação executada; diferencie número medido de estimativa; não invente dados nem fontes. Ao revisar episódio real, inspecione `prova.jpg` visualmente.
- **Comunicação:** pt-BR casual, direto, frases completas. Commits em português no imperativo curto; nunca force-push nem rebase de branch publicada.
- **Domínio vivo:** `docs/canal-en/biblia-folclore.md` (bíblia criativa/ética), `docs/pesquisa-nicho-retencao.md` (políticas de plataforma), `DEPLOY.md` (produção), `docs/LANE_LOCAL.md` (sandbox local). Limites numéricos vivem em `src/dramamuse/contrato.py`.
