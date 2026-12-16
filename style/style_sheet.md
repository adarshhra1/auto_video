# Reel Style Sheet

> **Status:** Default high-retention motion-graphics baseline.
> Drop 3 reference reels into `reference_reels/` and ask the agent to analyze them to overwrite this file and `.agents/rules/reel_style.md` with your custom style.

- **Format:** `1080x1920` (9:16), `30 fps`, H.264 (`yuv420p`) + AAC (`48 kHz`).
- **Safe Area:** `x: 120..888`, `y: 288..1248`.
- **Palette:** Ground `#0B0D12`, Ink `#F8FAFC`, Muted `#CBD5E1`, Accent `#FF4D4F`.
- **Typography:** Bold geometric sans (`72–96px` headlines, `38–48px` sublines, `>= 28px` min).
- **Motion & Cuts:** New visual beat every `1.5–3.0s`, snappy `power4.out` / `power3.out` entries (`0.25–0.45s`), Frame 0 always populated.
- **Captions:** `2–3` words per group, word-synced via Whisper (`scripts/transcribe.py`), placed above `y = 1220`.
- **Audio:** Edge TTS (`en-US-AndrewNeural`) or supplied voiceover, `-14 LUFS` normalized, music ducked under speech.

## Genre override

For finance projects, follow `content_profiles/finance.json` and
`style_references/finance/notes.md`. The finance default is a Benjamin-inspired
documentary story: one concrete market character, strategy, or event; a
consequence-first hook; evidence-led timeline and chart animation; dry,
skeptical narration; and a transferable lesson without a prediction or
personalized investment advice.
