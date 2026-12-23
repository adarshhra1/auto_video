# Visual Design Sheet — Astrolabe Reliquary asset (v1.0.0)

> Gate 1–2 record for reusable asset `assets/themes/astrolabe-reliquary/`
> (source run `runs/2026-12-22_astrolabe-reliquary-001/`; also used by 002 and
> later tempo/reaction variants). Canonical files: `theme.py`,
> `design_sheet.md`, `prototypes/*.png`, `make_design_prototypes.py`.
> Designed assets are original locally rendered PIL artwork. No text overlays
> are rendered in the video; labels appear only on this design sheet and the
> isolated asset-sheet prototype.

- **Main asset:** ceremonial sword blade (sword) — the single hero object used
  for thumbnails and the Reel cover. `prototypes/hero_asset.png` is the enlarged
  hero render; covers/thumbnails must use this enlarged asset image, not a
  generic video frame.

## Gate 1 — Theme and viewer experience

- **Theme (visual world + central idea):** *The Astrolabe Reliquary — Ember
  Splitter.* A midnight brass-and-glass astronomical shrine: one luminous
  ember-glass bead rests at the centre of a riveted bronze armillary chamber
  while a long ceremonial sword needle rotates behind it. Every accepted blade
  pass doubles the bead, progressively filling the ring with five generations
  of alchemical glass orbs until the measured 75% fill bursts the reliquary
  open into spinning bronze shards.
- **Viewer experience (frame 0 → payoff):** Stillness and precision at frame 0
  (one glowing bead, one crafted instrument, deep negative space), then a
  rising visual rhythm of splits and multiplying coloured orbs, a densely
  packed readable mosaic, and one earned outward climax where the ring breaks
  apart around the constellation and settles open for a calm hold before the
  loop fade.
- **Visual hook (designed object/scene in opening second):** A bright ivory
  ember bead set in a bronze hub at the centre of a 160-segment riveted
  armillary ring, with a long beveled ivory-and-brass sword pointing straight
  up and engraved astrolabe rings receding into near-black ink.
- **Progression (how the scene visibly escalates before the payoff):** One
  ivory bead becomes gold, teal, coral and amethyst generations. The pile
  evolves from open negative space to a warm, faceted glass mosaic; existing
  orbs are physically displaced by new generations, colour waves migrate
  across the chamber, and the blade remains a visible moving needle behind the
  beads.
- **Payoff image (exact satisfying visual state):** At the baked fill-threshold
  burst event the segmented bronze ring and blade are gone; 160 bronze-and-teal
  shards fly outward from the same burst source as a thin coral shock ring,
  while the full bead constellation spreads freely across the open dark frame
  and holds for 2.0 seconds.
- **Originality (differences from references and previous builds):** Not a
  plain circle with flat dots. The chamber is a handcrafted armillary
  instrument with 160 individually segmented bronze wall tiles, bronze bracket
  plates, 32 rivet bosses, a teal enamel inner lip, an ivory-and-brass sword
  with fuller groove and jeweled guard, five glass-bead material sprites with
  key lights and specular pins, engraved astrolabe dial rings, and burst-only
  shards and shock ring. Zero text, zero external images, zero stock or AI
  footage.
- **Alternatives considered (≥ 3 concepts and why this one won):**
  1. *Alchemical Hourglass* — sand-like bead flow inside glass bulbs; rejected
     because the circular chamber physics would fight the hourglass silhouette.
  2. *Neon Circuit Reactor* — cyan/magenta circuitry with hard sci-fi glow;
     rejected because glow-heavy circuits compete with dense bead separation at
     phone size and feel generic.
  3. *Candy Meteor Shower* — bright frosted candy spheres on pastel blue;
     rejected because the palette lacks the nocturnal contrast and material
     weight needed for a satisfying 40-second build.
  4. **Selected: The Astrolabe Reliquary** — bronze/ivory/teal/coral/amethyst
     gives warm-versus-cool separation, reads as a crafted object from frame 0,
     and lets glass beads stay individually distinct in the dense final pile.

## Gate 2 — Visual world and assets

### Art direction and world

- **Art direction / visual era / mood:** Nocturnal antique-futurist
  astronomical instrument; quiet, precise, warm and mysterious, with a dark
  museum-vitrine mood.
