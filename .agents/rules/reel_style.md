---
description: Active Instagram Reels visual, motion, caption, and sound-design style rule. Updated automatically when analyzing reference_reels/.
---

# Active Reel Style Rule

Follow this style sheet for every Instagram Reel created in `compositions/` unless the user explicitly overrides it in their prompt. (Update this file and `style/style_sheet.md` whenever `reference_reels/` are analyzed.)

## 1. Canvas & Safe Framing
- Format: `1080x1920` (9:16), `30 fps`.
- Primary safe content box: `x: 120..888` (`768px` wide), `y: 288..1248` (`960px` tall).
- Caption lane (the only allowed exception to the primary box): `x: 120..888`, `y: 1460..1600`. Captions never go below `y = 1600`.
- Frame 0 must immediately display a bold visual hook (never a blank/black fade-in from 0 opacity).

## 2. Color & Surface Look
- Primary background: `#0B0D12` (deep charcoal/obsidian with subtle radial accent glow).
- Primary ink: `#F8FAFC`; secondary muted text: `#CBD5E1`.
- Single accent color: `#FF4D4F` (high contrast for badges, active caption highlights, and key callout numbers).
- Cards/badges: dark translucent surfaces (`rgba(255,255,255,0.06)`) with `1px` crisp borders (`rgba(255,255,255,0.12)`).

For finance, this generic Reel palette is overridden by the finance house style:
alternate off-white paper and charcoal monitor plates, with restrained gold,
red, green, and blue semantic accents. Prefer physical evidence objects and
rough hand-drawn marks over polished UI cards.

## 3. Typography & Hierarchy
- Display headlines: bold sans-serif (`72px–96px`, weight `800`, `letter-spacing: -0.03em`, `line-height: 1.05`).
- Supporting callouts/sublines: `38px–48px`, weight `500–600`.
- Minimum readable size anywhere on screen: `28px`. Keep headlines to `<= 5` words per line.

## 4. Pacing, Transitions & Motion (GSAP)
- Beat cadence: change visual state or scene every `1.5–3.0s`.
- Entry motion: snappy `0.25s–0.45s` `power3.out` / `power4.out` vertical slide (`y: 28 -> 0`) + opacity (`0 -> 1`).
- Exit motion: crisp `0.15s–0.22s` `power2.in` before scene end, or hard cut on a spoken beat.
- Always use `gsap.timeline({ paused: true })` and `tl.fromTo(...)` inside `<template>` sub-compositions.

For finance plates, motion must explain a physical or editorial action: draw,
stamp, slide, crop, magnify, underline, circle, bend a chart, or move along a
timeline. Keep an incoming visual present before the outgoing visual leaves;
do not create blank transition frames.

## 5. Captions
- Word-level Whisper timings (`scripts/transcribe.py`), grouped into `2–3` words per group for high energy.
- Centered inside `x: 120..888`, `y: 1460..1600` in the dedicated lower caption lane; never place captions over the primary subject or scene evidence.
- Mark only the caption group with `data-layout-allow-safe-zone` because captions intentionally sit below the primary safe box. Never mark captions with `data-layout-allow-overlap` or `data-layout-allow-occlusion`.
- Highlight the active spoken word with the accent color or subtle `1.08` scale pop; never fade both container and inner words.

## 6. Voiceover & Sound Design
- Default Edge TTS voice: `en-US-AndrewNeural` (or user-specified voice/uploaded voiceover).
- Target speaking pace: `150–175 WPM` with tight pauses (`< 0.25s` dead air trimmed).
- Final loudness: `-14 LUFS`, `-1.5 dBTP`. Background music (when present) ducked under voiceover (`~0.12–0.16` base gain + sidechain compression).
