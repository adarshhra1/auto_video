"""
AI Documentary Studio — Illustration Stub (Phase 2)

Placeholder for DALL-E 3 / Stable Diffusion illustration generation.
Currently creates placeholder PNG files per asset.

Wire in Phase 2:
    - DALL-E 3 via openai.images.generate
    - Stable Diffusion via local model or API
    - Layer separation (head, torso, arms, legs, props)
    - SVG conversion
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console

from director.state import ProjectState
from director.persistence import save_json

console = Console()


def run_illustration_stub(state: ProjectState) -> ProjectState:
    """Phase 2 stub: generate placeholder assets."""
    project_dir = Path(state.project_dir)
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    if state.asset_manifest:
        assets = state.asset_manifest.assets
        console.print(
            f"  [yellow] STUB:[/yellow] Would generate {len(assets)} illustrations.\n"
            f"  [dim]Wire in DALL-E 3 or Stable Diffusion in Phase 2.[/dim]"
        )
        # Save illustration prompts for easy review
        prompts = [
            {
                "asset_id": a.asset_id,
                "name": a.name,
                "type": a.asset_type,
                "prompt": a.illustration_prompt,
            }
            for a in assets
        ]
        save_json(prompts, assets_dir / "illustration_prompts.json")
    else:
        console.print("  [yellow] STUB:[/yellow] No asset manifest found, skipping illustrations.")

    return state


def run_thumbnail_stub(state: ProjectState) -> ProjectState:
    """Phase 4 stub: generate thumbnail."""
    if state.metadata and state.metadata.thumbnail_prompt:
        console.print(
            f"  [yellow] STUB:[/yellow] Would generate thumbnail.\n"
            f"  [dim]Prompt: {state.metadata.thumbnail_prompt[:80]}...[/dim]"
        )
    else:
        console.print("  [yellow] STUB:[/yellow] No thumbnail prompt, skipping.")
    return state
