"""
AI Documentary Studio — YouTube Upload Stub (Phase 5)

Placeholder for YouTube Data API v3 upload.

Wire in Phase 5:
    - google-auth + google-api-python-client
    - OAuth2 flow for channel authentication
    - Resumable upload for large files
    - Set title, description, tags, chapters, category
    - Upload thumbnail separately
    - Set privacy (private → schedule → public)
    - Post pinned comment
    - Add to playlist

Required env vars:
    YOUTUBE_CLIENT_ID
    YOUTUBE_CLIENT_SECRET
    YOUTUBE_REFRESH_TOKEN
"""

from __future__ import annotations

from rich.console import Console
from director.state import ProjectState

console = Console()


def run_upload_stub(state: ProjectState) -> ProjectState:
    """Phase 5 stub: YouTube upload placeholder."""
    if state.metadata:
        console.print(
            f"  [yellow] STUB:[/yellow] Would upload to YouTube:\n"
            f"  [dim]  Title: {state.metadata.title}[/dim]\n"
            f"  [dim]  Tags: {len(state.metadata.tags)} tags[/dim]\n"
            f"  [dim]  Chapters: {len(state.metadata.chapters)} chapters[/dim]\n"
            f"  [dim]Wire in YouTube Data API v3 in Phase 5.[/dim]"
        )
    return state
