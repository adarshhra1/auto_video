# QA Review Checklist & Completion Note — <video-id>

> Copy into `runs/YYYY-MM-DD_video-id/qa/` after the final export. Pair with
> `qa/verify_report.json`, `qa/qa_report.json`, the 9-frame contact sheet, the
> asset-hero cover (enlarged main asset), `manifest.json`, and the watch-through
> evidence.

## Automated checks (must all pass)

- [ ] `check_env.py` passed (repo `.venv`, pinned packages, Pymunk 7, FFmpeg/FFprobe, AAC encoder)
- [ ] Spec validated (`validate_concept.py`), placeholders replaced
- [ ] Gate 1–3 artefacts exist: design sheet, opening still, asset sheet, representative composition
- [ ] All tests pass including bake/render correspondence and recovery test
- [ ] Seed search bounded, rationale saved, best valid seed selected
- [ ] Bake hashes recorded and match selected run
- [ ] Full MP4 decode passes; exact 1080×1920, 30 FPS CFR, H.264 High, yuv420p,
      progressive, square pixels, BT.709 SDR, faststart
- [ ] AAC-LC stereo 48 kHz 160–192 kbps, integrated loudness ≈ -14 LUFS
      (-16..-12), true peak ≤ -1.5 dBTP (+0.05 measurement tolerance)
- [ ] No missing/blank/frozen/dropped frames or unexpected gaps
- [ ] Audio present, aligned to accepted events only, no clipping
- [ ] Every frame's baked entity count matches simulation state; no pre-payoff escape/NaN
- [ ] Payoff caused by measured fill threshold; hashes match selected run

## Visual checks (timestamp/frame notes required for any failure)

- [ ] Contact sheet generated at 0%, 5%, 10%, 25%, 50%, 75%, 90%, 95%, 100%
- [ ] Inspected opening frame / first meaningful event / first split
- [ ] Inspected densest pile and exact payoff at full resolution
- [ ] Inspected burst and final frame; loop seam clean
- [ ] Watched full video at normal speed with sound and muted
- [ ] Phone-size readability, contrast, generation colour separation, negative space
- [ ] Smooth motion, clean antialiased edges, no overlap/leaks/ambiguity/clipping/flicker/jitter
- [ ] Audio is deliberate, synchronized, not abrupt; no music/voiceover/text
- [ ] Cover is an enlarged hero render of the asset's main asset (for
      `astrolabe-reliquary`, the ceremonial sword blade), high-quality
      JPEG/PNG, asset dominating the frame, not a generic frame grab or misleading

## Section 4 Phase 8 score

| Category | Available | Score | Notes |
| --- | ---: | ---: | --- |
| Theme strength, originality, coherence | 10 | | |
| Visual asset design, material quality, composition, render polish | 25 | | |
| Opening and first meaningful event | 10 | | |
| Physical correctness and stability | 15 | | |
| Escalation and visual progression | 10 | | |
| Payoff clarity and impact | 10 | | |
| Sound design and synchronisation | 10 | | |
| Ending and loop quality | 5 | | |
| Technical export and reproducibility | 5 | | |
| **Total** | **100** | | pass ≥ 85, no category < 60% |

- Critical defects: none / list:
- Automatic rejections triggered: none / list:
- Failed-check repair log (timestamp/frame, defect, likely cause, correction, retest result):

## Status label (Section 13)

Use only: not inspected / specified / implemented / unit-tested /
integration-tested / render-tested / human-reviewed / verified complete /
blocked. Evidence pointer required for every label beyond specified:

- Status:
- Evidence:

## Completion note

- What was built:
- What was tested:
- Exact file paths (final MP4, cover, spec, manifest, seed search, event log,
  bake, audio master, event map, contact sheet, QA report):
- Quality score:
- Known limitations:
- Human approval before posting: pending / approved (never post automatically)