- **Material language:** Aged bronze with satin bevels and patina, ivory enamel
  blade edge with brass fuller, oxidised teal enamel inner rim, and lit
  ember-glass beads with crisp rim lights and bright specular pins.
- **Lighting approach (highlights, shadows, reflections):** A warm key light
  from upper-left catches bronze bevels, the blade cutting edge and each bead's
  upper-left rim; a cool teal ambient fill gives lower-right glass reflections;
  a restrained teal radial halo sits behind the chamber. No bloom stacks.
- **Background treatment (near-black, restrained):** Flat deep ink `#07090D`
  with a faint teal radial glow centred on the chamber and engraved concentric
  astrolabe circles, broken arc segments, 72 fine dial ticks and four small
  cardinal diamond nodes. No grain, no text, no random particles.
- **Depth treatment:** Layered silhouettes and bevel highlights, not fake blur:
  dark outer support collar, lighter raised bronze segments, inner dark glass
  chamber, blade behind beads, beads in front. The only soft gradients are the
  background halo and subtle bead shading.
- **Shape language and proportions:** Perfect concentric rings around
  `(540, 960)`; 160 short rectangular bronze wall segments; slim tapered leaf
  blade with ornate quillons and round hub; spherical glass beads with radius
  15 px visible body and subtle 3–4 px halo.

### Palette and contrast

| Role | Hex | Usage | Contrast vs background |
| --- | --- | --- | --- |
| Primary | `#F7E8C3` | Ivory bead gen 0, blade edge, bright typography in design sheet | Very high warm contrast |
| Secondary | `#E0A84C` | Bronze chamber, guard, rivets, gold bead gen 1 | High warm contrast |
| Accent | `#62D8CF` | Oxidised enamel lip, teal bead gen 2, reflections | High cool contrast |
| Payoff | `#FF7A59` | Coral bead gen 3, burst shock ring, hub jewel | High warm-red contrast |
| Supporting 1 | `#9A86F5` | Amethyst bead gen 4 | High cool-violet contrast |
| Supporting 2 | `#3A4352` | Gunmetal collar, shadows, design-sheet panels | Mid-dark structural contrast |

- **Background:** `#07090D`.
- **Generation / state colour progression (distinguishable on black and in
  dense pile):** `generation % 5` maps deterministically to ivory (0), gold
  (1), teal (2), coral (3), amethyst (4). Each hue has a dark glass edge,
  bright upper-left rim and white specular pin so adjacent generations separate
  by hue and luminance even in the packed pile.

### Layering and draw order

1. Background / chamber backdrop: ink gradient + engraved astrolabe rings.
2. Chamber frame / wall segments: outer collar, brackets, rivets, 160-segment
   bronze ring, bevels and teal enamel lip (removed after burst).
3. Blade (behind balls, restrained highlight): supersampled rotating blade and
   hub jewel, drawn only before burst.
4. Balls / generation treatments: five pre-rendered ember-glass bead sprites.
5. Burst shards (only from burst event) / foreground: 160 deterministic shards
   and thin coral shock ring, then beads remain fully readable.

### Camera, scale, safe margins

- **Framing (static, centred, no drift/scale):** Fixed static camera centred on
  `(540, 960)`, no simulated drift or camera motion.
- **Object scale and negative space:** Chamber collar spans radius 460–538 px
  (x 2..1078, y 422..1498); generous dark top/bottom margins show the engraved
  dial rings and preserve 9:16 composition; bead radius is 15 px.
- **Phone-size legibility plan:** Bright rim lights, dark glass edges and a
  28 px bronze band produce strong silhouettes at 360 px wide; bead colours are
  grouped in spectra, not random noise; no tiny details carry meaning.
- **Safe margins / caption-free layout (no on-screen text):** No text or
  overlays anywhere in the video; core action stays within the chamber circle,
  well inside horizontal edges and vertically centred.

### Asset definitions

#### Chamber walls / frame

- **Silhouette:** Segmented circular bronze armillary ring inside a dark
  gunmetal support collar; round outer silhouette with beveled steps.
