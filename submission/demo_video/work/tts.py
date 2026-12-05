"""Narration lines -> one WAV per line with the local Kokoro model (offline). Writes durations.json."""
import json
import os
import pathlib
import sys

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

work = pathlib.Path(sys.argv[1])
model_dir = pathlib.Path(os.environ.get("KOKORO_MODEL_DIR", "kokoro-model"))  # holds kokoro-v1.0.onnx + voices-v1.0.bin
cfg = json.loads((work / "narration.json").read_text(encoding="utf-8"))
k = Kokoro(str(model_dir / "kokoro-v1.0.onnx"), str(model_dir / "voices-v1.0.bin"))
out = work / "voice"
out.mkdir(exist_ok=True)
durs = {}
for seg in cfg["segments"]:
    for line in seg["lines"]:
        samples, sr = k.create(line["say"], voice=cfg["voice"], speed=cfg["speed"], lang="en-us")
        a = np.asarray(samples, dtype=np.float32)
        # trim silence at both ends (threshold relative to peak)
        thr = 0.01 * float(np.max(np.abs(a)) or 1)
        idx = np.where(np.abs(a) > thr)[0]
        a = a[max(0, idx[0] - int(0.03 * sr)): idx[-1] + int(0.08 * sr)]
        sf.write(str(out / f"{line['id']}.wav"), a, sr)
        durs[line["id"]] = round(len(a) / sr, 3)
        print(line["id"], durs[line["id"]])
(work / "durations.json").write_text(json.dumps({"sr": sr, "durations": durs}, indent=1))
print("total", round(sum(durs.values()), 1))
