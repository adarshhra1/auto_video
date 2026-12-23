"""Twitch Helix HTTP client with pagination, bounded retries and rate-limit handling."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from clipper.twitch.auth import AuthForbidden, AuthRequired, TwitchApiError, TwitchAuth

HELIX_BASE = "https://api.twitch.tv/helix"


@dataclass
class HelixPage:
    items: list[dict[str, Any]]
    cursor: str | None
    total: int | None
    rate_limit: dict[str, str] = field(default_factory=dict)


class HelixClient:
    def __init__(
        self,
        auth: TwitchAuth,
        http_client: httpx.Client | None = None,
        base_url: str = HELIX_BASE,
        max_retries: int = 3,
        backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] | None = None,
        max_rate_limit_wait: float = 30.0,
    ):
        self.auth = auth
        self.http = http_client or httpx.Client(timeout=20.0)
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.sleep = sleep or time.sleep
        self.max_rate_limit_wait = max_rate_limit_wait
        self.request_count = 0
        self.last_rate_limit: dict[str, str] = {}
        self.request_log: list[dict[str, Any]] = []

    def request(self, method: str, path: str, params: dict[str, Any] | None = None,
                headers: dict[str, str] | None = None, use_app_token: bool = True) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        attempt = 0
        refreshed = False
        while True:
            attempt += 1
            req_headers = dict(headers or {})
            if use_app_token:
                req_headers.update(self.auth.auth_headers())
            else:
                req_headers.setdefault("Client-Id", self.auth.client_id)
            self.request_count += 1
            try:
                resp = self.http.request(method, url, params=params, headers=req_headers)
            except httpx.HTTPError as exc:
                if attempt > self.max_retries:
                    raise TwitchApiError(0, f"network error after retries: {type(exc).__name__}", retryable=True) from exc
                self._backoff(attempt)
                continue
            self.last_rate_limit = {
                k.lower(): v for k, v in resp.headers.items() if k.lower().startswith("ratelimit-")
            }
            self.request_log.append({
                "method": method, "path": path.split("?")[0], "status": resp.status_code,
                "attempt": attempt, "params_keys": _param_keys(params),
            })
            if resp.status_code == 401 and use_app_token and not refreshed:
                self.auth.get_app_token(force_refresh=True)
                refreshed = True
                continue
            if resp.status_code == 401:
                raise AuthRequired("Twitch API returned 401; re-authentication required")
            if resp.status_code == 403:
                raise AuthForbidden("Twitch API returned 403 (forbidden/insufficient scope)")
            if resp.status_code == 429:
                if attempt > self.max_retries:
                    raise TwitchApiError(429, "Twitch rate limit persisted after retries", retryable=True)
                wait = self._retry_after(resp, attempt)
                self.sleep(min(wait, self.max_rate_limit_wait))
                continue
            if 500 <= resp.status_code < 600:
                if attempt > self.max_retries:
                    raise TwitchApiError(resp.status_code, "Twitch transient server error", retryable=True)
                self._backoff(attempt)
                continue
            if resp.status_code == 404:
                raise TwitchApiError(404, "Twitch resource not found", retryable=False)
            if resp.status_code >= 400:
                raise TwitchApiError(resp.status_code, f"Twitch API error HTTP {resp.status_code}", body=_safe_json(resp))
            return resp.json() if resp.content else {}

    def _backoff(self, attempt: int) -> None:
        self.sleep(self.backoff_seconds * (2 ** max(0, attempt - 1)))

    def _retry_after(self, resp: httpx.Response, attempt: int) -> float:
        raw = resp.headers.get("Retry-After")
        if raw:
            try:
                return max(0.0, float(raw))
            except ValueError:
                pass
        rl_reset = resp.headers.get("Ratelimit-Reset")
        if rl_reset:
            try:
                import time as _t
                return max(0.0, float(rl_reset) - _t.time())
            except ValueError:
                pass
        return self.backoff_seconds * attempt

    def get(self, path: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        return self.request("GET", path, params=params, **kwargs)

    def post(self, path: str, json_body: dict[str, Any] | None = None,
             params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        headers = kwargs.pop("headers", {}) or {}
        headers.update(self.auth.auth_headers())
        resp = self.http.post(url, json=json_body, params=params, headers=headers)
        if resp.status_code >= 400:
            raise TwitchApiError(resp.status_code, f"Twitch POST failed HTTP {resp.status_code}", body=_safe_json(resp))
        return resp.json() if resp.content else {}

    def paginate(self, path: str, params: dict[str, Any] | None = None,
                 max_pages: int = 10, max_results: int = 1000,
                 stop_when: Callable[[dict[str, Any]], bool] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Follow cursors within explicit page/result budgets and record truncation."""
        items: list[dict[str, Any]] = []
        params = dict(params or {})
        pages = 0
        cursor: str | None = None
        truncated = False
        queries: list[dict[str, Any]] = []
        while True:
            if pages >= max_pages or len(items) >= max_results:
                truncated = True
                break
            page_params = dict(params)
            if cursor:
                page_params["after"] = cursor
            queries.append({"path": path, "params": {k: v for k, v in page_params.items()},
                            "page": pages + 1})
            payload = self.get(path, params=page_params)
            pages += 1
            batch = payload.get("data", [])
            stop = False
            for item in batch:
                if len(items) >= max_results:
                    truncated = True
                    break
                if stop_when and stop_when(item):
                    stop = True
                    break
                items.append(item)
            if truncated or stop:
                break
            cursor = (payload.get("pagination") or {}).get("cursor")
            if not cursor or not batch:
                break
        meta = {
            "pages": pages,
            "queries": queries,
            "truncated": truncated,
            "rate_limit": dict(self.last_rate_limit),
        }
        return items, meta


def _param_keys(params: Any) -> list[str]:
    if not params:
        return []
    if hasattr(params, "keys"):
        return sorted(str(k) for k in params.keys())
    return sorted({str(k) for k, _ in params})


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return None
