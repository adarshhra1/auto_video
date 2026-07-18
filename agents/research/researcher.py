"""
AI Documentary Studio — Research Agent (v2)

Phase 2 improvements:
  - All 6 LLM calls wrapped with tenacity retry
  - Parallelized with concurrent.futures (3x faster)
  - Uses core.utils.parse_json (no more duplication)
  - Structured logging via core.logging
  - Reloads existing JSON files on resume (avoids regeneration)
"""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain.schema import HumanMessage, SystemMessage

from core.logging import get_logger
from core.retry import retry_llm
from core.utils import parse_json
from director.state import (
    BibliographyEntry,
    Character,
    GlossaryTerm,
    Location,
    ProjectState,
    ResearchKnowledgeBase,
    TimelineEvent,
)
from director.persistence import save_json, load_json


# 
# Prompts
# 

RESEARCH_SYSTEM_PROMPT = """You are a world-class research historian and documentary producer.
Your job is to produce a comprehensive, factually accurate knowledge base for an educational
YouTube documentary. You prioritize accuracy, nuance, and engaging storytelling.

Always output VALID JSON only — no markdown, no explanation outside the JSON.
Cross-reference facts before including them.
"""

TIMELINE_PROMPT = """Research the topic: {topic}

Produce a detailed timeline of the most important events, covering:
- Historical/mythological period
- Key turning points
- Cultural significance

Return a JSON array of timeline events:
[
  {{
    "period": "approximate date or era",
    "event": "event name",
    "description": "2-3 sentence description",
    "significance": "why this matters to the overall story",
    "sources": ["source 1", "source 2"]
  }},
  ...
]

Include 10-20 events ordered chronologically. Be historically accurate.
"""

CHARACTERS_PROMPT = """For the topic: {topic}

Identify all major characters (people, deities, rulers, heroes, villains, supporting cast).

Return a JSON array:
[
  {{
    "name": "Full name",
    "aliases": ["alternative names"],
    "description": "Who this person/deity is",
    "role": "protagonist|antagonist|supporting|deity|ruler",
    "physical_description": "Appearance for illustration purposes — be specific about clothing, weapons, colors",
    "personality": "Key personality traits",
    "relationships": {{"Character Name": "relationship type"}}
  }},
  ...
]

Include all characters who appear in the story. Be specific and accurate.
"""

LOCATIONS_PROMPT = """For the topic: {topic}

Identify all major locations that appear in the narrative (kingdoms, cities, battlefields,
sacred sites, geographic features).

Return a JSON array:
[
  {{
    "name": "Location name",
    "description": "What this place is and its role in the story",
    "historical_period": "When this place was relevant",
    "visual_notes": "How to depict this visually for animation — lighting, color, atmosphere"
  }},
  ...
]
"""

GLOSSARY_PROMPT = """For the topic: {topic}

Create a glossary of important terms that a general audience might not know:
Sanskrit words, historical titles, religious concepts, geographic terms, etc.

Return a JSON array:
[
  {{
    "term": "The term",
    "definition": "Clear definition for a general audience",
    "pronunciation": "phonetic pronunciation",
    "category": "Sanskrit|title|concept|geographic|religious"
  }},
  ...
]

Include 20-40 terms.
"""

BIBLIOGRAPHY_PROMPT = """For the topic: {topic}

List the key scholarly sources, scriptures, and references a documentary
about this topic should draw from.

Return a JSON array:
[
  {{
    "title": "Title",
    "author": "Author name",
    "source_type": "book|scripture|article|website",
    "url": "URL if applicable",
    "notes": "Why this source is important"
  }},
  ...
]

Include 10-15 authoritative sources.
"""

KEY_THEMES_PROMPT = """For the topic: {topic}

Identify the 5-8 core thematic threads that run through this subject.
These will become chapter themes in the documentary.

Return a JSON array of strings, each being a theme title:
["Theme 1", "Theme 2", ...]
"""


# 
# LLM call helper
# 

@retry_llm
def _call_llm(llm: ChatOpenAI, system: str, human: str) -> str:
    messages = [SystemMessage(content=system), HumanMessage(content=human)]
    response = llm.invoke(messages)
    return response.content.strip()


# 
# Individual research tasks
# 

def _research_timeline(llm: ChatOpenAI, topic: str) -> list[TimelineEvent]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, TIMELINE_PROMPT.format(topic=topic))
    return [TimelineEvent(**item) for item in parse_json(raw)]


def _research_characters(llm: ChatOpenAI, topic: str) -> list[Character]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, CHARACTERS_PROMPT.format(topic=topic))
    return [Character(**item) for item in parse_json(raw)]


