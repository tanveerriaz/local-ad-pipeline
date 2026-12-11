# Local AI ad pipeline

**One project JSON in, a finished 15-second vertical ad out, rendered entirely on one Apple Silicon Mac.**

![Platform](https://img.shields.io/badge/platform-Apple%20Silicon-000000?logo=apple&logoColor=white)
![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![ComfyUI](https://img.shields.io/badge/runs%20in-ComfyUI-6366f1)
![Cloud](https://img.shields.io/badge/cloud%20calls-none-success)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p align="center">
  <img src="docs/images/overlay-title-over-grey.png" alt="Example overlay: the title 'Baked before sunrise.' rendered over a grey stand-in frame" width="240">
  <img src="docs/images/overlay-endcard.png" alt="Example overlay: the end card 'Your Bakery, open daily from 6 am'" width="240">
  <br><sub>The example overlay in <code>examples/overlay/</code>, captured at 2 s and 11.5 s. The grey frame stands in for footage.</sub>
</p>

<!-- TODO: capture a stills contact sheet and a finished frame from examples/example_project.json once it has been run end to end. -->

- **Prompt to MP4 in stages:** still image, then video clip, then a local AI check of each clip, then upscale, titles, music and the final cut.
- **No cloud:** every model runs locally through ComfyUI, mflux, Ollama and ACE-Step. Nothing is uploaded.
- **Gates where they matter:** you approve the stills before any clip renders, and a vision model checks each clip and re-rolls bad takes.

## ✨ Features

- **Stills:** Z-Image Turbo through mflux (4-bit), 576×1024, 8 steps. The driver writes a contact sheet for you to approve.
- **Clips:** LTX-2.3 (MLX, q8, distilled), 448×768 at 73 frames, plus a cheap draft mode (320×576, 49 frames). Contact actions, like a cup set down or a handshake, use first+last-frame mode so the end pose is forced.
- **Clip audit:** Qwen3-VL 8B looks at 6 frames of each clip and returns `{pass, score, issues[]}`. A failed take is re-rendered with a new seed and an "Avoid: …" prompt, and the best take is kept.
- **Paint-out:** FLUX.2 klein 4B edit removes a stray logo from a still before the clip is re-rendered.
- **Music:** ACE-Step 1.5 writes an instrumental. The driver measures the real BPM, cuts the shots on the beat and masters to −14 LUFS.
- **Finish:** Real-ESRGAN ×2, a Lanczos resize to 1080×1920, an HTML/SVG overlay rendered frame by frame with Playwright, then the mux.

## 🏗️ Architecture

```mermaid
%%{init: {'theme':'base','themeVariables':{
  'primaryColor':'#1e293b','primaryTextColor':'#e2e8f0','primaryBorderColor':'#475569',
  'lineColor':'#94a3b8'
}}}%%
flowchart TD
    PJ["Project JSON<br/><i>characters, shots, beats</i>"] --> ST["Stills<br/><i>Z-Image Turbo · mflux</i>"]
    ST --> GATE{{"You approve<br/>the contact sheet"}}
    GATE --> CL["Clips<br/><i>LTX-2.3 MLX</i>"]
    CL --> AU{{"Clip Auditor<br/><i>Qwen3-VL 8B · Ollama</i>"}}
    AU -->|fail: new seed + Avoid| CL
    AU -->|pass| UP["Upscale<br/><i>Real-ESRGAN ×2</i>"]
    PJ --> MU["Music<br/><i>ACE-Step 1.5</i>"]
    MU -->|BPM + beat grid| UP
    UP --> OV["HTML/SVG overlay<br/><i>Playwright</i>"]
    OV --> OUT(["1080×1920 MP4<br/><i>−14 LUFS</i>"])

    classDef entry fill:#0ea5e9,stroke:#0284c7,color:#fff
    classDef core  fill:#6366f1,stroke:#4f46e5,color:#fff
    classDef gate  fill:#f43f5e,stroke:#e11d48,color:#fff
    classDef out   fill:#10b981,stroke:#059669,color:#fff
    class PJ entry
    class ST,CL,UP,MU,OV core
    class GATE,AU gate
    class OUT out
```

`run.py` builds each stage as a ComfyUI graph and queues it through ComfyUI's HTTP API. The same graphs ship in UI form in `workflows/`, so you can open them and run by hand.

## 📋 Requirements

- An **Apple Silicon Mac**. Timings below were measured on an M4 Pro with 64 GB.
- **[ComfyUI](https://github.com/Comfy-Org/ComfyUI)** (Desktop or a source install) with two custom node packs:
  - `comfyui-node/mflux-cli-nodes` from this repo, for the MfluxImage, HTML/SVG Overlay and Clip Auditor nodes.
  - [comfyui-ltx2-mlx](https://github.com/tanis2000/comfyui-ltx2-mlx) (MIT), for the LTX nodes.
- **[mflux](https://github.com/mflux-community/mflux)**, whose `mflux-generate-*` commands must be on disk, by default in `~/.local/bin`.
- **[Ollama](https://ollama.com)**, with the auditor model pulled.
- **Playwright with Chromium** inside ComfyUI's Python environment.
- **[ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5)** checked out with its own `.venv`.
- **ffmpeg**, and the **`RealESRGAN_x2plus.pth`** weights in ComfyUI's `models/upscale_models/` folder.

## 🧠 Models and licenses

Weights are not included: download each model from its own page. Licenses were checked on each official page on 10 Dec 2026. Read them yourself before commercial work.

| Stage | Model | License | Commercial use of what you make |
|---|---|---|---|
| Stills | [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) ([mflux q4](https://huggingface.co/mflux-community/z-image-turbo-mflux-q4)) | Apache 2.0 | Allowed |
| Paint-out | [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | Apache 2.0 | Allowed (the 9B klein is non-commercial: don't swap it in) |
| Clips | [LTX-2.3](https://huggingface.co/Lightricks/LTX-2.3) ([MLX q8](https://huggingface.co/dgrauet/ltx-2.3-mlx-q8)) | [LTX-2 Community License](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2) | Free for organisations under $10M annual revenue. Above that you need a paid license. Read its use restrictions. |
| Audit | [Qwen3-VL 8B Instruct](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) | Apache 2.0 | Allowed |
| Upscale | [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) `RealESRGAN_x2plus.pth` | Code: BSD-3-Clause | The code allows it. **No license is stated for the weights**, so check with the author before commercial use. |
| Music | [ACE-Step 1.5](https://huggingface.co/ACE-Step/Ace-Step1.5) | MIT | Allowed. The model card says generated music may be used commercially. |
| Tools | [mflux](https://github.com/mflux-community/mflux) MIT · [ComfyUI](https://github.com/Comfy-Org/ComfyUI) GPL-3.0 · [comfyui-ltx2-mlx](https://github.com/tanis2000/comfyui-ltx2-mlx) MIT | | |

## 🚀 Quick start

1. Get the code, install the node pack into ComfyUI, then restart ComfyUI once:

   ```bash
   git clone https://github.com/tanveerriaz/local-ad-pipeline.git && cd local-ad-pipeline
   ```
   ```bash
   cp -R comfyui-node/mflux-cli-nodes /path/to/ComfyUI/custom_nodes/
   ```

2. Install the overlay renderer and the auditor model:

   ```bash
   /path/to/ComfyUI/.venv/bin/python -m pip install playwright
   ```
   ```bash
   /path/to/ComfyUI/.venv/bin/python -m playwright install chromium
   ```
   ```bash
   ollama pull qwen3-vl:8b-instruct
   ```

3. Point the driver at your folders:

   ```bash
   export COMFY_SHARED=~/ComfyUI-Shared
   export LTX_SNAP=/path/to/hub/models--dgrauet--ltx-2.3-mlx-q8/snapshots/<hash>/
   export ACE_ROOT=~/ACE-Step-1.5
   ```

4. Copy the example and run it one stage at a time:

   ```bash
   mkdir -p projects && cp examples/example_project.json projects/
   ```
   ```bash
   python3 run.py projects/example_project.json stills
   ```

   Open `projects/bakery_morning_stills_sheet.jpg`. Continue only when every still is right:

   ```bash
   python3 run.py projects/example_project.json music
   ```
   ```bash
   python3 run.py projects/example_project.json clips
   ```
   ```bash
   python3 run.py projects/example_project.json audit --tries 2
   ```
   ```bash
   python3 run.py projects/example_project.json finish
   ```

The finished ad is written next to the project file as `bakery_morning_final.mp4`.

> [!NOTE]
> The example project has not been run end to end in this repo's current form. The driver was proven on a real 15-second ad before it was cleaned up for sharing. If a stage fails on your machine, please open an issue with its output.

## ⚙️ Configuration

| Variable | Default | What it is |
|---|---|---|
| `COMFY` | `http://127.0.0.1:8188` | ComfyUI server |
| `COMFY_SHARED` | `~/ComfyUI-Shared` | ComfyUI's input/output folder |
| `LTX_SNAP` | *(required for clips)* | Local snapshot folder of `dgrauet/ltx-2.3-mlx-q8`. A repo id triggers a huge download. |
| `ACE_ROOT` | `~/ACE-Step-1.5` | ACE-Step 1.5 checkout with its `.venv` |
| `ACE_CK` | `$ACE_ROOT/checkpoints` | ACE-Step checkpoints |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama, for the auditor |
| `MFLUX_BIN` | `~/.local/bin` | Where the `mflux-generate-*` commands are. Read by the node, so set it for ComfyUI. |
| `MFLUX_HF_HOME` | *(unset)* | Optional model cache folder for mflux. Read by the node. |

## 🧰 Commands

| Command | What it does |
|---|---|
| `run.py P.json stills` | Stills plus a contact sheet. Approve it before clips. |
| `run.py P.json clips [--draft] [--only s2,s4]` | Final clips, or quick drafts at 320×576 |
| `run.py P.json audit [--tries 2]` | Audit each clip and re-roll failures |
| `run.py P.json paintout --only s4 --instruction "…"` | Edit a still, for example to remove a logo |
| `run.py P.json music` | ACE-Step track, BPM measured, mastered to −14 LUFS |
| `run.py P.json finish` | Beat cuts, upscale, overlay, mux |
| `run.py P.json all` | Music, clips, audit and finish, after the stills are approved |
| `track_screen.py CLIP OUT.json --bpm … --start-beat … --end-beat …` | Track a phone screen so overlay graphics follow it (needs scipy: run it with ComfyUI's Python) |
| `tools/audit_standalone.py P.json s1=clip.mp4` | Test the auditor without restarting ComfyUI |

## 📁 Repo map

```
run.py                       driver: project JSON -> ComfyUI graphs -> MP4
track_screen.py              screen tracking for overlays
comfyui-node/mflux-cli-nodes ComfyUI nodes: MfluxImage, HTML/SVG Overlay, Clip Auditor
workflows/                   the same pipeline as ComfyUI UI workflows (stills, clips, audit, finish)
examples/                    a neutral example project and overlay
skill/SKILL.md               the full playbook for a coding agent (Claude Code skill format)
docs/driver.md               how screen tracking for overlays works
```

## ⚠️ Constraints and known risks

- **Video models draw logos and garbled signs.** Prompt "plain surface, no logo" and avoid shop signs, menus and neon in prompts. Then audit.
- **The auditor is a first-pass filter, not a judge.** It reliably catches logos, garbled text, floating props and faces cut off at the edge. It is also noisy: it has hallucinated objects and flagged tiny expression changes. Read its reasons, and don't let it re-roll more than twice.
- **Image-to-video contact actions hover or lose the prop.** Use `flf` with a last-frame still.
- **ACE-Step does not always keep the BPM you ask for.** The driver measures it, so check the printed value.
- **New or edited ComfyUI nodes load only after a restart.**
- **All text lives in the HTML overlay.** The video model never draws text. For spec work on a real brand, use the brand's official marks unaltered and add a "Spec ad, not affiliated" line.
- **Measured on an M4 Pro with 64 GB:**
  - a still takes about 50 s, and a final clip 160 to 175 s
  - an audit takes about 35 s per clip, and the finish 241 s for 360 frames
  - a whole 15-second ad takes about 30 to 35 minutes of machine time

## 📜 License

The code in this repo is [MIT](LICENSE): use it, change it and share it, as long as you keep the copyright notice. The models are not covered by it. Each one keeps its own license (see [Models and licenses](#-models-and-licenses)).
