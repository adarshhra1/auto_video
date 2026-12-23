# Video review — decide what uploads

Generated from `registry.json` on every decision/sync. Do not edit
by hand. Primary interface: interactive page — run
`../.venv/bin/python review_server.py` from `satisfying-simulations/`
(or double-click `start-review.command`), open http://127.0.0.1:8766,
watch and approve/reject/comment there. Or tell any agent in chat:
`approve X, reject Y, revise Z: <comment>`, or use the CLI:

```bash
../.venv/bin/python review.py list
../.venv/bin/python review.py approve NAME [NAME...]
../.venv/bin/python review.py reject NAME [NAME...]
../.venv/bin/python review.py revise NAME --comment "what to change"
../.venv/bin/python review.py show NAME
```

Only `approved` videos upload. `awaiting_review`, `rejected` and
`revise_requested` are skipped by the runner. Revisions are picked
up first on the next agent run (see batch_videos/README.md).

| Video | Change made | File to open | Decision | Comment |
|---|---|---|---|---|
| batch-20261223-01-sword-slower | Sword speed 2.48x (from 4x) | /Users/adarsh/Everything/auto_videos/satisfying-simulations/runs/2026-12-23_batch-20261223-01-sword-slower/exports/batch-20261223-01-sword-slower.mp4 | awaiting_review | - |
| astrolabe-wide-scatter-003-4x-v2 | blade_speed x4.0; split_bounce x1.1; The Astrolabe Reliquary — Wide Scatter Reaction — 4x Sword Speed | not rendered | approved | Already on YouTube; approved for Instagram upload when Meta OAuth is ready. |
| unknown-spec-instagram-reel-dhqiqxy8rw | - | not rendered | approved | Already uploaded before review system existed. |
