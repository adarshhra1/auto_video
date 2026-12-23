# Visual Design Sheet — <video-id>

> Gate 1–2 record. Copy into `runs/YYYY-MM-DD_video-id/previews/design/visual_design_sheet.md`
> and complete every section before building the simulation. Authoritative
> reference: Section 1.3 of the Satisfying Simulation Engine page. This is a
> designed scene record, not debug-circle documentation.

## Gate 1 — Theme and viewer experience

- **Theme (visual world + central idea):**
- **Viewer experience (frame 0 → payoff):**
- **Visual hook (designed object/scene in opening second):**
- **Progression (how the scene becomes richer/denser/more tense):**
- **Payoff image (exact satisfying visual state):**
- **Originality (differences from references and prior builds):**
- **Alternatives considered (≥ 3 concepts and why this one won):**
  1.
  2.
  3.

## Gate 2 — Visual world and assets

### Art direction and world

- **Art direction / visual era / mood:**
- **Material language:**
- **Lighting approach (highlights, shadows, reflections):**
- **Background treatment (near-black, restrained):**
- **Depth treatment:**
- **Shape language and proportions:**

### Palette and contrast

| Role | Hex | Usage | Contrast vs background |
| --- | --- | --- | --- |
| Primary | | | |
| Secondary | | | |
| Accent | | | |
| Payoff | | | |
| Supporting 1 | | | |
| Supporting 2 | | | |

- **Generation / state colour progression (distinguishable on black and in dense pile):**

### Layering and draw order

1. Background / chamber backdrop:
2. Chamber frame / wall segments:
3. Blade (behind balls, restrained highlight):
4. Balls / generation treatments:
5. Burst shards (only from burst event) / foreground:

### Camera, scale, safe margins

- **Framing (static, centred, no drift/scale):**
- **Object scale and negative space:**
- **Phone-size legibility plan:**
- **Safe margins / caption-free layout (no on-screen text):**

### Asset definitions

For each major asset specify silhouette, dimensions, materials, colours,
surface details, animation-relevant states, and drawing approach.

#### Chamber walls / frame

- Silhouette:
- Dimensions (centre 540,960; inner radius 460; 160 segments; 28 px walls):
- Materials / finish:
- Edge, bevel, highlight, shadow details:
- States (intact → removed by burst event; shard treatment):

#### Rotating blade

- Silhouette / hilt / bevel:
- Dimensions (40 px off-centre → 460 px; sensor-only, passes through balls):
- Materials / finish:
- Highlight / separation from balls:
- States (rotating kinematic sensor → removed at burst):

#### Ball / generation visual system

- Base silhouette / construction (not a plain primitive circle):
- Dimensions (radius 15 px collision geometry; artwork may differ):
- Materials / finish / internal details:
- Generation progression (colours / markings; deterministic, not random):
- States (initial ball → split children → dense pile):

#### Burst / shards / climax

- Visual treatment of wall removal:
- Shard geometry and material:
- Highlight/payoff frame treatment:
- Final hold (1.5–2.5 s) and loop-seam fade (0.4 s presentation-only to frame 0):

### Edge treatment, surface and detail

- Edge/bevel strategy:
- Anti-aliasing / supersampling plan:
- Texture / internal detail that survives downscaling:
- Effects to avoid (excessive glow/trails/particles/gradients/fake depth):

### Progression visual system

- How generation, count, density and colour visibly evolve:
- How contact/readability is kept clear as the pile grows:
- How the final pile stays readable at phone size:

### Climax and final frame

- Exact payoff image:
- Burst choreography from seeded impulse + shards:
- Final-frame composition and loop return:

## Prototype artefacts (required before full simulation)

- [ ] Opening-scene still (`opening_scene.png`, inspected at 1080×1920 and phone size)
- [ ] Isolated asset sheet (`asset_sheet.png`)
- [ ] Representative composition (`representative_composition.png`)

## Gate 3 — Physics mapping

| Designed element | Physical role (dynamic/static/kinematic/sensor/visual-only/particle) | Shape / geometry | Material → friction / restitution / mass | Event that changes it |
| --- | --- | --- | --- | --- |
| Ball | dynamic | circle r=15 | | blade contact begin → split |
| Chamber | static | 160 wall segments, 28 px | | fill threshold → burst removes walls |
| Blade | kinematic sensor-only | segment r=40..460, 1.45 rad/s, -90° start | no response | removed at burst |
| Shards | visual-only consequence of burst | | | burst event |

## Agent review decision

- [ ] Theme/design/prototypes reviewed and accepted by agent (date, notes):
- [ ] Phone-size readability and contrast checked:
- [ ] No text overlays, no unlicensed assets, original design:
