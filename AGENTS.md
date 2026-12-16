# Auto Videos — Instagram Reels Agent Instructions

This repository is a self-contained, repo-local Instagram Reels production workspace powered by four tools:

1. **Edge TTS** (`edge-tts` in `.venv`) — Voiceovers
2. **Whisper** (`faster-whisper` in `.venv`) — Word-level timestamps & captions
3. **HyperFrames** (`hyperframes` in `node_modules`) — HTML/CSS/GSAP motion graphics & live preview
4. **FFmpeg** (`static-ffmpeg` binary in `.venv/bin`) — Cuts, concatenation, audio ducking/loudnorm, and Reels MP4 verification

Everything is installed locally inside this repository (`.venv/`, `.tools/`, `node_modules/`). Do **not** rely on global `node`, `npm`, `ffmpeg`, or system `python3`.

## Exact Tooling Commands

Always invoke tools using the repo-local paths/wrappers:

- **Python venv:** `.venv/bin/python`
- **HyperFrames CLI wrapper:** `scripts/hf <command>` (automatically exports `PATH`, `HYPERFRAMES_FFMPEG_PATH`, and `HYPERFRAMES_FFPROBE_PATH`)
- **Edge TTS:** `.venv/bin/python scripts/tts.py --text "..." --out work/<slug>/voiceover.mp3 --words-json work/<slug>/edge_words.json`
- **Whisper transcription:** `.venv/bin/python scripts/transcribe.py --input work/<slug>/voiceover.mp3 --out-json work/<slug>/transcript.json --out-srt work/<slug>/captions.srt --out-ass work/<slug>/captions.ass`
- **Reference Reel analyzer:** `.venv/bin/python scripts/analyze_reel.py`
- **FFmpeg cuts / concat / mix / check:**
  - `.venv/bin/python scripts/ffmpeg_utils.py cut ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py concat ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py mix ...`
  - `.venv/bin/python scripts/ffmpeg_utils.py check-reel --input output/<slug>.mp4`

## Folder Layout

- `reference_reels/` — User drops ~3 reference Reels (`.mp4`/`.mov`) here for style extraction.
- `style/` — Extracted `style_sheet.md` (synced with `.agents/rules/reel_style.md`).
- `inputs/` — User drops voiceovers, topic briefs/scripts, or optional `inputs/assets/` (B-roll, logos, music).
- `compositions/` — HyperFrames `1080x1920` projects (`compositions/_template_reel/` is the starter).
- `work/` — Intermediate audio, transcripts, contact sheets, and raw renders (gitignored).
- `output/` — Final Instagram-ready `1080x1920` H.264/AAC MP4 files (gitignored).
- `scripts/` — CLI utilities for Edge TTS, Whisper, FFmpeg, and Reference Analysis.
- `.agents/` — Workspace rules and skills (`hyperframes`, `hyperframes-cli`, `media-use`, `analyze-reference-reels`, `create-instagram-reel`).

## Core Workflows

### Workflow A — Extract Style from Reference Reels (Step 3)
When the user adds videos to `reference_reels/` or asks to learn a style from reference reels:
- Load `.agents/skills/analyze-reference-reels/SKILL.md` and follow it step by step.
- Output `style/style_sheet.md` and update `.agents/rules/reel_style.md` so all future Reels follow it automatically.

### Workflow B — Create an Instagram Reel (Step 4)
When the user gives a topic, script, or voiceover file in `inputs/` and asks to create a Reel:
- Load `.agents/skills/create-instagram-reel/SKILL.md` AND `.agents/skills/hyperframes/SKILL.md`.
- Always follow the active rules in `.agents/rules/reel_style.md`.
- Always validate with `scripts/hf check compositions/<slug> --safe-zone reels --json` and inspect key frames with `scripts/hf snapshot` before previewing or rendering.

## Non-Negotiable Reels Specs

- **Canvas:** `1080x1920` (9:16), `30` fps (`data-width="1080" data-height="1920" data-fps="30"`).
- **Safe Zone:** Keep all primary text, cards, and captions inside `x: 120..888` and `y: 288..1248`. Never place captions below `y = 1248`.
- **Frame 0:** Never start on a black or blank frame; Frame 0 is the thumbnail & hook.
- **Audio:** Normalize final mix to `-14 LUFS` (`TP -1.5 dBTP`). Duck background music under voiceover.
- **Encoding:** H.264 (`yuv420p`), AAC audio (`48 kHz`), `+faststart`. Verify with `scripts/ffmpeg_utils.py check-reel`.

## Sandbox & Network Notes (Zero-Interruption Execution)

- `scripts/transcribe.py` (`base.en` model cached) and `scripts/ffmpeg_utils.py` run offline inside the sandbox.
- `scripts/tts.py` connects to Microsoft Edge TTS over WSS (`speech.platform.bing.com`), and `scripts/hf check` / `scripts/hf render` / `scripts/hf preview` launch local headless Chrome against `127.0.0.1` / `localhost` — run those with `BypassSandbox: true` if sandboxed networking/loopback is blocked.
- Avoid `MultilingualNeural` voices with `WordBoundary` in `edge-tts`; `en-US-AndrewNeural` (or `en-US-AriaNeural` / `en-US-ChristopherNeural` / `en-US-GuyNeural`) is the reliable default.
