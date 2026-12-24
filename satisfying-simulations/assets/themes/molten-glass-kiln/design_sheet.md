# Visual Design Sheet — Molten Glass Kiln

## Gate 1 — Theme and viewer experience

- **Theme:** A compact foundry furnace built around a dark refractory ring. One heated radial cutter arm sweeps behind a molten marble. Contact with that arm's sensor path doubles the marble into a growing constellation of glowing glass beads; the measured fill threshold opens the ring in a burst of hot ceramic and iron fragments.
- **Viewer experience:** Begin with one bright bead, a clearly readable radial cutter and a quiet furnace. Splits increase in rhythm and colour variety. The packed chamber becomes a crisp warm/cool mosaic, then the chamber vanishes at the baked burst event while the balls remain legible.
- **Hook:** A turquoise-hot hub and a single bright cutter arm crossing one amber glass bead inside a riveted iron kiln.
- **Progression:** Generation colours move through pale furnace glass, molten orange, turquoise, coral and violet. Balls use dark outlines, a broad specular crescent and a pinpoint highlight to stay distinct in dense packing.
- **Payoff:** The refractory ring and wheel disappear at the actual burst state; a restrained expanding orange heat ring and deterministic ceramic/iron shards frame the baked ball trajectories.
- **Originality:** Industrial kiln geometry and glassmaking material cues replace the antique astronomical styling of the existing asset. Artwork is rendered locally with Pillow; no external images or footage.

## Gate 2 — Visual world and assets

- **Mood and materials:** Controlled foundry heat, dark graphite iron, firebrick, brushed steel, molten glass and small turquoise enamel accents.
- **Palette:** Background `#080B0F`; warm pale glass `#FFE0AD`; molten orange `#FF9742`; furnace turquoise `#37DCC7`; coral `#F15B4C`; violet `#A37EFF`.
- **Lighting:** Restrained orange furnace bounce around the inner rim, cool turquoise hub light and clean ivory bead highlights. Glow remains low so bead edges do not merge.
- **Chamber:** Centred circular kiln with 48 broad iron plates, visible rivets, copper-orange inner refractory lip and twelve dark ventilation slots. No text or UI.
- **Main asset:** A graphite-and-copper radial cutter arm with short hot teeth along one edge and a turquoise bearing. Its visible centerline starts and ends at the selected spec's sensor radii, follows the baked `blade_angle`, and stays behind balls. Ball contact with this arm's sensor path is the actual split trigger.
- **Balls:** Glass spheres with saturated generation colours, dark contour, curved highlight and compact specular pin. Generation hue is deterministic.
- **Burst:** Ring and wheel leave at the baked burst event. A thin heat ring and 72 deterministic small refractory/metal facets accompany the baked bead motion; no added ball motion.
- **Framing:** Static centred chamber, 1080×1920. Large silhouettes and broad details are intended to remain readable at phone size.
- **Physics mapping:** `format A / rotating_sensor_splitter`. The arm maps one-to-one to `simulation.sensors[id=blade]`: its centre, inner radius, outer radius and angle come from that sensor in the spec/bake. The chamber ring maps to `simulation.colliders[id=chamber]`. Splitting remains `blade_contact_begin`; artwork teeth and glow add no colliders or physics.

## Prototype checklist

- Opening scene: one-bead hook and kiln ring.
- Asset sheet: isolated wheel, chamber, glass generations and palette.
- Representative composition: dense pre-burst ball arrangement.
- Hero image: enlarged wheel for later cover use.

## v1.1 upgrade (2026-12-23)

- **Backdrop:** foundry brickwork, great arch rings, side pipes with
  valve wheels, hanging chains, static + rising embers, floor heat
  reflection and vignette.
- **Chamber:** angularly lit iron/copper kiln plates with bevels and
  heat stains, toothed outer ring, shaded rivets, glowing radial vents,
  molten inner lip with furnace breathing pulse, drop shadow, and a
  furnace-cavity interior (hot radial gradient, firebrick courses,
  glowing cracks, coal-bed glow with dark lumps, glass sheen).
- **Cutter:** forged tapered arm with faceted steel/copper spine,
  cooling holes with hot cores, saw teeth with hot tips, pointed tip
  cap, bearing hub with bolts and turquoise molten-glass core, tapered
  heat halo and subtle motion wedge. The glowing centreline still spans
  exactly the spec sensor inner→outer radius at the baked angle.
- **Marbles:** glossy molten glass with swirl, bubbles, hot heart,
  stronger halo, baked-in contact shadow and velocity trails
  (speed-gated, shortened when dense). Split flash rings appear only
  when the bake carries split/blade-contact events.
- **Burst:** opening flash, double heat rings, spark streaks, smoke
  puffs, faceted refractory/iron shards with motion streaks.
- **Compatibility:** asset id, palette, defaults, sensor/chamber geometry
  from the spec and the v1.0 `_base/_cutter/_ball/_burst` helpers are
  preserved. New optional `visual_design.asset_detail` keys:
  `plate_count` (or `wall_segment_count` alias), `rivet_count`,
  `vent_count`, `shard_count`, `spark_count`, `ember_count`,
  `cutter_glow`, `orb_halo`, `heat_glow`, `trail_strength`,
  `shock_color`. No text or watermarks anywhere, including the
  text-free asset sheet; hero is an enlarged cutter render.
