# Calibrar juízes contra métricas reais

Calibrar juízes compares the judges' scores with the real retention and views of the published episodes and writes a shadow report. It changes no pipeline decision: it is diagnostics the operator reads to know whether the judges agree with the audience.

## Sub-features

- `calibracao-notas` reads judge scores per episode from a `notas.md` table or a JSON file.
- `calibracao-metricas` reads retention, views and `video_id` per episode from a JSON file, and only falls back to YouTube Analytics for episodes still missing retention.
- `calibracao-relatorio` writes `relatorio.md` and `relatorio.json` with per-episode scores next to the metrics, one Spearman rank correlation per criterion and a verdict.
- `calibracao-shadow` never changes the pipeline and never fails the job: absent notes or metrics become `aviso:` lines, and an unexpected error prints `calibracao indisponivel: ...` and exits `0`.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --calibrar-juizes --calibracao-notas <notas.md|json> --calibracao-metricas <metricas.json> --calibracao-saida <dir>` from the repo root.
- Drop `--calibracao-saida` to write under `--out` (`out/calibracao-juizes` by default).
- Drop `--calibracao-notas` and it looks for the notes inside `--out`; with none found the report still writes, with `aviso: notas dos juizes ausentes: informe --calibracao-notas`.
- Drop `--calibracao-metricas` and it queries YouTube Analytics (`youtubeanalytics.googleapis.com`) with the OAuth token — that is network and must not be part of a verification run.
- Nothing here approves, renders or publishes anything.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok`.
- `<dir>` is a new directory outside `/projetos`.
- You have a notes JSON and a metrics JSON with synthetic episodes; both are untrusted data, so use made-up ids and numbers, never a real video id.

- **Write both fixture files.** Notes: `{"episodios": {"S01E17": {"gancho": 9, "reviravolta": 8}, ...}}`. Metrics: `{"S01E17": {"views": 1200, "retencao": 0.41, "video_id": "aaaaaaaaaaa"}, ...}`. `retencao` is a ratio (`0.41`), not a percentage.
- **Run it offline.** `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse --calibrar-juizes --calibracao-notas <notas> --calibracao-metricas <metricas> --calibracao-saida <dir>`. Exit code `0` and stdout is two `calibracao: <caminho>` lines plus a `calibracao juizes: n=3 · gancho +0.50, reviravolta -0.87, arco —, toque_humano — · amostra pequena` summary line. With only loopback reachable the run still succeeds, which is the proof that the metrics JSON kept it off YouTube.
- **Read the artifacts.** `<dir>/relatorio.md` and `<dir>/relatorio.json` both exist; the JSON has keys `avisos`, `episodios`, `fonte_metricas`, `fonte_notas`, `gerado_em`, `juizes`, `schema`, `sem_metrica`, `sem_nota`, and each episode row carries `metrica_retencao`, `metrica_views` and `metrica_video_id` beside the judge scores.
- **See the shadow contract.** With notes but no metrics file the report still writes, lists `aviso: sem video_id do YouTube para: ...` and `aviso: analytics indisponivel: sem video_id e sem arquivo de metricas`, and exits `0`; with an unreadable notes file it writes `aviso: notas ilegiveis: ...`. A calibration run is never a gate.
- **Proof.** Capture command, cwd, `sha`, stdout, stderr, exit and both artifacts outside the repo. This feature writes no `evidence/` file.

## Gotchas

- Retention as a percentage (`41`) instead of a ratio silently distorts every correlation: `_numero` accepts it as-is.
- Episodes with scores but no `retencao` trigger the YouTube call only when their `video_id` is known (metrics file or the season's `no ar` rows); without one they land in `aviso: sem video_id do YouTube para: ...`. To stay offline, give every scored episode a retention value.
- A three-episode sample is reported as `amostra pequena`: the verdict line is about sample size, not about the pipeline being wrong.
- Scores are read by name, including aliases (`toque_humano` maps to `autenticidade_youtube`); an unknown criterion name is ignored, not an error.
- The report never feeds back into judging or rendering. Treat a bad correlation as a finding to discuss, not as a change to make inside this harness.
