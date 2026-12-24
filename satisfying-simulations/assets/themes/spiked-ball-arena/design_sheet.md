# Spiked Ball Arena (v1.2.0)

Simple pitch-black simplification. No text overlays anywhere (spec
`on_screen_text` stays false; no title/counter slot was added).

- **Background:** solid pitch black `#000000`. The spec background is
  honoured as a flat fill only, so a black spec gives pure `#000000`
  corners and interior. No starfield, nebula, orbit arcs, floor
  grid, tick ring or glow.
- **Ring gear:** one huge silver internal ring gear centred
  `(540, 960)` — 43 teeth, module 20 px, pitch radius 430, tip 410,
  root 455 — with a thin silver outer rim. Teeth are the exact
  collider trapezoids from `sse.gear`, plain faceted silver shading
  inside the same polygons.
- **Spiked gear ball:** one silver 12-tooth gear ball (pitch radius
  120, tip 140, orbit radius 310) rolling inside the ring, teeth
  meshing continuously, scooping through the pile at the bottom.
  Brushed-silver body, dark cutouts, plain hub, subtle specular.
  No robot, no arm, no coral core, no glowing pins. Tooth polygons
  are exactly the engine sensor polygons; centre and spin come from
  the baked mover snapshot only.
- **Balls:** glossy spheres, smooth upper-left shading, one subtle
  specular pin, dark rim. No halo or trails.
- **Stage colour:** deterministic spectrum — hue steps 30° per
  generation (0 red through 11 rose, then repeats). Same generation,
  same colour; no randomness.
- **Burst:** ring gear and gear ball disappear; one thin silver
  shock ring and plain silver shards fly outward and fade while the
  baked balls spill across the black field. No confetti or sparks.
- `asset_detail.level` scales shard count only. Gear meshing math
  and geometry unchanged from v1.1.

## Prototypes

- `prototypes/opening_scene.png` — gear ball meshed at the bottom,
  one red stage-0 ball above it, silver ring on pitch black.
- `prototypes/representative_composition.png` — gear ball scooping
  the dense bottom pile, stage colours layered by generation.
- `prototypes/asset_sheet.png` — four phases along the bottom scoop
  arc, text-free.
- `prototypes/hero_asset.png` — chamber crop with the spiked gear
  ball at the bottom.
