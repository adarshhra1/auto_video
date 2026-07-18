"""
AI Documentary Studio — Metadata Generator (v2)

Phase 2 improvements:
  - tenacity retry
  - Uses core.utils.parse_json + seconds_to_timestamp
  - Structured logging
  - Fixes dead-code bug (chapters_with_times loop was broken in v1)
  - Cache resume
"""

from __future__ import annotations

import os
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain.schema import HumanMessage, SystemMessage

from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json, seconds_to_timestamp
from director.state import ProjectState, VideoMetadata
from director.persistence import save_json, load_json


METADATA_SYSTEM_PROMPT = """You are a YouTube growth expert and content strategist with
deep knowledge of educational content SEO. You write metadata that maximizes click-through
rate, watch time, and discoverability for educational documentary channels.
Output VALID JSON only — no markdown, no explanation outside the JSON.
"""

METADATA_PROMPT = """Create complete YouTube metadata for a documentary about: {topic}

Documentary title: {script_title}
Chapter timestamps:
{chapters_with_times}

Learning objectives:
{objectives}

Key characters/figures: {characters}
Themes: {themes}

Requirements:
- Title: max 70 characters, include power words (Complete Story, Full History, Epic, etc.)
- Description: 400-600 words, starts with 3-line hook, includes timestamps, ends with strong CTA
  Include relevant emojis (, ️, ️, etc.) tastefully
- Tags: 30-40 tags mixing broad and specific (mix channel-relevant and topic-specific)
- Pinned comment: engaging question that drives discussion

Return JSON:
{{
  "title": "...",
  "description": "Full 400-600 word description with timestamps section",
  "chapters": [
    {{"time": "0:00", "title": "Introduction"}},
    ...
  ],
  "tags": ["tag1", "tag2", ...],
  "category": "Education",
  "thumbnail_prompt": "Detailed DALL-E prompt for thumbnail: dramatic moment, 16:9, face close-up if character-based, high contrast, bold text area on left side",
  "pinned_comment": "Engaging question for discussion",
  "language": "en",
  "made_for_kids": false
}}
"""


@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    return llm.invoke(messages).content.strip()


def run_metadata_generator(state: ProjectState) -> ProjectState:
    log = get_logger("metadata", state.project_dir)
    log.info("metadata_started", topic=state.topic)
    log.start_timer("metadata")

    assert state.script is not None, "Script must be complete before metadata generation"

    project_dir = Path(state.project_dir)
    metadata_path = project_dir / "metadata" / "metadata.json"

    # Resume from cache
    cached = load_json(metadata_path)
    if cached:
        log.info("metadata_resumed_from_cache")
        state.metadata = VideoMetadata(**cached)
        return state

    script = state.script
    research = state.research

    #  Build chapter timecodes (fix for v1 dead-code bug) 
    # Map chapter name → cumulative elapsed seconds at first scene in that chapter
    chapter_elapsed: dict[str, int] = {}
    elapsed = 0
    for scene in script.scenes:
        if scene.chapter not in chapter_elapsed:
            chapter_elapsed[scene.chapter] = elapsed
        elapsed += scene.duration_seconds

    # Build chapter lines for prompt
    chapters_lines = ["0:00 — Introduction (Hook)"]
    for ch in script.chapters:
        if ch in chapter_elapsed:
            ts = seconds_to_timestamp(chapter_elapsed[ch])
            chapters_lines.append(f"{ts} — {ch}")
    chapters_text = "\n".join(chapters_lines)

    objectives = "\n".join(f"  - {o}" for o in script.learning_objectives[:8])
    characters = ", ".join(c.name for c in research.characters[:8]) if research else ""
    themes = ", ".join(research.key_themes) if research else ""

    model = os.getenv("LLM_MODEL", "gpt-4o")
    llm = ChatOpenAI(model=model, temperature=0.7)

    raw = _call_llm(llm, METADATA_SYSTEM_PROMPT, METADATA_PROMPT.format(
        topic=state.topic,
        script_title=script.title,
        chapters_with_times=chapters_text,
        objectives=objectives,
        characters=characters,
        themes=themes,
    ))
    data = parse_json(raw)

    metadata = VideoMetadata(
        title=data.get("title", script.title),
        description=data.get("description", ""),
        chapters=data.get("chapters", []),
        tags=data.get("tags", []),
        category=data.get("category", "Education"),
        thumbnail_prompt=data.get("thumbnail_prompt", ""),
        pinned_comment=data.get("pinned_comment", ""),
        language=data.get("language", "en"),
        made_for_kids=data.get("made_for_kids", False),
    )

    save_json(metadata.model_dump(), metadata_path)
    state.metadata = metadata

    elapsed_ms = log.elapsed_ms("metadata")
    log.info(
        "metadata_complete",
        title=metadata.title,
        tags=len(metadata.tags),
        chapters=len(metadata.chapters),
        duration_ms=elapsed_ms,
    )
    return state
