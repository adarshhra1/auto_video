# Content production structure

```text
content_profiles/       genre-specific voice, hooks, visual language, CTAs
style_references/       screenshots, videos, contact sheets, and style notes
platforms/              Instagram and YouTube technical rules
style/                  active house style and learned reference style
compositions/           code-authored video projects, one folder per video
work/<slug>/            scripts, transcripts, metadata, snapshots, reports
output/                 final rendered MP4 files
inputs/assets/          optional footage, images, logos, music, and SFX
reference_reels/        examples used to learn a genre or brand style
```

Each new project should have:

- a `work/<slug>/script.txt`;
- a `work/<slug>/project.json` manifest containing platform, genre, topic, hook, and visual beats;
- a `compositions/<slug>/` code project;
- a generated `work/<slug>/metadata.json` publishing bundle;
- a `work/<slug>/build_report.json` validation record.

Finance projects additionally follow `style_references/finance/style_bible.md`.
That bible is the locked house style: future finance videos may change topic,
story, evidence, and examples, but should not casually change the visual system.

Genre profiles are intentionally separate from platform specs. Finance can share a visual identity across platforms while Instagram and YouTube still receive different timing, framing, structure, and publishing metadata.
