"""
AI Documentary Studio — Stage Validation

Validates the ProjectState after each pipeline stage to ensure
every downstream agent has what it needs. Raises StageValidationError
with a structured error dict — n8n catches this as a 422 response.
"""

from __future__ import annotations

from director.state import ProjectState, PipelineStage


class StageValidationError(Exception):
    """Raised when a stage produces incomplete or invalid output."""

    def __init__(self, stage: str, issues: list[str]):
        self.stage = stage
        self.issues = issues
        super().__init__(f"Stage '{stage}' validation failed: {'; '.join(issues)}")

    def to_dict(self) -> dict:
        return {"stage": self.stage, "validation_errors": self.issues}


def validate_after_stage(state: ProjectState, stage: PipelineStage) -> None:
    """
    Run validation for the given stage.
    Raises StageValidationError if any required output is missing.
    """
    validators = {
        PipelineStage.RESEARCH:    _validate_research,
        PipelineStage.SCRIPT:      _validate_script,
        PipelineStage.STORYBOARD:  _validate_storyboard,
        PipelineStage.STYLE:       _validate_style,
        PipelineStage.ASSETS:      _validate_assets,
        PipelineStage.METADATA:    _validate_metadata,
        PipelineStage.ILLUSTRATION: _validate_illustration,
    }
    fn = validators.get(stage)
    if fn:
        fn(state)


def _validate_research(state: ProjectState) -> None:
    issues = []
    if not state.research:
        issues.append("research knowledge base is None")
        raise StageValidationError("research", issues)
    if not state.research.timeline:
        issues.append("timeline is empty")
    if not state.research.characters:
        issues.append("characters list is empty")
    if not state.research.key_themes:
        issues.append("key_themes is empty — script will have no chapters")
    if issues:
        raise StageValidationError("research", issues)


def _validate_script(state: ProjectState) -> None:
    issues = []
    if not state.script:
        issues.append("script is None")
        raise StageValidationError("script", issues)
    if not state.script.scenes:
        issues.append("script has no scenes")
    if len(state.script.scenes) < 10:
        issues.append(f"script has only {len(state.script.scenes)} scenes (expected ≥10)")
    if not state.script.chapters:
        issues.append("script has no chapters")
    if issues:
        raise StageValidationError("script", issues)


def _validate_storyboard(state: ProjectState) -> None:
    issues = []
    if not state.storyboard:
        issues.append("storyboard is empty")
        raise StageValidationError("storyboard", issues)
    # Check all scenes have illustration prompts
    missing_prompts = [s.scene for s in state.storyboard if not s.illustration_prompt]
    if missing_prompts and len(missing_prompts) > len(state.storyboard) * 0.2:
        issues.append(f"{len(missing_prompts)} scenes missing illustration prompts")
    if issues:
        raise StageValidationError("storyboard", issues)


def _validate_style(state: ProjectState) -> None:
    issues = []
    if not state.style_bible.art_style:
        issues.append("style_bible.art_style is empty")
    if not state.style_bible.palette.primary:
        issues.append("style_bible.palette.primary is empty")
    if issues:
        raise StageValidationError("style", issues)


def _validate_assets(state: ProjectState) -> None:
    issues = []
    if not state.asset_manifest:
        issues.append("asset_manifest is None")
        raise StageValidationError("assets", issues)
    if not state.asset_manifest.assets:
        issues.append("asset_manifest has no assets")
    # Check all assets have illustration prompts
    no_prompt = [a.name for a in state.asset_manifest.assets if not a.illustration_prompt]
    if no_prompt:
        issues.append(f"{len(no_prompt)} assets have no illustration_prompt")
    if issues:
        raise StageValidationError("assets", issues)


def _validate_metadata(state: ProjectState) -> None:
    issues = []
    if not state.metadata:
        issues.append("metadata is None")
        raise StageValidationError("metadata", issues)
    if not state.metadata.title:
        issues.append("metadata.title is empty")
    if len(state.metadata.tags) < 5:
        issues.append(f"only {len(state.metadata.tags)} tags (expected ≥5)")
    if issues:
        raise StageValidationError("metadata", issues)


def _validate_illustration(state: ProjectState) -> None:
    if not state.asset_manifest:
        raise StageValidationError("illustration", ["asset_manifest is None"])
    total = len(state.asset_manifest.assets)
    generated = sum(1 for a in state.asset_manifest.assets if a.generated)
    if generated == 0:
        raise StageValidationError("illustration", [f"0/{total} assets were generated"])
