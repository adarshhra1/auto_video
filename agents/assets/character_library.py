"""
AI Documentary Studio — Character Library

Cross-project persistent library of character/asset illustrations.
Prevents regenerating the same character (e.g., "Krishna") across
multiple documentaries, saving API cost and ensuring consistency.

Structure:
    character_library/
     index.json          ← registry of all characters
     characters/
         krishna.png
         arjuna.png
         ...

Usage:
    library = CharacterLibrary(project_root)  # e.g., Path(".")
    path = library.lookup("Krishna")          # returns Path or None
    library.register("Krishna", path, topics=["Mahabharata"])
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.logging import get_logger


class CharacterLibrary:
    """
    Persistent cross-project asset library.
    Thread-safe for single-process use (file-level locking not implemented
    since the illustration generator runs sequentially).
    """

    def __init__(self, root: Path):
        """
        Args:
            root: The root directory of the whole project (parent of projects/).
                  Library stored at root/character_library/
        """
        self.library_dir = Path(root) / "character_library"
        self.characters_dir = self.library_dir / "characters"
        self.index_path = self.library_dir / "index.json"
        self.log = get_logger("character_library")
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        self.library_dir.mkdir(parents=True, exist_ok=True)
        self.characters_dir.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> dict:
        if self.index_path.exists():
            try:
                return json.loads(self.index_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def _save_index(self, index: dict) -> None:
        self.index_path.write_text(
            json.dumps(index, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _normalize_name(self, name: str) -> str:
        """Normalize name to a filesystem-safe key."""
        return name.lower().strip().replace(" ", "_").replace("/", "_")

    def lookup(self, name: str) -> Optional[Path]:
        """
        Look up a character by name. Returns Path to PNG if found, None otherwise.
        Case-insensitive matching.
        """
        key = self._normalize_name(name)
        index = self._load_index()

        entry = index.get(key)
        if not entry:
            return None

        file_path = Path(entry["file_path"])
        if file_path.exists():
            return file_path

        # Stale entry — remove it
        self.log.warning("library_stale_entry", name=name, path=str(file_path))
        del index[key]
        self._save_index(index)
        return None

    def register(
        self,
        name: str,
        file_path: Path,
        topics: Optional[list[str]] = None,
    ) -> Path:
        """
        Register a character illustration in the library.
        Copies the file into the library directory.

        Returns:
            Path to the file in the library.
        """
        key = self._normalize_name(name)
        dest = self.characters_dir / f"{key}.png"

        # Copy to library
        shutil.copy2(file_path, dest)

        # Update index
        index = self._load_index()
        existing_topics = index.get(key, {}).get("topics", [])
        merged_topics = list(set(existing_topics + (topics or [])))

        index[key] = {
            "name": name,
            "key": key,
            "file_path": str(dest),
            "topics": merged_topics,
            "registered_at": datetime.utcnow().isoformat(),
            "uses": index.get(key, {}).get("uses", 0) + 1,
        }
        self._save_index(index)

        self.log.info(
            "library_registered",
            name=name,
            topics=merged_topics,
            path=str(dest),
        )
        return dest

    def list_all(self) -> list[dict]:
        """Return all registered characters as a list of dicts."""
        index = self._load_index()
        return list(index.values())

    def stats(self) -> dict:
        """Return summary statistics for the library."""
        index = self._load_index()
        total_size = sum(
            Path(v["file_path"]).stat().st_size
            for v in index.values()
            if Path(v["file_path"]).exists()
        )
        return {
            "total_characters": len(index),
            "total_size_mb": round(total_size / 1024 / 1024, 2),
            "characters": [v["name"] for v in index.values()],
        }
