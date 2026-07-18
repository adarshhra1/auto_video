"""
AI Documentary Studio — Director Agent (v2)

Phase 2 improvements:
  - Uses core.logging for structured stage events
  - Uses core.validation to validate output after each stage
  - duration_ms tracked and written to StageTracker
  - Illustration stage uses real illustration_gen (not stub)
"""

from __future__ import annotations

import time
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from core.logging import get_logger
from core.validation import validate_after_stage, StageValidationError
from director.state import PipelineStage, ProjectState
from director.persistence import save_state

console = Console()


# 
# Stage runner
# 

def _run_stage(
    state: ProjectState,
    stage: PipelineStage,
    fn,
    description: str,
    validate: bool = True,
) -> ProjectState:
    """
    Universal stage runner:
      1. Mark stage started + save state
      2. Run agent function
      3. Validate output (optional)
      4. Mark done + save state
      5. On error: mark failed + save state + re-raise
    """
    log = get_logger(stage.value, state.project_dir)
    console.rule(f"[bold cyan]Stage: {stage.value.upper()}[/bold cyan]")
    console.print(f"[yellow]→ {description}[/yellow]")

    state.mark_stage_started(stage)
    save_state(state)

    t0 = time.monotonic()

    try:
        state = fn(state)

        if validate:
            try:
                validate_after_stage(state, stage)
            except StageValidationError as ve:
                log.warning(
                    "stage_validation_warnings",
                    stage=stage.value,
                    issues=ve.issues,
                )
                # Validation warnings don't stop the pipeline — only errors do

        duration_ms = int((time.monotonic() - t0) * 1000)
        state.mark_stage_done(stage, duration_ms=duration_ms)
        save_state(state)
        console.print(f"[green] {stage.value} complete ({duration_ms}ms)[/green]\n")

    except Exception as exc:
        duration_ms = int((time.monotonic() - t0) * 1000)
        error_msg = str(exc)
        state.mark_stage_failed(stage, error_msg)
        save_state(state)
        log.error("stage_failed", stage=stage.value, error=error_msg, duration_ms=duration_ms)
        console.print(f"[red] {stage.value} failed ({duration_ms}ms): {error_msg}[/red]\n")
        raise

    return state


# 
# Director
# 

