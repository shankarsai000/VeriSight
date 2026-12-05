"""Turn the recorded frames + narration lines into brag.mp4 (H.264 1080p30 + AAC).

    python assemble.py <work_dir> <out_dir>

- video: every captured frame held until the next one arrived (real-time), resampled to 30 fps;
- narration: each line placed at the moment the recorder started it (timeline.json);
- music: a soft synthesized pad (A-minor-ish progression, 84 BPM) ducked under the voice;
- poster: the chosen still is baked in as frame 0 (duration unchanged).
"""
import json
import os
import pathlib
import subprocess
import sys

import numpy as np
import soundfile as sf

FF = os.environ.get("FFMPEG", "ffmpeg")  # path to an ffmpeg binary (the demo was built with ffmpeg 9.1)
WORK, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
fr = json.loads((WORK / "frames.json").read_text())
tl = json.loads((WORK / "timeline.json").read_text())
t0, t_end = fr["t0"], fr["t_end"]
frames = fr["frames"]
length = t_end - t0

# ---- video concat list (start at t0 with the newest frame captured before it)
first = max([i for i, (_, t) in enumerate(frames) if t <= t0] or [0])
seq = [(frames[first][0], 0.0)] + [(n, t - t0) for n, t in frames[first + 1:] if t - t0 < length]
lines = ["ffconcat version 1.0"]
for i, (n, t) in enumerate(seq):
    nxt = seq[i + 1][1] if i + 1 < len(seq) else length
    d = max(nxt - t, 0.001)
    lines += [f"file 'frames/{n}'", f"duration {d:.4f}"]
lines.append(f"file 'frames/{seq[-1][0]}'")
(WORK / "frames.ffconcat").write_text("\n".join(lines))

# ---- audio
SR = 48000
N = int(length * SR) + SR
voice = np.zeros(N, np.float32)
for ln in tl["lines"]:
    a, sr = sf.read(str(WORK / "voice" / f"{ln['id']}.wav"), dtype="float32")
    if a.ndim > 1:
        a = a.mean(axis=1)
    if sr != SR:  # linear resample 24k -> 48k
        x = np.arange(int(len(a) * SR / sr)) * sr / SR
        a = np.interp(x, np.arange(len(a)), a).astype(np.float32)
    s = int(ln["t"] * SR)
    voice[s:s + len(a)] += a[: max(0, N - s)]
pk = np.max(np.abs(voice)) or 1
voice *= 0.89 / pk  # peak about -1 dBFS

t = np.arange(N) / SR
BPM = 84
bar = 4 * 60 / BPM
chords = [[57, 60, 64, 67], [53, 57, 60, 64], [48, 52, 55, 59], [55, 59, 62, 67]]  # Am7 Fmaj7 Cmaj7 G
music = np.zeros(N, np.float32)
hz = lambda m: 440 * 2 ** ((m - 69) / 12)
seg = int(2 * bar * SR)
fade = int(0.9 * SR)
env = np.ones(seg, np.float32)
env[:fade] = np.linspace(0, 1, fade)
env[-fade:] = np.linspace(1, 0, fade)
tt = np.arange(seg) / SR
for k, s in enumerate(range(0, N, seg - fade)):
    ch = chords[k % len(chords)]
    blk = np.zeros(seg, np.float32)
    for m in ch:
        f = hz(m)
        blk += (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(2 * np.pi * 2 * f * tt + 0.3) + 0.12 * np.sin(2 * np.pi * 3 * f * tt)) \
            * (0.85 + 0.15 * np.sin(2 * np.pi * 0.21 * tt + m))
    blk += 0.8 * np.sin(2 * np.pi * hz(ch[0] - 12) * tt)  # soft bass
    blk *= env
    e = min(N, s + seg)
    music[s:e] += blk[: e - s]
music = music / (np.max(np.abs(music)) or 1)
# ducking: music at -24 dBFS normally, -33 dBFS under speech, smoothed
speech = np.abs(voice) > 0.02
win = int(0.35 * SR)
cs = np.cumsum(np.concatenate([[0], speech.astype(np.float32)]))
near = (cs[np.minimum(np.arange(N) + win, N)] - cs[np.maximum(np.arange(N) - win, 0)]) > 0
gain = np.where(near, 10 ** (-33 / 20), 10 ** (-24 / 20)).astype(np.float32)
k = int(0.25 * SR)
gain = np.convolve(gain, np.ones(k) / k, mode="same").astype(np.float32)
fin = np.minimum(1, t / 2.5) * np.minimum(1, np.maximum(0, (length - t) / 3.0))
mix = voice + music * gain * fin
mix = np.clip(mix, -0.99, 0.99)
sf.write(str(WORK / "mix.wav"), np.stack([mix, mix], 1)[: int(length * SR)], SR)

# ---- encode
OUT.mkdir(parents=True, exist_ok=True)
raw = WORK / "video_raw.mp4"
subprocess.run([FF, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(WORK / "frames.ffconcat"),
                "-vf", "scale=1920:1080:flags=lanczos,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                "-t", f"{length:.3f}", str(raw)], check=True, cwd=str(WORK))
poster = OUT / "brag.jpg"
args = [FF, "-y", "-v", "error", "-i", str(raw), "-i", str(WORK / "mix.wav")]
if poster.exists():
    args += ["-loop", "1", "-i", str(poster), "-filter_complex",
             "[2:v]scale=1920:1080,format=yuv420p[p];[0:v][p]overlay=enable='eq(n\\,0)'[v]", "-map", "[v]", "-map", "1:a"]
else:
    args += ["-map", "0:v", "-map", "1:a"]
args += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k", "-t", f"{length:.3f}",
         "-movflags", "+faststart", str(OUT / "brag.mp4")]
subprocess.run(args, check=True)
print(f"length {length:.1f}s, frames captured {len(frames)}")
