---
name: comfyui-ad-master
description: Make a short AI ad (script to delivered MP4) on an Apple Silicon Mac with one project JSON driving ComfyUI stills, LTX clips, a local-VLM clip audit with reroll, upscale, HTML/SVG overlays and a beat-cut music mix.
---
# ComfyUI ad master pipeline (Apple Silicon)

Paths: set them once as environment variables (see the repo README): `COMFY` (ComfyUI URL), `COMFY_SHARED` (ComfyUI input/output folder), `LTX_SNAP` (local LTX snapshot folder), `ACE_ROOT` / `ACE_CK` (ACE-Step 1.5 checkout and checkpoints), `OLLAMA_URL`, optional `MFLUX_BIN` / `MFLUX_HF_HOME`. Commands below run from the repo root.

## Stage order (do not skip the gates)
1. **Brief:** ask the frame/aspect ratio every time. Check any factual claim (launch date, partners) on the web before it goes on screen, and keep on-screen claims minimal.
2. **Script:** 4-6 shots + end card in script.md: shot size, action, sound, and overlay text per shot. Shot lengths are counted in **beats** of the music.
3. **Characters:** characters.md, one fixed wording per character (face, hair, outfit colours) and per setting. Paste the exact same words into every prompt.
4. **Stills:** `run.py PROJECT.json stills`. Z-Image Turbo, 576x1024, 8 steps, about 50 s each. This writes a contact sheet. **Gate: the user approves the contact sheet before any clip render.**
5. **Draft clips (optional):** `clips --draft`, 320x576 / 49 frames, to check the motion cheaply.
6. **Final clips:** `clips`, 448x768 / 73 frames, about 170 s each. For contact actions (a hand sets a cup down, a handshake, a phone touches a reader) set `flf` on the shot. Then the driver renders a last-frame still and runs first+last-frame LTX, which forces the end pose. Image-to-video alone tends to hover or make the prop vanish.
7. **Audit + reroll:** `audit --tries 2`. The Clip Auditor samples 6 frames and asks a local VLM for {pass, score, issues[]}. On a fail the driver re-renders with seed+101*n and appends the issues to the prompt as "Avoid: ...", then keeps the best take. Static defects (a logo on a prop) are fixed with `paintout --only sN --instruction "..."` (klein edit on the first frame), then `clips --only sN`.
8. **Music:** `music`. ACE-Step 1.5 (turbo, MLX) makes an instrumental of duration+5 s. The driver measures the real BPM (ACE does not always honour the bpm you ask for), finds the bar phase, trims, fades and two-pass loudnorms to -14 LUFS / -1.5 dBTP.
9. **Finish:** `finish`. Trim each clip to its beat count, RealESRGAN x2plus, lanczos to 1080x1920 with a center crop, batch, HTML/SVG overlay, mux the master, SaveVideo. Exact length = duration x fps frames; the overlay pads the last frame for the end card.
10. **QC:** ffprobe (frame count, 15.000 s), ebur128 (-14 LUFS), a contact sheet by eye, and a listen to the audio.

## Node pack `comfyui-node/mflux-cli-nodes` (copy into ComfyUI `custom_nodes/`)
- **MfluxImage**: Z-Image Turbo (mflux q4) or FLUX.2 klein 4B (mflux 4-bit) via the mflux CLIs; optional `reference` image switches to klein edit.
- **HtmlSvgOverlay** ("HTML/SVG Overlay (Playwright)"): headless Chromium renders an HTML page frame by frame (transparent background) and alpha-composites it over the IMAGE batch. The page must define `window.seek(t)`; use CSS animations with `animation-play-state:paused` and seek with `document.getAnimations().forEach(a=>a.currentTime=t*1000)`. Needs `pip install playwright && python -m playwright install chromium` in ComfyUI's venv (about 100 MB). Load local files by plain path. A query string after file:// breaks the load.
- **ClipAuditor** ("Clip Auditor (local VLM via Ollama)"): IMAGE batch + shot text + character sheet, returns verdict JSON / pass / score. The model is `qwen3-vl:8b-instruct` (6.2 GB, `ollama pull qwen3-vl:8b-instruct`), called through http://127.0.0.1:11434/api/chat with a JSON schema, temperature 0 and num_predict 4096. It hard-fails on logo, garbled_text or prop_vanish_or_float, and it filters out "no issue" filler entries. Do NOT use the thinking tag `qwen3-vl:8b`: it thinks even with think:false, runs 300+ s and returns empty JSON.
- New nodes need one ComfyUI restart (Desktop: quit + reopen, about 1 min). Batch node changes so you restart once.

