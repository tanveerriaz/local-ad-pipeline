#!/usr/bin/env python3
"""Clip checker: compares every clip with the still you approved, and points at what changed.
It only warns. It never re-renders or deletes anything.

Usage:  python check.py PROJECT.json [--only s2] [--whole]          check the clips
        python check.py PROJECT.json keep s1 [--why "..."]           record your decision
        python check.py PROJECT.json redo s2 --why "second arm"      record your decision
        python check.py PROJECT.json score                           how often it agreed with you

Needs ffmpeg, Ollama with a vision model (CHECK_MODEL, default qwen4) and Apple's swiftc.
Decisions are saved next to the project as NAME.decisions.jsonl.
"""
import argparse, base64, hashlib, json, os, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("CHECK_MODEL", "qwen4:latest")
FACES, HANDS, PEOPLE = "faces", "hands", "people"


# ---------- measuring (no AI opinion involved)
def extract(video, out, first=0, last=None):
    sel = f"select='gte(n,{first})" + (f"*lte(n,{last})'" if last is not None else "'")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf", sel, "-fps_mode", "vfr", os.path.join(out, "%04d.png")], check=True)
    return sorted(os.path.join(out, f) for f in os.listdir(out) if f.endswith(".png"))


def gray(video, first=0, last=None, w=96, h=160):
    sel = f"select='gte(n,{first})" + (f"*lte(n,{last})'," if last is not None else "',")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vf", sel + f"scale={w}:{h},format=gray", "-fps_mode", "vfr",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    n = w * h
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def jumps(frames):
    """Cuts: one frame-to-frame step far larger than the movement around it."""
    d = [diff(a, b) for a, b in zip(frames, frames[1:])]
    out = []
    for i, v in enumerate(d):
        near = sorted(d[max(0, i - 6):i] + d[i + 1:i + 7])
        usual = near[len(near) // 2] if near else 0
        if v > 12 and v > 4 * max(usual, 0.5):
            out.append(i + 1)
    return out


def blackout(frames):
    """Fades: the picture loses (or gains) a large share of its brightness."""
    lum = [sum(f) / len(f) for f in frames]
    base = max(lum[0], 1)
    return next((i for i, v in enumerate(lum) if v < 0.6 * base or v > 1.7 * base), None)


def facts_tool():
    src = os.path.join(ROOT, "frame_facts.swift")
    tag = hashlib.sha1(open(src, "rb").read()).hexdigest()[:10]
    exe = os.path.join(tempfile.gettempdir(), f"frame_facts_{tag}")
    if not os.path.exists(exe):
        subprocess.run(["swiftc", "-O", src, "-o", exe], check=True)
    return exe


def frame_facts(paths):
    r = subprocess.run([facts_tool(), paths[0]] + paths[1:], capture_output=True, text=True, check=True)
    return [json.loads(l) for l in r.stdout.splitlines()]


def steady_change(counts):
    """(from, to, index) when a count changes and stays changed for 3 sampled frames (2 at the very end)."""
    base = counts[0]
    for i in range(1, len(counts) - 1):
        run = counts[i:i + 3]
        if counts[i] != base and len(set(run)) == 1:
            return base, counts[i], i
    return None


# ---------- asking the vision model
def ask(prompt, schema, images=(), seed=1):
    """Asks twice before giving up: a small model sometimes rambles until it hits the length limit."""
    try:
        return ask_once(prompt, schema, images, 0 if seed == 1 else 0.4, seed)
    except (OSError, ValueError):
        return ask_once(prompt, schema, images, 0.3, seed + 10)


def ask_once(prompt, schema, images, temperature, seed):
    body = {"model": MODEL, "stream": False, "think": False, "format": schema, "options": {"temperature": temperature, "seed": seed, "num_predict": 1500, "num_ctx": 16384},
            "messages": [{"role": "user", "content": prompt,
                          "images": [base64.b64encode(open(p, "rb").read()).decode() for p in images]}]}
    req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(json.load(urllib.request.urlopen(req, timeout=180))["message"]["content"])


SPOT = """Image 1 is the approved start of a video shot. Images 2 to {n} are the same shot at later moments, in order.
List only clear, visible differences from image 1 in:
- which people, hands, arms or faces are in view (one appeared, vanished, or is cut off at the edge)
- which objects are in view (one appeared, vanished, floats, or merged with another)
- the shape or identity of an object, or whether a face became a different person
- the framing or background (zoom, cut to another place, dark picture)
Ignore steam, smoke, flames, drips, light, reflections, facial expressions and small movements.
Name each thing precisely ("the phone in the hand"), and report it once, at the first image where it shows.
If nothing like that changed, return an empty list."""
SPOT_SCHEMA = {"type": "object", "properties": {"changes": {"type": "array", "items": {"type": "object", "properties": {
    "thing": {"type": "string"}, "change": {"type": "string", "enum": ["appeared", "vanished", "cut off at the edge", "changed shape", "became someone or something else", "zoomed or cut"]},
    "image": {"type": "integer"}}, "required": ["thing", "change", "image"]}}}, "required": ["changes"]}

JUDGE = """Image 1 is the approved start of a video shot. Images 2 to {n} are the same shot at later moments, in order.

The planned action for this shot:
"{plan}"

Someone noticed these changes after image 1:
{items}

For each numbered change, look at the images and answer:
- real: is it truly visible in the images?
- expected: does the planned action ask for it, or does it follow naturally from the planned action (for example a face turning out of view when the plan says the person turns, a planned camera move, a cup leaving the table when the plan says someone drinks)?
- breaks_plan: does it contradict something the plan states, such as "stays still", "rests untouched", "nothing moves" or "out of frame"? Judge by the words of the plan, not by whether the action looks natural.
- obvious: would an ordinary viewer notice it as a mistake while watching the video once?"""
JUDGE_SCHEMA = {"type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
    "number": {"type": "integer"}, "real": {"type": "boolean"}, "expected": {"type": "boolean"}, "breaks_plan": {"type": "boolean"},
    "obvious": {"type": "boolean"}, "reason": {"type": "string"}}, "required": ["number", "real", "expected", "breaks_plan", "obvious", "reason"]}}}, "required": ["answers"]}