- **Dimensions (centre 540,960; inner radius 460; 160 segments; 28 px walls):**
  Ring 460–488 px (28 px thick); outer collar 488–538 px; 8 bracket plates;
  32 rivets at radius 515 px; fixed to chamber.
- **Materials / finish:** Antique bronze `#E0A84C` / `#B47E36` segments,
  dark patina seams, gunmetal `#1F2428` collar, teal enamel inner line
  `#62D8CF` and ivory bevel highlight.
- **Edge, bevel, highlight, shadow details:** Inner ivory bevel line at radius
  462–464 px, teal enamel line at 460.6 px, dark segment outlines 460–488 px,
  alternating per-segment bronze values, outer collar highlight arc and
  top-left warm rim highlight.
- **States (intact → removed by burst event; shard treatment):** Intact frame 0
  through last pre-burst frame; completely absent after burst; 160 spinning
  bronze-and-enamel shards appear only at/after the burst event.

#### Rotating blade

- **Silhouette / hilt / bevel:** Long tapered leaf sword with ornate curved
  quillons, teal guard jewels, short ricasso and round bronze-rimmed hub with a
  coral center jewel. Points right in local art space; starts pointing up.
- **Dimensions (40 px off-centre → 460 px; sensor-only, passes through balls):**
  Visual blade runs 40–462 px; sprite canvas 940×940 logical px; rotation about
  `(540, 960)` follows baked `blade_angle` only.
- **Materials / finish:** Ivory enamel blade body, brass fuller groove, bronze
  outline, warm bronze guard, dark hub with ivory/gold inlay and coral jewel.
- **Highlight / separation from balls:** Bright upper edge line and tiny teal
  tip inset; always drawn behind bead sprites so overlapping beads stay on top
  and the sensor contact remains readable.
- **States (rotating kinematic sensor → removed at burst):** Rotates clockwise
  at 1.45 rad/s from -90°; drawn for all pre-burst frames; removed after burst
  with the chamber walls.

#### Ball / generation visual system

- **Base silhouette / construction (not a plain primitive circle):** Glass
  sphere: dark glass body, directional core gradient, inner crescent facet,
  bright upper-left rim light, lower-right teal reflection, dark edge caustic,
  one bright specular pin and a tiny secondary glint, plus subtle outer halo.
- **Dimensions (radius 15 px collision geometry; artwork may differ):** Body
  radius 15 px exactly; sprite canvas 48×48 logical px including halo; sprites
  rendered at 4× supersampling then LANCZOS-downsampled.
- **Materials / finish / internal details:** Translucent ember glass with
  saturated saturated core, dark edges and crisp specular. Intentionally not
  uniform flat fill.
- **Generation progression (colours / markings; deterministic, not random):**
  Generation 0 ivory, 1 gold, 2 teal, 3 coral, 4 amethyst, retained modulo 5
  for later generations; children inherit next generation. No random colour.
- **States (initial ball → split children → dense pile):** Initial bead sits at
  center over hub; children pop out in opposite half-planes with baked
  velocity; dense pile forms mosaic with dark glass borders keeping individual
  beads readable.

#### Burst / shards / climax

- **Visual treatment of wall removal:** At the baked burst event, the entire
  chamber overlay and blade disappear; no crossfade, no fake cut of bead
  positions.
- **Shard geometry and material:** 160 small irregular bronze/brass shard
  polygons (4 pre-rendered variants, some with teal enamel edge), rotated over
  time and launched outward from the same burst source point 150 px below
  centre, with deterministic per-shard seeded speeds and spins; ball shards
  follow ballistic arcs under gravity and leave frame.
- **Highlight/payoff frame treatment:** One thin expanding coral shock ring
  centred on the chamber with subtle warm haze, fading by 1.15 s; no excessive
  bloom or particles. Beads remain fully visible and continue along their baked
  burst trajectories.
- **Final hold (1.5–2.5 s) and loop-seam fade (0.4 s presentation-only to frame
  0):** Post-burst hold is 2.0 s at 30 FPS; renderer appends 12 fade frames
  blending the final baked frame back to frame 0. Audio duration includes the
  0.4 s presentation transition; no physical reset event is implied.

### Edge treatment, surface and detail

