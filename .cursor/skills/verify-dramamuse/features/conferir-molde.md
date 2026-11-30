# Conferir o molde

Conferir o molde tells the operator whether a competitor table is backed by a downloaded-video transcription. Each video row needs a `.md` link whose file has a timestamp mark and at least 20 words. A pass prints `APROVADO`. A miss prints `REPROVADO` and exits 1. The command does not download video, does not call a model, and does not write project state.

## Sub-features

- `molde-pass` accepts a table whose every video row links a valid transcription.
- `molde-refuse` exits 1 when the table has no header with `id` and either `canal` or `views`, a row has no `.md` link, or the linked file is missing, unreadable, timeless, or shorter than 20 words.
- `molde-root` resolves copied relative links through `--raiz-transcricoes` instead of the mold's directory.
- `molde-write` writes `--saida` only after the same check passes. A refusal leaves an existing destination file in place.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --conferir-molde <arquivo>` from a checkout. `<arquivo>` is a markdown table, not the live second brain.
- Add `--raiz-transcricoes <dir>` when the `.md` links should resolve by basename in that directory.
- Add `--saida <arquivo>` only when you want a validated copy. Do not point it at the brain.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is an absolute scratch directory outside `/projetos` and outside the evidence folder.
- The mold and the transcription are files you wrote for this run. Do not read `estrutura-concorrentes.md` from the real second brain.
- Run it isolated: `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse --conferir-molde <arquivo>`.

- **Refuse a title-only row.** Write a table with header `| id | canal | views |` and one row whose first cell has no `.md` link. Exit code `1`. Stdout contains `REPROVADO molde` and `sem link de transcricao do video baixado`. No file is written outside `<dir>`.
- **Accept a downloaded transcription.** Write `transcricoes/abc12345678.md` with a `**[0.0s]**` mark and at least 20 words, and a row `| [abc12345678](transcricoes/abc12345678.md) | Rako | 1 |`. Exit code `0`. Stdout is `APROVADO molde: transcricoes dos videos baixados conferidas`.
- **Proof.** Capture stdout, stderr, and the exit code in an external audit directory. This proves the mold gate, not that a real competitor video was downloaded.

## Gotchas

- Without `--saida`, the command only reads. With `--saida` it writes the validated markdown after the same check passes. It never fetches the video named in the table; a passing file is not evidence that yt-dlp ran.
- A transcription without `**[0.0s]**`-style marks fails even when the prose is long. Fewer than 20 words fails even with a timestamp.
- Relative links resolve next to the mold unless `--raiz-transcricoes` is set. A copied mold with the original relative path fails until you pass that root or keep the transcription beside it.
- `--saida` is not a dry-run alias. It writes the validated markdown. Omit it when the proof must not create a second mold.
