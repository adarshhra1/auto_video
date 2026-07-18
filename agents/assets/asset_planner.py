"""
AI Documentary Studio — Asset Planner (v2)

Phase 2 improvements:
  - tenacity retry
  - Uses core.utils.parse_json
  - Structured logging
  - Cache resume
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain.schema import HumanMessage, SystemMessage

from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json
from director.state import Asset, AssetManifest, AssetType, ProjectState
from director.persistence import save_json, load_json


ASSET_SYSTEM_PROMPT = """You are a production art director building the asset library
for an animated documentary. You create clear, actionable specifications for every
visual element needed.
Output VALID JSON only.
"""

ASSET_PROMPT = """Build the complete asset library for a documentary about: {topic}
Art style: {art_style}

Here are all assets referenced across all storyboard scenes:
CHARACTERS/PROPS: {assets_summary}
BACKGROUNDS: {backgrounds_summary}

Rules:
1. DEDUPLICATE — if "Krishna" appears in 30 scenes, create ONE Krishna asset entry
2. Every character needs a FULL BODY illustration prompt (for cut-out animation)
3. Every background needs a LANDSCAPE illustration prompt
4. Be specific in prompts — "blue-skinned deity with peacock feather crown" not "Krishna"
5. Characters should be illustrated against transparent background (for layering)

Return a JSON array:
[
  {{
    "asset_id": "unique_snake_case_identifier",
    "name": "Human-readable name",
    "asset_type": "character|background|prop|weapon|animal|map|icon|effect|ui_overlay",
    "description": "What this asset looks like in detail",
    "illustration_prompt": "Complete DALL-E/SD prompt: [art style]. [Character/scene description]. [Specific visual details]. [Lighting]. [Composition].",
    "scenes_used_in": [1, 2, 5, 12],
    "tags": ["relevant", "searchable", "tags"]
  }},
  ...
]
"""


@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    return llm.invoke(messages).content.strip()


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

    # Collect all assets and backgrounds across storyboard scenes
    asset_scenes: dict[str, list[int]] = defaultdict(list)
    background_scenes: dict[str, list[int]] = defaultdict(list)

    for scene in state.storyboard:
        for asset_name in scene.assets:
            if asset_name.strip():
                asset_scenes[asset_name.strip()].append(scene.scene)
        if scene.background.strip():
            background_scenes[scene.background.strip()].append(scene.scene)

    assets_summary = json.dumps(
        {k: v[:5] for k, v in list(asset_scenes.items())[:50]},
        indent=2,
    )
    backgrounds_summary = json.dumps(
        {k: v[:5] for k, v in list(background_scenes.items())[:30]},
        indent=2,
    )

    model = os.getenv("LLM_MODEL", "gpt-4o")
    llm = ChatOpenAI(model=model, temperature=0.3, max_tokens=8000)

    log.info("assets_llm_call", unique_assets=len(asset_scenes), unique_backgrounds=len(background_scenes))
    raw = _call_llm(llm, ASSET_SYSTEM_PROMPT, ASSET_PROMPT.format(
        topic=state.topic,
        art_style=state.style_bible.art_style,
        assets_summary=assets_summary,
        backgrounds_summary=backgrounds_summary,
    ))
    items = parse_json(raw)

    assets: list[Asset] = []
    for item in items:
        try:
            # Validate asset_type
            asset_type_raw = item.get("asset_type", "prop").lower()
            try:
                asset_type = AssetType(asset_type_raw)
            except ValueError:
                asset_type = AssetType.PROP

            assets.append(Asset(
                asset_id=item.get("asset_id", f"asset_{len(assets):03d}"),
                name=item.get("name", "Unknown"),
                asset_type=asset_type,
                description=item.get("description", ""),
                illustration_prompt=item.get("illustration_prompt", ""),
                scenes_used_in=item.get("scenes_used_in", []),
                tags=item.get("tags", []),
            ))
        except Exception as e:
            log.error("asset_parse_error", error=str(e), item=str(item)[:100])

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
        type_counts[a.asset_type] += 1

    elapsed = log.elapsed_ms("assets")
    log.info("assets_complete", total=len(assets), by_type=dict(type_counts), duration_ms=elapsed)
    return state
