# Auto Videos — Instagram Reels Studio

Self-contained Instagram Reels creation workspace built with **HyperFrames**, **FFmpeg**, **Whisper (`faster-whisper`)**, and **Edge TTS** — all isolated inside this repository (`.venv/`, `.tools/`, `node_modules/`).

## Folder Structure

| Folder | Purpose |
| :--- | :--- |
| `reference_reels/` | Drop ~3 Reels you like here so the agent extracts their style. |
| `style/` | Generated `style_sheet.md` describing colors, typography, motion, captions, and sound. |
| `inputs/` | Drop voiceovers (`.mp3`/`.wav`), topics/scripts (`.txt`/`.md`), or assets in `inputs/assets/`. |
| `compositions/` | HyperFrames `1080x1920` HTML/GSAP Reel projects (starter in `compositions/_template_reel/`). |
| `work/` | Intermediate TTS audio, Whisper transcripts, contact sheets, and raw renders. |
| `output/` | Final Instagram-ready `1080x1920` H.264/AAC `.mp4` Reels. |
| `scripts/` | Repo-local CLI helpers (`hf`, `tts.py`, `transcribe.py`, `analyze_reel.py`, `ffmpeg_utils.py`). |
| `.agents/` | Antigravity workspace rules (`.agents/rules/reel_style.md`) and skills. |

## How to Use (4-Step Workflow)

1. **Tools installed locally**
   - `.venv/` → Python `3.14.6`, `edge-tts`, `faster-whisper`, `static-ffmpeg` (`ffmpeg` / `ffprobe` 7.0)
   - `.tools/node/` → Portable Node.js `v22.24.0` (`arm64`)
   - `node_modules/` → `hyperframes` `0.10.46` + cached `chrome-headless-shell`
2. **Learn your style (Step 3)**
   - Drop 3 reference `.mp4`/`.mov` Reels into `reference_reels/`.
   - Prompt the agent: *"Analyze the 3 reels in `reference_reels/` and save the unified style sheet and rule."*
   - The agent runs `scripts/analyze_reel.py`, inspects contact sheets + motion/cut/audio metrics, and updates `style/style_sheet.md` + `.agents/rules/reel_style.md`.
3. **Create a Reel (Step 4)**
   - Drop a voiceover or script in `inputs/`, or just type a topic prompt:
     *"Make a 25-second Instagram Reel about [topic] in `inputs/` — show live preview, then render to `output/`."*
   - The agent runs **Edge TTS → Whisper → HyperFrames (`1080x1920`) → Live Preview → FFmpeg master (`-14 LUFS`, H.264/AAC)** without manual timeline editing.

## Quick Verification Commands

```bash
# Activate local environment (puts python, node, npm, npx, ffmpeg, ffprobe on PATH)
source scripts/env.sh

# Check HyperFrames health
scripts/hf doctor

# List Edge TTS English voices
.venv/bin/python scripts/tts.py --list-voices --locale en-US

# Lint the 1080x1920 starter Reel template
scripts/hf check compositions/_template_reel --safe-zone reels --json
```

## One-command build

For an existing project with `work/<slug>/voiceover.mp3` and
`work/<slug>/transcript.json`, run:

```bash
.venv/bin/python scripts/build_reel.py \
  --slug momentum-rule \
  --platform instagram \
  --render \
  --deliver
```

This synchronizes the project duration to the transcript, regenerates the
caption scene from word-level timings, copies the voiceover into the project,
runs the safe-zone check, captures review snapshots, renders and masters the
MP4, validates the final file, writes `work/<slug>/build_report.json`, and
copies the verified result to the iCloud `check_video` folder.

Use `--no` options by simply omitting `--render` or `--deliver` when you only
want to sync and inspect a project. Use `--icloud-dir PATH` to override the
default delivery folder.

## Production modes

The agent now chooses between two explicit modes:

```bash
# Vertical Instagram Reel: normally 15–45 seconds
.venv/bin/python scripts/build_reel.py \
  --slug topic-reel \
  --platform instagram \
  --genre education \
  --topic "The topic in one sentence" \
  --hook "The surprising opening claim" \
  --render --deliver

# YouTube long-form: target is 7 minutes / 420 seconds
.venv/bin/python scripts/build_reel.py --slug topic-youtube --platform youtube --render
```

Platform specifications live in `platforms/instagram.json` and
`platforms/youtube.json`. The storytelling requirements are in
`.agents/rules/visual_storytelling.md` and `.agents/rules/youtube_longform.md`.
The visual-quality gate is run automatically before rendering and rejects
projects with weak beat density, blank hooks, too little visual variety, or
text-heavy compositions.

Genre-specific profiles live in `content_profiles/` for finance, comedy,
education, and general videos. Every build also writes `work/<slug>/project.json`
and `work/<slug>/metadata.json`. Instagram metadata includes a caption, cover
text, CTA, and hashtags. YouTube metadata includes a title, description,
chapters, and tags. See `PROJECT_STRUCTURE.md` for the full content framework.

Visual references live in `style_references/<genre>/`. You can place screenshots,
short videos, contact sheets, and `notes.md` files there. Pass a different
folder with `--style-reference-dir PATH` when a project needs a campaign- or
brand-specific look. The selected reference directory and its files are saved
in the project manifest.
