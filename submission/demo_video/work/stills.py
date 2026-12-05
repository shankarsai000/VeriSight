"""Contact sheets of the recorded frames: two stills per narration line (early and late in the line)."""
import bisect
import json
import pathlib
import sys

from PIL import Image, ImageDraw

W = pathlib.Path(sys.argv[1])
fr = json.loads((W / "frames.json").read_text())
tl = json.loads((W / "timeline.json").read_text())
t0 = fr["t0"]
ts = [t - t0 for _, t in fr["frames"]]
names = [n for n, _ in fr["frames"]]


def at(sec):
    i = max(0, bisect.bisect_right(ts, sec) - 1)
    return names[i]


shots = []
for ln in tl["lines"]:
    for k in (0.35, 0.95):
        sec = ln["t"] + ln["dur"] * k
        shots.append((f"{ln['id']} {sec:.1f}s", at(sec)))
tw, th = 640, 360
per = 12
for s in range(0, len(shots), per):
    grp = shots[s:s + per]
    sheet = Image.new("RGB", (tw * 3 + 20, (th + 24) * 4), "white")
    d = ImageDraw.Draw(sheet)
    for i, (label, n) in enumerate(grp):
        im = Image.open(W / "frames" / n).convert("RGB").resize((tw, th))
        x, y = (i % 3) * (tw + 10), (i // 3) * (th + 24)
        sheet.paste(im, (x, y + 22))
        d.text((x + 4, y + 4), label, fill="black")
    sheet.save(W / f"sheet_{s // per}.png")
    print(W / f"sheet_{s // per}.png")
