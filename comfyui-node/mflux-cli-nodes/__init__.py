import os, subprocess, tempfile
import numpy as np, torch
from PIL import Image
BIN = os.path.expanduser(os.environ.get("MFLUX_BIN", "~/.local/bin"))   # where the mflux-generate-* commands live
MODELS = {
    "z-image-turbo (mflux q4)": ("mflux-generate-z-image-turbo", ["--model", "mflux-community/z-image-turbo-mflux-q4"]),
    "flux2-klein-4b (mflux 4bit)": ("mflux-generate-flux2", ["--model", "Runpod/FLUX.2-klein-4B-mflux-4bit", "--base-model", "flux2-klein-4b"]),
}
class MfluxImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model": (list(MODELS),), "prompt": ("STRING", {"multiline": True}),
                "width": ("INT", {"default": 576, "min": 256, "max": 2048, "step": 64}),
                "height": ("INT", {"default": 1024, "min": 256, "max": 2048, "step": 64}),
                "steps": ("INT", {"default": 8, "min": 1, "max": 50}),
                "seed": ("INT", {"default": 42, "min": 0, "max": 4294967295})},
                "optional": {"reference": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "run"
    CATEGORY = "mflux"
    def run(self, model, prompt, width, height, steps, seed, reference=None):
        tmp = tempfile.mkdtemp(prefix="mflux_"); out = os.path.join(tmp, "out.png")
        exe, args = MODELS[model]; extra = []
        if reference is not None:
            if "klein" not in model: raise ValueError("reference image needs the klein model")
            exe = "mflux-generate-flux2-edit"; p = os.path.join(tmp, "ref.png")
            Image.fromarray((reference[0].cpu().numpy() * 255).clip(0, 255).astype(np.uint8)).save(p)
            extra = ["--image-paths", p]
        cmd = [os.path.join(BIN, exe), *args, "--steps", str(steps), "--seed", str(seed), "--width", str(width),
               "--height", str(height), "--prompt", prompt, "--output", out, *extra]
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
        if os.environ.get("MFLUX_HF_HOME"): env["HF_HOME"] = os.environ["MFLUX_HF_HOME"]   # optional: model cache on another drive
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if r.returncode or not os.path.exists(out):
            raise RuntimeError("mflux failed: " + (r.stderr or r.stdout)[-2000:])
        im = np.array(Image.open(out).convert("RGB")).astype(np.float32) / 255.0
        return (torch.from_numpy(im)[None],)
NODE_CLASS_MAPPINGS = {"MfluxImage": MfluxImage}
NODE_DISPLAY_NAME_MAPPINGS = {"MfluxImage": "mflux Image (Z-Image / klein, MLX)"}


class HtmlSvgOverlay:
    """Render an HTML/SVG animation with headless Chromium (Playwright) frame by frame and alpha-composite it over IMAGE frames.
    The page must define window.seek(t_seconds); CSS/Web Animations are paused and seeked, so output is deterministic."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"images": ("IMAGE",), "html_path": ("STRING", {"default": ""}),
                "fps": ("FLOAT", {"default": 24.0, "min": 1, "max": 120}),
                "duration": ("FLOAT", {"default": 0.0, "min": 0, "max": 600, "tooltip": "0 = length of the batch; longer pads with the last frame"})}}
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "run"
    CATEGORY = "mflux"
    def run(self, images, html_path, fps, duration):
        import sys, glob
        n = int(round(duration * fps)) if duration > 0 else images.shape[0]
        if n > images.shape[0]:
            images = torch.cat([images, images[-1:].repeat(n - images.shape[0], 1, 1, 1)], 0)
        images = images[:n]
        h, w = images.shape[1], images.shape[2]
        out = tempfile.mkdtemp(prefix="overlay_")
        script = os.path.join(os.path.dirname(__file__), "render_overlay.py")
        r = subprocess.run([sys.executable, script, html_path, out, str(fps), str(n), str(w), str(h)], capture_output=True, text=True)
        if r.returncode: raise RuntimeError("overlay render failed: " + (r.stderr or r.stdout)[-2000:])
        res = images.clone()
        for i, f in enumerate(sorted(glob.glob(out + "/*.png"))[:n]):
            a = np.array(Image.open(f).convert("RGBA")).astype(np.float32) / 255.0
            if a[..., 3].max() == 0: continue
            t = torch.from_numpy(a)
            al = t[..., 3:4]
            res[i] = t[..., :3] * al + res[i] * (1 - al)
        return (res,)

NODE_CLASS_MAPPINGS["HtmlSvgOverlay"] = HtmlSvgOverlay
NODE_DISPLAY_NAME_MAPPINGS["HtmlSvgOverlay"] = "HTML/SVG Overlay (Playwright)"


AUDIT_SCHEMA = {"type": "object", "properties": {
    "pass": {"type": "boolean"}, "score": {"type": "integer"},
    "issues": {"type": "array", "items": {"type": "object", "properties": {
        "type": {"type": "string", "enum": ["logo", "garbled_text", "hands", "identity_drift", "prop_vanish_or_float", "edge_face_slice", "shot_mismatch", "other"]},
        "frame": {"type": "integer"}, "detail": {"type": "string"}}, "required": ["type", "detail"]}},
    "summary": {"type": "string"}}, "required": ["pass", "score", "issues", "summary"]}

AUDIT_PROMPT = """You are a strict film QC reviewer for an advertisement. The {n} images are frames sampled in time order (frame 1 to {n}) from ONE AI-generated video clip.
Shot description: {shot}
Character sheet: {chars}
Inspect every frame carefully and report EVERY problem you can see:
1. logo: any brand logo or trademark anywhere (for example an apple logo on the back of a phone, brand names on cups, signs or devices). The ad must contain no logos at all.
2. garbled_text: garbled, misspelled or nonsense text, letters, signs or neon lettering.
3. hands: hands with extra, missing or fused fingers or impossible poses.
4. identity_drift: a character's face, hair or outfit changes between frames or does not match the character sheet.
5. prop_vanish_or_float: an object that disappears, appears, duplicates or floats unsupported between frames (for example a phone vanishing from a hand).
6. edge_face_slice: a partial face or body cut by the frame edge that is not the intended subject.
7. shot_mismatch: the action does not match the shot description (for example the phone should touch the terminal but never does).
Only list problems you actually see; never add an entry saying something is fine; use an empty issues list for a clean clip. Give score 1-10 (10 = clean enough to broadcast). Set pass to true only if there is no logo, no garbled_text, no prop_vanish_or_float and the score is at least 7. Answer with JSON only."""

class ClipAuditor:
    """Sample frames from a clip and ask a local vision model (Ollama) for a QC verdict JSON."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"images": ("IMAGE",), "shot": ("STRING", {"multiline": True, "default": ""}),
                "characters": ("STRING", {"multiline": True, "default": ""}),
                "model": ("STRING", {"default": "qwen3-vl:8b-instruct"}),
                "frames": ("INT", {"default": 6, "min": 2, "max": 8}),
                "pass_score": ("INT", {"default": 7, "min": 1, "max": 10}),
                "ollama_url": ("STRING", {"default": "http://127.0.0.1:11434"})}}
    RETURN_TYPES = ("STRING", "BOOLEAN", "INT")
    RETURN_NAMES = ("verdict_json", "pass", "score")
    OUTPUT_NODE = True
    FUNCTION = "run"
    CATEGORY = "mflux"
    def run(self, images, shot, characters, model, frames, pass_score, ollama_url):
        import json, base64, io, time, urllib.request
        n = images.shape[0]; k = min(frames, n)
        idx = sorted(set(round(i * (n - 1) / max(1, k - 1)) for i in range(k)))
        b64 = []
        for i in idx:
            im = Image.fromarray((images[i].cpu().numpy() * 255).clip(0, 255).astype(np.uint8))
            im.thumbnail((768, 768)); buf = io.BytesIO(); im.save(buf, "JPEG", quality=90)
            b64.append(base64.b64encode(buf.getvalue()).decode())
        def ask(imgs):
            body = {"model": model, "stream": False, "think": False, "format": AUDIT_SCHEMA,
                    "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 4096},
                    "messages": [{"role": "user", "content": AUDIT_PROMPT.format(n=len(imgs), shot=shot, chars=characters or "n/a"), "images": imgs}]}
            req = urllib.request.Request(ollama_url + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=900))["message"]["content"]
        t0 = time.time(); v = None
        for imgs in (b64, b64[::2]):   # retry with half the frames if the model returns nothing or broken JSON
            c = ask(imgs)
            try: v = json.loads(c); break
            except Exception: last = c
        if v is None: v = {"pass": False, "score": 0, "issues": [{"type": "other", "detail": "unparseable: " + last[:300]}], "summary": ""}
        import re
        v["issues"] = [i for i in v.get("issues", []) if not re.match(r"^(no|none|n/a|not applicable)\b", str(i.get("detail", "")).strip().lower()) and "acceptable" not in str(i.get("detail", "")).lower()]
        bad = {"logo", "garbled_text", "prop_vanish_or_float"}
        v["pass"] = bool(v.get("pass")) and int(v.get("score", 0)) >= pass_score and not any(i.get("type") in bad for i in v.get("issues", []))
        v["frames_sampled"] = idx; v["model"] = model; v["seconds"] = round(time.time() - t0, 1)
        txt = json.dumps(v)
        return {"ui": {"text": [txt]}, "result": (txt, v["pass"], int(v.get("score", 0)))}

NODE_CLASS_MAPPINGS["ClipAuditor"] = ClipAuditor
NODE_DISPLAY_NAME_MAPPINGS["ClipAuditor"] = "Clip Auditor (local VLM via Ollama)"
