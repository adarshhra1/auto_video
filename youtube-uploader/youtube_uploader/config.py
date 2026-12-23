"""Profile and path configuration for the YouTube uploader.

Named profiles mirror instagram-publisher: one profile per channel.
``--profile twoballloop`` uses::

    youtube-uploader/profiles/twoballloop/client_secrets.json
    youtube-uploader/profiles/twoballloop/token.json
    youtube-uploader/state/twoballloop.sqlite3

Without ``--profile`` the single-account layout is used::

    youtube-uploader/client_secrets.json
    youtube-uploader/token.json
    youtube-uploader/state/uploads.sqlite3

Secret file *contents* are never read here, only their existence.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError

UPLOADER_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = UPLOADER_ROOT.parent

# youtube.upload is the narrow upload scope. youtube.readonly is included
# only so `doctor --online` can verify which channel the token belongs to
# (channels.list?mine=true) before any upload; it grants no write access.
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

_PROFILE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def validate_profile_name(profile: str | None) -> str:
    """Normalize a profile name; empty string means the default profile."""
    if profile is None:
        return ""
    name = str(profile).strip().lower().lstrip("@")
    if not name:
        return ""
    if not _PROFILE_RE.match(name):
        raise ConfigError(
            f"Invalid profile name {profile!r}: use lowercase letters, "
            "digits, '-' or '_', starting with a letter or digit"
        )
    return name


@dataclass(frozen=True)
class UploaderConfig:
    profile: str
    profile_dir: Path
    client_secrets_path: Path
    token_path: Path
    ledger_path: Path
    ffprobe_path: Path | None

    @property
    def client_secrets_present(self) -> bool:
        return self.client_secrets_path.is_file()

    @property
    def token_present(self) -> bool:
        return self.token_path.is_file()


def resolve_ffprobe_path(explicit: Path | None = None) -> Path | None:
    if explicit is not None:
        return Path(explicit).expanduser()
    env = os.environ.get("FFPROBE_PATH")
    if env:
        return Path(env).expanduser()
    for candidate in (
        REPO_ROOT / ".venv" / "bin" / "ffprobe",
        UPLOADER_ROOT / ".venv" / "bin" / "ffprobe",
    ):
        if candidate.is_file():
            return candidate
    found = shutil.which("ffprobe")
    return Path(found) if found else None


def load_config(
    profile: str | None = None,
    *,
    ffprobe_path: Path | None = None,
    root: Path | None = None,
) -> UploaderConfig:
    """Resolve paths for a profile. Does not require secrets to exist."""
    name = validate_profile_name(profile)
    base = Path(root) if root is not None else UPLOADER_ROOT
    if name:
        profile_dir = base / "profiles" / name
        ledger_path = base / "state" / f"{name}.sqlite3"
    else:
        profile_dir = base
        ledger_path = base / "state" / "uploads.sqlite3"
    return UploaderConfig(
        profile=name,
        profile_dir=profile_dir,
        client_secrets_path=profile_dir / "client_secrets.json",
        token_path=profile_dir / "token.json",
        ledger_path=ledger_path,
        ffprobe_path=resolve_ffprobe_path(ffprobe_path),
    )


def require_client_secrets(config: UploaderConfig) -> Path:
    if not config.client_secrets_present:
        profile_hint = f" --profile {config.profile}" if config.profile else ""
        raise ConfigError(
            "client_secrets.json not found at "
            f"{config.client_secrets_path}. Download the OAuth Desktop-app "
            "client JSON from Google Cloud Console, save it at that exact "
            f"path (never commit it), then run: publish.py auth{profile_hint}"
        )
    return config.client_secrets_path


def require_token(config: UploaderConfig) -> Path:
    if not config.token_present:
        profile_hint = f" --profile {config.profile}" if config.profile else ""
        raise ConfigError(
            f"token.json not found at {config.token_path}. "
            f"Run: publish.py auth{profile_hint} and approve access for "
            "the intended channel."
        )
    return config.token_path
