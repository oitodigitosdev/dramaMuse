# Selecionar episódio da temporada

Selecionar episódio shows the operator which single season file may be generated next, or refuses with a reason, without rendering a short and without posting it.

## Sub-features

- `season-read` reads `sNNeNN.md` files and prints one JSON report.
- `season-pick` returns the earliest `proximo` whose previous episode is `feito` or `em_andamento`.
- `season-refuse` exits 1 when the folder is missing, has a gap, or would skip a `nao-produzido` episode.
- `season-no-publish` keeps `publicou` and `gerou` false on the read-only path.

## How to get to it (user POV)

- Run `python scripts/checar_s01.py --pasta <temporada>` in a checkout. This is the read-only selector.
- Run `python scripts/checar_s01.py --pasta <temporada> --gerar --out <dir>` only when you intentionally want an offline placeholder episode. That is a different entry point (`lote-dry-run`), not this proof.
- Run `DRAMAMUSE_TEMPORADA=<temporada> python scripts/checar_s01.py` when you want the default folder instead of `--pasta`. The default folder on the VPS is the real season. Do not use it from this harness.
- Run `scripts/job_s01_cerebro.sh` with `DRAMAMUSE_S01_GERAR` unset to do the same read-only check the cron *would* do. Leave it unset. Do not install that cron.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` reports `ok: true` for this checkout.
- `--run-id` is not already used (`/tmp/dramamuse-verify-<run-id>` is absent).
- You are not pointing at `/projetos/dramaMuse-prod` or the real segundo-cerebro season.

- **Read the minimal fixture.** Ask which episode is next without a production season on disk. Run `.cursor/skills/verify-dramamuse/control-dramamuse season --dry-run --scaffold minimal --run-id <run-id> --evidence .cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json`. Exit code `0`. Stdout JSON has `selector.id` `s01e12`, `selector.pode_gerar` true, `selector.anterior` `s01e11`, `selector.publicou` false, `selector.gerou` false, `generated` false, `network` false, and `fixture_unchanged` true.
- **Confirm the app command.** Read `app_command` in that JSON. It includes `scripts/checar_s01.py` and `--pasta`, and it does not include `--gerar` or `--publicar`.
- **Copy an existing fixture.** Point at a temporada directory you already built. Run `.cursor/skills/verify-dramamuse/control-dramamuse season --dry-run --pasta <fixture> --run-id <run-id> --evidence .cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json`. The scratch copy is what gets read. `origem` is the absolute source path. `fixture_unchanged` stays true.
- **Refusal is a result.** A fixture whose only `proximo` would skip a gap exits 1 from `checar_s01.py`. The harness JSON has `ok` false and `selector.pode_gerar` false, and `selector.erro` names the blocked id. Do not rerun with `--gerar` to "fix" it.
- **Proof.** The evidence file is `.cursor/skills/verify-dramamuse/evidence/selecionar-episodio.json`. It contains the same object as stdout, including `evidence` set to that path.

## Gotchas

- A Status line that contains both `proximo` and a hold word is not `proximo`. Hold wins: `avaliação`, `na fila`, or `em andamento` classify as `em_andamento`; `não produzido` without those classifies as `nao_produzido`. `Status: avaliação, não publicado.` (E10) is `em_andamento`. `na fila` alone is never `proximo`.
- `s01e11` is never generated again even if a file marks it `proximo`. `pode_gerar` rejects that id.
- Two `proximo` files do not start two episodes. The selector keeps the earliest one whose predecessor is not a gap.
- `--gerar` on `scripts/checar_s01.py` runs the offline pipeline (`rodar_lote` dry-run) and writes an episode under `--out`. The harness rejects `--gerar` with exit 2. That is not a successful season proof.
- The harness copies the fixture into `/tmp` before reading. A proof that hashed the production season instead of the scratch copy is the wrong tree.
- Cleanup removes the scratch temporada. It does not remove the evidence JSON.
