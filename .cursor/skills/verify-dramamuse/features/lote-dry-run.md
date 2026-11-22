# Gerar episódio em dry-run

The default CLI renders one independent daily avulso with placeholders and no paid API calls. It writes `roteiro.json`, `short.mp4`, and `manifesto.json` under the output folder. It does not read the next season episode or write `temporada.json`. Verification must reject this synthetic episode.

## Sub-features

- `lote-avulso` uses the daily independent premise with the default `en_folclore` profile; `--temas` and `--limite` do not select it.
- `lote-offline` simulates the script, Jev, narration, and images while rendering real media locally.
- `lote-not-verified` produces placeholders that are not publishable.

## How to get to it (user POV)

- Run `<checkout>/.venv/bin/dramamuse --dry-run --out <dir>`.
- Explicit `DRAMAMUSE_PERFIL=pt_40s` and `--abastecer-temas` are removed legacy forms.
- Do not add publishing flags. The historical season selector is a separate read-only feature.

## Driving it with control-dramamuse

Preconditions:

- Doctor passes before each drive. Follow SKILL.md isolation: clean snapshot without `.env`, empty environment, scratch cwd/HOME, and `unshare -n`.
- Set `DRAMAMUSE_TEMPORADA` and `RV_CEREBRO` to synthetic scratch paths even though default generation no longer selects a season.
- Supply a locally synthesized audio bed via `--musica <scratch>/synthetic.mp3` and a complete `<scratch>/synthetic.credito.txt`. Generate audio with `ffmpeg -f lavfi -i sine=f=90:d=150 <scratch>/synthetic.mp3`; use a clearly labeled synthetic fixture credit satisfying `musica.credito_para_uso`, never claim a third-party recording was downloaded.
- Use a disposable media root outside `/projetos`; a full local render is required.

- **Render independently.** From scratch cwd run `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 DRAMAMUSE_TEMPORADA=<scratch-season> RV_CEREBRO=<scratch-season> unshare -n <checkout>/.venv/bin/dramamuse --dry-run --musica <scratch>/synthetic.mp3 --out <dir>`. Require exit 0, `Concluido.`, and `roteiro.json`, `short.mp4`, and `manifesto.json` under `<dir>/<slug>/`. Inspect `roteiro.json` for `avulso: true`; require no `temporada.json` or `publicacao.json`.
- **Prove rejection.** After doctor, run `control-dramamuse verificar --mp4 <dir>/<slug>/short.mp4` without `--evidence`, capturing stdout/stderr/exit externally. Require harness exit 1, `dramamuse_verificar.exit_code: 1`, and `dramamuse_verificar.ok: false`. Inspect the actual placeholder/receipt/media failures. Exit 2 or a skipped contract is not proof.
- **Proof.** Preserve commands, logs, exits, script, manifest, verifier JSON and media hashes outside the disposable root. Keep evidence after deleting media and sibling `.bundles/`.

## Gotchas

- Dry-run skips Jev and returns a simulated 9.0. Its bound receipt has `origem=dry-run`; it is not a real judgment or authorization.
- Missing music is still allowed in dry-run and may make silent narration fail loudnorm. Real generation refuses missing music before TTS/images. A supplied but invalid credit is refused even in dry-run.
- Real generation uses Hydrogen high with Codex fallback; never drop `--dry-run` during this pass.
- `--dry-run` does not suppress the separate `--publicar` branch. Never pass publication flags.
- `scripts/checar_s01.py --gerar` still calls the current generator and then compares its output with the selected season id. It can produce an avulso and report `terminou: false`; do not describe it as the same season-generation path or change product code in this audit.
- A placeholder rejection proves the local quality gate, not real provider behavior, costs, or publication readiness.
- `DRAMAMUSE_EN_DRY` does not simulate Jev. Without `--dry-run`, the value `1` exits 1 and prints `DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada`. Any other value exits 1 and prints `DRAMAMUSE_EN_DRY invalido; execucao recusada`, including when `--dry-run` is set. Neither call writes media.
