# Gerar episódio avulso

`--avulso ARQ` reads one independent Markdown script, derives its id from the filename, and bypasses season selection. Real generation requires approved local judges and paid providers; this maintenance recipe only proves the offline refusal gates.

## Sub-features

- `avulso-read` requires one JSON block with `cenas`; each scene has exactly two `imagens` (`descricao` or `prompt`).
- `avulso-budget` validates a finite nonnegative `--teto-usd`, restricted to avulso. In real mode the initial image estimate must fit; dry-run does not enforce that estimate.
- `avulso-judges` requires approved local records even in dry-run, before TTS or images.

## How to get to it (user POV)

- `<checkout>/.venv/bin/dramamuse --avulso <scratch>/ep01.md --dry-run --out <scratch>/out`.
- Add `--teto-usd N` for the image budget. Removing `--dry-run` reaches paid providers and is outside this pass.

## Driving it with control-dramamuse

Preconditions:

- Doctor passes before each drive. Use the SKILL.md clean-snapshot launch rules: empty environment, scratch season paths, no `.env`, `unshare -n`.
- Write `ep01.md` in scratch, without sibling judge records:

  ````markdown
  ```json
  {"titulo":"Synthetic","cenas":[{"fala":"A door opened.","imagens":[{"descricao":"A door"},{"descricao":"A room"}]}]}
  ```
  ````

- **Budget refusal.** Run the entry command with `--teto-usd -1`. Expect nonzero and `--teto-usd exige avulso e valor finito nao negativo`; no media is generated.
- **Missing approval.** After another doctor, run without the budget flag. Expect nonzero and `juizes avulsos: registro de juizes avulsos ausente`.
- **Proof.** Capture commands/stdout/stderr/exits externally. Mark successful generation `verified-unreachable`: the attempted dry-run route requires approved sibling `juizes/ep01` records. Do not invent approval to reach media. Remove staging/recovery output only after preserving evidence.

## Gotchas

- `--dry-run` does not bypass avulso judges. A missing record is a prerequisite refusal, not evidence that rendering succeeded.
- Paid image configuration and real budget charging remain unreachable in this pass. A dry-run cannot prove provider costs or visual reference quality.
- The CLI may print a traceback for these errors. Check the explicit reason and absence of media, not a particular friendly error format.
