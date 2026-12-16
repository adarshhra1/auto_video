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

## Step 1 — Voiceover (Edge TTS or Supplied Audio)

- **If the user dropped an audio file** in `inputs/` (`.mp3`, `.wav`, `.m4a`):
  Use it directly (or trim dead silence with `scripts/ffmpeg_utils.py cut`).
- **If the user provided a topic or script**:
  1. Write a punchy Reels script (hook in first `1.5s`, short concrete beats every `2–3s`, CTA/payoff at end; `~40–130` words for `15–45s`).
  2. Save the spoken text to `work/<slug>/script.txt`.
  3. Generate the voiceover with Edge TTS:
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
- Include a dedicated captions sub-composition (`data-track-kind="captions"`) driven by the `groups` and `words` from `work/<slug>/transcript.json`, keeping caption bottoms at `y <= 1220` inside `x: 120..888`.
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
