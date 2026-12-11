#!/usr/bin/env python3
"""AdMaster driver: one project JSON -> stills -> clips (draft/final, FLF) -> audit + reroll -> music -> finish,
all through the ComfyUI HTTP API (nodes: MfluxImage, LTX2MLX*, ClipAuditor, HtmlSvgOverlay + core).
Usage:  python3 run.py PROJECT.json stills | clips [--draft] [--only s1,s2] | audit [--tries 2] [--only ..] [--video s4=/path.mp4]
                       | paintout --only s4 --instruction "remove the logo from the mug" | music | finish | all
State (chosen files, verdicts) is written next to the project JSON as <name>.state.json."""
import re, argparse, json, os, sys, time, urllib.request, urllib.error, uuid, shutil, subprocess, glob
S = os.environ.get("COMFY", "http://127.0.0.1:8188")
SHARED = os.path.expanduser(os.environ.get("COMFY_SHARED", "~/ComfyUI-Shared"))
SNAP = os.path.expanduser(os.environ.get("LTX_SNAP", ""))   # local snapshot folder of dgrauet/ltx-2.3-mlx-q8 (a repo id triggers a huge download)
ACE_ROOT = os.path.expanduser(os.environ.get("ACE_ROOT", "~/ACE-Step-1.5"))
ACE_CK = os.path.expanduser(os.environ.get("ACE_CK", os.path.join(ACE_ROOT, "checkpoints")))
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
HERE = os.path.dirname(os.path.abspath(__file__))

