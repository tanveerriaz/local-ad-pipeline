"""Run the Clip Auditor on existing clips without restarting ComfyUI (useful after editing the node).
Usage (inside ComfyUI's Python environment, which has torch):
    python tools/audit_standalone.py PROJECT.json s1=/path/clip_s1.mp4 [s2=/path/clip_s2.mp4 ...]
Needs Ollama running with the auditor model pulled (ollama pull qwen3-vl:8b-instruct)."""
import sys, os, json, subprocess, importlib.util, numpy as np, torch
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mcn", os.path.join(HERE, "..", "comfyui-node", "mflux-cli-nodes", "__init__.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
pj = json.load(open(sys.argv[1])); url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
model = pj.get("auditor_model", "qwen3-vl:8b-instruct")
for arg in sys.argv[2:]:
    sid, f = arg.split("=", 1)
    w, h = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", f],
                                   capture_output=True, text=True).stdout.strip().split(","))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32) / 255
    shot = [s for s in pj["shots"] if s["id"] == sid][0]["motion"]
    v = json.loads(m.ClipAuditor().run(torch.from_numpy(fr), shot, pj["characters"], model, 6, 7, url)["result"][0])
    print(sid, "pass", v["pass"], "score", v.get("score"), v.get("seconds"), "s |", v.get("summary", "")[:200])
    for i in v.get("issues", []): print("   -", i.get("type"), i.get("detail", "")[:170])
