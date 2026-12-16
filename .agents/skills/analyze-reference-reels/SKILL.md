---
name: analyze-reference-reels
description: >-
  Use when the user drops reference Instagram Reels into reference_reels/ and asks
  to analyze their transitions, animations, typography, pacing, and sound design
  to generate a unified style sheet and workspace rule.
---

# Analyze Reference Reels (Step 3)

Turn up to 3 example Reels in `reference_reels/` into one concrete style sheet (`style/style_sheet.md`) and one active Antigravity rule (`.agents/rules/reel_style.md`) so every future Reel automatically matches that aesthetic.

## Procedure

1. **Verify inputs exist**
   Check `reference_reels/` for `.mp4`, `.mov`, `.webm`, or `.mkv` files. If empty, tell the user to drop 1–3 Reels into `reference_reels/` and stop.

2. **Run automated measurement & contact-sheet extraction**
   ```bash
   .venv/bin/python scripts/analyze_reel.py
   ```
   This creates for each video in `work/reference_analysis/<name>/`:
   - `contact_sheet.jpg` (12-frame visual overview)
   - `report.json` (resolution, fps, duration, audio LUFS/silences, WPM, `hyperframes measure probe|cuts|events|look`)
   - `transcript.json` (Whisper word-level timing)
   - `work/reference_analysis/summary.md`

3. **Inspect the visual evidence and metrics directly**
   - Read `work/reference_analysis/summary.md` and each `report.json`.
   - View every `work/reference_analysis/<name>/contact_sheet.jpg` using `read_file` so you observe the actual colors, font weight, caption placement, card layouts, and framing.
   - If a specific transition needs closer inspection, run:
     `scripts/hf measure frames reference_reels/<file>.mp4 --events`
     or `scripts/hf measure curve ...` as needed.

4. **Synthesize one unified style sheet + active rule**
   Extract concrete numbers (never vague adjectives):
   - **Color tokens:** exact hex codes for background, primary ink, secondary ink, accent(s), and card surfaces.
   - **Typography:** font style, headline/body/caption pixel sizes, casing, letter-spacing, weight, max words per line.
   - **Layout & Safe Zone:** exact coordinates/margins inside `1080x1920`, keeping content inside `x: 120..888, y: 288..1248`.
   - **Transitions & GSAP Eases:** average shot duration (s), entry/exit duration (s), GSAP ease curves (`power4.out`, `back.out`, etc.), cut vs whip/fade ratio.
   - **Captions:** words per group, placement (`y` coordinate), active-word highlight behavior, stroke/shadow/pill styling.
   - **Sound Design:** speaking WPM, silence gap tolerance, target LUFS, music presence/ducking level, SFX cue density (whoosh/pop on scene transitions).

5. **Write both files**
   - Write human-readable breakdown to `style/style_sheet.md`.
   - Write the concise enforceable rule (strictly under `20 KB`) to `.agents/rules/reel_style.md` (keeping its YAML `description` frontmatter).
   - Summarize the extracted style tokens and confirm to the user that every future Reel will follow `.agents/rules/reel_style.md`.
