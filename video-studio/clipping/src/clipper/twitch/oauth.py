"""Interactive Twitch user OAuth (Authorization Code flow) for `user:read:chat`.

The user completes browser consent; this helper only listens on loopback for the
redirect, exchanges the code using the app credentials, validates the granted
scope, and stores the user access token + login in the local secrets file.
"""
from __future__ import annotations

import os
import secrets as pysecrets
import tempfile
import threading
import time
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from clipper.twitch.auth import AuthForbidden, AuthRequired, REQUIRED_CHAT_SCOPE, TwitchApiError

AUTHORIZE_URL = "https://id.twitch.tv/oauth2/authorize"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
DEFAULT_REDIRECT_URI = "http://localhost:3000/auth/twitch/callback"


@dataclass
class OAuthLoginResult:
    login: str
    user_id: str | None
    scopes: tuple[str, ...]
    expires_in: float
    secrets_file: str
    refresh_token_saved: bool


def build_authorize_url(client_id: str, redirect_uri: str, state: str,
                        scopes: tuple[str, ...] = (REQUIRED_CHAT_SCOPE,)) -> str:
    if REQUIRED_CHAT_SCOPE not in scopes:
        raise ValueError(f"scope {REQUIRED_CHAT_SCOPE} is required")
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "state": state,
    })
    return f"{AUTHORIZE_URL}?{query}"


def validate_local_redirect(redirect_uri: str) -> tuple[str, int, str]:
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("redirect URI must be http://localhost:<port> or http://127.0.0.1:<port>")
    if not parsed.port:
        raise ValueError("redirect URI must include an explicit local port")
    return parsed.hostname, parsed.port, parsed.path or "/"


def update_secrets_file(path: Path, updates: dict[str, str]) -> None:
    """Merge key=value updates into an ignored secrets file atomically with mode 600."""
    path = Path(path).expanduser()
    existing_lines: list[str] = []
    if path.exists():
        existing_lines = path.read_text().splitlines()
    remaining = dict(updates)
    out: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".secrets-", dir=str(path.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write("\n".join(out) + "\n")
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str,
                  http_client: httpx.Client | None = None) -> dict[str, Any]:
    client = http_client or httpx.Client(timeout=20.0)
    resp = client.post(TOKEN_URL, data={
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    })
    if resp.status_code in (400, 401, 403):
        raise AuthRequired(f"Twitch user OAuth token exchange rejected (HTTP {resp.status_code})")
    if resp.status_code >= 500:
        raise TwitchApiError(resp.status_code, "Twitch token endpoint unavailable", retryable=True)
    if resp.status_code >= 400:
        raise TwitchApiError(resp.status_code, "Twitch user OAuth token exchange failed")
    payload = resp.json()
    if not payload.get("access_token"):
        raise AuthRequired("Twitch token response did not include an access token")
    return payload


def validate_user_access_token(access_token: str, http_client: httpx.Client | None = None) -> dict[str, Any]:
    client = http_client or httpx.Client(timeout=20.0)
    resp = client.get(VALIDATE_URL, headers={"Authorization": f"OAuth {access_token}"})
    if resp.status_code == 401:
        raise AuthRequired("Twitch user access token is invalid or expired")
    if resp.status_code >= 400:
        raise AuthForbidden(f"Twitch user token validation failed (HTTP {resp.status_code})")
    payload = resp.json()
    scopes = tuple(payload.get("scopes", []))
    if REQUIRED_CHAT_SCOPE not in scopes:
        raise AuthForbidden(f"user token lacks required scope {REQUIRED_CHAT_SCOPE}")
    return payload


class _CallbackHandler(BaseHTTPRequestHandler):
    result: dict[str, str] = {}

    def do_GET(self) -> None:  # noqa: N802 (stdlib handler naming)
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        self.result.clear()
        self.result.update({k: v[0] for k, v in query.items() if v})
        body = (
            "<!doctype html><html><body><h2>Twitch authorization received.</h2>"
            "<p>You can close this tab and return to the terminal.</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def run_user_oauth_login(
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    secrets_file: Path,
    open_browser: bool = True,
    http_client: httpx.Client | None = None,
    log: Callable[[str], None] = print,
    timeout_seconds: float = 300.0,
    clock: Callable[[], float] = time.monotonic,
) -> OAuthLoginResult:
    if not client_id or not client_secret:
        raise AuthRequired("TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are required for user OAuth")
    host, port, path = validate_local_redirect(redirect_uri)
    state = pysecrets.token_urlsafe(24)
    authorize_url = build_authorize_url(client_id, redirect_uri, state)

    holder: dict[str, str] = {}

    class Handler(_CallbackHandler):
        result = holder

    # Accept only the path registered with Twitch; the server itself remains loopback-only.
    class PathHandler(Handler):
        def do_GET(self) -> None:  # noqa: N802
            if urlparse(self.path).path != path:
                self.send_error(404)
                return
            super().do_GET()

    try:
        server = HTTPServer(("127.0.0.1", port), PathHandler)
    except OSError as exc:
        if getattr(exc, "errno", None) in {1, 48, 98, 10048}:
            detail = "is blocked by local permissions" if exc.errno == 1 else "is already in use"
            raise AuthRequired(
                f"callback port {port} {detail}. Stop the local service using it, "
                "or register another redirect URI and pass that URI with --redirect-uri."
            ) from exc
        raise
    server.timeout = 0.5
    try:
        if open_browser:
            webbrowser.open(authorize_url)
        else:
            log(f"Open this URL in your browser and authorize only {REQUIRED_CHAT_SCOPE}:\n{authorize_url}")
        log(f"Waiting for Twitch OAuth callback on {redirect_uri} (timeout {int(timeout_seconds)}s)...")
        deadline = clock() + timeout_seconds
        while not holder and clock() < deadline:
            server.handle_request()
        if not holder:
            raise AuthRequired("timed out waiting for Twitch OAuth callback")
        if holder.get("error"):
            raise AuthRequired(f"Twitch authorization failed: {holder.get('error')}")
        if holder.get("state") != state:
            raise AuthRequired("Twitch OAuth state mismatch; start the login flow again")
        code = holder.get("code")
        if not code:
            raise AuthRequired("Twitch OAuth callback did not include an authorization code")
        token_payload = exchange_code(client_id, client_secret, code, redirect_uri, http_client=http_client)
        access_token = str(token_payload["access_token"])
        validated = validate_user_access_token(access_token, http_client=http_client)
        login = str(validated.get("login") or "")
        updates = {
            "TWITCH_USER_ACCESS_TOKEN": access_token,
            "TWITCH_USER_LOGIN": login,
        }
        refresh_token = token_payload.get("refresh_token")
        if refresh_token:
            updates["TWITCH_USER_REFRESH_TOKEN"] = str(refresh_token)
        update_secrets_file(secrets_file, updates)
        expires_in = float(token_payload.get("expires_in") or validated.get("expires_in") or 0.0)
        return OAuthLoginResult(
            login=login,
            user_id=str(validated.get("user_id")) if validated.get("user_id") else None,
            scopes=tuple(validated.get("scopes", [])),
            expires_in=expires_in,
            secrets_file=str(secrets_file),
            refresh_token_saved=bool(refresh_token),
        )
    finally:
        server.server_close()
