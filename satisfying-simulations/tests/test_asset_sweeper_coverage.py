"""Asset sweeper coverage: kept assets must keep splitting balls.

Rule (2026-12-23): a usable asset needs a rotating/orbiting sweeper
guaranteeing repeated contact across the chamber -- a full-disc
radial sweep, or an orbiting gear ball whose annulus settled balls
keep crossing. Assets without one are archived (kept on disk,
excluded from picker/duplicate/register/materialize/new specs,
showcase entries rejected).

Mechanic validation only (no payoff pass/fail for videos): each
kept asset's showcase spec is simulated headless with music
disabled (music calm->chaos envelope changes mover speed; geometry
is what is under test), 3 seeds, 24 s or until burst. Assert first
split <= 3 s, ball growth, and no no-split stall > 6 s while below
the fill threshold.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

KEPT_ASSET_IDS = {
    "astrolabe-reliquary", "spiked-ball-arena",
}
ARCHIVED_ASSET_IDS = {
    "orbiting-cutter", "escape-square-arena",
    "escape-concentric-rings", "bottom-hammer", "bounce-tower-disc",
    "domino-chain-reaction", "spring-plunger", "side-press",
    "neon-race-tracks", "break-glass-chamber",
    "molten-glass-kiln", "spiked-robot-arena",
    "bounce-duplicate-circle", "rotating-barrier-powers",
    "versus-split-arenas", "grow-on-collision-orbs",
    "crash-counter-chamber", "last-ball-standing-arena",
    "rainbow-spike-rim", "splitter-funnel-chamber",
    "sword-crowd-arena",
}
DURATION_S = 24.0
SEED_OFFSETS = (0, 101, 202)


def _index_assets() -> list[dict]:
    index = json.loads(
        (ROOT / "assets" / "index.json").read_text(encoding="utf-8"))
    return index["assets"]


def _showcase_spec(asset_id: str) -> dict:
    candidates = sorted(
        (ROOT / "batch_videos" / "batches").glob(
            f"*/specs/asset-showcase-{asset_id}.json"))
    if not candidates:
        pytest.skip(f"no showcase spec for {asset_id}")
    return json.loads(candidates[-1].read_text(encoding="utf-8"))


def test_index_kept_and_archived_statuses():
    by_id = {a["asset_id"]: a for a in _index_assets()}
    registered = {aid for aid, a in by_id.items()
                  if a.get("status") == "registered"}
    archived = {aid for aid, a in by_id.items()
                if a.get("status") == "archived"}
    assert registered == KEPT_ASSET_IDS
    assert archived == ARCHIVED_ASSET_IDS
    for aid in ARCHIVED_ASSET_IDS:
        assert by_id[aid].get("archived_reason"), aid
        meta = json.loads(
            (ROOT / "assets" / "themes" / aid / "asset.json")
            .read_text(encoding="utf-8"))
        assert meta["status"] == "archived", aid
        assert meta.get("archived_reason"), aid


def test_archived_assets_refused_for_new_work():
    from sse.assets import AssetError, assert_asset_usable, load_asset

    for aid in sorted(ARCHIVED_ASSET_IDS):
        with pytest.raises(AssetError, match="archived"):
            assert_asset_usable(load_asset(aid))


@pytest.mark.parametrize("asset_id", sorted(KEPT_ASSET_IDS))
def test_kept_asset_sweeper_keeps_splitting(asset_id):
    from sse.simulation.engine import SwordSplitterEngine

    base = _showcase_spec(asset_id)
    for offset in SEED_OFFSETS:
        spec = copy.deepcopy(base)
        if isinstance(spec.get("music"), dict):
            spec["music"]["enabled"] = False
        seed = int(spec["seed"]) + offset
        engine = SwordSplitterEngine(spec, seed=seed)
        counts: dict[int, int] = {}
        while not engine.finished and engine.time_s < DURATION_S - 1e-9:
            engine.advance_to_time(
                min(DURATION_S, engine.time_s + 0.5))
            for mark in (5, 10, 20):
                if mark not in counts and engine.time_s >= mark:
                    counts[mark] = engine.entity_count
        split_times = [
            event["time_s"] for event in engine.event_log.events
            if event["type"] == "split" and event.get("accepted")]
        label = f"{asset_id} seed={seed}"
        assert split_times, f"{label}: no splits in {DURATION_S}s"
        assert split_times[0] <= 3.0, (
            f"{label}: first split at {split_times[0]:.2f}s > 3s")
        assert counts.get(20, 0) > counts.get(10, 0) >= 2, (
            f"{label}: no growth, counts={counts}")
        assert engine.entity_count >= 32, (
            f"{label}: final count {engine.entity_count} < 32")
        # Max no-split stall before burst/fill (fill threshold is
        # far above the counts reached here, so the whole run
        # counts; tail runs to burst or the 24 s cap).
        end = engine.burst_time or DURATION_S
        gaps = [split_times[0]]
        gaps += [b - a for a, b in zip(split_times, split_times[1:])]
        gaps.append(end - split_times[-1])
        assert max(gaps) <= 6.0, (
            f"{label}: max no-split stall {max(gaps):.2f}s > 6s")