def _research_locations(llm: ChatOpenAI, topic: str) -> list[Location]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, LOCATIONS_PROMPT.format(topic=topic))
    return [Location(**item) for item in parse_json(raw)]


def _research_glossary(llm: ChatOpenAI, topic: str) -> list[GlossaryTerm]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, GLOSSARY_PROMPT.format(topic=topic))
    return [GlossaryTerm(**item) for item in parse_json(raw)]


def _research_bibliography(llm: ChatOpenAI, topic: str) -> list[BibliographyEntry]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, BIBLIOGRAPHY_PROMPT.format(topic=topic))
    return [BibliographyEntry(**item) for item in parse_json(raw)]


def _research_themes(llm: ChatOpenAI, topic: str) -> list[str]:
    raw = _call_llm(llm, RESEARCH_SYSTEM_PROMPT, KEY_THEMES_PROMPT.format(topic=topic))
    data = parse_json(raw)
    return data if isinstance(data, list) else []


# 
# Main entry point
# 

def run_research(state: ProjectState) -> ProjectState:
    """
    Run the Research Agent.
    Phase 2: parallel execution of all 6 LLM calls (3x faster).
    On resume, reloads existing JSON files instead of regenerating.
    """
    log = get_logger("research", state.project_dir)
    log.info("research_started", topic=state.topic)
    log.start_timer("research")

    model = os.getenv("LLM_MODEL", "gpt-4o")
    llm = ChatOpenAI(model=model, temperature=0.3)
    topic = state.topic
    project_dir = Path(state.project_dir)
    research_dir = project_dir / "research"

    # Granular Resume: reload only what already exists
    existing_files = {
        "timeline": research_dir / "timeline.json",
        "characters": research_dir / "characters.json",
        "locations": research_dir / "locations.json",
        "glossary": research_dir / "glossary.json",
        "bibliography": research_dir / "bibliography.json",
        "themes": research_dir / "themes.json",
    }
    
    preloaded = {}
    for k, v in existing_files.items():
        data = load_json(v)
        if data:
            preloaded[k] = data
            log.info("research_stage_loaded_from_cache", task=k)

    # Parallel LLM calls only for missing sub-stages
    all_tasks = {
        "timeline":    lambda: _research_timeline(llm, topic),
        "characters":  lambda: _research_characters(llm, topic),
        "locations":   lambda: _research_locations(llm, topic),
        "glossary":    lambda: _research_glossary(llm, topic),
        "bibliography": lambda: _research_bibliography(llm, topic),
        "themes":      lambda: _research_themes(llm, topic),
    }

    tasks_to_run = {k: v for k, v in all_tasks.items() if k not in preloaded}
    results = preloaded.copy()

    if tasks_to_run:
        log.info("research_parallel_start", tasks=list(tasks_to_run.keys()))
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(fn): name for name, fn in tasks_to_run.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    res = future.result()
                    results[name] = res
                    log.info("research_task_done", task=name)

                    # Save to disk immediately on success
                    path = existing_files[name]
                    if isinstance(res, list) and len(res) > 0 and hasattr(res[0], "model_dump"):
                        save_json([item.model_dump() for item in res], path)
                    else:
                        save_json(res, path)
                except Exception as e:
                    log.error("research_task_failed", task=name, error=str(e))
                    raise

    # Convert results (handles both raw loaded dicts and Pydantic models)
    timeline = [
        e if isinstance(e, TimelineEvent) else TimelineEvent(**e)
        for e in results["timeline"]
    ]
    characters = [
        c if isinstance(c, Character) else Character(**c)
        for c in results["characters"]
    ]
    locations = [
        l if isinstance(l, Location) else Location(**l)
        for l in results["locations"]
    ]
    glossary = [
        g if isinstance(g, GlossaryTerm) else GlossaryTerm(**g)
        for g in results["glossary"]
    ]
    bibliography = [
        b if isinstance(b, BibliographyEntry) else BibliographyEntry(**b)
        for b in results["bibliography"]
    ]
    themes = results["themes"]


    kb = ResearchKnowledgeBase(
        topic=topic,
        timeline=timeline,
        characters=characters,
        locations=locations,
        glossary=glossary,
        bibliography=bibliography,
        key_themes=themes,
    )
    state.research = kb

    elapsed = log.elapsed_ms("research")
    log.info(
        "research_complete",
        timeline=len(timeline),
        characters=len(characters),
        locations=len(locations),
        themes=len(themes),
        duration_ms=elapsed,
    )
    return state
