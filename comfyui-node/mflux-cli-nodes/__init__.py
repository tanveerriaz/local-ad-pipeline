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
