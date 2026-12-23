"""OAuth 2.0 Desktop-app flow; token.json stored mode 600, never printed."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .config import SCOPES, UploaderConfig, require_client_secrets, require_token
from .errors import ConfigError, PublishError


def _import_google_auth() -> tuple[Any, Any, Any]:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise PublishError(
            "Google client libraries not installed. Run: "
            ".venv/bin/python -m pip install -r youtube-uploader/requirements.txt"
        ) from exc
    return Request, Credentials, InstalledAppFlow


def save_token(credentials: Any, token_path: Path) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(token_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, credentials.to_json().encode("utf-8"))
    finally:
        os.close(fd)
    os.chmod(token_path, 0o600)


def run_auth_flow(config: UploaderConfig, *, port: int = 0) -> dict[str, Any]:
    """Interactive consent in the local browser; stores token.json."""
    require_client_secrets(config)
    _, _, InstalledAppFlow = _import_google_auth()
    flow = InstalledAppFlow.from_client_secrets_file(
        str(config.client_secrets_path), SCOPES
    )
    credentials = flow.run_local_server(port=port, prompt="consent")
    save_token(credentials, config.token_path)
    return {
        "ok": True,
        "profile": config.profile or "default",
        "token_path": str(config.token_path),
        "scopes": SCOPES,
        "has_refresh_token": bool(getattr(credentials, "refresh_token", None)),
        "next_step": (
            "publish.py doctor --online"
            + (f" --profile {config.profile}" if config.profile else "")
        ),
    }


def load_credentials(config: UploaderConfig) -> Any:
    """Load token.json, refreshing the access token when expired."""
    require_token(config)
    Request, Credentials, _ = _import_google_auth()
    try:
        credentials = Credentials.from_authorized_user_file(
            str(config.token_path), SCOPES
        )
    except Exception as exc:  # malformed token file; do not echo contents
        raise ConfigError(
            f"token.json at {config.token_path} could not be parsed; "
            "re-run auth to replace it"
        ) from exc
    if credentials and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except Exception as exc:
            raise PublishError(
                "OAuth token refresh failed (revoked or expired; note "
                "Testing-mode consent screens expire refresh tokens "
                "after 7 days). Re-run auth for this profile."
            ) from exc
        save_token(credentials, config.token_path)
    if not credentials or not credentials.valid:
        raise PublishError(
            "OAuth credentials are not valid; re-run auth for this profile"
        )
    return credentials