class Director:
    """
    Drives the full production pipeline for a single topic.

    Usage:
        director = Director(state)
        final_state = director.run()
    """

    PHASE_1_STAGES = [
        PipelineStage.RESEARCH,
        PipelineStage.SCRIPT,
        PipelineStage.STORYBOARD,
        PipelineStage.STYLE,
        PipelineStage.ASSETS,
        PipelineStage.METADATA,
    ]

    STUB_STAGES = [
        PipelineStage.ANIMATION,
        PipelineStage.VOICE,
        PipelineStage.MUSIC,
        PipelineStage.SFX,
        PipelineStage.RENDER,
        PipelineStage.QUALITY,
        PipelineStage.THUMBNAIL,
        PipelineStage.UPLOAD,
    ]

    def __init__(self, state: ProjectState, skip_stubs: bool = False, dry_run: bool = False, trial: bool = False):
        self.state = state
        self.skip_stubs = skip_stubs
        self.dry_run = dry_run  # dry_run=True: illustration planning only, no image calls
        self.trial = trial      # trial=True: use free Pollinations.ai images regardless of keys
        self.log = get_logger("director", state.project_dir)

    def run(self) -> ProjectState:
        """Execute the full pipeline."""
        mode_label = "DRY RUN (no images)" if self.dry_run else ("TRIAL (free images)" if self.trial else "Full quality")
        console.print(
            Panel.fit(
                f"[bold magenta] AI Documentary Studio v2[/bold magenta]\n"
                f"[white]Topic:[/white] [cyan]{self.state.topic}[/cyan]\n"
                f"[white]Project:[/white] [dim]{self.state.project_dir}[/dim]\n"
                f"[white]Mode:[/white] [dim]{mode_label}[/dim]",
                border_style="magenta",
            )
        )
        self.log.info("pipeline_started", topic=self.state.topic, dry_run=self.dry_run, trial=self.trial)
        t0 = time.monotonic()

        #  Phase 1: Core pipeline 
        self.state = self._run_research()
        self.state = self._run_script()
        self.state = self._run_storyboard()
        self.state = self._run_style()
        self.state = self._run_asset_planner()

        #  Phase 2: Illustrations 
        self.state = self._run_illustration()

        #  Metadata 
        self.state = self._run_metadata()

        #  Voice
        self.state = self._run_voice()

        #  Animation & Render
        self.state = self._run_animation()
        self.state = self._run_render()



        #  Phases 3-5: Stub stages 
        if not self.skip_stubs:
            self.state = self._run_stub_stages()

        self.state.current_stage = PipelineStage.COMPLETE
        save_state(self.state)

        total_ms = int((time.monotonic() - t0) * 1000)
        self.log.info("pipeline_complete", topic=self.state.topic, duration_ms=total_ms)

        console.print(
            Panel.fit(
                " [bold green]Pipeline complete![/bold green]\n"
                f"[white]Output:[/white] [dim]{self.state.project_dir}[/dim]\n"
                f"[white]Time:[/white] [dim]{total_ms // 1000}s[/dim]",
                border_style="green",
            )
        )
        return self.state

    # 
    # Stage runners
    # 

    def _run_research(self) -> ProjectState:
        from agents.research.researcher import run_research
        return _run_stage(self.state, PipelineStage.RESEARCH, run_research,
                          "Researching topic (parallel LLM calls)...")

    def _run_script(self) -> ProjectState:
        from agents.script.script_writer import run_script_writer
        return _run_stage(self.state, PipelineStage.SCRIPT, run_script_writer,
                          "Writing documentary script...")

    def _run_storyboard(self) -> ProjectState:
        from agents.storyboard.storyboard_gen import run_storyboard_generator
        return _run_stage(self.state, PipelineStage.STORYBOARD, run_storyboard_generator,
                          "Generating storyboard scenes (batched)...")

    def _run_style(self) -> ProjectState:
        from agents.style.style_agent import run_style_agent
        return _run_stage(self.state, PipelineStage.STYLE, run_style_agent,
                          "Creating Style Bible...")

    def _run_asset_planner(self) -> ProjectState:
        from agents.assets.asset_planner import run_asset_planner
        return _run_stage(self.state, PipelineStage.ASSETS, run_asset_planner,
                          "Planning and cataloguing assets...")

    def _run_illustration(self) -> ProjectState:
        from agents.assets.illustration_gen import run_illustration_generator

        def _run(state: ProjectState) -> ProjectState:
            return run_illustration_generator(state, dry_run=self.dry_run, trial=self.trial)

        if self.dry_run:
            label = "Planning illustrations (DRY RUN - no API calls)..."
        elif self.trial:
            label = "Generating illustrations with free Pollinations.ai (TRIAL MODE)..."
        else:
            label = "Generating illustrations with gpt-image-1..."

        return _run_stage(
            self.state,
            PipelineStage.ILLUSTRATION,
            _run,
            label,
            validate=True,
        )

    def _run_metadata(self) -> ProjectState:
        from agents.metadata.metadata_gen import run_metadata_generator
        return _run_stage(self.state, PipelineStage.METADATA, run_metadata_generator,
                          "Generating YouTube metadata...")

    def _run_voice(self) -> ProjectState:
        from agents.voice.voice_gen import run_voice_generator
        return _run_stage(self.state, PipelineStage.VOICE, run_voice_generator,
                          "Generating narration audio...")

    def _run_animation(self) -> ProjectState:
        from agents.animation.animation_gen import run_animation_generator
        return _run_stage(self.state, PipelineStage.ANIMATION, run_animation_generator,
                          "Generating programmatically animated scene frames...")

    def _run_render(self) -> ProjectState:
        from agents.render.render_gen import run_render_pipeline
        return _run_stage(self.state, PipelineStage.RENDER, run_render_pipeline,
                          "Compiling final video using local FFmpeg concat...")

    def _run_stub_stages(self) -> ProjectState:
        stub_map = {
            PipelineStage.MUSIC: (
                "agents.music.music_stub", "run_music_stub",
                "Generating music (stub — Phase 3)...",
            ),
            PipelineStage.SFX: (
                "agents.sfx.sfx_stub", "run_sfx_stub",
                "Adding sound effects (stub — Phase 3)...",
            ),
            PipelineStage.QUALITY: (
                "agents.quality.quality_agent", "run_quality_agent",
                "Quality checks (stub — Phase 5)...",
            ),
            PipelineStage.THUMBNAIL: (
                "agents.assets.illustration_stub", "run_thumbnail_stub",
                "Generating thumbnail (stub — Phase 4)...",
            ),
            PipelineStage.UPLOAD: (
                "agents.upload.upload_stub", "run_upload_stub",
                "Uploading to YouTube (stub — Phase 5)...",
            ),
        }


        for stage, (module_path, fn_name, description) in stub_map.items():
            import importlib
            mod = importlib.import_module(module_path)
            fn = getattr(mod, fn_name)
            self.state = _run_stage(self.state, stage, fn, description, validate=False)

        return self.state
