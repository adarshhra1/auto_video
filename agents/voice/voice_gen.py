"""
AI Documentary Studio — Voice Agent (Phase 3)

Generates narration audio for each script scene.
- Uses ElevenLabs API if ELEVENLABS_API_KEY is configured in the environment.
- Automatically falls back to the free gTTS (Google Text-to-Speech) library
  if no key is present or during local trial runs, requiring zero cost.
"""

from __future__ import annotations

import os
from pathlib import Path
from rich.console import Console
from director.state import ProjectState
from core.logging import get_logger

console = Console()


def run_voice_generator(state: ProjectState) -> ProjectState:
    log = get_logger("voice", state.project_dir)
    log.info("voice_generation_started", topic=state.topic)
    log.start_timer("voice")

    if not state.script:
        log.error("voice_generation_failed", error="No script found in state")
        return state

    project_dir = Path(state.project_dir)
    narration_dir = project_dir / "audio" / "narration"
    narration_dir.mkdir(parents=True, exist_ok=True)

    # Make sure other audio dirs exist
    (project_dir / "audio" / "music").mkdir(parents=True, exist_ok=True)
    (project_dir / "audio" / "sfx").mkdir(parents=True, exist_ok=True)

    eleven_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM").strip()  # Default female voice

    use_eleven = bool(eleven_key and eleven_key != "your_key_here")
    log.info("voice_generation_config", use_elevenlabs=use_eleven)

    scenes = state.script.scenes
    total_scenes = len(scenes)

    for i, scene in enumerate(scenes):
        audio_path = narration_dir / f"scene_{scene.scene_id:03d}.mp3"

        # Resume/Cache: skip if already generated
        if audio_path.exists() and audio_path.stat().st_size > 0:
            log.info("voice_cached", scene_id=scene.scene_id, path=str(audio_path))
            continue

        text = scene.narration.strip()
        if not text:
            log.info("voice_empty_narration", scene_id=scene.scene_id)
            continue

        log.info("voice_generating_scene", scene_id=scene.scene_id, text=text[:60])

        if use_eleven:
            try:
                from elevenlabs.client import ElevenLabs
                client = ElevenLabs(api_key=eleven_key)
                
                audio_stream = client.generate(
                    text=text,
                    voice=voice_id,
                    model="eleven_monolingual_v1"
                )
                
                with open(audio_path, "wb") as f:
                    for chunk in audio_stream:
                        if chunk:
                            f.write(chunk)
                log.info("voice_eleven_success", scene_id=scene.scene_id)
            except Exception as e:
                log.error("voice_eleven_failed", scene_id=scene.scene_id, error=str(e))
                log.info("voice_falling_back_to_gtts", scene_id=scene.scene_id)
                _generate_gtts(text, audio_path)
        else:
            _generate_gtts(text, audio_path)

    log.info("voice_generation_complete", duration_ms=log.elapsed_ms("voice"))
    return state


def _generate_gtts(text: str, output_path: Path) -> None:
    from gtts import gTTS
    # Remove SSML tags like <break time="0.5s"/> from gTTS input
    clean_text = text.replace("<break time=\"0.5s\"/>", "... ")
    clean_text = clean_text.replace("<break time='0.5s'/>", "... ")

    tts = gTTS(text=clean_text, lang="en")
    tts.save(str(output_path))
