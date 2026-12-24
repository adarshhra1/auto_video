# Orbiting Cutter — Physics and Visual Design

## Viewer experience

A toothed saw disc on a truss arm orbits the chamber centre hub, its hot rim ending exactly at the sensor tip, crossing balls on a repeatable path. One initial glass bead grows through contact-triggered splits inside a segmented, bracketed machine chamber, then the measured fill threshold blows the wall outward in a shard-and-shock-ring burst. The machine, chamber and beads carry distinct materials, glow, shadows and depth at phone size; no text is drawn.

## Main object

The orbiting cutter is the visible interpretation of `simulation.mover`. Its position is taken from each baked mover transform; the renderer never invents motion and never moves a contact surface. The mover silhouette stays inside the original envelope (hammer head 300x64, press plate 56x300 with wedge tip 38px from centre, plunger cap/spring envelope, cutter arm 320px with the disc rim at the tip), and the chamber wall stays at radius 460 around (540, 960). Balls are drawn in front of the mover so contact remains readable; the chamber rim is drawn last so balls read as contained.

## Materials and palette

Electric blue working light, radial spoke backdrop, dashed orbit track, motion arc trail, rim sparks and a jewelled centre hub. Background `#080B0F`; generation-coded glossy glass beads `#FFE0AD, #FF9742, #37DCC7, #F15B4C, #A37EFF` with specular highlights, fresnel rim light, halos and speed trails. Chamber: segmented machined wall, bracket plates, rivets, dial ticks, glass highlight sweep and inner shadow.

## Detail scaling

`visual_design.asset_detail` scales the design without touching geometry: `rivet_count`, `bracket_plates`, `dial_ticks`, `wall_segment_count`, `shard_count`, `blade_glow` (mover glow), `orb_halo`, `bronze_tint` (metal tint), `blade_jewel_color` and `shock_color`. Defaults are rich; extremes stay readable.

## Physics binding

- Format: A, Pymunk 7, sensor-only mover.
- Mechanic: `orbit_cutter`.
- Sensor id: `blade`; accepted contact event: `blade_contact_begin`.
- Mover settings are stored in `simulation.mover`; baked transforms drive artwork.
- The mover does not push balls. Contact only queues a split after the physics step.
- Chamber collision, split impulse, cooldown, burst threshold and audio remain in the JSON spec.
- Split/contact events with positions render as impact spark rings; the burst event renders the exploding wall, shards and shock rings.

## Preview checklist

Opening hook, dense representative composition, hero striking pose and asset sheet (full frame, mover close-up, palette orbs) are generated locally by the asset prototype script.
