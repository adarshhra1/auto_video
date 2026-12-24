# Visual Design Sheet — Astrolabe Reliquary asset (v1.2.0)

> Simple pitch-black simplification of the v1.1 nocturnal theme.
> Canonical files: `theme.py`, `design_sheet.md`, `prototypes/*.png`,
> `make_design_prototypes.py`. Original locally rendered PIL artwork.
> No text overlays anywhere (spec `on_screen_text` stays false; the
> theme architecture has no title/counter slot and none was added).

## Look

- **Background:** solid pitch black `#000000`. The spec background is
  honoured as a flat fill only, so a black spec gives pure `#000000`
  corners and interior. No starfield, nebula, dial rings, pedestal
  glow, ambient motes or vignette.
- **Chamber:** one huge circle centred `(540, 960)`, inner radius
  460 px (unchanged physics wall). Thin segmented brass ring
  (160 segments aligned to the wall, gently lit upper-left), ivory
  inner lip, dark outer edge. Brass accents only; no brackets,
  rivets, jewels, teal enamel or glass dome.
- **Sword:** plain ivory/white long sword, axis and tip aligned to
  the sensor segment 40→462 px, drawn behind the balls. One shaded
  facet and a white ridge line. Brass crossguard, grip, pommel and
  centre pivot ring with ivory pin. No fuller inlay, jewels, halo or
  motion wedge. Sensor-only: it passes through balls.
- **Balls:** glossy spheres, smooth upper-left shading, one subtle
  specular pin, slight dark rim so packed balls stay separate. No
  halo, trails, swirl or bubbles. Body radius as baked (15 px).
- **Stage colour:** deterministic spectrum — hue steps 30° per
  generation (0 red, 1 orange, 2 yellow, 3 chartreuse, 4 green,
  5 spring, 6 cyan, 7 azure, 8 blue, 9 violet, 10 magenta, 11 rose,
  then repeats). Same generation, same colour; no randomness and no
  spec-palette dependence.
- **Split feedback:** one thin ivory ring expanding for 0.30 s, only
  from baked split/blade-contact events. Nothing invented.
- **Burst:** chamber and sword disappear at the baked burst event;
  one thin brass shock ring and plain brass/ivory wall shards fly
  outward and fade while the baked balls spill across the black
  field. No flash, sparks, dust or glow.

## Compatibility

- Geometry, ids and physics binding unchanged from v1.1.
- Old `asset_detail` keys are accepted; decorative v1.1 knobs
  (stars, nebula, glow, halo, trails, ambient, rivets, brackets,
  dial ticks, jewel/shock colours) are ignored by design.
  `wall_segment_count`, `shard_count` and `bronze_tint` still apply.
- Draws only from baked frame data; never advances physics.

## Prototypes

- `prototypes/opening_scene.png` — one red stage-0 ball at the pivot,
  ivory sword pointing up, brass ring on pitch black.
- `prototypes/representative_composition.png` — dense stage-colour
  pile (spectrum bands by generation), sword diagonal behind balls.
- `prototypes/asset_sheet.png` — spectrum palette, ball stages,
  sword, chamber and burst kit on black, text-free.
- `prototypes/hero_asset.png` — enlarged ivory sword with brass
  pivot for covers/thumbnails.
