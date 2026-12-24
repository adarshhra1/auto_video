"""Batch variant generator for satisfying simulations.

Design (Adarsh, 2026-12-23): each batch starts from the JSON of the last
video made (the seed) and makes N distinct single-change variants of it
(branching, not cumulative), where N is set by Adarsh per request
(--count N; never assume a number). The next batch seeds from the last
variant made. Agents do NOT watch or QC the videos; only technical
success checks are allowed.

Counts above the catalog size cycle the catalog: cycle 2, 3, ... reuse
mutations with the mover-speed multiplier scaled (x0.92 per extra cycle,
or x1.08 if already slow; no clamping to invented bounds), so
variants stay unique and valid at any N.

Every mutation maps to a real spec field the engine/theme already
consumes and stays inside src/sse/validation/spec.py bounds:
- mover speed: user_overrides.blade_angular_speed_multiplier (any
  positive; scales radial omega or frequency-mover frequency_hz)
- ball speed: user_overrides.split_bounce_multiplier (any positive) scaling
  split impulse (initial velocity must stay zero, format A invariant)
- non-linear mover motion: sensors[blade].speed_profile
  (sine/multi_sine/pulse/chirp/ramp, engine-supported)
- gravity on mover: speed_profile gravity_rotor
- ball gravity/restitution/friction: simulation fields in range
- asset look: palette/background (theme gen colours) and
  visual_design.asset_detail (theme detail knobs)
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
from dataclasses import dataclass, field
from typing import Any, Callable

from sse.mechanics import apply_radial_blade_start_angle, mover_contract

BASE_BLADE_SPEED = 1.45
HASHTAGS_YOUTUBE = "#Shorts #satisfying #oddlysatisfying #physics #simulation #loop #asmr #history"
HASHTAGS_INSTAGRAM = "#satisfying #oddlysatisfying #physics #simulation #loop #reels #asmr #history"


@dataclass
class Mutation:
    slug: str
    title_hook: str
    description: str
    apply: Callable[[dict[str, Any], random.Random], dict[str, Any]]


def _blade(spec: dict[str, Any]) -> dict[str, Any]:
    return next(s for s in spec["simulation"]["sensors"] if s.get("id") == "blade")


def _split(spec: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in spec["simulation"]["rules"] if r.get("id") == "split_rule")


def _overrides(spec: dict[str, Any]) -> tuple[float, float]:
    ov = spec.get("user_overrides") or {}
    return (
        float(ov.get("blade_angular_speed_multiplier", 1.01)),
        float(ov.get("split_bounce_multiplier", 1.01)),
    )


def _sync_speed_bounce(spec: dict[str, Any], speed_mult: float, bounce_mult: float,
                       seed_id: str, note: str) -> None:
    """Recompute every field the validator ties to the two multipliers."""
    old_speed, old_bounce = _overrides(spec)
    mover = spec["simulation"].get("mover")
    contract = mover_contract((mover or {}).get("kind", "radial_sweep"))
    if contract.speed_field == "frequency_hz":
        nominal = float(mover.get("base_frequency_hz", mover["frequency_hz"]))
        mover["base_frequency_hz"] = nominal
        mover["frequency_hz"] = round(nominal * speed_mult, 4)
    else:
        blade = _blade(spec)
        nominal = float(blade["angular_speed_rad_per_s"]) / old_speed
        blade["angular_speed_rad_per_s"] = round(nominal * speed_mult, 4)
        if isinstance(mover, dict) and "angular_speed_rad_per_s" in mover:
            mover["angular_speed_rad_per_s"] = blade["angular_speed_rad_per_s"]
    split = _split(spec)
    for key in ("up_px_per_s", "side_px_per_s"):
        split["impulse"][key] = [
            int(round(float(v) / old_bounce * bounce_mult))
            for v in split["impulse"][key]
        ]
    timing = min(speed_mult, 2.0)
    thresholds = spec["simulation"]["seed_search"]["acceptance_thresholds"]
    thresholds["first_split_seconds"] = [round(1.5 / speed_mult, 6), round(3.5 / speed_mult, 6)]
    # No payoff acceptance rules (Adarsh, 2026-12-23): strip legacy
    # payoff window/escape fields; renormalize scoring weights to 1.0.
    thresholds.pop("payoff_seconds", None)
    thresholds.pop("zero_pre_payoff_escapes", None)
    _search = spec["simulation"]["seed_search"]
    _search["rejection_reasons"] = ["invalid_state"]
    _weights = spec["simulation"]["seed_search"].get("scoring_weights", {})
    _weights.pop("payoff_timing_impact", None)
    _total = sum(float(v) for v in _weights.values())
    if _total > 0:
        for _k in _weights:
            _weights[_k] = round(float(_weights[_k]) / _total, 6)
    # Duration and max speed are Adarsh's choices: never clamp them
    # to an invented window/cap (2026-12-23). Only widen the export
    # range so it stays consistent with the chosen duration.
    duration = float(spec["duration_seconds"])
    rng = spec["export"].get("duration_seconds_range") or [duration, duration]
    spec["export"]["duration_seconds_range"] = [
        min(float(rng[0]), duration), max(float(rng[1]), duration)]
    spec["user_overrides"] = {
        "authorized": True,
        "request": (
            "Batch-videos pipeline authorized by Adarsh 2026-12-23: N single-change "
            f"variants per batch from the last video JSON. This variant: {note}"
        ),
        "base_video_id": seed_id,
        "blade_angular_speed_multiplier": speed_mult,
        "split_bounce_multiplier": bounce_mult,
    }
    changed = spec.setdefault("changed_rule_numbers", {})
    if contract.speed_field == "frequency_hz":
        changed["mover_frequency_hz"] = mover["frequency_hz"]
        changed.pop("blade_angular_speed_rad_per_s", None)
    else:
        changed["blade_angular_speed_rad_per_s"] = blade["angular_speed_rad_per_s"]
    changed["split_up_impulse_min_px_per_s"] = split["impulse"]["up_px_per_s"][0]
    changed["split_up_impulse_max_px_per_s"] = split["impulse"]["up_px_per_s"][1]
    changed["split_side_impulse_min_px_per_s"] = split["impulse"]["side_px_per_s"][0]
    changed["split_side_impulse_max_px_per_s"] = split["impulse"]["side_px_per_s"][1]


def _profile(kind: str, **kw: float) -> Callable:
    def apply(spec, rng):
        _blade(spec)["speed_profile"] = {"type": kind, **{k: round(v, 4) for k, v in kw.items()}}
        return {"simulation.sensors[blade].speed_profile": _blade(spec)["speed_profile"]}
    return apply


def _catalog(seed: dict[str, Any]) -> list[Mutation]:
    seed_speed, seed_bounce = _overrides(seed)
    slower = round(seed_speed * 0.62, 4)
    mid = round(seed_speed * 0.8, 4)
    if mid == slower:
        mid = round(slower + 0.5, 2)

    def speed_to(mult):
        def apply(spec, rng):
            _sync_speed_bounce(spec, mult, _overrides(spec)[1], seed["video_id"],
                               f"mover speed {mult:g}x")
            mover = spec["simulation"].get("mover")
            speed_change = ({"mover_frequency_hz": mover["frequency_hz"]}
                            if mover_contract((mover or {}).get(
                                "kind", "radial_sweep")).speed_field == "frequency_hz"
                            else {"angular_speed_rad_per_s":
                                  _blade(spec)["angular_speed_rad_per_s"]})
            return {"blade_angular_speed_multiplier": mult,
                    **speed_change}
        return apply

    def bounce_to(mult):
        def apply(spec, rng):
            _sync_speed_bounce(spec, _overrides(spec)[0], mult, seed["video_id"],
                               f"split bounce {mult:g}x")
            return {"split_bounce_multiplier": mult,
                    "impulse": copy.deepcopy(_split(spec)["impulse"])}
        return apply

    def gravity_y(value):
        def apply(spec, rng):
            spec["simulation"]["gravity"]["y"] = value
            spec["changed_rule_numbers"]["gravity_y_px_per_s2"] = value
            return {"simulation.gravity.y": value}
        return apply

    def material(ball_rest=None, ball_fric=None, chamber_rest=None):
        def apply(spec, rng):
            ent = spec["simulation"]["entities"][0]
            out = {}
            if ball_rest is not None:
                ent["restitution"] = ball_rest
                spec["simulation"]["materials"]["ball"]["restitution"] = ball_rest
                out["ball_restitution"] = ball_rest
            if ball_fric is not None:
                ent["friction"] = ball_fric
                spec["simulation"]["materials"]["ball"]["friction"] = ball_fric
                out["ball_friction"] = ball_fric
            if chamber_rest is not None:
                chamber = spec["simulation"]["colliders"][0]
                chamber["restitution"] = chamber_rest
                spec["simulation"]["materials"]["chamber"]["restitution"] = chamber_rest
                out["chamber_restitution"] = chamber_rest
            return out
        return apply

    def palette(colors, background=None):
        def apply(spec, rng):
            spec["palette"] = list(colors)
            roles = spec["visual_design"]["palette_roles"]
            for role, color in zip(
                    ("primary", "secondary", "accent", "payoff", "supporting_1", "supporting_2"),
                    colors):
                roles[role] = color
            out = {"palette": list(colors)}
            if background:
                spec["background"] = background
                out["background"] = background
            return out
        return apply

    def asset_detail(**detail):
        def apply(spec, rng):
            current = dict(spec["visual_design"].get("asset_detail") or {})
            current.update(detail)
            spec["visual_design"]["asset_detail"] = current
            return {"visual_design.asset_detail": current}
        return apply

    def cooldown(value):
        def apply(spec, rng):
            split = _split(spec)
            split["cooldown_seconds"] = value
            split["conditions"]["cooldown_seconds"] = value
            spec["changed_rule_numbers"]["split_cooldown_seconds"] = value
            return {"split_cooldown_seconds": value}
        return apply

    def fill_threshold(value):
        def apply(spec, rng):
            burst = next(r for r in spec["simulation"]["rules"] if r.get("id") == "burst_rule")
            burst["conditions"]["fill_threshold"] = value
            spec["changed_rule_numbers"]["fill_threshold"] = value
            return {"fill_threshold": value}
        return apply

    catalog = [
        Mutation("sword-slower", "the mover slows down",
                 f"Mover speed {slower:g}x (from {seed_speed:g}x)", speed_to(slower)),
        Mutation("sword-mid", "a steadier mover",
                 f"Mover speed {mid:g}x (from {seed_speed:g}x)", speed_to(mid)),
        Mutation("bounce-strong", "every split launches harder",
                 "Split bounce 1.6x: balls launch faster", bounce_to(1.6)),
        Mutation("bounce-soft", "gentle splits only",
                 "Split bounce 1.01x: softest launches", bounce_to(1.01)),
        Mutation("sword-sine", "the mover breathes",
                 "Non-linear mover: sine speed profile",
                 _profile("sine", amplitude=0.45, period_s=6.0, phase_rad=0.0)),
        Mutation("sword-multi-sine", "two rhythms, one mover",
                 "Non-linear mover: multi-sine speed profile",
                 _profile("multi_sine", amplitude=0.35, period_s=7.0, phase_rad=0.0,
                          amplitude_2=0.25, period_2_s=2.6, phase_2_rad=1.1)),
        Mutation("sword-pulse", "the mover pulses",
                 "Non-linear mover: pulse speed profile",
                 _profile("pulse", amplitude=0.7, period_s=4.0, phase_rad=0.0, sharpness=3.0)),
        Mutation("sword-chirp", "the mover keeps speeding its rhythm",
                 "Non-linear mover: chirp speed profile",
                 _profile("chirp", amplitude=0.55, period_start_s=9.0,
                          period_end_s=2.5, phase_rad=0.0)),
        Mutation("sword-ramp-up", "slow start, wild finish",
                 "Non-linear mover: ramp-up speed profile",
                 _profile("ramp", start_scale=0.45, end_scale=1.6, curve_power=1.6)),
        Mutation("sword-ramp-down", "fast start, calm finish",
                 "Non-linear mover: ramp-down speed profile",
                 _profile("ramp", start_scale=1.35, end_scale=0.65, curve_power=0.7)),
        Mutation("sword-gravity-mild", "gravity pulls the mover",
                 "Gravity-driven mover motion, mild",
                 _profile("gravity_rotor", gravity_gain_rad_per_s2=1.2, damping_per_s=0.8)),
        Mutation("sword-gravity-strong", "the mover falls and swings",
                 "Gravity-driven mover motion, strong",
                 _profile("gravity_rotor", gravity_gain_rad_per_s2=3.2, damping_per_s=0.35)),
        Mutation("gravity-heavy", "heavier gravity",
                 "Ball gravity y=2150 px/s^2", gravity_y(2150)),
        Mutation("gravity-light", "floatier balls",
                 "Ball gravity y=1350 px/s^2", gravity_y(1350)),
        Mutation("ball-bouncier", "bouncier balls",
                 "Ball restitution 0.88", material(ball_rest=0.88)),
        Mutation("ball-slippery", "slippery chamber",
                 "Ball friction 0.05, chamber restitution 0.8",
                 material(ball_fric=0.05, chamber_rest=0.8)),
        Mutation("palette-rotate", "same chamber, new colours",
                 "Generation palette rotated",
                 palette(["#62D8CF", "#FF7A59", "#9A86F5", "#F7E8C3", "#E0A84C", "#3A4352"])),
        Mutation("palette-ember", "ember and ash",
                 "Ember palette on darker background",
                 palette(["#FFE3B3", "#FF9E57", "#FF5D47", "#C73E54", "#7C4DBD", "#2B2D42"],
                         background="#0B0608")),
        Mutation("detail-dial", "more chamber detail",
                 "Asset detail: rivets/ticks/glow up",
                 asset_detail(rivet_count=48, dial_ticks=120, blade_glow=1.5, orb_halo=1.3)),
        Mutation("detail-shards", "bigger burst fragments",
                 "Asset detail: shards/jewel/shock/bronze tint",
                 asset_detail(shard_count=240, blade_jewel_color="#62D8CF",
                              shock_color="#9A86F5", bronze_tint=0.18,
                              bracket_plates=12)),
    ]
    mover = seed.get("simulation", {}).get("mover") or {}
    contract = mover_contract(mover.get("kind", "radial_sweep"))
    if not contract.supports_speed_profile:
        profile_mutations = {
            "sword-sine", "sword-multi-sine", "sword-pulse", "sword-chirp",
            "sword-ramp-up", "sword-ramp-down", "sword-gravity-mild",
            "sword-gravity-strong",
        }
        catalog = [item for item in catalog
                   if item.slug not in profile_mutations]
    if not contract.supports_asset_detail:
        catalog = [item for item in catalog
                   if item.slug not in {"detail-dial", "detail-shards"}]
    return catalog


# Agent-invented ideas slot: append Mutation(...) entries here (or pass
# extra_mutations to generate_variants). Extras run first, then the
# catalog, cycling with parameter scaling if count exceeds the total.
# Any idea must map to a real spec field and keep the invariants below.
EXTRA_IDEAS: list[Mutation] = []


def assert_invariants(spec: dict[str, Any]) -> None:
    sim = spec["simulation"]
    assert sim["initial_entity_count"] == 1, "must start with exactly 1 ball"
    assert sim["initial_position"] == {"x": 540, "y": 960}, "ball drops from dead centre"
    assert sim["initial_velocity_px_per_second"] == {"x": 0, "y": 0}
    blade = _blade(spec)
    assert blade["sensor_only"] is True and blade["collision_response"] == "none"
    split = _split(spec)
    assert split["splits_into"] == 2 and split["blade_passes_through"] is True
    assert split["sustained_contact_force"] is False
    assert spec["on_screen_text"] is bool((spec.get("overlay") or {}).get("enabled"))


def _cycle_scale(spec: dict[str, Any], cycle: int, seed_id: str) -> dict[str, Any]:
    """Scale sword speed for catalog cycles beyond the first.

    Keeps cycled variants distinct: scale down x0.92 per extra cycle,
    or up x1.08 per extra cycle when already slow. No clamping to
    invented bounds; any positive multiplier is valid.
    """
    speed, bounce = _overrides(spec)
    if speed > 1.25:
        scaled = round(speed * (0.92 ** cycle), 4)
    else:
        scaled = round(speed * (1.08 ** cycle), 4)
    if scaled == speed:
        scaled = round(speed + 0.05 * cycle, 4)
    _sync_speed_bounce(spec, scaled, bounce, seed_id,
                       f"catalog cycle {cycle + 1} sword-speed scaling {scaled:g}x")
    return {"catalog_cycle": cycle + 1,
            "cycle_scaled_blade_angular_speed_multiplier": scaled}


def generate_variants(seed_spec: dict[str, Any], date: str, count: int,
                      extra_mutations: list[Mutation] | None = None,
                      mutation_slugs: list[str] | None = None,
                      combine: bool = False) -> list[dict[str, Any]]:
    """Return exactly ``count`` variants [{spec, mutation, changed}].

    Count is always the total created (Adarsh, 2026-12-23).
    ``mutation_slugs`` is a pool to draw from, cycling in the given
    order; empty/None means the full catalog in catalog order.
    ``combine=True`` applies every pool mutation to each JSON instead
    of one mutation per JSON. Cycles beyond the first get slug
    suffixes, title "take" suffixes, and _cycle_scale parameter
    scaling so every variant stays unique and valid.
    """
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError(f"count must be a positive integer, got {count!r}")
    catalog = list(extra_mutations or EXTRA_IDEAS) + _catalog(seed_spec)
    if mutation_slugs:
        by_slug = {m.slug: m for m in catalog}
        unknown = [slug for slug in mutation_slugs if slug not in by_slug]
        if unknown:
            raise ValueError(
                f"unknown mutations: {unknown}; choose from "
                f"{sorted(by_slug)}")
        pool = [by_slug[slug] for slug in
                dict.fromkeys(mutation_slugs)]  # dedupe, keep order
    else:
        pool = catalog
    if combine and not mutation_slugs:
        raise ValueError("combine needs at least one selected mutation")
    rng = random.Random(
        f"batch_videos:{seed_spec['video_id']}:{date}:{count}:"
        f"{','.join(m.slug for m in pool)}:{combine}")
    variants = []
    for index in range(1, count + 1):
        if combine:
            cycle = index - 1
            applied = pool
        else:
            cycle, pos = divmod(index - 1, len(pool))
            applied = [pool[pos]]
        spec = copy.deepcopy(seed_spec)
        changed: dict[str, Any] = {}
        # New radial variants start the blade at 45 deg so first
        # contact is prompt (see sse.mechanics); the seed spec and
        # gear/frequency movers are untouched.
        if apply_radial_blade_start_angle(spec):
            changed["blade_initial_angle_deg"] = _blade(spec)["initial_angle_deg"]
        for mutation in applied:
            changed.update(mutation.apply(spec, rng))
        description = "; ".join(m.description for m in applied)
        if combine:
            slug = "combined-" + "-".join(m.slug for m in applied)
            if len(slug) > 72:
                digest = hashlib.sha256(slug.encode()).hexdigest()[:8]
                slug = slug[:63].rstrip("-") + "-" + digest
            title_hook = applied[0].title_hook
            if len(applied) > 1:
                title_hook += f" + {len(applied) - 1} more changes"
        else:
            slug = applied[0].slug
            title_hook = applied[0].title_hook
        if cycle:
            changed = {**changed, **_cycle_scale(spec, cycle, seed_spec["video_id"])}
            description = f"{description} (cycle {cycle + 1}, sword speed scaled)"
            slug = f"{slug}-r{cycle + 1}"
            title_hook = f"{title_hook} (take {cycle + 1})"
        video_id = f"batch-{date.replace('-', '')}-{index:02d}-{slug}"
        spec["video_id"] = video_id
        spec["output_name"] = f"{video_id}.mp4"
        spec["title"] = f"{title_hook} #Shorts"
        spec["single_variable"] = description
        spec["concept_one_line"] = (
            f"{description}. Batch variant {index} of {count} branched "
            f"from {seed_spec['video_id']}."
        )
        spec["seed"] = rng.randint(1, 40)
        if spec.get("user_overrides", {}).get("base_video_id") != seed_spec["video_id"]:
            speed, bounce = _overrides(spec)
            _sync_speed_bounce(spec, speed, bounce, seed_spec["video_id"],
                               description)
        assert_invariants(spec)
        variants.append({
            "index": index,
            "video_id": video_id,
            "slug": slug,
            "mutations": [m.slug for m in applied],
            "cycle": cycle + 1,
            "combine": combine,
            "title": spec["title"],
            "change": description,
            "changed_parameters": changed,
            "spec": spec,
            "spec_sha256": hashlib.sha256(
                json.dumps(spec, sort_keys=True).encode()).hexdigest(),
        })
    ids = [v["video_id"] for v in variants]
    assert len(set(ids)) == len(ids), "variant ids must be unique"
    hashes = [v["spec_sha256"] for v in variants]
    assert len(set(hashes)) == len(hashes), "variant specs must be distinct"
    return variants
