# Gerar episódio avulso

`--avulso ARQ` reads one independent Markdown script, derives its id from the filename, and bypasses season selection. The current runtime uses the same local editorial rules and Jev receipt as the daily flow. This maintenance recipe only proves offline refusal gates.

## Sub-features

- `avulso-read` requires one JSON block with `cenas`; each invented scene has exactly two `imagens` (`descricao` or `prompt`). A `modo=modelado` scene accepts one or more images and requires a reference with literal transcript validation.
- `avulso-budget` validates a finite nonnegative `--teto-usd`, restricted to avulso. In real mode the initial image estimate must fit; dry-run does not enforce that estimate.
- `avulso-editorial` validates the literal script with local rules and Jev before TTS or images. It does not rewrite approved dialogue. Dry-run simulates Jev and cannot approve publication.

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
- **Invalid literal script.** After another doctor, run the one-scene, three-word example without the budget flag. Expect exit 1 and `roteiro fora do contrato: cenas: 1 (esperado 6 a 8)` before narration or images; preserve the actual reason and exit. Missing sibling three-judge records are no longer a generation prerequisite.
- **Proof.** Capture commands/stdout/stderr/exits externally. Mark media generation unverified when only refusal was driven. Do not invent a valid receipt to reach media. Remove staging/recovery output only after preserving evidence.

## Gotchas

- `--dry-run` simulates Jev; local rule refusal is not evidence that rendering succeeded. The active verifier uses Jev and episode mode; this recipe does not prove publication readiness.
- Paid image configuration and real budget charging remain unreachable in this pass. A dry-run cannot prove provider costs or visual reference quality.
- The CLI may print a traceback for these errors. Check the explicit reason and absence of media, not a particular friendly error format.