def post(path, obj):
    r = urllib.request.Request(S + path, data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"})
    try: return json.load(urllib.request.urlopen(r, timeout=60))
    except urllib.error.HTTPError as e: sys.exit("HTTP %s %s" % (e.code, e.read().decode()[:3000]))

def run(graph, label=""):
    t0 = time.time(); pid = post("/prompt", {"prompt": graph, "client_id": str(uuid.uuid4())})["prompt_id"]
    while True:
        h = json.load(urllib.request.urlopen(S + "/history/" + pid, timeout=60))
        if pid in h: break
        time.sleep(3)
    e = h[pid]; st = e["status"]
    for m in st["messages"]:
        if m[0] == "execution_error": raise RuntimeError(json.dumps(m[1])[:2000])
    print("[%s] %s in %.0fs" % (label, st["status_str"], time.time() - t0), flush=True)
    return e["outputs"]

def files_of(outs, nid, key="images"):
    return [os.path.join(SHARED, "output", f["subfolder"], f["filename"]) for f in outs.get(str(nid), {}).get(key, [])]

def to_input(src, name):
    shutil.copy(src, os.path.join(SHARED, "input", name)); return name

class P:
    def __init__(self, path):
        self.path = path; self.p = json.load(open(path)); self.name = self.p["name"]
        self.dir = os.path.dirname(os.path.abspath(path)); self.sf = os.path.join(self.dir, self.name + ".state.json")
        self.state = json.load(open(self.sf)) if os.path.exists(self.sf) else {}
    def save(self): json.dump(self.state, open(self.sf, "w"), indent=1)
    def shots(self, only):
        return [s for s in self.p["shots"] if not only or s["id"] in only.split(",")]

def g_still(p, s, prompt=None, ref=None, seed=None):
    st = p.p.get("stills", {}); g = {}
    model = st.get("model", "z-image-turbo (mflux q4)")
    g["1"] = {"class_type": "MfluxImage", "inputs": {"model": model, "prompt": prompt or (s["still"] + " " + p.p.get("look", "")),
              "width": st.get("w", 576), "height": st.get("h", 1024), "steps": st.get("steps", 8), "seed": seed if seed is not None else s.get("seed", 42)}}
    if ref:
        g["0"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
        g["1"]["inputs"].update({"model": "flux2-klein-4b (mflux 4bit)", "steps": 4, "reference": ["0", 0]})
    g["2"] = {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "%s/still_%s" % (p.name, s["id"])}}
    return g

def g_clip(p, s, still, seed, prompt, draft, last=None):
    if not SNAP: sys.exit("Set LTX_SNAP to your local dgrauet/ltx-2.3-mlx-q8 snapshot folder (see README).")
    w, h, f = (320, 576, 49) if draft else (448, 768, 73)
    f = s.get("frames_render", f) if not draft else f
    g = {"1": {"class_type": "LTX2MLXModelLoader", "inputs": {"model_dir": "dgrauet/ltx-2.3-mlx-q8", "pipeline_type": "distilled", "low_ram": False, "custom_model_dir": SNAP}},
         "2": {"class_type": "LoadImage", "inputs": {"image": still}},
         "3": {"class_type": "LTX2MLXGenerate", "inputs": {"pipeline": ["1", 0], "image": ["2", 0], "prompt": prompt, "height": h, "width": w,
               "num_frames": f, "seed": seed, "cfg_scale": 3.0, "frame_rate": float(p.p.get("fps", 24)),
               "filename_prefix": "%s/%sclip_%s" % (p.name, "draft_" if draft else "", s["id"])}}}
    if last:
        g["4"] = {"class_type": "LoadImage", "inputs": {"image": last}}; g["3"]["inputs"]["last_image"] = ["4", 0]
    return g

def g_audit(p, s, video):
    return {"1": {"class_type": "LoadVideo", "inputs": {"file": video}},
            "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
            "3": {"class_type": "ClipAuditor", "inputs": {"images": ["2", 0], "shot": s["motion"], "characters": p.p.get("characters", ""),
                  "model": p.p.get("auditor_model", "qwen3-vl:8b-instruct"), "frames": 6, "pass_score": 7, "ollama_url": OLLAMA}}}

def cmd_stills(p, a):
    sheet = []
    for s in p.shots(a.only):
        outs = run(g_still(p, s), "still " + s["id"]); f = files_of(outs, 2)[-1]
        p.state.setdefault(s["id"], {})["still"] = to_input(f, "%s_%s.png" % (p.name, s["id"])); sheet.append(f); p.save()
        if s.get("flf"):   # last-frame still for first+last-frame clips
            outs = run(g_still(p, s, prompt=s["flf"] + " " + p.p.get("look", ""), seed=s.get("flf_seed")), "last-frame " + s["id"])
            g = files_of(outs, 2)[-1]; p.state[s["id"]]["last_still"] = to_input(g, "%s_%s_last.png" % (p.name, s["id"])); sheet.append(g); p.save()
    contact(sheet, os.path.join(p.dir, p.name + "_stills_sheet.jpg"))
    print("Approve the contact sheet before rendering clips:", os.path.join(p.dir, p.name + "_stills_sheet.jpg"))

def contact(files, out):
    if not files: return
    ins = sum([["-i", f] for f in files], [])
    flt = "".join("[%d]scale=360:640[v%d];" % (i, i) for i in range(len(files))) + "".join("[v%d]" % i for i in range(len(files))) + "hstack=%d" % len(files)
    subprocess.run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", flt if len(files) > 1 else "scale=360:640", out], check=True)

def render_clip(p, s, draft, seed, prompt):
    st = p.state.setdefault(s["id"], {}); still = st.get("still") or "%s_%s.png" % (p.name, s["id"])
    last = st.get("last_still") if s.get("flf") else None
    outs = run(g_clip(p, s, still, seed, prompt, draft, last), ("draft " if draft else "clip ") + s["id"])
    f = files_of(outs, 3)[-1]; st["draft" if draft else "clip"] = f; st["seed"] = seed; st["prompt"] = prompt; p.save(); return f

def cmd_clips(p, a):
    for s in p.shots(a.only):
        if s.get("flf") and not p.state.get(s["id"], {}).get("last_still"):
            outs = run(g_still(p, s, prompt=s["flf"] + " " + p.p.get("look", "")), "last-frame " + s["id"])
            p.state[s["id"]]["last_still"] = to_input(files_of(outs, 2)[-1], "%s_%s_last.png" % (p.name, s["id"])); p.save()
        render_clip(p, s, a.draft, s.get("seed", 42), s["motion"])

def audit_one(p, s, path):
    name = to_input(path, "%s_audit_%s.mp4" % (p.name, s["id"]))
    outs = run(g_audit(p, s, name), "audit " + s["id"])
    v = json.loads(outs["3"]["text"][0])
    # client-side re-filter so a node that has not been reloaded still gives the right verdict: drop "no problem found" filler entries
    v["issues"] = [i for i in v.get("issues", []) if not re.match(r"^(no|none|n/a|not applicable|all)\b", str(i.get("detail", "")).strip().lower()) and "acceptable" not in str(i.get("detail", "")).lower()]
    bad = {"logo", "garbled_text", "prop_vanish_or_float"}
    v["pass"] = int(v.get("score", 0)) >= 7 and not any(i.get("type") in bad for i in v["issues"])
    return v

def cmd_audit(p, a):
    forced = dict(kv.split("=", 1) for kv in (a.video or []))
    for s in p.shots(a.only):
        st = p.state.setdefault(s["id"], {}); path = forced.get(s["id"]) or st.get("clip")
        if not path: print("no clip for", s["id"]); continue
        v = audit_one(p, s, path); hist = [{"clip": path, "verdict": v}]
        print(s["id"], json.dumps(v, indent=1)[:1500])
        tries = 0
        while not v["pass"] and tries < a.tries:
            tries += 1
            avoid = "; ".join(i["detail"] for i in v.get("issues", [])[:4])
            prompt = s["motion"] + " Keep every prop solid and in hand, keep faces fully in frame, no text, no logos. Avoid: " + avoid
            path = render_clip(p, s, False, s.get("seed", 42) + 101 * tries, prompt)
            v = audit_one(p, s, path); hist.append({"clip": path, "verdict": v}); print(s["id"], "retry", tries, v["pass"], v.get("score"), v.get("summary"))
        best = max(hist, key=lambda h: (h["verdict"]["pass"], h["verdict"].get("score", 0)))
        if forced.get(s["id"]) and tries == 0:
            st.setdefault("audit_checks", []).extend(hist)   # --video only inspects; it never replaces the chosen clip
        else:
            st["clip"] = best["clip"]; st["audit"] = hist
        p.save()

def cmd_paintout(p, a):
    for s in p.shots(a.only):
        st = p.state.setdefault(s["id"], {})
        prompt = "The same photograph as the reference image, identical composition, people, lighting and colours. " + a.instruction
        outs = run(g_still(p, s, prompt=prompt, ref=st.get("still") or "%s_%s.png" % (p.name, s["id"]), seed=s.get("seed", 42)), "paintout " + s["id"])
        st["still"] = to_input(files_of(outs, 2)[-1], "%s_%s_clean.png" % (p.name, s["id"])); p.save()
        print("cleaned still ->", st["still"], "; now run: clips --only", s["id"])

ACE = r'''
import os, sys
os.environ["ACESTEP_CHECKPOINTS_DIR"]=sys.argv[5]; os.environ["ACESTEP_LM_BACKEND"]="mlx"; os.environ["TOKENIZERS_PARALLELISM"]="false"
from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationParams, GenerationConfig, generate_music
dit=AceStepHandler(); llm=LLMHandler()
dit.initialize_service(project_root=os.getcwd(), config_path="acestep-v15-turbo", device="auto", use_mlx_dit=True)
llm.initialize(checkpoint_dir=sys.argv[5], lm_model_path="acestep-5Hz-lm-1.7B", backend="mlx", device="auto")
kw=dict(caption=sys.argv[1], lyrics="[Instrumental]", instrumental=True, duration=float(sys.argv[2]), inference_steps=8, seed=int(sys.argv[3]), thinking=True, bpm=int(sys.argv[6]), timesignature="4")
res=generate_music(dit, llm, GenerationParams(**kw), GenerationConfig(batch_size=1, audio_format="wav"), save_dir=sys.argv[4])
for a in res.audios: print("OUT", a["path"])
'''

def measure_bpm(path):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "22050", "-f", "s16le", "-"], capture_output=True).stdout
    y = np.frombuffer(raw, np.int16).astype(np.float32) / 32768; sr = 22050; h = 256
    e = np.array([np.sum(y[i:i + 512] ** 2) for i in range(0, len(y) - 512, h)]); o = np.maximum(0, np.diff(np.log(e + 1e-6))); fps = sr / h
    oc = o - o.mean(); ac = np.correlate(oc, oc, "full")[len(oc) - 1:]
    lags = np.arange(1, len(ac)) / fps; bp = 60 / lags; m = (bp > 70) & (bp < 140)
    bpm = bp[m][np.argmax(ac[1:][m])]   # autocorrelation peak (the max-over-grid version always picked the range edge)
    bar = 240 / bpm
    off = max((o[(np.arange(off, len(o) / fps, bar) * fps).astype(int)].sum(), off) for off in np.arange(0, bar, 1 / fps))[1]
    return float(round(bpm, 1)), float(round(off, 3))

