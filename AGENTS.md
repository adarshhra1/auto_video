# Auto Videos — Instagram Reels Agent Instructions

This repository is a self-contained, repo-local Instagram Reels production workspace powered by four tools:

1. **Edge TTS** (`edge-tts` in `.venv`) — Voiceovers
2. **Whisper** (`faster-whisper` in `.venv`) — Word-level timestamps & captions
3. **HyperFrames** (`hyperframes` in `node_modules`) — HTML/CSS/GSAP motion graphics & live preview
4. **FFmpeg** (`static-ffmpeg` binary in `.venv/bin`) — Cuts, concatenation, audio ducking/loudnorm, and Reels MP4 verification

Everything is installed locally inside this repository (`.venv/`, `.tools/`, `node_modules/`). Do **not** rely on global `node`, `npm`, `ffmpeg`, or system `python3`.

## Exact Tooling Commands

## Readable source rule

All HTML, CSS, and JavaScript composition source must be written and kept in a
human-readable, properly indented structure. Never generate an entire
composition or scene as one minified line. Use one element, declaration, and
significant timeline statement per line; keep styles, markup, and scripts in
clearly separated blocks. Run the repository-local formatter after mechanical
HTML changes, then rerun HyperFrames checks and snapshots. Readability is part
of the production pipeline because these files are edited by humans and agents.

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
- **Pipeline animation audit:** `.venv/bin/python scripts/pipeline_audit.py compositions/<slug>`
- **Rendered frame gate:** `.venv/bin/python scripts/frame_gate.py work/<slug>/snapshots`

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

### Workflow 0 — Style-led finance production
When creating a finance video, use the installed local skills in this order:

1. `style-sampling` — inspect the finance reference images and write a beat-level style plan.
2. `media-use` / `video-illustrator` — prefer real or licensed photos, scans, screenshots, and source documents; use an original rough reconstruction only when no real asset exists.
3. `p5-paint-animation` — use for handwriting, paint-on annotations, rough arrows, and imperfect chart strokes.
4. `vox-explainer` — use its collage and seam principles for layered source material and continuous transitions, without copying Vox branding.
5. `video-polish-qa` — inspect timestamps, scene seams, centering, motion overlap, and the final decoded MP4.

The approved finance benchmark is the rough case-file treatment in the latest
`barings-case` render. Future finance compositions must inherit the locked
recipe in `style_references/finance/style_bible.md`: full-frame paper/monitor
plates, tangible borders and texture, one evidence object per beat, rough
hand-drawn marks, real/source-led imagery when available, populated frame 0,
and no dashboard/PPT/card-grid look.

Use `reverse-any-video` when the user supplies a reference video and asks to learn or remake its editing grammar. Do not use a named creator's face, voice, footage, logo, or show identity. The installed skills live in `.agents/skills/` and are project-local.

### Workflow A — Extract Style from Reference Reels (Step 3)
When the user adds videos to `reference_reels/` or asks to learn a style from reference reels:
- Load `.agents/skills/analyze-reference-reels/SKILL.md` and follow it step by step.
- Output `style/style_sheet.md` and update `.agents/rules/reel_style.md` so all future Reels follow it automatically.

### Workflow B — Create an Instagram Reel (Step 4)
When the user gives a topic, script, or voiceover file in `inputs/` and asks to create a Reel:
- Load `.agents/skills/create-instagram-reel/SKILL.md` AND `.agents/skills/hyperframes/SKILL.md`.
- Always follow the active rules in `.agents/rules/reel_style.md`.
- Always validate with `scripts/hf check compositions/<slug> --safe-zone reels --json` and inspect key frames with `scripts/hf snapshot` before previewing or rendering.
- The build must pass `scripts/pipeline_audit.py` before HyperFrames rendering. This catches repeated global animation selectors and scene-local timing errors that can make a later animation appear already completed or stack on a previous one.
- Before delivering any final video, the agent must inspect the generated contact sheet and representative key frames from the actual composition/export. A passing render or codec check is not visual approval. Reject and fix any blank frame, duplicated state, unreadable overlap, stale animation, or scene that looks materially worse than the approved reference treatment.
- The build must pass `scripts/frame_gate.py` after snapshots are generated. Then the agent must visually inspect the contact sheet and at least one full-resolution frame from every scene boundary before delivery.
- After every thumbnail/cover generation, run `.venv/bin/python scripts/thumbnail_qa.py` and visually inspect both generated images at full resolution. Check title wrapping, safe margins, contrast, crop, subject legibility, and whether the frame is a useful hook rather than a random or cluttered moment.
- Thumbnail QA is a repair loop, not a one-shot gate: if either image fails automated or visual inspection, choose a better frame/title treatment, regenerate it, inspect it again, and rerun `thumbnail_qa.py`. Never copy a failed thumbnail or cover to iCloud. Do not deliver or mark the video ready until both variants pass.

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
