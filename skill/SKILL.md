---
name: comfyui-ad-master
description: Make a short AI ad (script to delivered MP4) on an Apple Silicon Mac with one project JSON driving ComfyUI stills, LTX clips, upscale, HTML/SVG overlays and a beat-cut music mix.
---
# ComfyUI ad master pipeline (Apple Silicon)

Paths: set them once as environment variables (see the repo README): `COMFY` (ComfyUI URL), `COMFY_SHARED` (ComfyUI input/output folder), `LTX_SNAP` (local LTX snapshot folder), `ACE_ROOT` / `ACE_CK` (ACE-Step 1.5 checkout and checkpoints), optional `MFLUX_BIN` / `MFLUX_HF_HOME`. Commands below run from the repo root. `PY` is ComfyUI's own Python (the music stage needs numpy).

## Stage order (do not skip the gates)
1. **Brief:** ask the frame/aspect ratio every time. Check any factual claim (launch date, partners) on the web before it goes on screen, and keep on-screen claims minimal.
2. **Script:** 4-6 shots + end card in script.md: shot size, action, sound, and overlay text per shot. Shot lengths are counted in **beats** of the music.
3. **Characters:** characters.md, one fixed wording per character (face, hair, outfit colours) and per setting. Paste the exact same words into every prompt.
4. **Stills:** `run.py PROJECT.json stills`. Z-Image Turbo, 576x1024, 8 steps, about 50 s each. This writes a contact sheet. **Gate: the user approves the contact sheet before any clip render.**
5. **Draft clips (optional):** `clips --draft`, 320x576 / 49 frames, to check the motion cheaply.
6. **Final clips:** `clips`, 448x768 / 73 frames, about 170 s each. For contact actions (a hand sets a cup down, a handshake, a phone touches a reader) set `flf` on the shot. Then the driver renders a last-frame still and runs first+last-frame LTX, which forces the end pose. Image-to-video alone tends to hover or make the prop vanish.
7. **Check every clip by eye:** look for second hands, faces that change, props that vanish or float, logos and garbled text. **Gate: the user approves the clips before the finish.** To redo a take, set a new `clip_seed` on the shot (or tighten its motion prompt) and run `clips --only sN`. Static defects (a logo on a prop) are fixed with `paintout --only sN --instruction "..."` (klein edit on the first frame), then `clips --only sN`.
8. **Music:** `music`. ACE-Step 1.5 (turbo, MLX) makes an instrumental of duration+5 s. The driver measures the real BPM (ACE does not always honour the bpm you ask for), finds the bar phase, trims, fades and two-pass loudnorms to -14 LUFS / -1.5 dBTP.
9. **Finish:** `finish`. Trim each clip to its beat count, RealESRGAN x2plus, lanczos to 1080x1920 with a center crop, batch, HTML/SVG overlay, mux the master, SaveVideo. Exact length = duration x fps frames; the overlay pads the last frame for the end card.
10. **QC:** ffprobe (frame count, 15.000 s), ebur128 (-14 LUFS), a contact sheet by eye, and a listen to the audio.

## Node pack `comfyui-node/mflux-cli-nodes` (copy into ComfyUI `custom_nodes/`)
- **MfluxImage**: Z-Image Turbo (mflux q4) or FLUX.2 klein 4B (mflux 4-bit) via the mflux CLIs; optional `reference` image switches to klein edit.
- **HtmlSvgOverlay** ("HTML/SVG Overlay (Playwright)"): headless Chromium renders an HTML page frame by frame (transparent background) and alpha-composites it over the IMAGE batch. The page must define `window.seek(t)`; use CSS animations with `animation-play-state:paused` and seek with `document.getAnimations().forEach(a=>a.currentTime=t*1000)`. Needs `pip install playwright && python -m playwright install chromium` in ComfyUI's venv (about 100 MB). Load local files by plain path. A query string after file:// breaks the load.
- New nodes need one ComfyUI restart (Desktop: quit + reopen, about 1 min). Batch node changes so you restart once.

## Workflows (UI format in `workflows/`; drag into ComfyUI to inspect or run by hand)
AdMaster-1-stills, AdMaster-2-clips (final group + draft settings note + FLF branch), AdMaster-3-finish. The driver builds the same graphs in API format from the project JSON, so a new ad = a new project JSON.

## Project JSON (`projects/<name>.json`, see `examples/example_project.json`)
~~~json
{"name":"brand_ad","characters":"<one paragraph character sheet>","look":"<look line appended to every still>",
 "stills":{"model":"z-image-turbo (mflux q4)","w":576,"h":1024,"steps":8},
 "fps":24,"duration":15,"width":1080,"height":1920,"lufs":-14,"upscaler":"RealESRGAN_x2plus.pth",
 "overlay_html":"/absolute/path/to/overlay.html",
 "music":{"caption":"<genre, instruments, mood>","bpm":96,"seed":11,"path":null},
 "shots":[{"id":"s1","still":"<still prompt>","motion":"<LTX motion paragraph>","seed":42,"beats":4,"trim_start":2},
          {"id":"s4","still":"...","motion":"...","flf":"<last-frame still prompt for the contact pose>","beats":4}]}
~~~
Run the stages one at a time: `$PY run.py projects/brand_ad.json stills|clips [--draft] [--only s2,s4]|paintout --only s4 --instruction "..."|music|finish`. The `all` stage runs music, clips and finish after the stills are approved. State (chosen clips, seeds, BPM) goes to `<name>.state.json`. Shot beats + end card must fit the duration: end card = duration - sum(beats) x 60/BPM.

## Overlay rules
- All text, logos and end cards live in the HTML. The video model never draws text.
- Use a brand's official mark files from its marketing site, unaltered, and keep a "Spec ad. Not affiliated with..." line for spec work. Check the brand's guidelines before animating the mark itself.
- One type move (letter rise / blur-in), one shape move (ripple, line draw), one compositing pass. Use system fonts through @font-face file URLs.

## Measured (M4 Pro 64 GB)
- Still: about 50 s (Z-Image, 576x1024).
- Final clip: 160-175 s (448x768x73); five clips in a single queue about 14 min.
- Finish: 241 s for 360 frames (upscale + overlay + mux).
- ACE-Step 20 s track: about 70 s.
- Whole 15 s ad: about 30-35 min of machine time.

## Pitfalls
- Video and image models draw logos (a logo on a phone back) and garbled signage. Prompt "plain back, no logo" and avoid neon signs, menus and shopfronts in prompts ("no readable letters" is not enough). Then check by eye.
- I2V contact actions hover or lose the prop; use FLF.
- Faces sliced at the frame edge appear when a hand close-up implies a person; frame wider or prompt "no other people in frame".
- ACE-Step may ignore the bpm; always measure.
- Comfy Desktop restarts cost minutes and interrupt the user's session; batch node installs.
- Pass the LOCAL LTX snapshot folder to the loader; a repo id triggers huge downloads.
- After editing the node pack, ComfyUI only loads the change after a restart.

## Files in this repo
- Driver: `run.py`; screen tracker for overlays: `track_screen.py` (see `docs/driver.md`)
- Node pack: `comfyui-node/mflux-cli-nodes/` (`__init__.py`, `render_overlay.py`)
- Workflows (UI format): `workflows/AdMaster-1..3`
- Example project + overlay: `examples/example_project.json`, `examples/overlay/overlay.html`
