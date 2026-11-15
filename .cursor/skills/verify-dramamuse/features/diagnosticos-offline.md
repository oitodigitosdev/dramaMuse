# Diagnósticos locais

The operator can compare judge scores with supplied metrics and validate the transcript links in a competitor molde. Both routes can run with synthetic local inputs, without models, YouTube requests, downloads, or publication.

## Sub-features

- `calibracao-local` writes `relatorio.md` and `relatorio.json` comparing supplied episode scores with views and retention.
- `molde-check` requires each video row to link an existing Markdown transcript with a timestamp and at least 20 words.
- `molde-copy` writes a validated copy via `--saida`; `--raiz-transcricoes` relocates relative transcript links by basename.

## How to get to it (user POV)

- `<checkout>/.venv/bin/dramamuse --out <scratch>/out --calibrar-juizes --calibracao-notas <scratch>/notas.json --calibracao-metricas <scratch>/metricas.json --calibracao-saida <scratch>/relatorio`.
- `<checkout>/.venv/bin/dramamuse --conferir-molde <scratch>/molde.md --raiz-transcricoes <scratch> --saida <scratch>/validado.md`.

## Driving it with control-dramamuse

Preconditions:

- Doctor passes before every short-lived drive. Follow SKILL.md isolation: clean snapshot and cwd without `.env`, empty environment and `unshare -n`.
- Explicitly set `DRAMAMUSE_TEMPORADA` and `RV_CEREBRO` to an empty scratch directory. Calibration reads the season even with complete metrics.
- Supply all metrics to avoid OAuth/YouTube fallback. Generate two JSON files as follows:

  ```python
  notas = {"episodios": {}}
  metricas = {"episodios": {}}
  for i in range(6):
      ep = f"S01E{16+i:02d}"
      notas["episodios"][ep] = dict(gancho=4+i, reviravolta=4+i,
                                      toque_humano=4+i, arco=8)
      metricas["episodios"][ep] = dict(views=100*(i+1), retencao=20+5*i)
  # json.dump each object to its respective file.
  ```

- **Calibrate.** Run the calibration command. Require both reports, `juizes.gancho.n == 6`, `rho_views == rho_retencao == 1.0`, and `juizes.arco.veredito == "não se aplica"` in JSON.
- **Check molde.** Write `molde.md` with `| id | canal |`, separator `|---|---|`, and row `| [synthetic](old/transcricao.md) | fixture |`. Write the transcript at the scratch root as `<scratch>/transcricao.md` (with `**[0.0s]**` followed by twenty words), not under `old/`: `--raiz-transcricoes <scratch>` relocates every link by basename. Run the molde command with `--raiz-transcricoes <scratch>`; require `APROVADO molde`, exit 0, and a byte-identical copy.
- **Reject missing links.** Replace the row's first cell with `synthetic` (no link). After doctor, repeat with an existing output file. Require exit 1, `REPROVADO molde` and `sem link de transcricao`; the output file must remain unchanged.
- **Proof.** Preserve inputs, reports, commands/stdout/stderr/exits and hashes outside the disposable run directory, then clean it.

## Gotchas

- Calibration is shadow: unexpected errors may still exit 0. Require actual report content, never just the exit code.
- Omitting metrics may initiate YouTube authentication/API calls; this is not authorized here.
- Molde validates structure and local text existence; a synthetic fixture does not prove a real download happened.
- Neither route publishes. `.env` loading still occurs at CLI startup before these branches.
