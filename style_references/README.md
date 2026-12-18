# Style references

Use this folder for visual examples in addition to JSON rules.

```text
style_references/
  finance/
    reference-01.mp4
    reference-02.jpg
    notes.md
  comedy/
  education/
  general/
```

Add screenshots (`.png`, `.jpg`, `.jpeg`), short videos (`.mp4`, `.mov`,
`.webm`), contact sheets, or an `notes.md` file explaining what should be
copied: framing, color, typography, camera movement, visual rhythm, captions,
character behavior, transitions, and endings.

References are inspiration and style constraints, not content to copy. The
agent should inspect them before creating a project and combine the reference
style with the matching `content_profiles/<genre>.json` profile.

For finance, the files in `examples/` are the supplied visual reference set.
The agent must inspect them before planning a finance composition and record
which reference treatment it used in the project manifest.

To analyze videos in a genre folder:

```bash
.venv/bin/python scripts/analyze_reel.py \
  --dir style_references/finance \
  --out work/style_analysis/finance
```
