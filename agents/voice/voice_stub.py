"""
AI Documentary Studio — Voice Stub (Phase 3)

Placeholder for ElevenLabs / OpenAI TTS narration generation.

Wire in Phase 3:
    - ElevenLabs: elevenlabs.client.ElevenLabs().generate()
    - OpenAI TTS: openai.audio.speech.create()
    - SSML processing for pauses and emphasis
    - Timestamp extraction for subtitle sync
    - Word-level timestamps via Whisper alignment
"""

from __future__ import annotations

from pathlib import Path
from rich.console import Console
from director.state import ProjectState

console = Console()


def run_voice_stub(state: ProjectState) -> ProjectState:
    """Phase 3 stub: narration generation placeholder."""
    if state.script:
        total_words = sum(
            len(scene.narration.split()) for scene in state.script.scenes
        )
        total_seconds = state.script.total_duration_seconds
        console.print(
            f"  [yellow] STUB:[/yellow] Would generate ~{total_words} words of narration "
            f"({total_seconds // 60} min) via ElevenLabs / OpenAI TTS.\n"
            f"  [dim]Wire in ElevenLabs API key (ELEVENLABS_API_KEY) in Phase 3.[/dim]"
        )
        # Create audio directory structure for Phase 3
        audio_dir = Path(state.project_dir) / "audio"
        (audio_dir / "narration").mkdir(parents=True, exist_ok=True)
        (audio_dir / "music").mkdir(parents=True, exist_ok=True)
        (audio_dir / "sfx").mkdir(parents=True, exist_ok=True)
    return state
