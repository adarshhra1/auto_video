"""
AI Documentary Studio — Asset Planner (v2)

Programmatically maps all storyboard scene assets and backgrounds to the manifest.
- Eliminates LLM-based planning calls to avoid token truncation or parser failures.
- Ensures 100% exact name matching between the storyboard scenes and the manifest.
- Configures background scene descriptions as direct establishing image prompts.
- Fuzzy classifies characters and props dynamically to build a complete asset library.
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from core.utils import slugify
from core.logging import get_logger
from director.state import Asset, AssetManifest, AssetType, ProjectState
from director.persistence import save_json, load_json


def run_asset_planner(state: ProjectState) -> ProjectState:
    log = get_logger("assets", state.project_dir)
    log.info("assets_started", topic=state.topic)
    log.start_timer("assets")

    assert state.storyboard, "Storyboard must be complete before asset planning"

    project_dir = Path(state.project_dir)
    manifest_path = project_dir / "assets" / "asset_manifest.json"

    # Resume from cache
    cached = load_json(manifest_path)
    if cached:
        log.info("assets_resumed_from_cache")
        assets = [Asset(**a) for a in cached.get("assets", [])]
        state.asset_manifest = AssetManifest(
            topic=state.topic,
            assets=assets,
            total_unique_assets=len(assets),
        )
        return state

    assets: list[Asset] = []
    seen_asset_ids: set[str] = set()

    prop_keywords = [
        "press", "liquid", "vessels", "beans", "bar", "vat", "cup",
        "label", "rays", "sunlight", "table", "chair", "bed", "coin", "gold",
        "beans", "cacao", "pod", "vessel", "urn", "mug", "paper", "book", "scroll"
    ]

    for scene in state.storyboard:
        # 1. Process scene background as a unique background asset
        bg_name = scene.background.strip()
        if bg_name:
            bg_id = f"bg_scene_{scene.scene:03d}"
            assets.append(Asset(
                asset_id=bg_id,
                name=bg_name,
                asset_type=AssetType.BACKGROUND,
                description=f"Establishing background for Chapter {scene.chapter}, Scene {scene.scene}",
                illustration_prompt=bg_name,
                scenes_used_in=[scene.scene],
                tags=["background", f"chapter_{scene.chapter}"]
            ))

        # 2. Process scene characters and props
        for raw_asset_name in scene.assets:
            asset_name = raw_asset_name.strip()
            if not asset_name:
                continue

            asset_id = slugify(asset_name).replace("-", "_")
            
            # Simple keyword-based prop vs character classification
            if any(k in asset_name.lower() for k in prop_keywords):
                asset_type = AssetType.PROP
                desc = f"Visual prop: {asset_name}"
                prompt = f"{asset_name}, high-quality close-up prop"
            else:
                asset_type = AssetType.CHARACTER
                desc = f"Character figure: {asset_name}"
                prompt = f"{asset_name}, full body cartoon vector character"

            # Check if asset already exists to append scene reference
            existing = next((a for a in assets if a.asset_id == asset_id), None)
            if existing:
                if scene.scene not in existing.scenes_used_in:
                    existing.scenes_used_in.append(scene.scene)
            else:
                assets.append(Asset(
                    asset_id=asset_id,
                    name=asset_name,
                    asset_type=asset_type,
                    description=desc,
                    illustration_prompt=prompt,
                    scenes_used_in=[scene.scene],
                    tags=[asset_type.value]
                ))

    manifest = AssetManifest(
        topic=state.topic,
        assets=assets,
        total_unique_assets=len(assets),
    )

    save_json(manifest.model_dump(), manifest_path)
    state.asset_manifest = manifest

    # Type breakdown logging
    type_counts: dict[str, int] = defaultdict(int)
    for a in assets:
        type_counts[a.asset_type.value] += 1

    elapsed = log.elapsed_ms("assets")
    log.info("assets_complete", total=len(assets), by_type=dict(type_counts), duration_ms=elapsed)
    return state
