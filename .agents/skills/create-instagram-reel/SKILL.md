---
name: create-instagram-reel
description: >-
  Use when creating an Instagram Reel from a topic, script, or voiceover file.
  Orchestrates Edge TTS voiceover, Whisper word-level captions, HyperFrames
  1080x1920 motion graphics, live Studio preview, and FFmpeg final MP4 export.
---

# Create Instagram Reel (Step 4)

End-to-end zero-interruption workflow to turn a topic, script, or voiceover in `inputs/` into a validated `1080x1920` Instagram Reel in `output/<slug>.mp4`.

## Prerequisites Before Starting

1. Read `.agents/rules/reel_style.md` and `style/style_sheet.md` so all colors, fonts, pacing, captions, and audio follow the active style.
2. Also load `.agents/skills/hyperframes/SKILL.md` (and `references/types/vertical.md` / `references/captions.md`) before writing HyperFrames HTML/GSAP code.
3. Choose a short URL-safe `<slug>` (e.g., `ai-tools-hook`). Create `work/<slug>/` and copy `compositions/_template_reel/` to `compositions/<slug>/`.

## Step 0 — Script first (mandatory before voiceover)

Load `.agents/rules/script_first.md` and `.agents/skills/script-forge/SKILL.md`.
No voiceover, captions, or composition work starts until the script has passed
the multi-agent loop and the user has approved it:

```bash
.venv/bin/python scripts/script_forge.py \
  --slug <slug> \
  --topic "..." \
  --genre <finance|comedy|education|general> \
  --platform instagram \
  --duration 25 \
  --brief "optional context" \
  --source "optional allowed facts"
```

The forge runs writer → critic → revision rounds → independent judge. If it
returns `needs_revision`, do not continue: improve the brief or add rounds and
rerun. If it returns `ready_for_confirmation`, show the script and scorecard to
the user and ask for confirmation. Only after they approve:

```bash
.venv/bin/python scripts/script_forge.py --slug <slug> --approve
```

`scripts/build_reel.py` refuses to build without
`work/<slug>/script_approval.json` matching the current `script.txt` hash.
For a script/voiceover the user supplied, still run it through
`script_forge.py --from-file ...` so it is judged and approved first.

## Step 1 — Voiceover (Edge TTS or Supplied Audio)

- **If the user dropped an audio file** in `inputs/` (`.mp3`, `.wav`, `.m4a`):
  Use it directly (or trim dead silence with `scripts/ffmpeg_utils.py cut`).
- **If the user provided a topic or script** (already approved via Step 0):
  1. Generate the voiceover from the approved `work/<slug>/script.txt`:
     ```bash
     .venv/bin/python scripts/tts.py \
       --file work/<slug>/script.txt \
       --voice en-US-AndrewNeural \
       --out work/<slug>/voiceover.mp3 \
       --words-json work/<slug>/edge_words.json
     ```

## Step 2 — Word-Level Captions (Whisper)

Run `faster-whisper` on the voiceover to get exact audio-aligned word & caption-group timings:
```bash
.venv/bin/python scripts/transcribe.py \
  --input work/<slug>/voiceover.mp3 \
  --model base.en \
  --max-words 3 \
  --out-json work/<slug>/transcript.json \
  --out-srt work/<slug>/captions.srt \
  --out-ass work/<slug>/captions.ass
```
Read `work/<slug>/transcript.json` to verify word accuracy and note `duration` (rounded up slightly by `+0.3s` for the final hold).

## Step 3 — Motion Graphics Composition (HyperFrames)

Build the Reel inside `compositions/<slug>/`:
- Copy `work/<slug>/voiceover.mp3` (and any music/B-roll from `inputs/assets/`) into `compositions/<slug>/assets/` so all asset paths are relative (`assets/voiceover.mp3`).
- Set root `#root` `data-duration` to match audio duration, `data-width="1080"`, `data-height="1920"`, `data-fps="30"`.
- Build one sub-composition file per beat inside `compositions/<slug>/scenes/` (wrapped in `<template>`, using `gsap.timeline({ paused: true })` and `tl.fromTo(...)`).
- Include a dedicated captions sub-composition (`data-track-kind="captions"`) driven by the `groups` and `words` from `work/<slug>/transcript.json`. Write every timed caption group directly in the HTML with a stable `id` and `data-start`/`data-duration` (never create them at runtime); center them in `x: 120..888`, `y: 1460..1600`, and mark only those groups with `data-layout-allow-safe-zone`.
- Include `<audio id="vo" src="assets/voiceover.mp3" data-start="0" data-duration="..." data-volume="1"></audio>` (and optional `<audio id="bgm" ... data-volume="0.14" ...>`).
- **Frame 0 rule:** Ensure the hook headline/visual is immediately visible at `t = 0` (`opacity: 1` or already framed).

## Step 4 — Check & Visual Snapshot (Mandatory Before Preview/Render)

Run HyperFrames's full check with the Instagram Reels safe zone:
```bash
scripts/hf check compositions/<slug> --safe-zone reels --json
```
Fix all errors and review warnings. Then capture visual snapshots across the timeline and inspect them with `read_file`:
```bash
scripts/hf snapshot compositions/<slug> --at 0,1.5,5,10 --out work/<slug>/snapshots
```

## Step 5 — Live Preview & Final Render

1. Start the persistent Studio preview so the user can inspect live if they want:
   ```bash
   (cd compositions/<slug> && ../../scripts/hf preview --background)
   ```
   Report the preview URL.
2. Render to MP4 (immediately if the user asked for no stops / direct output, or once preview is approved):
   ```bash
   scripts/hf render compositions/<slug> -o work/<slug>/raw_render.mp4
   ```
3. Run FFmpeg final mastering (audio `-14 LUFS` normalization + optional music ducking + `+faststart` H.264/AAC check) into `output/<slug>.mp4`:
   ```bash
   .venv/bin/python scripts/ffmpeg_utils.py mix \
     --video work/<slug>/raw_render.mp4 \
     --out output/<slug>.mp4
   ```
   *(Pass `--voice` / `--music` / `--subtitles` here if cutting external B-roll clips with FFmpeg instead of embedding audio inside HyperFrames.)*
4. Confirm `"instagram_ready": true` in the `check-reel` JSON output and give the user the final path `output/<slug>.mp4`.

## Step 6 — Asset-first thumbnails and cover (mandatory)

Build `work/<slug>/thumbnails/youtube_thumbnail.jpg` and
`work/<slug>/thumbnails/instagram_cover.jpg` from an enlarged, high-resolution
hero image of the video's **main asset** — the single object that carries the
hook (for the sword/astrolabe videos, the ceremonial sword blade). Do not use a
generic video frame or full-scene grab. Record `main_asset` (name + source
asset/image path) in `work/<slug>/project.json`, pass the hero image with
`build_reel.py --asset-image PATH` or `generate_thumbnails.py --asset-image
PATH`, make the asset dominate the frame, keep any title overlay short and
clear of the subject, then run `scripts/thumbnail_qa.py` and inspect both JPEGs
at full resolution.
