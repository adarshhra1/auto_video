"""
AI Documentary Studio — Style Agent (v2)

Phase 2 improvements:
  - tenacity retry
  - Uses core.utils.parse_json
  - Structured logging
  - Cache resume
"""

from __future__ import annotations

import os
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain.schema import HumanMessage, SystemMessage

from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json
from director.state import ColorPalette, ProjectState, StyleBible
from director.persistence import save_json, load_json


STYLE_SYSTEM_PROMPT = """You are a senior visual development artist and creative director
for an educational documentary animation studio. You define the complete visual language
for the production.
Output VALID JSON only — no markdown, no explanation outside the JSON.
Be specific, artistic, and consistent. Every detail should serve the story.
"""

STYLE_PROMPT = """Create a complete Style Bible for a documentary about: {topic}

Thematic context: {themes}
Historical period: {period_hint}

Consider:
- The cultural, historical, and emotional tone of the subject
- Colors that evoke the correct historical period and geography
- An art style that balances authenticity with visual engagement for YouTube

For ancient India topics: warm ochres, deep reds, gold accents, indigo blues
For medieval European topics: dark stone greys, crimson, heraldic gold
For Greek/Roman topics: white marble, azure blues, terracotta reds

Return a JSON object:
{{
  "line_thickness": "description of line quality",
  "palette": {{
    "primary": "#hex",
    "secondary": "#hex",
    "accent": "#hex",
    "highlight": "#hex",
    "background": "#hex",
    "text": "#hex",
    "shadow": "#hex"
  }},
  "typography": "Font choices and usage rules",
  "shadow_rules": "How shadows are rendered",
  "character_proportions": "Character design proportions",
  "camera_rules": "Camera movement guidelines",
  "transition_rules": "Scene transition rules",
  "motion_language": "Animation movement style",
  "art_style": "1-2 sentence art style description that will be prepended to EVERY illustration prompt"
}}
"""


@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    return llm.invoke(messages).content.strip()


def run_style_agent(state: ProjectState) -> ProjectState:
    log = get_logger("style", state.project_dir)
    log.info("style_started", topic=state.topic)
    log.start_timer("style")

    project_dir = Path(state.project_dir)
    style_path = project_dir / "style" / "style_bible.json"

    # Resume from cache
    cached = load_json(style_path)
    if cached:
        log.info("style_resumed_from_cache")
        palette = ColorPalette(**cached.get("palette", {}))
        sb_data = {k: v for k, v in cached.items() if k != "palette"}
        state.style_bible = StyleBible(palette=palette, **sb_data)
        return state

    r = state.research
    themes = ", ".join(r.key_themes[:5]) if r and r.key_themes else "Historical narrative"
    period_hint = r.timeline[0].period if r and r.timeline else "ancient times"

    model = os.getenv("LLM_MODEL", "gpt-4o")
    llm = ChatOpenAI(model=model, temperature=0.8)

    raw = _call_llm(llm, STYLE_SYSTEM_PROMPT, STYLE_PROMPT.format(
        topic=state.topic,
        themes=themes,
        period_hint=period_hint,
    ))
    data = parse_json(raw)

    palette_data = data.pop("palette", {})
    palette = ColorPalette(**{k: v for k, v in palette_data.items() if k in ColorPalette.model_fields})
    style_bible = StyleBible(palette=palette, **{k: v for k, v in data.items() if k in StyleBible.model_fields})

    save_json(style_bible.model_dump(), style_path)
    state.style_bible = style_bible

    elapsed = log.elapsed_ms("style")
    log.info("style_complete", art_style=style_bible.art_style[:60], duration_ms=elapsed)
    return state