def cmd_music(p, a):
    m = p.p["music"]; dur = float(p.p.get("duration", 15)); src = m.get("path")
    if not src:
        out = os.path.join(p.dir, p.name + "_music"); os.makedirs(out, exist_ok=True); sc = os.path.join(out, "ace_run.py"); open(sc, "w").write(ACE)
        r = subprocess.run([os.path.join(ACE_ROOT, ".venv/bin/python"), sc, m["caption"], str(dur + 5), str(m.get("seed", 11)), out, ACE_CK, str(m.get("bpm", 96))],
                           cwd=ACE_ROOT, capture_output=True, text=True)
        src = [l[4:] for l in r.stdout.splitlines() if l.startswith("OUT ")][-1]
    bpm, off = measure_bpm(src)
    if m.get("bpm_override"): bpm, off = float(m["bpm_override"]), float(m.get("start_override", off))
    p.state["music"] = {"src": src, "bpm": bpm, "start": off}
    lufs = p.p.get("lufs", -14); chain = "atrim=start=%s:duration=%s,asetpts=PTS-STARTPTS,afade=t=out:st=%s:d=1.4" % (off, dur, dur - 1.4)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", src, "-af", chain + ",loudnorm=I=%s:TP=-1.5:LRA=11:print_format=json" % lufs, "-f", "null", "-"], capture_output=True, text=True).stderr
    j = json.loads(r[r.rindex("{"):r.rindex("}") + 1])
    ln = "loudnorm=I=%s:TP=-1.5:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true" % (lufs, j["input_i"], j["input_tp"], j["input_lra"], j["input_thresh"], j["target_offset"])
    name = p.name + "_master.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-af", chain + "," + ln + ",aresample=48000,atrim=0:%s" % dur, "-ac", "2", "-c:a", "pcm_s16le", os.path.join(SHARED, "input", name)], check=True)
    p.state["music"]["master"] = name; p.save(); print("music", p.state["music"])