## Workflows (UI format in `workflows/`; drag into ComfyUI to inspect or run by hand)
AdMaster-1-stills, AdMaster-2-clips (final group + draft settings note + FLF branch), AdMaster-3-audit, AdMaster-4-finish. The driver builds the same graphs in API format from the project JSON, so a new ad = a new project JSON.

## Project JSON (`projects/<name>.json`, see `examples/example_project.json`)
~~~json
{"name":"brand_ad","characters":"<one paragraph character sheet>","look":"<look line appended to every still>",
 "stills":{"model":"z-image-turbo (mflux q4)","w":576,"h":1024,"steps":8},
 "fps":24,"duration":15,"width":1080,"height":1920,"lufs":-14,"upscaler":"RealESRGAN_x2plus.pth","auditor_model":"qwen3-vl:8b-instruct",
 "overlay_html":"/absolute/path/to/overlay.html",
 "music":{"caption":"<genre, instruments, mood>","bpm":96,"seed":11,"path":null},
 "shots":[{"id":"s1","still":"<still prompt>","motion":"<LTX motion paragraph>","seed":42,"beats":4,"trim_start":2},
          {"id":"s4","still":"...","motion":"...","flf":"<last-frame still prompt for the contact pose>","beats":4}]}
~~~
Run the stages one at a time: `python3 run.py projects/brand_ad.json stills|clips [--draft] [--only s2,s4]|audit [--tries 2]|paintout --only s4 --instruction "..."|music|finish`. The `all` stage runs music, clips, audit and finish after the stills are approved. State (chosen clips, seeds, verdicts, BPM) goes to `<name>.state.json`. Shot beats + end card must fit the duration: end card = duration - sum(beats) x 60/BPM.

## Overlay rules
- All text, logos and end cards live in the HTML. The video model never draws text.
- Use a brand's official mark files from its marketing site, unaltered, and keep a "Spec ad. Not affiliated with..." line for spec work. Check the brand's guidelines before animating the mark itself.
- One type move (letter rise / blur-in), one shape move (ripple, line draw), one compositing pass. Use system fonts through @font-face file URLs.

## Measured (M4 Pro 64 GB)
- Still: about 50 s (Z-Image, 576x1024).
- Final clip: 160-175 s (448x768x73); five clips in a single queue about 14 min.
- Finish: 241 s for 360 frames (upscale + overlay + mux).
- ACE-Step 20 s track: about 70 s.
- Audit (qwen3-vl:8b-instruct, 6 frames): about 35 s per clip warm.
- Whole 15 s ad: about 30-35 min of machine time.

## Pitfalls
- Video and image models draw logos (a logo on a phone back) and garbled signage. Prompt "plain back, no logo" and avoid neon signs, menus and shopfronts in prompts ("no readable letters" is not enough). Then audit.
- I2V contact actions hover or lose the prop; use FLF.
- Faces sliced at the frame edge appear when a hand close-up implies a person; frame wider or prompt "no other people in frame".
- ACE-Step may ignore the bpm; always measure.
- Comfy Desktop restarts cost minutes and interrupt the user's session; batch node installs.
- Pass the LOCAL LTX snapshot folder to the loader; a repo id triggers huge downloads.
- The auditor is a first-pass filter, not a judge. In testing it reliably caught a logo on a phone back, garbled neon, a hovering phone, a vanished prop and an edge face slice. But it is noisy run to run: it hallucinated a phone in a pouring shot, flagged tiny expression changes as identity drift, and penalised camera moves it could not see in still frames. Read its reasons; do not let it reroll blindly more than twice.
- After editing the node pack, ComfyUI only loads the change after a restart. Test the auditor standalone first (`tools/audit_standalone.py`) to avoid extra restarts.

## Files in this repo
- Driver: `run.py`; screen tracker for overlays: `track_screen.py` (see `docs/driver.md`)
- Node pack: `comfyui-node/mflux-cli-nodes/` (`__init__.py`, `render_overlay.py`)
- Workflows (UI format): `workflows/AdMaster-1..4`
- Example project + overlay: `examples/example_project.json`, `examples/overlay/overlay.html`
- Standalone auditor test: `tools/audit_standalone.py PROJECT.json s1=/path/clip.mp4`
