"""Configuration loading and secret redaction for the Instagram publisher."""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

PUBLISHER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PUBLISHER_ROOT.parent
DEFAULT_API_VERSION = "v27.0"
DEFAULT_STATE_PATH = PUBLISHER_ROOT / "state" / "uploads.sqlite3"
DEFAULT_FFPROBE = REPO_ROOT / ".venv" / "bin" / "ffprobe"
PROFILES_DIR = PUBLISHER_ROOT / "profiles"
_PROFILE_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")


def validate_profile_name(profile: str | None) -> str:
    """Return a normalized profile name, or '' for the default profile."""
    name = (profile or "").strip().lstrip("@").lower()
    if not name:
        return ""
    if not _PROFILE_NAME_RE.fullmatch(name):
        raise ConfigError(
            f"Invalid profile name {profile!r}; use lowercase letters, digits, '-' or '_'"
        )
    return name


def profile_env_path(profile: str) -> Path:
    return PROFILES_DIR / f"{validate_profile_name(profile)}.env"


def profile_ledger_path(profile: str) -> Path:
    name = validate_profile_name(profile)
    if not name:
        return DEFAULT_STATE_PATH
    return PUBLISHER_ROOT / "state" / f"{name}.sqlite3"

ENV_KEYS = (
    "META_GRAPH_API_VERSION",
    "META_APP_ID",
    "META_APP_SECRET",
    "META_PAGE_ID",
    "META_IG_USER_ID",
    "META_IG_USERNAME",
    "META_PAGE_ACCESS_TOKEN",
    "META_UPLOAD_ACCESS_TOKEN",
    "META_OAUTH_REDIRECT_URI",
    "META_OAUTH_CONFIG_ID",
    "INSTAGRAM_PUBLISHER_STATE",
    "INSTAGRAM_USER_ID",
    "INSTAGRAM_ACCESS_TOKEN",
    "FFPROBE_PATH",
)


class ConfigError(ValueError):
    """Raised when required local configuration is missing or invalid."""


def parse_dotenv_text(text: str) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from a .env file.

    Supports comments, blank lines, an optional ``export`` prefix, and single
    or double quoted values. Existing environment variables are not modified
    here; callers decide precedence.
    """

    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = (
                    value.replace("\\n", "\n")
                    .replace("\\r", "\r")
                    .replace("\\t", "\t")
                    .replace('\\"', '"')
                    .replace("\\\\", "\\")
                )
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def read_dotenv_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return parse_dotenv_text(path.read_text(encoding="utf-8"))


def load_environment(
    env_file: Path | str | None = None,
    *,
    profile: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Load config values with precedence: process env > explicit file.

    Precedence, lowest to highest: repository root ``.env``,
    ``instagram-publisher/.env``, ``instagram-publisher/profiles/<profile>.env``
    (when a profile is named), then process environment variables. Shared
    Meta app credentials can live in the root/publisher file while each
    profile file holds only that account's Page/IG IDs and tokens. An
    explicit ``env_file`` replaces all of those files.
    """

    env = dict(os.environ if environ is None else environ)
    file_values: dict[str, str] = {}
    if env_file is not None:
        path = Path(env_file)
        if not path.is_file():
            raise ConfigError(f"Environment file not found: {path}")
        file_values.update(read_dotenv_file(path))
    else:
        root_env = REPO_ROOT / ".env"
        publisher_env = PUBLISHER_ROOT / ".env"
        if root_env.is_file():
            file_values.update(read_dotenv_file(root_env))
        if publisher_env.is_file():
            file_values.update(read_dotenv_file(publisher_env))
        profile_name = validate_profile_name(profile)
        if profile_name:
            named_env = profile_env_path(profile_name)
            if named_env.is_file():
                file_values.update(read_dotenv_file(named_env))
    merged = {**file_values, **env}
    return {key: merged.get(key, "") for key in ENV_KEYS}


def _first_nonempty(*values: str | None) -> str:
    for value in values:
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def resolve_ffprobe_path(env: Mapping[str, str] | None = None) -> Path:
    values = load_environment(environ=env)
    configured = values.get("FFPROBE_PATH", "").strip()
    if configured:
        return Path(configured).expanduser()
    if DEFAULT_FFPROBE.is_file():
        return DEFAULT_FFPROBE
    on_path = shutil.which("ffprobe")
    if on_path:
        return Path(on_path)
    return DEFAULT_FFPROBE


