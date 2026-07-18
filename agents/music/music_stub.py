"""
AI Documentary Studio — Music Stub (Phase 3)

Placeholder for Suno / licensed loop music generation.

Wire in Phase 3:
    - Suno API for AI music generation per chapter
    - Licensed royalty-free loop library
    - Audio ducking: lower music under narration (-12dB)
    - Intelligent looping to fill scene duration
"""

from __future__ import annotations

from pathlib import Path
from rich.console import Console
from director.state import ProjectState

console = Console()

# Unique music moods detected across storyboard
MUSIC_MOOD_MAP = {
    "epic swell": "Orchestral epic, soaring strings and brass",
    "low tension": "Sparse strings, subtle drone, building unease",
    "peaceful ambient": "Soft sitar, nature sounds, gentle tabla",
    "melancholic strings": "Cello solo, minor key, emotional weight",
    "triumphant": "Full orchestra, major key, victorious horns",
    "spiritual devotional": "Bhajan-style, harmonium, reverb-heavy vocals",
    "battle drums": "Intense percussion, war drums, urgent rhythm",
    "silence": "No music, ambient room tone only",
}


def run_music_stub(state: ProjectState) -> ProjectState:
    """Phase 3 stub: music generation placeholder."""
    if state.storyboard:
        moods = {scene.music for scene in state.storyboard}
        chapters = len({scene.chapter for scene in state.storyboard})
        console.print(
            f"  [yellow] STUB:[/yellow] Would generate music for {chapters} chapters, "
            f"{len(moods)} unique moods: {', '.join(sorted(moods))}.\n"
            f"  [dim]Wire in Suno API or licensed loop library in Phase 3.[/dim]"
        )
    return state