def check_clip(video, plan, first=0, last=None, fps=24, log=None):
    """Returns {"warn": bool, "warnings": [{"at": seconds, "what": str, "sure": bool}]}"""
    with tempfile.TemporaryDirectory() as tmp:
        paths = extract(video, tmp, first, last)
        n = len(paths)
        small = gray(video, first, last)
        at = lambda i: round(i / fps, 1)
        warnings, items, unsure = [], [], False

        for i in jumps(small):
            warnings.append({"at": at(i), "what": "the picture jumps, like a cut to another shot", "sure": True})
        dark = blackout(small)
        if dark is not None:
            warnings.append({"at": at(dark), "what": "the picture goes much darker or brighter", "sure": True})

        idx = list(range(0, n, 4))
        facts = frame_facts([paths[i] for i in idx])
        for key, word in ((HANDS, "hands"), (FACES, "faces"), (PEOPLE, "people")):
            counts = [f.get(key, 0) if key == HANDS else len(f.get(key, [])) for f in facts]
            c = steady_change(counts)
            if c:
                items.append((idx[c[2]], f"the number of {word} in view went from {c[0]} to {c[1]}"))
        scale = [f.get("scale", 1) for f in facts]
        z = next((i for i in range(len(scale) - 1) if all(v < 0.8 or v > 1.25 for v in scale[i:i + 2])), None)
        if z is not None:
            items.append((idx[z], "the camera zoomed a lot"))
        start_text = {t.lower() for f in facts[:2] for t in f.get("text", [])}
        for j, f in enumerate(facts):
            new = [t for t in f.get("text", []) if t.lower() not in start_text and sum(c.isalpha() for c in t) >= 3]
            if new:
                items.append((idx[j], "letters appeared: " + ", ".join(new[:3])))
                break

        look = [0] + [round((n - 1) * k / 5) for k in range(1, 6)]
        images = [paths[i] for i in look]
        try:
            seen = ask(SPOT.format(n=len(images)), SPOT_SCHEMA, images)["changes"]
        except (OSError, ValueError):
            seen = []
            unsure = True
        for c in seen:
            if 2 <= c["image"] <= len(images):
                what = f"{c['thing']}: {c['change']}"
                if what not in [w for _, w in items]:
                    items.append((look[c["image"] - 1], what))
        if items and not warnings:
            items = items[:12]
            listing = "\n".join(f"{k + 1}. {w} (around image {min(range(len(look)), key=lambda q: abs(look[q] - i)) + 1})" for k, (i, w) in enumerate(items))
            try:
                prompt = JUDGE.format(n=len(images), plan=plan or "(none written)", items=listing)
                ballots = [ask(prompt, JUDGE_SCHEMA, images, seed)["answers"] for seed in (1, 2, 3)]
            except (OSError, ValueError):
                ballots, unsure = [], True
            if log is not None:
                log.append({"items": items, "answers": ballots})
            # three separate opinions: one alone changes its mind too often to be trusted
            for k, (i, w) in enumerate(items):
                votes = sum(any(a["number"] == k + 1 and a["real"] and (a["breaks_plan"] or (a["obvious"] and not a["expected"]))
                                for a in b) for b in ballots)
                if votes == 3:
                    warnings.append({"at": at(i), "what": w, "sure": False})
        elif log is not None:
            log.append({"items": items, "answers": []})
        warnings.sort(key=lambda w: w["at"])
        if unsure and not warnings:
            warnings.append({"at": 0, "what": "the vision model gave no usable answer, so check this one yourself", "sure": False})
        return {"warn": bool(warnings), "warnings": warnings, "unsure": unsure}


# ---------- project commands
def project(path):
    sys.path.insert(0, ROOT)
    import run
    return run.P(path)


def used_frames(p, s, whole):
    """The part of the clip that ends up in the ad, so flaws in trimmed-off frames are ignored."""
    bpm = (p.state.get("music") or {}).get("bpm")
    if whole or not bpm:
        return 0, None
    start = s.get("trim_start", 2)
    return start, start + round(s.get("beats", 4) * 60 / bpm * p.p.get("fps", 24))


def decisions_file(p):
    return os.path.join(p.dir, p.name + ".decisions.jsonl")


def read_decisions(p):
    f = decisions_file(p)
    return [json.loads(l) for l in open(f)] if os.path.exists(f) else []


def cmd_check(p, only, whole):
    results = p.state.setdefault("checks", {})
    for s in p.p["shots"]:
        sid = s["id"]
        clip = p.state.get(sid, {}).get("clip")
        if (only and sid not in only) or not clip:
            continue
        t = time.time()
        first, last = used_frames(p, s, whole)
        r = check_clip(clip, s.get("motion", ""), first, last, p.p.get("fps", 24))
        results[clip] = r
        print(f"\n{sid}: " + ("LOOK AT THIS" if r["warn"] else "nothing suspicious") + f"   ({time.time() - t:.0f}s)")
        for w in r["warnings"]:
            print(f"   {w['at']}s  {w['what']}")
        p.save()
    print("\nThese are warnings only. Watch the clips, then record what you decided:\n"
          "   python check.py PROJECT.json keep s1\n   python check.py PROJECT.json redo s2 --why \"what was wrong\"")


def cmd_decide(p, verdict, sid, why):
    clip = p.state.get(sid, {}).get("clip")
    if not clip:
        sys.exit(f"{sid} has no clip yet")
    r = p.state.get("checks", {}).get(clip)
    row = {"when": time.strftime("%Y-%m-%d %H:%M"), "shot": sid, "clip": clip, "you": verdict, "why": why or "",
           "checker": None if r is None else ("redo" if r["warn"] else "keep"), "model": MODEL}
    with open(decisions_file(p), "a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"saved: {sid} {verdict}")


def cmd_score(p):
    last = {r["clip"]: r for r in read_decisions(p) if r["checker"]}
    if not last:
        return print("no decisions recorded yet")
    rows = list(last.values())
    print(f"agreed with you on {sum(r['you'] == r['checker'] for r in rows)} of {len(rows)} clips")
    print(f"missed problems: {sum(r['you'] == 'redo' and r['checker'] == 'keep' for r in rows)}   "
          f"false alarms: {sum(r['you'] == 'keep' and r['checker'] == 'redo' for r in rows)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("cmd", nargs="?", default="check", choices=["check", "keep", "redo", "score"])
    ap.add_argument("shot", nargs="?")
    ap.add_argument("--only")
    ap.add_argument("--whole", action="store_true", help="check the whole clip, not just the part used in the ad")
    ap.add_argument("--why")
    a = ap.parse_args()
    p = project(a.project)
    if a.cmd == "check":
        cmd_check(p, a.only.split(",") if a.only else None, a.whole)
    elif a.cmd == "score":
        cmd_score(p)
    else:
        if not a.shot:
            sys.exit("which shot? e.g. keep s1")
        cmd_decide(p, a.cmd, a.shot, a.why)
