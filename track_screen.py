"""Track a phone's bright screen through one shot so overlay graphics can follow it.
Usage: python3 track_screen.py CLIP.mp4 OUT/track.json --bpm 83.4 --start-beat 10 --end-beat 14 [--fps 24] [--trim 2]
Coordinates are in final-frame pixels (1080x1920 after the same upscale/crop as the finish step)."""
import subprocess, json, os, argparse, numpy as np
from scipy import ndimage
from PIL import Image
ap = argparse.ArgumentParser(); ap.add_argument("clip"); ap.add_argument("out")
ap.add_argument("--bpm", type=float, required=True); ap.add_argument("--start-beat", type=float, required=True); ap.add_argument("--end-beat", type=float, required=True)
ap.add_argument("--fps", type=int, default=24); ap.add_argument("--trim", type=int, default=2); ap.add_argument("--shot", default="s4")
a = ap.parse_args()
fps = a.fps; beat = 60 / a.bpm
start_s4 = round(a.start_beat * beat * fps); end_s4 = round(a.end_beat * beat * fps); trim = a.trim
clip = os.path.expanduser(a.clip)
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", clip, "-vf", "scale=1120:1920:flags=lanczos,crop=1080:1920", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
fr = np.frombuffer(raw, np.uint8).reshape(-1, 1920, 1080, 3).astype(np.float32)
n = end_s4 - start_s4
keys = []
prev = None
for i in range(n):
    f = fr[trim + i]; g = f.mean(2)
    m = (g > 225) & ((f.max(2) - f.min(2)) < 28)
    lab, k = ndimage.label(m)
    if k == 0: keys.append(None); continue
    sizes = ndimage.sum(m, lab, range(1, k + 1))
    best = int(np.argmax(sizes)) + 1
    ys, xs = np.nonzero(lab == best)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    # orientation via PCA of pixels
    pts = np.stack([xs - xs.mean(), ys - ys.mean()], 1).astype(np.float32)
    cov = np.cov(pts.T); w, v = np.linalg.eigh(cov)
    ax = v[:, -1]
    if ax[1] < 0: ax = -ax          # point downwards
    ang = np.degrees(np.arctan2(-ax[0], ax[1]))  # phone tilt: + = top leans right (clockwise)
    L = 4 * np.sqrt(w[-1]); W = 4 * np.sqrt(w[0])
    # contact point: lowest pixel of screen
    keys.append({"f": start_s4 + i, "cx": float(xs.mean()), "cy": float(ys.mean()), "w": float(W), "h": float(L), "angle": float(ang),
                 "x0": int(x0), "x1": int(x1), "y0": int(y0), "y1": int(y1), "bottom": [int(xs[ys.argmax()]), int(ys.max())], "area": int(sizes[best - 1])})
out = os.path.expanduser(a.out)
os.makedirs(os.path.dirname(out), exist_ok=True)
# smooth with median over 5
def med(vals):
    a = np.array(vals, float); r = a.copy()
    for i in range(len(a)): r[i] = np.median(a[max(0, i - 2): i + 3])
    return r
good = [k for k in keys if k]
for key in ("cx", "cy", "w", "h", "angle"):
    sm = med([k[key] for k in good])
    for k, v in zip(good, sm): k[key] = round(float(v), 2)
json.dump({"fps": fps, "shot": a.shot, "start_frame": start_s4, "keys": good}, open(out, "w"))
for k in good[::6]: print(k)
print("frames", n, "tracked", len(good), "start_s4", start_s4)
# debug image
ims = []
for i in (0, n // 3, 2 * n // 3, n - 1):
    k = keys[i]; im = Image.fromarray(fr[trim + i].astype(np.uint8))
    if k:
        from PIL import ImageDraw
        d = ImageDraw.Draw(im); d.rectangle([k["x0"], k["y0"], k["x1"], k["y1"]], outline=(255, 0, 0), width=4)
    ims.append(im.resize((270, 480)))
m = Image.new("RGB", (1080, 480)); [m.paste(im, (i * 270, 0)) for i, im in enumerate(ims)]; m.save(os.path.splitext(out)[0] + "_debug.jpg")
