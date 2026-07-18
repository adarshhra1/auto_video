"""
AI Documentary Studio — Storyboard Generator (v2)

Phase 2 improvements:
  - tenacity retry on each batch
  - Uses core.utils.parse_json
  - Structured logging with per-batch timing
  - Resumes from cached storyboard.json
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain.schema import HumanMessage, SystemMessage

from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json
from director.state import ProjectState, StoryboardScene
from director.persistence import save_json, load_json


STORYBOARD_SYSTEM_PROMPT = """You are a master animation director and storyboard artist.
Turn narration scripts into precise visual directions for an animation team.
Output VALID JSON only. Be specific and visual. Every scene must be drawable.
"""

STORYBOARD_BATCH_PROMPT = """Convert these script scenes into storyboard scenes.

Art style: {art_style}
Camera rules: {camera_rules}
Motion language: {motion_language}

Script scenes (JSON):
{scenes_json}

For EACH scene, produce a storyboard entry. Return a JSON array (same number of elements):
[
  {{
    "scene": <scene_id>,
    "chapter": "<chapter name>",
    "duration": <seconds>,
    "camera": "slow zoom|pan left|pan right|static wide|close up|tilt up|tilt down|dolly in|dolly out|overhead",
    "emotion": "<dominant emotion>",
    "assets": ["Character or prop name as they appear in scene"],
    "background": "Background scene description",
    "voice": "Exact narration text",
    "music": "epic swell|low tension|peaceful ambient|melancholic strings|triumphant|spiritual devotional|battle drums|silence|mysterious|joyful",
    "sfx_cues": ["battle", "wind", "fire", "river", "horse", "crowd", "temple", "paper", "thunder", "birds", "drums"],
    "transition_in": "crossfade|wipe left|wipe right|dissolve|cut|iris wipe",
    "transition_out": "crossfade|wipe left|wipe right|dissolve|cut|iris wipe",
    "illustration_prompt": "Full DALL-E/Stable Diffusion prompt: art style + characters + setting + lighting + composition. Be very specific."
  }}
]
"""


@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    return llm.invoke(messages).content.strip()


def _storyboard_batch(
    llm: ChatOpenAI,
    scenes_batch: list,
    style_bible,
) -> list[StoryboardScene]:
    scenes_json = json.dumps(
        [s.model_dump() for s in scenes_batch],
        ensure_ascii=False,
        indent=2,
    )
    prompt = STORYBOARD_BATCH_PROMPT.format(
        art_style=style_bible.art_style,
        camera_rules=style_bible.camera_rules,
        motion_language=style_bible.motion_language,
        scenes_json=scenes_json,
    )
    raw = _call_llm(llm, STORYBOARD_SYSTEM_PROMPT, prompt)
    items = parse_json(raw)
    results = []
    for i, item in enumerate(items):
        try:
            results.append(StoryboardScene(**item))
        except Exception:
            # Fallback for individual malformed item in a successful parsed response
            orig = scenes_batch[i]
            results.append(StoryboardScene(
                scene=orig.scene_id,
                chapter=orig.chapter,
                duration=orig.duration_seconds,
                camera="static wide",
                emotion=orig.suggested_emotion,
                assets=orig.characters_visible,
                background=orig.location or "Ancient setting",
                voice=orig.narration,
                music="peaceful ambient",
                sfx_cues=[],
                illustration_prompt=f"{style_bible.art_style}. {orig.visual_notes}",
            ))
    return results


def _storyboard_batch_robust(
    llm: ChatOpenAI,
    scenes_batch: list,
    style_bible,
    log,
) -> list[StoryboardScene]:
    """
    Generate storyboard scenes for a batch of scenes.
    Recursively splits the batch in half if it fails, only using fallback defaults
    for individual scenes if a single-item batch fails.
    """
    if not scenes_batch:
        return []

    try:
        return _storyboard_batch(llm, scenes_batch, style_bible)
    except Exception as e:
        batch_size = len(scenes_batch)
        log.warning(
            "storyboard_batch_failed_subdividing",
            batch_size=batch_size,
            error=str(e),
        )
        if batch_size > 1:
            mid = batch_size // 2
            left = _storyboard_batch_robust(llm, scenes_batch[:mid], style_bible, log)
            right = _storyboard_batch_robust(llm, scenes_batch[mid:], style_bible, log)
            return left + right
        else:
            # Fallback for a single scene that failed
            orig = scenes_batch[0]
            log.error("storyboard_scene_fallback", scene_id=orig.scene_id)
            return [StoryboardScene(
                scene=orig.scene_id,
                chapter=orig.chapter,
                duration=orig.duration_seconds,
                camera="static wide",
                emotion=orig.suggested_emotion,
                assets=orig.characters_visible,
                background=orig.location or "Ancient setting",
                voice=orig.narration,
                music="peaceful ambient",
                sfx_cues=[],
                illustration_prompt=f"{style_bible.art_style}. {orig.visual_notes}",
            )]


def run_storyboard_generator(state: ProjectState) -> ProjectState:
    log = get_logger("storyboard", state.project_dir)
    log.info("storyboard_started", topic=state.topic)
    log.start_timer("storyboard")

    assert state.script is not None, "Script must be complete before storyboard generation"

    project_dir = Path(state.project_dir)
    sb_path = project_dir / "storyboard" / "storyboard.json"

    # Resume from cache
    cached = load_json(sb_path)
    if cached:
        log.info("storyboard_resumed_from_cache", scenes=len(cached))
        state.storyboard = [StoryboardScene(**s) for s in cached]
        return state

    model = os.getenv("LLM_MODEL", "gpt-4o")
    llm = ChatOpenAI(model=model, temperature=0.6, max_tokens=8000)

    scenes = state.script.scenes
    batch_size = 10
    all_storyboard: list[StoryboardScene] = []

    log.info("storyboard_batches", total_scenes=len(scenes), batch_size=batch_size)

    for i in range(0, len(scenes), batch_size):
        batch = scenes[i: i + batch_size]
        batch_num = i // batch_size + 1
        log.info("storyboard_batch_start", batch=batch_num, scenes=len(batch))
        log.start_timer(f"batch_{batch_num}")
        
        result = _storyboard_batch_robust(llm, batch, state.style_bible, log)
        all_storyboard.extend(result)
        log.info("storyboard_batch_done", batch=batch_num, duration_ms=log.elapsed_ms(f"batch_{batch_num}"))

    # Save individual scene files
    scenes_dir = project_dir / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)
    for sb_scene in all_storyboard:
        save_json(sb_scene.model_dump(), scenes_dir / f"scene_{sb_scene.scene:03d}.json")

    # Save full storyboard
    save_json([s.model_dump() for s in all_storyboard], sb_path)
    state.storyboard = all_storyboard

    elapsed = log.elapsed_ms("storyboard")
    log.info("storyboard_complete", scenes=len(all_storyboard), duration_ms=elapsed)
    return state

