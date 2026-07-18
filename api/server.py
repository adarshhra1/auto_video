"""
AI Documentary Studio — FastAPI Server (v2)

Phase 2: Stage-granular endpoints for n8n orchestration.

Endpoints (n8n calls these one at a time):
  POST /stage/research         Run Research Agent
  POST /stage/script           Run Script Writer
  POST /stage/storyboard       Run Storyboard Generator
  POST /stage/style            Run Style Agent
  POST /stage/assets           Run Asset Planner
  POST /stage/illustration     Run Illustration Generator (sync, blocks until done)
  POST /stage/metadata         Run Metadata Generator

Status & control:
  GET  /status/{slug}          Full project status
  GET  /projects               List all projects
  GET  /health                 Health check
  POST /generate               Full pipeline (CLI use, unchanged)
"""

from __future__ import annotations

import os
import time
import uuid
import fcntl
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from dotenv import load_dotenv
load_dotenv()

from director.state import PipelineStage, ProjectState
from director.persistence import load_state, save_state
from core.utils import slugify

# 
# App
# 

app = FastAPI(
    title="AI Documentary Studio",
    description="Automated educational YouTube documentary generation pipeline",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECTS_DIR = Path(os.getenv("PROJECTS_DIR", "./projects"))


# 
# Locking utilities
# 

@contextmanager
def try_acquire_project_lock(project_dir: Path):
    """
    Acquire a process-level lock on the project directory.
    Returns False immediately if another process holds the lock.
    """
    lock_file = project_dir / "project.lock"
    try:
        lock_file.touch(exist_ok=True)
        f = open(lock_file, "r+")
    except Exception:
        # If we can't create/open lock file, yield True to avoid blocking normal flow
        yield True
        return

    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield True
    except BlockingIOError:
        yield False
    finally:
        try:
            fcntl.flock(f, fcntl.LOCK_UN)
        except Exception:
            pass
        f.close()


# 
# Shared models
# 

class StageRequest(BaseModel):
    topic: str
    dry_run: bool = False
    n8n_execution_id: Optional[str] = None


class StageResponse(BaseModel):
    stage: str
    status: str
    project_slug: str
    project_id: str
    duration_ms: int
    output: dict[str, Any] = {}
    error: Optional[str] = None


class GenerateRequest(BaseModel):
    topic: str
    skip_stubs: bool = False


# 
# Project helpers
# 

def _get_or_create_state(topic: str, n8n_execution_id: Optional[str] = None) -> tuple[ProjectState, Path]:
    """Load existing project state or create a fresh one."""
    slug = slugify(topic)
    project_dir = PROJECTS_DIR / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    state = load_state(str(project_dir))
    if not state:
        log_path = str(project_dir / "logs" / "pipeline.log")
        state = ProjectState(
            project_id=str(uuid.uuid4()),
            topic=topic,
            project_dir=str(project_dir),
            log_path=log_path,
        )
        save_state(state)

    if n8n_execution_id:
        state.n8n_execution_id = n8n_execution_id

    return state, project_dir


def _run_stage_endpoint(
    topic: str,
    stage: PipelineStage,
    agent_fn,
    output_extractor=None,
    n8n_execution_id: Optional[str] = None,
) -> StageResponse:
    """
    Generic handler for all stage endpoints.
    Locks project, loads state, runs agent, saves state, returns StageResponse.
    """
    slug = slugify(topic)
    project_dir = PROJECTS_DIR / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    with try_acquire_project_lock(project_dir) as acquired:
        if not acquired:
            raise HTTPException(
                status_code=409,
                detail=f"Project '{slug}' is currently locked. Another stage is running.",
            )

        state, _ = _get_or_create_state(topic, n8n_execution_id)
        t0 = time.monotonic()

        state.mark_stage_started(stage)
        save_state(state)

        try:
            state = agent_fn(state)
            duration_ms = int((time.monotonic() - t0) * 1000)
            state.mark_stage_done(stage, duration_ms=duration_ms)
            save_state(state)

            output = output_extractor(state) if output_extractor else {}
            return StageResponse(
                stage=stage.value,
                status="done",
                project_slug=slug,
                project_id=state.project_id,
                duration_ms=duration_ms,
                output=output,
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            error_msg = str(exc)
            state.mark_stage_failed(stage, error_msg)
            save_state(state)
            raise HTTPException(
                status_code=500,
                detail={
                    "stage": stage.value,
                    "status": "failed",
                    "error": error_msg,
                    "project_slug": slug,
                    "project_id": state.project_id,
                    "duration_ms": duration_ms,
                },
            )



# 
# Health
# 

@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "AI Documentary Studio",
        "version": "2.0.0",
        "projects_dir": str(PROJECTS_DIR.resolve()),
    }


# 
# Stage endpoints (called by n8n)
# 

@app.post("/stage/research", response_model=StageResponse)
def stage_research(req: StageRequest):
    """Research Agent — builds knowledge base from topic."""
    from agents.research.researcher import run_research

    def _output(state: ProjectState) -> dict:
        r = state.research
        if not r:
            return {}
        return {
            "timeline_events": len(r.timeline),
            "characters": len(r.characters),
            "locations": len(r.locations),
            "glossary_terms": len(r.glossary),
            "themes": r.key_themes,
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.RESEARCH, run_research, _output, req.n8n_execution_id
    )


@app.post("/stage/script", response_model=StageResponse)
def stage_script(req: StageRequest):
    """Script Writer — produces full documentary script."""
    from agents.script.script_writer import run_script_writer

    def _output(state: ProjectState) -> dict:
        s = state.script
        if not s:
            return {}
        return {
            "title": s.title,
            "scenes": len(s.scenes),
            "chapters": len(s.chapters),
            "duration_minutes": round(s.total_duration_seconds / 60, 1),
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.SCRIPT, run_script_writer, _output, req.n8n_execution_id
    )


@app.post("/stage/storyboard", response_model=StageResponse)
def stage_storyboard(req: StageRequest):
    """Storyboard Generator — creates per-scene visual directions."""
    from agents.storyboard.storyboard_gen import run_storyboard_generator

    def _output(state: ProjectState) -> dict:
        moods = {s.music for s in state.storyboard}
        cameras = {s.camera for s in state.storyboard}
        return {
            "scenes": len(state.storyboard),
            "unique_music_moods": len(moods),
            "unique_camera_types": len(cameras),
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.STORYBOARD, run_storyboard_generator, _output, req.n8n_execution_id
    )


@app.post("/stage/style", response_model=StageResponse)
def stage_style(req: StageRequest):
    """Style Agent — generates the topic-specific Style Bible."""
    from agents.style.style_agent import run_style_agent

    def _output(state: ProjectState) -> dict:
        sb = state.style_bible
        return {
            "art_style": sb.art_style[:80],
            "palette": sb.palette.model_dump(),
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.STYLE, run_style_agent, _output, req.n8n_execution_id
    )


@app.post("/stage/assets", response_model=StageResponse)
def stage_assets(req: StageRequest):
    """Asset Planner — deduplicates and catalogues all visual assets."""
    from agents.assets.asset_planner import run_asset_planner

    def _output(state: ProjectState) -> dict:
        am = state.asset_manifest
        if not am:
            return {}
        type_counts: dict[str, int] = {}
        for a in am.assets:
            type_counts[a.asset_type] = type_counts.get(a.asset_type, 0) + 1
        return {"total_assets": am.total_unique_assets, "by_type": type_counts}

    return _run_stage_endpoint(
        req.topic, PipelineStage.ASSETS, run_asset_planner, _output, req.n8n_execution_id
    )


@app.post("/stage/illustration", response_model=StageResponse)
def stage_illustration(req: StageRequest):
    """
    Illustration Generator — generates DALL-E 3 images for all assets.

    This endpoint is SYNCHRONOUS — it blocks until all assets are generated.
    n8n timeout should be set to 600000ms (10 min).

    Set dry_run=true to plan without API calls.
    """
    from agents.assets.illustration_gen import run_illustration_generator

    slug = slugify(req.topic)
    project_dir = PROJECTS_DIR / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    with try_acquire_project_lock(project_dir) as acquired:
        if not acquired:
            raise HTTPException(
                status_code=409,
                detail=f"Project '{slug}' is currently locked. Another stage is running.",
            )

        state, _ = _get_or_create_state(req.topic, req.n8n_execution_id)
        t0 = time.monotonic()

        state.mark_stage_started(PipelineStage.ILLUSTRATION)
        save_state(state)

        try:
            state = run_illustration_generator(state, dry_run=req.dry_run)
            duration_ms = int((time.monotonic() - t0) * 1000)
            state.mark_stage_done(PipelineStage.ILLUSTRATION, duration_ms=duration_ms)
            save_state(state)

            am = state.asset_manifest
            return StageResponse(
                stage="illustration",
                status="done",
                project_slug=slug,
                project_id=state.project_id,
                duration_ms=duration_ms,
                output={
                    "total": am.total_unique_assets if am else 0,
                    "generated": am.generated_count if am else 0,
                    "failed": am.failed_count if am else 0,
                    "from_library": am.library_reuse_count if am else 0,
                    "dry_run": req.dry_run,
                },
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            state.mark_stage_failed(PipelineStage.ILLUSTRATION, str(exc))
            save_state(state)
            raise HTTPException(
                status_code=500,
                detail={
                    "stage": "illustration",
                    "status": "failed",
                    "error": str(exc),
                    "project_slug": slug,
                    "duration_ms": duration_ms,
                },
            )



@app.post("/stage/metadata", response_model=StageResponse)
def stage_metadata(req: StageRequest):
    """Metadata Generator — produces YouTube title, description, tags, chapters."""
    from agents.metadata.metadata_gen import run_metadata_generator

    def _output(state: ProjectState) -> dict:
        m = state.metadata
        if not m:
            return {}
        return {
            "title": m.title,
            "tags": len(m.tags),
            "chapters": len(m.chapters),
            "thumbnail_prompt": m.thumbnail_prompt[:60] + "..." if m.thumbnail_prompt else "",
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.METADATA, run_metadata_generator, _output, req.n8n_execution_id
    )


@app.post("/stage/voice", response_model=StageResponse)
def stage_voice(req: StageRequest):
    """Voice Generator — produces free gTTS narration audio files for each scene."""
    from agents.voice.voice_gen import run_voice_generator

    def _output(state: ProjectState) -> dict:
        s = state.script
        if not s:
            return {}
        return {
            "scenes_with_audio": len(s.scenes),
            "narration_directory": str(Path(state.project_dir) / "audio" / "narration"),
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.VOICE, run_voice_generator, _output, req.n8n_execution_id
    )


@app.post("/stage/animation", response_model=StageResponse)
def stage_animation(req: StageRequest):
    """Animation Generator — renders scene video frames and merges narration audio."""
    from agents.animation.animation_gen import run_animation_generator

    def _output(state: ProjectState) -> dict:
        return {
            "scenes_animated": len(state.storyboard),
            "scenes_directory": str(Path(state.project_dir) / "renders" / "scenes"),
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.ANIMATION, run_animation_generator, _output, req.n8n_execution_id
    )


@app.post("/stage/render", response_model=StageResponse)
def stage_render(req: StageRequest):
    """Render Agent — compiles final documentary video from animated scene clips."""
    from agents.render.render_gen import run_render_pipeline

    def _output(state: ProjectState) -> dict:
        return {
            "final_video_path": state.final_video_path,
        }

    return _run_stage_endpoint(
        req.topic, PipelineStage.RENDER, run_render_pipeline, _output, req.n8n_execution_id
    )




# 
# Status & project listing
# 

@app.get("/status/{topic_slug}")
def get_status(topic_slug: str):
    slug = slugify(topic_slug)
    project_dir = PROJECTS_DIR / slug

    if not project_dir.exists():
        # Try matching by project_id
        for p in PROJECTS_DIR.iterdir():
            if p.is_dir():
                s = load_state(str(p))
                if s and s.project_id == topic_slug:
                    return _state_to_status(s)
        raise HTTPException(status_code=404, detail=f"Project '{topic_slug}' not found")

    state = load_state(str(project_dir))
    if not state:
        raise HTTPException(status_code=404, detail="Project state not found")
    return _state_to_status(state)


@app.get("/projects")
def list_projects():
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    projects = []
    for p in sorted(PROJECTS_DIR.iterdir()):
        if p.is_dir():
            state = load_state(str(p))
            if state:
                projects.append({
                    "project_id": state.project_id,
                    "topic": state.topic,
                    "stage": state.current_stage,
                    "updated_at": state.updated_at,
                })
    return {"projects": projects}


@app.get("/project/{topic_slug}")
def get_project(topic_slug: str):
    slug = slugify(topic_slug)
    project_dir = PROJECTS_DIR / slug
    if not project_dir.exists():
        raise HTTPException(status_code=404, detail="Project not found")
    state = load_state(str(project_dir))
    if not state:
        raise HTTPException(status_code=404, detail="Project state not found")
    return state.to_dict()


# 
# Full pipeline (CLI / legacy)
# 

def _run_pipeline_sync(project_id: str, topic: str, skip_stubs: bool) -> None:
    """Run the full pipeline in a background task (CLI use)."""
    from director.director_agent import Director

    slug = slugify(topic)
    project_dir = PROJECTS_DIR / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    existing = load_state(str(project_dir))
    if existing and existing.current_stage not in [
        PipelineStage.IDLE, PipelineStage.FAILED, PipelineStage.COMPLETE,
    ]:
        state = existing
    else:
        log_path = str(project_dir / "logs" / "pipeline.log")
        state = ProjectState(
            project_id=project_id,
            topic=topic,
            project_dir=str(project_dir),
            log_path=log_path,
        )
        save_state(state)

    Director(state, skip_stubs=skip_stubs).run()


@app.post("/generate")
def generate(req: GenerateRequest, background_tasks: BackgroundTasks):
    """Start the full pipeline as a background task (for CLI / non-n8n use)."""
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="topic must not be empty")
    project_id = str(uuid.uuid4())
    background_tasks.add_task(
        _run_pipeline_sync,
        project_id=project_id,
        topic=req.topic.strip(),
        skip_stubs=req.skip_stubs,
    )
    slug = slugify(req.topic)
    return {
        "project_id": project_id,
        "project_slug": slug,
        "message": f"Pipeline started for topic: '{req.topic}'",
        "status_url": f"/status/{slug}",
    }


# 
# Helpers
# 

def _state_to_status(state: ProjectState) -> dict:
    am = state.asset_manifest
    return {
        "project_id": state.project_id,
        "topic": state.topic,
        "current_stage": state.current_stage,
        "stages": {k: v.model_dump() for k, v in state.stages.items()},
        "created_at": state.created_at,
        "updated_at": state.updated_at,
        "script_scenes": len(state.script.scenes) if state.script else 0,
        "storyboard_scenes": len(state.storyboard),
        "assets_total": am.total_unique_assets if am else 0,
        "assets_generated": am.generated_count if am else 0,
        "illustration_progress": state.illustration_progress,
    }
