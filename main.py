#!/usr/bin/env python3
"""
AI Documentary Studio - CLI Entry Point (v2)

Usage:
  python main.py --topic "Mahabharata"
  python main.py --topic "Roman Empire" --dry-run
  python main.py --topic "Roman Empire" --trial      # Free images, fast preview
  python main.py --topic "Mahabharata" --resume
  python main.py --list
  python main.py --library          List character library
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()
console = Console()

PROJECTS_DIR = Path(os.getenv("PROJECTS_DIR", "./projects"))


def validate_env(trial: bool = False) -> bool:
    """Check all required env vars are set."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    has_gemini = gemini_key and not gemini_key.startswith("AQ.Ab8...")
    has_openai = openai_key and not openai_key.startswith("sk-...")

    if not has_gemini and not has_openai:
        console.print(
            "[bold red]ERROR: Neither GEMINI_API_KEY nor OPENAI_API_KEY is configured.[/bold red]\n"
            f"Edit [cyan]{Path('.env').resolve()}[/cyan] and add your Gemini or OpenAI key."
        )
        return False

    if trial:
        console.print(
            "[bold yellow] TRIAL MODE[/bold yellow] — using free Pollinations.ai images. "
            "Run without [cyan]--trial[/cyan] to generate with paid image APIs."
        )
    return True



def run_pipeline(
    topic: str,
    skip_stubs: bool = False,
    resume: bool = False,
    dry_run: bool = False,
    trial: bool = False,
) -> None:
    """Run the full pipeline for a topic."""
    import uuid
    from core.utils import slugify
    from director.director_agent import Director
    from director.persistence import load_state, save_state
    from director.state import PipelineStage, ProjectState

    slug = slugify(topic)
    project_dir = PROJECTS_DIR / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    existing = load_state(str(project_dir))

    if existing:
        if existing.current_stage == PipelineStage.COMPLETE and not resume:
            console.print(
                f"[green] Project '{topic}' is already complete.[/green]\n"
                f"  Use [cyan]--resume[/cyan] to force a re-run.\n"
                f"  Output: [dim]{project_dir}[/dim]"
            )
            return
        if resume:
            state = existing
            console.print(f"[yellow] Resuming project '{topic}' from stage: {existing.current_stage}[/yellow]")
        else:
            state = existing  # Re-use state (agents will cache-resume individual stages)
    else:
        state = ProjectState(
            project_id=str(uuid.uuid4()),
            topic=topic,
            project_dir=str(project_dir),
            log_path=str(project_dir / "logs" / "pipeline.log"),
        )
        save_state(state)

    Director(state, skip_stubs=skip_stubs, dry_run=dry_run, trial=trial).run()
    _print_summary(state)


def list_projects() -> None:
    """Print a table of all projects."""
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    from director.persistence import load_state

    table = Table(title=" All Projects", show_lines=True)
    table.add_column("Topic", style="cyan")
    table.add_column("Stage", style="yellow")
    table.add_column("Scenes")
    table.add_column("Assets")
    table.add_column("Generated")
    table.add_column("Updated", style="dim")

    for p in sorted(PROJECTS_DIR.iterdir()):
        if p.is_dir():
            state = load_state(str(p))
            if state:
                am = state.asset_manifest
                table.add_row(
                    state.topic,
                    state.current_stage,
                    str(len(state.script.scenes) if state.script else 0),
                    str(am.total_unique_assets if am else 0),
                    str(am.generated_count if am else 0),
                    state.updated_at[:19].replace("T", " "),
                )

    console.print(table)


def list_library() -> None:
    """Print character library contents."""
    from agents.assets.character_library import CharacterLibrary
    library = CharacterLibrary(Path("."))
    stats = library.stats()
    characters = library.list_all()

    table = Table(title=f" Character Library ({stats['total_characters']} characters, {stats['total_size_mb']}MB)", show_lines=True)
    table.add_column("Name", style="cyan")
    table.add_column("Topics", style="dim")
    table.add_column("Uses")
    table.add_column("Path", style="dim")

    for char in characters:
        table.add_row(
            char["name"],
            ", ".join(char.get("topics", [])),
            str(char.get("uses", 1)),
            Path(char["file_path"]).name,
        )
    console.print(table)


def _print_summary(state) -> None:
    """Print final project summary."""
    from rich.panel import Panel

    table = Table(show_header=False, box=None, padding=(0, 1))
    r = state.research
    s = state.script
    am = state.asset_manifest
    m = state.metadata

    if r:
        table.add_row("[dim]Research[/dim]", f"{len(r.characters)} characters, {len(r.timeline)} events")
    if s:
        table.add_row("[dim]Script[/dim]", f"{len(s.scenes)} scenes, {len(s.chapters)} chapters, {s.total_duration_seconds // 60} min")
    if am:
        table.add_row("[dim]Assets[/dim]", f"{am.total_unique_assets} total, {am.generated_count} generated, {am.failed_count} failed, {am.library_reuse_count} from library")
    if m:
        table.add_row("[dim]Title[/dim]", m.title)
        table.add_row("[dim]Tags[/dim]", f"{len(m.tags)} tags")
    table.add_row("[dim]Output[/dim]", state.project_dir)

    console.print(Panel(table, title="[bold green] Pipeline Complete[/bold green]", border_style="green"))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=" AI Documentary Studio — Generate educational YouTube documentaries",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--topic", "-t", help="Documentary topic (e.g. 'Mahabharata')")
    parser.add_argument("--skip-stubs", action="store_true", help="Skip Phase 3-5 stub stages")
    parser.add_argument("--resume", "-r", action="store_true", help="Resume an existing project")
    parser.add_argument("--dry-run", action="store_true", help="Plan illustrations without any image API calls")
    parser.add_argument("--trial", action="store_true",
                        help="Trial mode: use free Pollinations.ai images to preview the video without spending credits")
    parser.add_argument("--list", "-l", action="store_true", help="List all projects")
    parser.add_argument("--library", action="store_true", help="List character library")
    parser.add_argument("--no-env-check", action="store_true", help="Skip env validation")

    args = parser.parse_args()

    if args.list:
        list_projects()
        return

    if args.library:
        list_library()
        return

    if not args.topic:
        parser.print_help()
        sys.exit(1)

    if not args.no_env_check and not validate_env(trial=args.trial):
        sys.exit(1)

    run_pipeline(
        topic=args.topic.strip(),
        skip_stubs=args.skip_stubs,
        resume=args.resume,
        dry_run=args.dry_run,
        trial=args.trial,
    )


if __name__ == "__main__":
    main()
