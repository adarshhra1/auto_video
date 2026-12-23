---
name: script-forge
description: >-
  Use before creating any Reel or video from a topic or brief. Runs the mandatory
  script-first loop: writer drafts, critic gives engagement reasons, writer
  revises for a few rounds, an independent judge scores quality, then the user
  confirms the exact script before any voiceover or rendering begins.
---

# Script Forge — multi-agent script pipeline

Use this workflow whenever the user gives a topic, brief, or rough idea.

## Steps

1. Capture brief facts/sources. Do NOT let the writer invent statistics.
2. Run the multi-agent loop:

   ```bash
   .venv/bin/python scripts/script_forge.py \
     --slug <slug> \
     --topic "..." \
     --genre <finance|comedy|education|general> \
     --platform <instagram|youtube> \
     --duration 25 \
     --brief "optional context" \
     --source "optional allowed facts"
   ```

   Default: 3 critic/revision rounds, then an independent judge scores the final
   script. It writes:
   - `work/<slug>/script.txt`
   - `work/<slug>/script_review.md` (full critique history + scorecard)
   - `work/<slug>/script_score.json`
   - `work/<slug>/script_iterations.json`

3. If status is `needs_revision`, read the failures/scorecard, improve the brief
   or add rounds, and rerun. Do not proceed with a failing script.
4. When status is `ready_for_confirmation`, show the user the script and
   scorecard, and ask for explicit confirmation.
5. On approval, record it:

   ```bash
   .venv/bin/python scripts/script_forge.py --slug <slug> --approve
   ```

   This writes `work/<slug>/script_approval.json` with the script hash.
6. Only then proceed to TTS, transcription, composition, and build. `build_reel.py`
   enforces the approval gate.

## Rules

- Never edit `script.txt` after approval; rerun the forge and reconfirm.
- `--allow-unverified-claims` only if the user explicitly approves the claim.
- User feedback goes back into the forge (`--brief "..."`), not into manual edits.
