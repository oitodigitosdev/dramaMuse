# Gerar capítulo em dry-run

Gerar capítulo em dry-run builds one placeholder episode of the season with no paid API calls: model script, dark placeholder images, estimated silence. The operator can inspect `roteiro.json` and `short.mp4` in `out/<slug>/`, and `--verificar` is expected to reject the result. The loose theme queue (`temas.txt`) no longer exists.

## Sub-features

- `lote-season-next` generates exactly the season episode the selector marks `proximo`; there is no theme queue and no multi-theme batch.
- `lote-offline` runs the pipeline with placeholders (model script, dark PNG, estimated silence) and never reaches a provider.
- `lote-not-verified` leaves an episode that fails `dramamuse --verificar` on purpose and has no `verificacao.json`.
- `lote-legacy-queue` keeps `--temas`, `--limite`, `--abastecer-temas` and `DRAMAMUSE_PERFIL=pt_40s` out of the entry point: the queue is legacy and does not choose an episode.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --out <dir> --dry-run` from the repo root, with `DRAMAMUSE_TEMPORADA` pointing at a fixture season that has one `proximo`.
- Run `python scripts/checar_s01.py --pasta <fixture> --gerar --out <dir>` when you want the selector and the generation in one call. It sets `en_folclore` itself and records `gerou`.
- Run `scripts/job_s01_cerebro.sh` with `DRAMAMUSE_S01_GERAR=dry-run` to do the same generation the cron would, into `DRAMAMUSE_S01_OUT`.
- `--temas <arquivo>` and `--limite N` are accepted and ignored by EN generation: it always generates the next season chapter. `--abastecer-temas` and `DRAMAMUSE_PERFIL=pt_40s` exit with `forma legada removida`.
- Do not add `--publicar`, `--rascunho` or `--agendar`; publishing is a separate command over `--episodio`.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is an empty directory outside `/projetos`, and `DRAMAMUSE_TEMPORADA` points at a fixture season. `tests/fixtures/s01-teste` copied to `/tmp` works: it marks `s01e02` as `proximo`.
- You accept a full offline render (ffmpeg only). Skip this feature when the task forbids episode generation; prove `selecionar-episodio` instead.

- **Render the next chapter.** From the repo root, run `DRAMAMUSE_TEMPORADA=<fixture> <checkout>/.venv/bin/dramamuse --out <dir> --dry-run`. Exit code `0`, stdout ends with `OK  s01e02 season outline` and `Concluido.`.
- **Keep the cwd at the repo root.** A run whose cwd is an empty scratch directory fails the render with `falha ao queimar legenda/loudnorm (libass?) ... Numerical result out of range`, because the checkout-relative soundtrack directory is empty. That is a cwd gotcha, not a product failure.
- **Inspect the folder.** `<dir>/s01e02-season-outline/` contains `roteiro.json`, `manifesto.json`, `legendas.srt`, `legendas.ass`, `post.md`, `imagem-NN.png` and `short.mp4`; it has no `verificacao.json` and no `publicacao.json`.
- **Show it is not approved.** Run `.cursor/skills/verify-dramamuse/control-dramamuse verificar --mp4 <dir>/s01e02-season-outline/short.mp4` without `--evidence`. Expect harness exit `1` and `dramamuse_verificar.ok` false, with `motivos` naming the placeholder images, the silent placeholder audio, the opening line and scene movement. Capture stdout, stderr and exit outside the repo; a harness error (exit `2`) is not proof of rejection.
- **Selector plus generation.** `DRAMAMUSE_TEMPORADA=<fixture> .venv/bin/python scripts/checar_s01.py --pasta <fixture> --gerar --out <dir2>` prints the selector JSON with `gerou` true, `publicou` false, `terminou` false, and exits `1` with `erro` `... artefatos sem verificacao atual: <pasta>/verificacao.json`. The generation succeeded; the publication path refuses an unverified episode.
- **Refusal is a result.** An empty season exits `1` with `FALHA recusa: nenhum sNNeNN.md em <pasta>: o app nao inventa episodio`. Do not add `--gerar` to the harness `season` subcommand (exit `2`).
- **Proof.** Capture command, cwd, `sha`, stdout, stderr, exit and the folder listing outside the repo. This feature writes no `evidence/` file.

## Gotchas

- `--dry-run` avoids the roteiro LLM (Command Code/DeepSeek), Runware/MiniMax, Gemini TTS and the incompetech download. It does not affect `--publicar`, which is a separate command that never generates.
- The queue is gone: `temas.txt` no longer selects anything, `--limite` is ignored by EN generation, `--abastecer-temas` exits with `forma legada removida`, and `DRAMAMUSE_PERFIL=pt_40s` refuses generation with the same text.
- `--dry-run` also skips Jev (TypeSafe): `julgar_roteiro` returns `9.0` with motivo `dry-run: Jev skipped`, theme scoring returns `0.75`, and the music mood falls back to `noturno_neutro`. A dry-run score of 9.0 is not a real judgment.
- `DRAMAMUSE_EN_DRY` is normalized with strip/lower. Accepted truthy values are `1`, `true`, `yes`, `on`; accepted falsy values are empty, `0`, `false`, `no`, `off`. Truthy without explicit dry-run raises `DRAMAMUSE_EN_DRY exige dry_run=True; execucao real recusada`; any other value raises `DRAMAMUSE_EN_DRY invalido; execucao recusada`.
- `roteiro.json` stores the Jev receipt inline under `jev.vinculo` with schema `dramamuse.jev.v1`. `origem=dry-run` means simulation; `aprovado=True` in dry-run only accepts that simulation, never a real judgment or human approval.
- Placeholder audio is estimated silence. `trilha` then fails `--verificar`. A rejected dry-run episode is the expected contract result, not a broken install.
- The CLI no longer refuses `en_folclore` without `--dry-run`. Dropping `--dry-run` there is a real EN episode with Command Code (DeepSeek) roteiro, Jev, Gemini TTS and Runware/MiniMax images. Never drop it.
- `carregar_dotenv()` reads `.env` from the current directory, then from the root of the checkout that `.venv` installed (`src/dramamuse/utils.py`). Neither may have a `.env`. Never `cd` into `/projetos/dramaMuse-dados`.
- The daily job `scripts/job_diario.sh` is the production publisher. Do not start it to learn what dry-run does.