def cmd_finish(p, a):
    fps = int(p.p.get("fps", 24)); bpm = p.state["music"]["bpm"]; beat = 60 / bpm
    g = {"1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": p.p.get("upscaler", "RealESRGAN_x2plus.pth")}}}
    prev = None; acc = 0; cut = 0
    for k, s in enumerate(p.p["shots"]):
        acc += s["beats"]; end = round(acc * beat * fps); length = end - cut; cut = end
        b = 10 + k * 10; vid = to_input(p.state[s["id"]]["clip"], "%s_final_%s.mp4" % (p.name, s["id"]))
        g[str(b)] = {"class_type": "LoadVideo", "inputs": {"file": vid}}
        g[str(b + 1)] = {"class_type": "GetVideoComponents", "inputs": {"video": [str(b), 0]}}
        g[str(b + 2)] = {"class_type": "ImageFromBatch", "inputs": {"image": [str(b + 1), 0], "batch_index": s.get("trim_start", 2), "length": length}}
        g[str(b + 3)] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["1", 0], "image": [str(b + 2), 0]}}
        g[str(b + 4)] = {"class_type": "ImageScale", "inputs": {"image": [str(b + 3), 0], "upscale_method": "lanczos", "width": p.p.get("width", 1080), "height": p.p.get("height", 1920), "crop": "center"}}
        if prev is None: prev = str(b + 4)
        else:
            g[str(b + 5)] = {"class_type": "ImageBatch", "inputs": {"image1": [prev, 0], "image2": [str(b + 4), 0]}}; prev = str(b + 5)
    print("shot cuts end at frame", cut, "of", int(p.p.get("duration", 15) * fps), "(rest = end card from the overlay)")
    g["80"] = {"class_type": "HtmlSvgOverlay", "inputs": {"images": [prev, 0], "html_path": os.path.abspath(os.path.expanduser(p.p["overlay_html"])), "fps": fps, "duration": p.p.get("duration", 15)}}
    g["81"] = {"class_type": "LoadAudio", "inputs": {"audio": p.state["music"]["master"]}}
    g["82"] = {"class_type": "CreateVideo", "inputs": {"images": ["80", 0], "audio": ["81", 0], "fps": fps}}
    g["83"] = {"class_type": "SaveVideo", "inputs": {"video": ["82", 0], "filename_prefix": "%s/final" % p.name, "format": "auto", "codec": "auto"}}
    outs = run(g, "finish"); f = files_of(outs, 83)[-1]; dst = os.path.join(p.dir, p.name + "_final.mp4"); shutil.copy(f, dst); print("FINAL", dst)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("project"); ap.add_argument("cmd", choices=["stills", "clips", "audit", "paintout", "music", "finish", "all"])
    ap.add_argument("--only"); ap.add_argument("--draft", action="store_true"); ap.add_argument("--tries", type=int, default=2)
    ap.add_argument("--video", action="append"); ap.add_argument("--instruction", default="Remove any logo or text from the device; plain surface.")
    a = ap.parse_args(); p = P(a.project)
    steps = {"stills": cmd_stills, "clips": cmd_clips, "audit": cmd_audit, "paintout": cmd_paintout, "music": cmd_music, "finish": cmd_finish}
    if a.cmd == "all":
        for c in ("music", "clips", "audit", "finish"): steps[c](p, a)
    else: steps[a.cmd](p, a)
