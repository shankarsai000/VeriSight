# VeriSight demo video plan

**Format:** landscape 1920×1080, 30 fps, about 5 minutes (the user asked for a 5-minute demo, overriding the skill's 20 s default).
**Tone:** polished: calm narration, long holds, soft fades.
**Angle:** "Answers proven by code, grading that checks where the model looked." The real Studio, running live on the DGX Spark, navigated in a real Chromium in real time.
**Hook (0–10 s):** title card, then straight into a working product. The first live action is a twin pair compiled in under a second with 0 LLM calls.

## How it is made
- **Footage:** the actual Diagnostic Studio (`verisight serve` on the Spark, Core-200 bundle, the 2,895-reply ledger), opened through an SSH tunnel in headless Chromium at 1440×810 with a 4/3 device scale factor (renders at 1920×1080) and captured with the Chrome DevTools screencast. Every number on screen comes from the app.
- **Overlays drawn over the live page:** cursor and click ripples, captions, chapter pills, title, problem and outro cards, and a camera zoom (CSS scale on the app root). The app's data and behaviour are not changed.
- **Voice:** a local Kokoro TTS model (offline, voice `af_heart`), one clip per line. Each clip is placed at the exact moment the recorder started that line, so voice, captions and actions stay in sync.
- **Music:** a soft synthesized pad (Am7 / Fmaj7 / Cmaj7 / G at 84 BPM, two bars per chord), ducked from −24 to −33 dBFS under speech, with fade in and out.
- **No personal data:** the quiz uses the default participant field and is never submitted, so no human baseline row is created.

## Storyboard (durations follow the narration)
| # | Scene | What is on screen |
|---|---|---|
| 1 | Intro (~12 s) | Title card: VeriSight, Challenge 02, Team Myself |
| 2 | The problem (~30 s) | Card: the problem, then three guarantees appearing one by one |
| 3 | Live Task Factory (~65 s) | enterprise_ui permission matrix with phone capture: compile, zoom on the evidence box, toggle label boxes; then a multi-needle gauge with scan_print, and the homography details |
| 4 | Twin Inspector (~60 s) | Dual-axis chart twins, zoom on the red crosshair (wrong evidence); muse-glimmer with "Pair failed"; audit receipt zoom |
| 5 | Arena and cliffs (~65 s) | Leaderboard of 13 models, pending-pair upper bounds, JGA breakdown by tier and realism, failure cliffs, crop-on-zoom, blind gate |
| 6 | RLVR export (~30 s) | compute_reward live: correct = 1.0, ungrounded = 0.0, wrong = 0.0, malformed = 0.0 |
| 7 | Human calibration (~12 s) | Quiz started, an evidence point clicked |
| 8 | Outro (~12 s) | Card: 13 models · 2,895 replies · 200 images · 0 LLM calls in ground truth |

## Rebuilding the video

The scripts in `work/` recorded and assembled `VeriSight_demo.mp4`. The large intermediates (frames, per-line voice WAVs, the audio mix) are gitignored.

1. Start the Studio on the golden bundle: `verisight serve --port 8765`.
2. `python work/record_demo.py work http://127.0.0.1:8765`. It drives the real Studio in headless Chromium (Playwright) and records the screen with the Chrome DevTools screencast. It writes `frames.json` and `timeline.json`.
3. `python work/tts.py work`. It turns `narration.json` into one WAV per line with the offline Kokoro model (set `KOKORO_MODEL_DIR`).
4. `python work/assemble.py work .`. It builds H.264 1080p30 + AAC, holds frames in real time, ducks the music under the voice, and bakes the poster in as frame 0. Set `FFMPEG` if ffmpeg is not on `PATH`.

Every screen in the video is the running Studio serving the committed bundle. No result shown was edited.
