# Amostrar a capa no frame 0

Amostra a capa no frame 0 renders a one-second local clip with the hook title-card burnt into frame 0 and extracts that frame, so the operator can check the card before an episode exists. It uploads nothing and calls no provider.

## Sub-features

- `capa-local` draws the 1080x1920 title card with Pillow only (no image model, no network).
- `capa-frame0` burns the card into frame 0 only, keeping the clip duration and its audio.
- `capa-artefatos` writes `amostra.mp4`, `capa.jpg` and `frame0.png` into the directory given on the command line.
- `capa-sem-publicar` leaves no episode state: no `roteiro.json`, no `verificacao.json`, no `publicacao.json`, no upload.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --amostra-frame0 <dir>` from the repo root.
- Expect exit `0` and three printed paths: `<dir>/amostra.mp4`, `<dir>/capa.jpg`, `<dir>/frame0.png`.
- Use it to preview the card; the real episode gets the same card burnt at render time, so this sample is not an artifact of an episode.
- Do not pass `--publicar`, `--out` or `--dry-run` with it; the flag returns before any of those paths.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` reports `ffmpeg` and `ffprobe`.
- `<dir>` is a new directory outside `/projetos`.

- **Render the sample.** Run `.venv/bin/dramamuse --amostra-frame0 /tmp/frame0-<run-id>`. Exit code `0`; stdout is exactly the three paths, in the order clip, card, frame.
- **Measure the clip.** Run `ffprobe -v error -show_entries stream=codec_name,width,height,duration -of csv=p=0 <dir>/amostra.mp4`. Measured: `h264,1080,1920,1.000000` and `aac,1.000000`. A duration other than one second, or a missing audio stream, is a failed drive.
- **Inspect the frame.** `<dir>/frame0.png` is a full-size still of frame 0 and `<dir>/capa.jpg` is the card itself; both exist after exit `0`. Reading them is enough — this harness never needs to open a player.
- **Confirm nothing else was written.** The directory holds only those three files: no `roteiro.json`, `verificacao.json` or `publicacao.json`, and no episode folder is touched.
- **Proof.** Capture command, cwd, `sha`, stdout, stderr and exit outside the repo. This feature writes no `evidence/` file.

## Gotchas

- The card text is fixed in the sample path (`NEVER LOOK AT ITS FACE`, episode 17): the sample proves the burn and the extraction, not the wording of a real episode's hook.
- Without `ffmpeg` on `PATH` the command fails before writing anything; `doctor` is the check.
- The clip is generated from `lavfi` sources, so it has no relation to a real render's bitrate, loudness or subtitles. Do not use it as evidence for `verificar-mp4`.
- The directory is created if missing; a leftover `amostra.mp4` from an earlier run is overwritten, so use a fresh directory per run.
