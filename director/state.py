"""
AI Documentary Studio — Director Agent State Models (v2)

Defines the complete global state that the Director maintains
across all pipeline stages. Every downstream agent reads from
and writes back to this shared state.

Phase 2 additions:
  - Asset.raw_file_path / transparent_file_path / generation_attempts
  - Asset.from_library (reused from character library)
  - ProjectState.illustration_progress (per-asset status map)
  - ProjectState.n8n_execution_id (tracing)
  - ProjectState.log_path
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Union, get_origin, get_args

from pydantic import BaseModel, Field, model_validator
import pydantic_core

class SafeBaseModel(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def convert_nulls_to_empty(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for field_name, field_info in cls.model_fields.items():
                annotation = field_info.annotation
                
                # Check if it is a string or Optional[str]
                is_str_field = False
                if annotation is str:
                    is_str_field = True
                else:
                    origin = get_origin(annotation)
                    if origin is Union:
                        is_str_field = str in get_args(annotation)

                if is_str_field and data.get(field_name) is None:
                    default = field_info.default
                    if default == pydantic_core.PydanticUndefined or default is None:
                        data[field_name] = ""
                    else:
                        data[field_name] = default
        return data




# 
# Enumerations
# 

class PipelineStage(str, Enum):
    IDLE = "idle"
    RESEARCH = "research"
    SCRIPT = "script"
    STORYBOARD = "storyboard"
    STYLE = "style"
    ASSETS = "assets"
    ILLUSTRATION = "illustration"
    ANIMATION = "animation"
    VOICE = "voice"
    MUSIC = "music"
    SFX = "sfx"
    RENDER = "render"
    QUALITY = "quality"
    METADATA = "metadata"
    THUMBNAIL = "thumbnail"
    UPLOAD = "upload"
    COMPLETE = "complete"
    FAILED = "failed"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class AssetStatus(str, Enum):
    PENDING = "pending"
    GENERATING = "generating"
    DONE = "done"
    FAILED = "failed"
    FROM_LIBRARY = "from_library"


# 
# Style Bible
# 

class ColorPalette(SafeBaseModel):
    primary: str = "#1A1A2E"
    secondary: str = "#16213E"
    accent: str = "#E94560"
    highlight: str = "#F5A623"
    background: str = "#0F3460"
    text: str = "#FFFFFF"
    shadow: str = "#000000"


class StyleBible(SafeBaseModel):
    line_thickness: str = "2px medium weight"
    palette: ColorPalette = Field(default_factory=ColorPalette)
    typography: str = "Bold sans-serif titles, serif body text"
    shadow_rules: str = "Soft drop shadows at 45 degrees, 30% opacity"
    character_proportions: str = "Stylized with slightly larger heads (1/6 body ratio)"
    camera_rules: str = "Slow zooms, parallax depth, rule-of-thirds composition"
    transition_rules: str = "Cross-fade 0.5s, wipe left for chapter transitions"
    motion_language: str = "Smooth easing, never abrupt. Breathe life with subtle idle animations."
    art_style: str = "2D line art, semi-flat with subtle gradients, historically inspired"


# 
# Research Knowledge Base
# 

class TimelineEvent(SafeBaseModel):
    period: str
    event: str
    description: str
    significance: str
    sources: list[str] = Field(default_factory=list)


class Character(SafeBaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    role: str
    physical_description: str = ""
    personality: str = ""
    relationships: dict[str, str] = Field(default_factory=dict)
    first_appearance_scene: Optional[int] = None
    asset_id: Optional[str] = None


class Location(SafeBaseModel):
    name: str
    description: str
    historical_period: str = ""
    visual_notes: str = ""
    asset_id: Optional[str] = None


class GlossaryTerm(SafeBaseModel):
    term: str
    definition: str
    pronunciation: str = ""
    category: str = ""


class BibliographyEntry(SafeBaseModel):
    title: str
    author: str = ""
    source_type: str = ""
    url: str = ""
    notes: str = ""


class ResearchKnowledgeBase(SafeBaseModel):
    topic: str
    timeline: list[TimelineEvent] = Field(default_factory=list)
    characters: list[Character] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    glossary: list[GlossaryTerm] = Field(default_factory=list)
    bibliography: list[BibliographyEntry] = Field(default_factory=list)
    key_themes: list[str] = Field(default_factory=list)
    target_audience: str = "General educated audience"
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


# 
# Script
# 

class ScriptScene(SafeBaseModel):
    scene_id: int
    chapter: str
    chapter_index: int
    narration: str
    visual_notes: str
    duration_seconds: int = 8
    learning_objective: str = ""
    suggested_emotion: str = "neutral"
    characters_visible: list[str] = Field(default_factory=list)
    location: str = ""


class Script(SafeBaseModel):
    topic: str
    title: str
    total_duration_seconds: int = 0
    learning_objectives: list[str] = Field(default_factory=list)
    chapters: list[str] = Field(default_factory=list)
    scenes: list[ScriptScene] = Field(default_factory=list)
    hook: str = ""
    outro: str = ""
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


# 
# Storyboard
# 

class StoryboardScene(SafeBaseModel):
    scene: int
    chapter: str
    duration: int
    camera: str
    emotion: str
    assets: list[str] = Field(default_factory=list)
    background: str
    voice: str
    music: str
    sfx_cues: list[str] = Field(default_factory=list)
    transition_in: str = "crossfade"
    transition_out: str = "crossfade"
    illustration_prompt: str = ""
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


# 
# Asset Registry (Phase 2 enhanced)
# 

class AssetType(str, Enum):
    CHARACTER = "character"
    BACKGROUND = "background"
    PROP = "prop"
    WEAPON = "weapon"
    ANIMAL = "animal"
    MAP = "map"
    ICON = "icon"
    EFFECT = "effect"
    UI_OVERLAY = "ui_overlay"


class Asset(SafeBaseModel):
    asset_id: str
    name: str
    asset_type: AssetType
    description: str
    illustration_prompt: str = ""
    scenes_used_in: list[int] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    # Phase 2: generation tracking
    status: AssetStatus = AssetStatus.PENDING
    raw_file_path: Optional[str] = None        # Path to raw DALL-E PNG
    transparent_file_path: Optional[str] = None  # Path after rembg
    file_path: Optional[str] = None            # Alias for transparent_file_path (legacy)
    generated: bool = False
    generation_attempts: int = 0
    generation_error: Optional[str] = None
    from_library: bool = False                 # Reused from character library


class AssetManifest(SafeBaseModel):
    topic: str
    assets: list[Asset] = Field(default_factory=list)
    total_unique_assets: int = 0
    generated_count: int = 0
    failed_count: int = 0
    library_reuse_count: int = 0
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


# 
# Metadata
# 

class VideoMetadata(SafeBaseModel):
    title: str
    description: str
    chapters: list[dict[str, Any]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    category: str = "Education"
    thumbnail_prompt: str = ""
    pinned_comment: str = ""
    language: str = "en"
    made_for_kids: bool = False
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())


# 
# Stage Tracking
# 

class StageTracker(SafeBaseModel):
    stage: PipelineStage
    status: StageStatus = StageStatus.PENDING
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
    output_path: Optional[str] = None
    duration_ms: Optional[int] = None


# 
# Global Project State
# 

class ProjectState(SafeBaseModel):
    """
    The single source of truth for an entire video project.
    All agents read from and write to this state.
    """
    project_id: str
    topic: str
    project_dir: str
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

    # Pipeline stage tracking
    current_stage: PipelineStage = PipelineStage.IDLE
    stages: dict[str, StageTracker] = Field(default_factory=dict)

    # Phase 2: tracing + logging
    n8n_execution_id: Optional[str] = None
    log_path: str = ""

    # Knowledge components
    research: Optional[ResearchKnowledgeBase] = None
    script: Optional[Script] = None
    storyboard: list[StoryboardScene] = Field(default_factory=list)
    style_bible: StyleBible = Field(default_factory=StyleBible)
    asset_manifest: Optional[AssetManifest] = None
    metadata: Optional[VideoMetadata] = None

    # Phase 2: per-asset illustration progress
    illustration_progress: dict[str, str] = Field(default_factory=dict)  # asset_id → AssetStatus

    # Final output paths
    final_video_path: Optional[str] = None
    thumbnail_path: Optional[str] = None

    def touch(self) -> None:
        self.updated_at = datetime.utcnow().isoformat()

    def mark_stage_started(self, stage: PipelineStage) -> None:
        self.current_stage = stage
        self.stages[stage.value] = StageTracker(
            stage=stage,
            status=StageStatus.RUNNING,
            started_at=datetime.utcnow().isoformat(),
        )
        self.touch()

    def mark_stage_done(
        self,
        stage: PipelineStage,
        output_path: str = "",
        duration_ms: Optional[int] = None,
    ) -> None:
        if stage.value in self.stages:
            tracker = self.stages[stage.value]
            tracker.status = StageStatus.DONE
            tracker.completed_at = datetime.utcnow().isoformat()
            tracker.output_path = output_path
            if duration_ms is not None:
                tracker.duration_ms = duration_ms
        self.touch()

    def mark_stage_failed(self, stage: PipelineStage, error: str) -> None:
        if stage.value in self.stages:
            tracker = self.stages[stage.value]
            tracker.status = StageStatus.FAILED
            tracker.error = error
            tracker.completed_at = datetime.utcnow().isoformat()
        self.current_stage = PipelineStage.FAILED
        self.touch()

    def to_dict(self) -> dict:
        return self.model_dump()
