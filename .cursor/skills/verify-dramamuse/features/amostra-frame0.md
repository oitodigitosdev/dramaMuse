# Amostrar o frame 0 com a capa

Amostrar o frame 0 renders a one-second clip with the episode's cover burned into frame 0 and extracts that frame, so the operator can see the cover that the scrolling feed will show before any full render. It is local Pillow plus ffmpeg: no model, no upload, no publish.

## Sub-features

- `frame0-clip` builds a 1080x1920, 30 fps, one-second `amostra.mp4` with a silent 48 kHz stereo track.
- `frame0-cover` renders `capa.jpg` from the hook text `NEVER LOOK AT ITS FACE` for episode 17 and burns it into the clip's first frame.
- `frame0-extract` writes `frame0.png`, the image the operator checks for legibility and framing.

## How to get to it (user POV)

- Run `.venv/bin/dramamuse --amostra-frame0 <dir>` from a checkout. The directory is created when missing.
- Read the three paths the command prints, in this order: `amostra.mp4`, `capa.jpg`, `frame0.png`.
- Do not use it to preview a real episode's cover: the hook text and the episode number are fixed in the CLI, so this proves the pipeline, not the editorial choice.

## Driving it with control-dramamuse

Preconditions:

- `control-dramamuse doctor` is `ok` (it guarantees `ffmpeg`).
- `<dir>` is an absolute path to an empty directory you created for this run, outside `/projetos` and outside the evidence folder.
- The checkout and working directory must have no `.env` (the CLI loads dotenv before dispatch). No season, no profile, and no credential is needed; run it isolated anyway: `env -i PATH=/usr/bin:/bin HOME=<scratch> LANG=C.UTF-8 unshare -n <checkout>/.venv/bin/dramamuse --amostra-frame0 <dir>`.

- **Render the sample.** Exit code `0`; stdout is exactly three absolute paths ending in `amostra.mp4`, `capa.jpg`, and `frame0.png`. All three files exist and are non-empty.
- **Check the clip.** `ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate,sample_rate -show_entries format=duration -of json <dir>/amostra.mp4` shows h264 1080x1920 at 30 fps, an AAC track at 48000 Hz, and a duration of about 1 s.
- **Check the frame.** `<dir>/frame0.png` is 1080x1920 and is not uniformly dark: measure it with the same Pillow call the verifier uses for `brilho_frame0` (`ImageStat.Stat(Image.open(...).convert("L")).mean[0]`), which is readable above 20 on this sample.
- **Proof.** Capture stdout, the exit code, the ffprobe JSON, and the sha256 of the three files in an external audit directory. This proves the cover/frame-0 path only; it does not approve an episode.

## Gotchas

- The cover is Pillow with bundled TrueType fonts. A missing or invalid font raises `OSError`; there is no default-font fallback. Diagnose it with `capa._fonte("missing-verification-font.ttf", 20)` and expect `OSError`.
- The clip carries silence, so it fails `--verificar` by design. Do not run the mp4 contract on it and do not read that rejection as a cover bug.
- `--amostra-frame0` exits before touching the pipeline: it does not read `DRAMAMUSE_TEMPORADA`, does not select a season episode, and does not write anything outside `<dir>`.
- The fixed hook text and episode number mean two different episodes produce the same cover here. Use the real render for editorial approval.
