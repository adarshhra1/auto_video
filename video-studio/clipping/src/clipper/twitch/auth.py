"""Twitch OAuth: app access tokens (Client Credentials) and minimum-scope user tokens."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx

from clipper.config import redact
from clipper.paths import iso_utc, utcnow

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
REQUIRED_CHAT_SCOPE = "user:read:chat"


class AuthRequired(RuntimeError):
    """Missing user consent/token or expired credentials needing user action."""


class AuthForbidden(RuntimeError):
    """Credentials authenticated but do not carry the required scope/join permission."""


class TwitchApiError(RuntimeError):
    def __init__(self, status: int, message: str, retryable: bool = False, body: Any = None):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.body = body


@dataclass
class Token:
    value: str = field(repr=False)
    expires_at_monotonic: float
    scopes: tuple[str, ...] = ()
    user_id: str | None = None
    login: str | None = None
    obtained_at_utc: str = ""

    def valid(self, skew_seconds: float = 60.0, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        return current < self.expires_at_monotonic - skew_seconds

    def redacted_dict(self) -> dict[str, Any]:
        return {
            "value": "[REDACTED]",
            "expires_at_monotonic": self.expires_at_monotonic,
            "scopes": list(self.scopes),
            "user_id": self.user_id,
            "login": self.login,
            "obtained_at_utc": self.obtained_at_utc,
        }


class TwitchAuth:
    """Handles Client Credentials app tokens and validates user chat tokens.

    App tokens are renewed by starting a new Client Credentials flow (never via
    user refresh tokens). User tokens are only validated here; they must come
    from the user's external OAuth consent with `user:read:chat`.
    """

    def __init__(
        self,
        client_id: str | None,
        client_secret: str | None,
        user_access_token: str | None = None,
        user_login: str | None = None,
        http_client: httpx.Client | None = None,
        clock: Callable[[], float] | None = None,
        cache_path: Path | None = None,
        user_refresh_token: str | None = None,
        secrets_file: Path | None = None,
    ):
        self.client_id = client_id or ""
        self.client_secret = client_secret or ""
        self.user_access_token = user_access_token or ""
        self.user_login = user_login or ""
        self.user_refresh_token = user_refresh_token or ""
        self.secrets_file = Path(secrets_file).expanduser() if secrets_file else None
        self.http = http_client or httpx.Client(timeout=15.0)
        self.clock = clock or time.monotonic
        self.cache_path = cache_path
        self._app_token: Token | None = None
        self._user_token: Token | None = None
        if cache_path and cache_path.exists():
            self._load_cache()

    def __repr__(self) -> str:  # never expose secrets
        return f"TwitchAuth(client_id={'set' if self.client_id else 'missing'}, user_login={self.user_login or None!r})"

    def has_app_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _load_cache(self) -> None:
        try:
            raw = json.loads(self.cache_path.read_text())  # type: ignore[union-attr]
        except Exception:
            return
        if raw.get("client_id") != self.client_id:
            return
        exp = float(raw.get("expires_at_monotonic", 0.0))
        if raw.get("access_token") and exp > self.clock():
            self._app_token = Token(raw["access_token"], exp, obtained_at_utc=raw.get("obtained_at_utc", ""))

    def _save_cache(self) -> None:
        if not self.cache_path or not self._app_token:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "client_id": self.client_id,
            "access_token": self._app_token.value,
            "expires_at_monotonic": self._app_token.expires_at_monotonic,
            "obtained_at_utc": self._app_token.obtained_at_utc,
        }
        # Store restricted permissions: token cache is local/ignored.
        self.cache_path.write_text(json.dumps(payload))
        try:
            self.cache_path.chmod(0o600)
        except OSError:
            pass

    def get_app_token(self, force_refresh: bool = False) -> Token:
        if not force_refresh and self._app_token and self._app_token.valid(now=self.clock()):
            return self._app_token
        if not self.has_app_credentials():
            raise AuthRequired(
                "TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are required for Helix discovery. "
                "Set them in the environment, Keychain, or CLIPPER_SECRETS_FILE (never paste secrets into chat)."
            )
        try:
            resp = self.http.post(
                TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "grant_type": "client_credentials",
                },
            )
        except httpx.HTTPError as exc:
            raise TwitchApiError(0, f"token request failed: {type(exc).__name__}", retryable=True) from exc
        if resp.status_code in (400, 401, 403):
            raise AuthRequired(f"Twitch app token rejected (HTTP {resp.status_code}); check client credentials")
        if resp.status_code >= 500:
            raise TwitchApiError(resp.status_code, "Twitch token endpoint unavailable", retryable=True)
        if resp.status_code >= 400:
            raise TwitchApiError(resp.status_code, "Twitch token request failed")
        data = resp.json()
        token = str(data["access_token"])
        expires_in = float(data.get("expires_in", 3600))
        self._app_token = Token(
            value=token,
            expires_at_monotonic=self.clock() + expires_in,
            obtained_at_utc=iso_utc(utcnow()),
        )
        self._save_cache()
        return self._app_token

    def refresh_user_token(self) -> str:
        """Refresh the user access token using the stored refresh token and persist it."""
        if not self.user_refresh_token:
            raise AuthRequired(
                "Twitch user access token expired and no refresh token is stored; re-run oauth-login"
            )
        if not self.has_app_credentials():
            raise AuthRequired("TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are required to refresh user OAuth")
        try:
            resp = self.http.post(TOKEN_URL, data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": self.user_refresh_token,
            })
        except httpx.HTTPError as exc:
            raise TwitchApiError(0, f"user token refresh failed: {type(exc).__name__}", retryable=True) from exc
        if resp.status_code in (400, 401, 403):
            raise AuthRequired(
                f"Twitch user refresh token rejected (HTTP {resp.status_code}); re-run oauth-login"
            )
        if resp.status_code >= 500:
            raise TwitchApiError(resp.status_code, "Twitch token endpoint unavailable", retryable=True)
        if resp.status_code >= 400:
            raise TwitchApiError(resp.status_code, "Twitch user token refresh failed")
        payload = resp.json()
        token = payload.get("access_token")
        if not token:
            raise AuthRequired("Twitch user token refresh response did not include an access token")
        self.user_access_token = str(token)
        if payload.get("refresh_token"):
            self.user_refresh_token = str(payload["refresh_token"])
        self._persist_user_tokens(payload)
        return self.user_access_token

    def _persist_user_tokens(self, payload: dict[str, Any]) -> None:
        if not self.secrets_file:
            return
        try:
            from clipper.twitch.oauth import update_secrets_file

            updates = {"TWITCH_USER_ACCESS_TOKEN": self.user_access_token}
            if self.user_refresh_token:
                updates["TWITCH_USER_REFRESH_TOKEN"] = self.user_refresh_token
            if self.user_login:
                updates["TWITCH_USER_LOGIN"] = self.user_login
            update_secrets_file(self.secrets_file, updates)
        except Exception:
            # Persistence failure must not break in-memory refresh; next run may refresh again.
            pass

    def validate_user_token(self, allow_refresh: bool = True) -> Token:
        """Validate user token and enforce minimum read-chat scope; refresh once if available."""
        if not self.user_access_token and self.user_refresh_token:
            self.refresh_user_token()
        if not self.user_access_token:
            raise AuthRequired(
                "No Twitch user access token for EventSub chat. Complete user OAuth with scope "
                "user:read:chat in your browser and store the token locally (Keychain or ignored file)."
            )
        refreshed = False
        while True:
            try:
                resp = self.http.get(VALIDATE_URL, headers={"Authorization": f"OAuth {self.user_access_token}"})
            except httpx.HTTPError as exc:
                raise TwitchApiError(0, f"user token validation failed: {type(exc).__name__}", retryable=True) from exc
            if resp.status_code == 401:
                if allow_refresh and not refreshed and self.user_refresh_token:
                    self.refresh_user_token()
                    refreshed = True
                    continue
                raise AuthRequired("Twitch user access token is invalid or expired; re-authorize in browser")
            if resp.status_code >= 400:
                raise AuthForbidden(f"Twitch user token validation failed (HTTP {resp.status_code})")
            break
        data = resp.json()
        scopes = tuple(data.get("scopes", []))
        if REQUIRED_CHAT_SCOPE not in scopes:
            raise AuthForbidden(
                f"user token lacks required scope {REQUIRED_CHAT_SCOPE}; request only minimum scopes"
            )
        self._user_token = Token(
            value=self.user_access_token,
            expires_at_monotonic=self.clock() + float(data.get("expires_in", 3600)),
            scopes=scopes,
            user_id=str(data.get("user_id")) if data.get("user_id") else None,
            login=data.get("login"),
            obtained_at_utc=iso_utc(utcnow()),
        )
        if not self.user_login and self._user_token.login:
            self.user_login = self._user_token.login
        return self._user_token

    def auth_headers(self) -> dict[str, str]:
        token = self.get_app_token()
        return {"Client-Id": self.client_id, "Authorization": f"Bearer {token.value}"}

    def redacted_state(self) -> dict[str, Any]:
        return {
            "client_id_set": bool(self.client_id),
            "client_secret_set": bool(self.client_secret),
            "user_token_set": bool(self.user_access_token),
            "user_login": self.user_login or None,
            "app_token": self._app_token.redacted_dict() if self._app_token else None,
        }

    def safe_log_fields(self) -> dict[str, Any]:
        return redact(self.redacted_state(), {"client_secret": self.client_secret, "token": self.user_access_token})
