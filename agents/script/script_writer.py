"""
AI Documentary Studio — Script Writer Agent (v2)

Phase 2 improvements:
  - tenacity retry on LLM call
  - Uses core.utils.parse_json
  - Structured logging
  - Resumes from cache on re-run
"""

from __future__ import annotations

import os
from pathlib import Path

from langchain.schema import HumanMessage, SystemMessage
from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json, get_llm

from director.state import ProjectState, Script, ScriptScene
from director.persistence import save_json, load_json



SCRIPT_SYSTEM_PROMPT = """You are a master storyteller and award-winning documentary screenwriter, famous for writing viral YouTube documentaries (like Kurzgesagt, Johnny Harris, or Vox).
Your sole focus is MAXIMIZING VIEWER RETENTION. You write scripts that are historically accurate, deeply engaging, and absolutely impossible to click away from.

Narration style: fast-paced, punchy, mysterious, authoritative yet conversational.
Scenes must be highly visual. Every single scene must make the viewer want to see what happens next.
Output VALID JSON only — no markdown, no explanation outside the JSON.
Each scene = one visual moment. Scene durations: 5-12s (keep it moving!).
Use <break time="0.5s"/> for dramatic pauses in narration.
Visual notes must be specific enough for an illustrator.
"""

SCRIPT_PROMPT = """Write a highly engaging, high-retention documentary script about: {topic}

Available research:
- THEMES: {themes}
- CHARACTERS: {characters}
- LOCATIONS: {locations}
- TIMELINE: {timeline_summary}

Requirements:
- Total: 5-8 minutes (300-480 seconds total)
- Chapters: 3-5 thematic chapters based on the themes
- Scenes: 2-3 scenes per chapter (~10-15 scenes total)
- Hook: The first 30-45 seconds MUST be an incredibly catchy, high-stakes hook that raises a massive question or sets up an insane premise to guarantee viewer retention.
- Outro: 30 second closing with a satisfying payoff and CTA.
- Scene duration: 5-12 seconds each (fast pacing keeps attention).
- Narration: punchy, mysterious, mind-blowing facts, conversational and authoritative.

Output a single JSON object:
{{
  "topic": "{topic}",
  "title": "Documentary title (compelling, YouTube-ready)",
  "total_duration_seconds": 400,
  "learning_objectives": ["Objective 1", "Objective 2", ...],
  "chapters": ["Chapter 1 Name", "Chapter 2 Name", ...],
  "hook": "Full hook narration text (30-45 seconds worth)",
  "outro": "Full outro text (30 seconds worth)",
  "scenes": [
    {{
      "scene_id": 1,
      "chapter": "Chapter name this scene belongs to",
      "chapter_index": 0,
      "narration": "Exact narration text for this scene. Use <break time='0.5s'/> for pauses.",
      "visual_notes": "Specific visual direction for illustrator",
      "duration_seconds": 10,
      "learning_objective": "What the viewer learns in this scene",
      "suggested_emotion": "awe|tension|sadness|joy|curiosity|reverence|excitement",
      "characters_visible": ["Character Name"],
      "location": "Location name"
    }}
  ]
}}
"""


@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    response = llm.invoke(messages)
    return response.content.strip()


def run_script_writer(state: ProjectState) -> ProjectState:
    log = get_logger("script", state.project_dir)
    log.info("script_started", topic=state.topic)
    log.start_timer("script")

    assert state.research is not None, "Research must be complete before script writing"

    project_dir = Path(state.project_dir)
    script_path = project_dir / "script" / "script.json"

    # Resume: reload from cache
    cached = load_json(script_path)
    if cached:
        log.info("script_resumed_from_cache")
        scenes = [ScriptScene(**s) for s in cached.get("scenes", [])]
        script = Script(
            topic=cached.get("topic", state.topic),
            title=cached.get("title", ""),
            total_duration_seconds=cached.get("total_duration_seconds", 0),
            learning_objectives=cached.get("learning_objectives", []),
            chapters=cached.get("chapters", []),
            scenes=scenes,
            hook=cached.get("hook", ""),
            outro=cached.get("outro", ""),
        )
        state.script = script
        return state

    r = state.research
    llm = get_llm(temperature=0.7, max_tokens=16000)


    # Build condensed research summaries to fit in context window
    themes_text = "\n".join(f"  - {t}" for t in r.key_themes)
    chars_text = "\n".join(
        f"  - {c.name} ({c.role}): {c.description[:100]}"
        for c in r.characters[:15]
    )
    locs_text = "\n".join(
        f"  - {l.name}: {l.description[:80]}"
        for l in r.locations[:10]
    )
    timeline_text = "\n".join(
        f"  - [{e.period}] {e.event}: {e.description[:80]}"
        for e in r.timeline[:15]
    )

    prompt = SCRIPT_PROMPT.format(
        topic=state.topic,
        themes=themes_text,
        characters=chars_text,
        locations=locs_text,
        timeline_summary=timeline_text,
    )

    log.info("script_llm_call", model=os.getenv("LLM_MODEL", "gemini-3.5-flash"), max_tokens=16000)
    raw = _call_llm(llm, SCRIPT_SYSTEM_PROMPT, prompt)
    
    # Save raw debug file
    debug_log_dir = Path(state.project_dir) / "logs"
    debug_log_dir.mkdir(parents=True, exist_ok=True)
    with open(debug_log_dir / "raw_script_debug.txt", "w") as f:
        f.write(raw)
        
    data = parse_json(raw)

    scenes = [ScriptScene(**s) for s in data.get("scenes", [])]
    total_dur = data.get("total_duration_seconds", 0)
    if total_dur == 0:
        total_dur = sum(s.duration_seconds for s in scenes)

    script = Script(
        topic=data.get("topic", state.topic),
        title=data.get("title", f"The Complete Story of {state.topic}"),
        total_duration_seconds=total_dur,
        learning_objectives=data.get("learning_objectives", []),
        chapters=data.get("chapters", []),
        scenes=scenes,
        hook=data.get("hook", ""),
        outro=data.get("outro", ""),
    )

    save_json(script.model_dump(), script_path)
    state.script = script

    elapsed = log.elapsed_ms("script")
    log.info(
        "script_complete",
        title=script.title,
        scenes=len(scenes),
        chapters=len(script.chapters),
        duration_min=round(total_dur / 60, 1),
        duration_ms=elapsed,
    )
    return state
