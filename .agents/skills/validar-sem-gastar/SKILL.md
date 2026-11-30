---
name: validar-sem-gastar
description: Use quando quiser testar uma mudança do dramaMuse de ponta a ponta na VPS sem gastar crédito nem publicar (snapshot em /tmp, sem MiniMax/Cloudinary/Buffer).
version: 1.0.0
metadata:
  hermes:
    tags: [dramamuse, validacao, vps, custo]
    requires_toolsets: [terminal]
---

# Validar sem gastar

## When to Use
Antes de dizer que uma mudança funciona "de verdade" (além do pytest), ou para reproduzir um problema de produção sem arriscar a fila, o cron nem as contas.

## Procedure
1. Fora da janela 17h50–18h40 BRT. Confira que o job não está rodando: `pgrep -f 'dramamuse-job-en.sh|dramamuse-job-2030-en.sh' || echo parado`.
2. Snapshot temporário do código (branch da mudança), **sem** `.env`:
   ```sh
   SNAP=/tmp/dm-snap-$(date +%Y%m%d-%H%M)
   gh repo clone marcoscoelhov/dramaMuse "$SNAP" -- -q --branch <branch>
   cd "$SNAP" && uv venv -q .venv && uv pip install -q --python .venv/bin/python -e ".[test]"
   .venv/bin/pytest -q
   ```
3. Caminhos grátis (nenhum gasta nem publica):
   - pipeline inteiro offline: `.venv/bin/dramamuse --temas temas.txt --out out --dry-run --limite 1` (reprova no verificar por design);
   - episódio real copiado (só leitura na origem): `cp -a /projetos/dramaMuse/out/<slug> "$SNAP/out/"` e então `.venv/bin/dramamuse --verificar out/<slug>`;
   - refazer voz/legenda/render de um episódio copiado: `--reaproveitar` usa o `roteiro.json` e as `cena-*.png` existentes (edge-tts é grátis). Rode com `--temas` apontando para um arquivo com o tema daquele episódio;
   - abastecer temas offline: `.venv/bin/dramamuse --abastecer-temas 3 --temas /tmp/temas-teste.txt --dry-run`.
4. Precisa de API paga (DeepSeek do roteiro no provider Command Code, Muse Spark, Jev, Gemini, MiniMax) ou de Cloudinary/Buffer? **Pare e peça ok ao Marcos**, dizendo qual chamada, quantas vezes e custo estimado. Com ok, as chaves entram por variável de ambiente que o Marcos indicar; você não abre nem copia o arquivo de chaves.
5. No fim: `rm -rf "$SNAP"` e relate o que foi medido (comandos + saídas) vs estimado.

## Pitfalls
- `carregar_dotenv()` lê `.env` do diretório atual: **nunca** rode o snapshot de dentro de `/projetos/dramaMuse` nem de `dramaMuse-dados`, senão ele pega as chaves reais.
- Nunca passe `--publicar` num snapshot sem ok, nem com `--rascunho` (rascunho no Buffer também é publicação para esta regra, e faz upload ao Cloudinary).
- Não escreva em `/projetos/*`: cópia é só de lá para `/tmp`.
- O lock `/tmp/dramamuse.lock` é do job e do deploy; o snapshot não usa, não apague.

## Verification
- `ls /tmp | grep dm-snap` vazio no fim.
- Nenhuma linha nova em `/projetos/dramaMuse/out/job.log` causada por você; `crontab -l` igual ao de antes.