@dataclass(frozen=True)
class MetaConfig:
    api_version: str
    app_id: str
    app_secret: str
    page_id: str
    ig_user_id: str
    page_access_token: str
    upload_access_token: str
    oauth_redirect_uri: str
    ledger_path: Path
    ffprobe_path: Path
    oauth_config_id: str = ""
    profile: str = ""
    ig_username: str = ""

    def secrets(self) -> tuple[str, ...]:
        return tuple(
            value
            for value in (
                self.page_access_token,
                self.upload_access_token,
                self.app_secret,
            )
            if value
        )


def load_config(
    env_file: Path | str | None = None,
    *,
    profile: str | None = None,
    require_credentials: bool = True,
    environ: Mapping[str, str] | None = None,
) -> MetaConfig:
    profile_name = validate_profile_name(profile)
    values = load_environment(env_file, profile=profile_name, environ=environ)
    api_version = values.get("META_GRAPH_API_VERSION") or DEFAULT_API_VERSION
    if not re.fullmatch(r"v\d+(?:\.\d+)?", api_version):
        raise ConfigError(
            f"Invalid META_GRAPH_API_VERSION {api_version!r}; expected form v27.0"
        )
    ig_user_id = _first_nonempty(
        values.get("META_IG_USER_ID"),
        values.get("INSTAGRAM_USER_ID"),
    )
    page_access_token = _first_nonempty(
        values.get("META_PAGE_ACCESS_TOKEN"),
        values.get("INSTAGRAM_ACCESS_TOKEN"),
    )
    upload_access_token = _first_nonempty(
        values.get("META_UPLOAD_ACCESS_TOKEN"),
        page_access_token,
    )
    missing: list[str] = []
    if require_credentials:
        if not ig_user_id:
            missing.append("META_IG_USER_ID")
        if not page_access_token:
            missing.append("META_PAGE_ACCESS_TOKEN")
    if missing:
        raise ConfigError(
            "Missing required Instagram configuration: "
            + ", ".join(missing)
            + ". Add them to .env or instagram-publisher/.env."
        )
    state_value = values.get("INSTAGRAM_PUBLISHER_STATE", "").strip()
    ledger_path = (
        Path(state_value).expanduser()
        if state_value
        else profile_ledger_path(profile_name)
    )
    if not ledger_path.is_absolute():
        ledger_path = (REPO_ROOT / ledger_path).resolve()
    configured_ffprobe = values.get("FFPROBE_PATH", "").strip()
    if configured_ffprobe:
        ffprobe_path = Path(configured_ffprobe).expanduser()
    elif DEFAULT_FFPROBE.is_file():
        ffprobe_path = DEFAULT_FFPROBE
    else:
        on_path = shutil.which("ffprobe")
        ffprobe_path = Path(on_path) if on_path else DEFAULT_FFPROBE
    return MetaConfig(
        api_version=api_version,
        app_id=values.get("META_APP_ID", "").strip(),
        app_secret=values.get("META_APP_SECRET", "").strip(),
        page_id=values.get("META_PAGE_ID", "").strip(),
        ig_user_id=ig_user_id,
        page_access_token=page_access_token,
        upload_access_token=upload_access_token,
        oauth_redirect_uri=values.get("META_OAUTH_REDIRECT_URI", "").strip(),
        ledger_path=ledger_path,
        ffprobe_path=ffprobe_path,
        oauth_config_id=values.get("META_OAUTH_CONFIG_ID", "").strip(),
        profile=profile_name,
        ig_username=values.get("META_IG_USERNAME", "").strip().lstrip("@"),
    )


def redact_secrets(text: str, secrets: tuple[str, ...] | list[str]) -> str:
    """Replace every non-empty secret value in text with [REDACTED]."""

    if not text:
        return text
    redacted = str(text)
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        redacted = redacted.replace(secret, "[REDACTED]")
        # Also redact URL-encoded forms of tokens when present in query strings.
        encoded = secret.replace("|", "%7C").replace(" ", "%20")
        if encoded != secret:
            redacted = redacted.replace(encoded, "[REDACTED]")
    # Redact common token-bearing query/form parameter names as a fallback.
    for key in ("access_token", "input_token", "fb_exchange_token"):
        redacted = re.sub(
            rf"({re.escape(key)}=)([^&\s\"']+)",
            r"\1[REDACTED]",
            redacted,
        )
    return redacted