- **Edge/bevel strategy:** High-resolution sprite masters with dark outlines,
  bright bevel lines and patina shadow faces; background/chamber drawn at 2×
  and beads at 4× then downsampled with LANCZOS.
- **Anti-aliasing / supersampling plan:** Static background/chamber 2×; blade
  2×; beads 4×; shards 4×; shock ring drawn from 512 px radial master and
  resampled; every rotated sprite uses bicubic resampling.
- **Texture / internal detail that survives downscaling:** Rivet dots, segment
  seams, teal inner enamel line, blade fuller contrast, bead specular pins and
  dark glass borders are all sized to survive 360 px phone width.
- **Effects to avoid (excessive glow/trails/particles/gradients/fake depth):**
  No trails, no lens flare, no bloom stacking, no random particle snow, no
  camera shake, no text overlays.

### Progression visual system

- **How generation, count, density and colour visibly evolve:** Count roughly
  doubles visual complexity through splitting; deterministic five-hue
  generation sequence shifts the palette in visible waves as newer generations
  (warmer → cooler → violet → back) spread through the chamber.
- **How contact/readability is kept clear as the pile grows:** Blade is always
  behind beads with a bright upper edge; beads have dark rims and saturated
  rims; bright teal/coral pins mark contact visually without glow merge.
- **How the final pile stays readable at phone size:** Glass beads remain
  distinct spheres with hue/rim/specular separation rather than flat blobs;
  dense packing stays inside the bronze ring; no text or UI competes.

### Climax and final frame

- **Exact payoff image:** Full 706-bead glass constellation (75% fill) at the
  moment the bronze ring and blade disappear; ring shards and thin coral shock
  ring expand outward from the lower burst source as beads surge upward and
  sideways along baked impulses.
- **Burst choreography from seeded impulse + shards:** Baked physics moves all
  beads outward from the burst source below centre; visual-only shards derive
  deterministic seeded velocities/spins from the burst event and same source,
  and the shock ring fades by 1.15 s.
- **Final-frame composition and loop return:** After the 2.0 s hold the
  constellation rests open against the dark astrolabe backdrop; the 0.4 s
  crossfade returns smoothly to the opening single-bead composition for a clean
  loop seam.

## Prototype artefacts (required before full simulation)

- [x] Opening-scene still: `previews/design/opening_scene.png` — inspected at
      1080×1920; bead, blade, bronze segments, rivets and astrolabe halo read
      clearly on black.
- [x] Isolated asset sheet: `previews/design/asset_sheet.png` — inspected;
      palette, five glass beads, blade, chamber, shards and shock ring shown.
- [x] Representative composition: `previews/design/representative_composition.png`
      — inspected; 552-bead glass mosaic over bronze chamber with blade behind
      reads clearly at full size and thumbnail scale.

## Gate 3 — Physics mapping

| Designed element | Physical role (dynamic/static/kinematic/sensor/visual-only/particle) | Shape / geometry | Material → friction / restitution / mass | Event that changes it |
| --- | --- | --- | --- | --- |
| Ember-glass bead | dynamic | circle r=15 px | mass 1.0, restitution 0.78, friction 0.16 | blade contact begin → split; fill threshold → burst impulse |
| Chamber armillary wall | static | 160 wall segments, 28 px thick, inner radius 460, centre (540,960) | restitution 0.68, friction 0.12 | fill threshold → burst removes walls via queued transition |
| Ceremonial blade | kinematic sensor-only | segment r=40..460, 1.45 rad/s, -90° start | sensor-only, no physical response | removed at burst |
| Burst shards / shock ring | visual-only consequence of burst | 160 shards seeded from burst event | none | burst event only |
| Engraved astrolabe backdrop | static visual-only | concentric rings + dial ticks | none | always present |

## Agent review decision

- [x] Theme/design/prototypes reviewed and accepted by agent (2026-12-22):
      original designed artwork, coherent nocturnal bronze/glass material
      language, no text overlays, no stock/AI assets, no copied reference.
- [x] Phone-size readability and contrast checked (when reduced to thumbnail
      scale, bronze ring, bright bead palette and blade silhouette read).
- [x] No text overlays, no unlicensed assets, original design; only locally
      generated PIL artwork and deterministic code.
