# Script-first rule (mandatory)

No voiceover, captions, composition, render, or upload begins until a script
has passed the multi-agent loop **and** the user has approved that exact script.

## Pipeline

1. **Brief** — capture topic, genre, platform, target duration, and any facts or
   sources. Save optional context in `work/<slug>/brief.md` or pass `--brief`.
2. **Draft (Agent A)** — the writer drafts spoken narration against the genre
   profile, the word budget (140–180 WPM target), and the active style rules.
3. **Critique (Agent B)** — an independent retention editor explains with
   specific reasons why viewers would swipe away and gives exact rewrite
   instructions.
4. **Revise (Agent A)** — the writer rewrites using the critique. Steps 3–4
   repeat for 3 rounds by default.
5. **Judge (Agent C)** — an independent judge scores the final script on hook,
   clarity, retention, specificity/credibility, pacing, and payoff/CTA
   (weighted /10). Deterministic checks enforce the word budget, hook length, no
   weak opener, and no unverified statistical claims.
6. **Pass gate** — weighted score ≥ 8.0, every criterion ≥ 6.0, and all
   deterministic checks pass. Otherwise the result is `needs_revision` and the
   command exits non-zero.
7. **User confirmation** — show `work/<slug>/script.txt` and
   `work/<slug>/script_review.md` to the user. Only after explicit confirmation
   run `--approve`.
8. **Production** — TTS → Whisper → composition → HyperFrames gates → render.
   `build_reel.py` refuses to run without a matching
   `work/<slug>/script_approval.json`.

## Commands

```bash
# 1. Forge, critique, revise, judge (print the script for the user)
.venv/bin/python scripts/script_forge.py \
  --slug <slug> \
  --topic "The topic in one sentence" \
  --genre education \
  --platform instagram \
  --duration 25

# Optional: inspect the current script/score
.venv/bin/python scripts/script_forge.py --slug <slug> --show

# 2. Only after the user approves the exact script shown
.venv/bin/python scripts/script_forge.py --slug <slug> --approve

# 3. Only after approval: voiceover, transcript, composition, render
```

## Hard rules

- Never invent statistics, percentages, studies, quotes, or money figures unless
  they are supplied in the brief/sources. `--allow-unverified-claims` requires
  explicit user consent.
- If the user requests changes, rerun `script_forge.py` with their feedback in
  `--brief`; do not hand-edit `script.txt` after approval.
- Changing `script.txt` after approval invalidates the hash and blocks the build.
- Never voice or render an unapproved script. `--allow-unapproved-script` is a
  legacy escape hatch, not a shortcut.
- For an existing script/voiceover supplied by the user, adapt it through the
  same loop (`--from-file`) so it is still critiqued, scored, and approved.
