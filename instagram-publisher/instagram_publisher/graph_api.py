"""Meta Graph API client for local-file Instagram Reels publishing."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

import requests

from .config import MetaConfig, redact_secrets
from .errors import GraphAPIError

# Meta error codes that are worth retrying with bounded backoff.
TRANSIENT_GRAPH_CODES = {1, 2, 4, 17, 32, 613}
# Business Use Case rate limit: stop rather than hammering the endpoint.
THROTTLED_GRAPH_CODE = 80002
# Invalid/expired access token.
REAUTH_GRAPH_CODE = 190
# is_ai_generated is always false for these code-made videos.
IS_AI_GENERATED = "false"


def _coerce_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


class GraphClient:
    """Small requests-based Graph API client with retries and redaction."""

    def __init__(
        self,
        config: MetaConfig,
        *,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        max_backoff: float = 30.0,
        timeout: tuple[float, float] = (15.0, 120.0),
    ):
        self.config = config
        self.session = session or requests.Session()
        self.sleep = sleep
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.max_backoff = max_backoff
        self.timeout = timeout

    def _redact(self, text: Any) -> str:
        cleaned = redact_secrets(str(text), self.config.secrets())
        # Redact token query/form parameters even if a token value was not
        # included in config.secrets() (for example an app id|secret token).
        for key in (
            "access_token",
            "input_token",
            "fb_exchange_token",
            "client_secret",
        ):
            marker = f"{key}="
            if marker in cleaned:
                parts = cleaned.split(marker)
                rebuilt = parts[0]
                for part in parts[1:]:
                    suffix = ""
                    for separator in ("&", " ", '"', "'", "\n", "\r"):
                        if separator in part:
                            suffix = separator + part.split(separator, 1)[1]
                            break
                    rebuilt += f"{marker}[REDACTED]{suffix}"
                cleaned = rebuilt
        return cleaned

    def _url(self, path: str) -> str:
        return (
            f"https://graph.facebook.com/{self.config.api_version}/"
            f"{path.lstrip('/')}"
        )

    def _parse_error_response(self, response: Any) -> GraphAPIError:
        status_code = _coerce_int(getattr(response, "status_code", None))
        body_text = ""
        try:
            body_text = response.text or ""
        except Exception:
            body_text = ""
        parsed: Any = None
        try:
            parsed = response.json()
        except Exception:
            parsed = None
        error = parsed.get("error") if isinstance(parsed, dict) else None
        if not isinstance(error, dict):
            error = {}
        code = _coerce_int(error.get("code"))
        subcode = _coerce_int(error.get("error_subcode"))
        message = str(error.get("message") or body_text or "Unknown Graph API error")
        error_type = str(error.get("type") or "")
        fbtrace_id = str(error.get("fbtrace_id") or "")
        details = [message]
        if code is not None:
            details.append(f"code={code}")
        if subcode is not None:
            details.append(f"subcode={subcode}")
        if error_type:
            details.append(f"type={error_type}")
        if fbtrace_id:
            details.append(f"fbtrace_id={fbtrace_id}")
        if status_code is not None:
            details.append(f"http={status_code}")
        clean_message = self._redact("; ".join(details))
        reauth = code == REAUTH_GRAPH_CODE
        throttled = code == THROTTLED_GRAPH_CODE
        transient = (
            status_code in {429, 500, 502, 503, 504}
            or code in TRANSIENT_GRAPH_CODES
        )
        retryable = transient and not throttled and not reauth
        if reauth:
            clean_message += (
                "; access token is invalid or expired. Re-authenticate with "
                "publisher.py auth-url / auth-exchange and update .env"
            )
        if throttled:
            clean_message += (
                "; Meta Business Use Case rate limit reached; stop and retry later"
            )
        return GraphAPIError(
            clean_message,
            status_code=status_code,
            code=code,
            subcode=subcode,
            transient=transient,
            retryable=retryable,
            reauth_required=reauth,
            throttled=throttled,
        )

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: tuple[float, float] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        attempts = (self.max_retries + 1) if retry else 1
        last_error: GraphAPIError | None = None
        for attempt in range(attempts):
            try:
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    headers=headers,
                    timeout=timeout or self.timeout,
                )
            except requests.RequestException as exc:
                last_error = GraphAPIError(
                    f"Network error calling Meta API: {self._redact(exc)}",
                    transient=True,
                    retryable=True,
                )
                if retry and attempt < attempts - 1:
                    self._backoff(attempt)
                    continue
                raise last_error from None
            except Exception as exc:
                raise GraphAPIError(
                    f"Unexpected Meta API client error: {self._redact(exc)}"
                ) from None

            status_code = _coerce_int(getattr(response, "status_code", None)) or 0
            parsed: Any = None
            parse_failed = False
            try:
                parsed = response.json()
            except Exception:
                parse_failed = True
            has_error_payload = isinstance(parsed, dict) and bool(parsed.get("error"))
            if status_code >= 400 or has_error_payload:
                last_error = self._parse_error_response(response)
                if retry and last_error.retryable and attempt < attempts - 1:
                    self._backoff(attempt, response)
                    continue
                raise last_error
            if parse_failed or not isinstance(parsed, dict):
                raw = ""
                try:
                    raw = response.text or ""
                except Exception:
                    raw = ""
                raise GraphAPIError(
                    f"Meta API returned non-JSON response: {self._redact(raw[:500])}",
                    status_code=status_code,
                )
            return parsed
        raise last_error or GraphAPIError("Meta API request failed")

    def _backoff(self, attempt: int, response: Any | None = None) -> None:
        delay = min(self.max_backoff, self.backoff_base * (2**attempt))
        if response is not None:
            retry_after = None
            try:
                retry_after = response.headers.get("Retry-After")
            except Exception:
                retry_after = None
            if retry_after is not None:
                try:
                    delay = max(delay, min(self.max_backoff, float(retry_after)))
                except (TypeError, ValueError):
                    pass
        self.sleep(delay)

    def create_reel_container(
        self,
        *,
        caption: str,
        share_to_feed: bool | None = None,
        cover_url: str | None = None,
        thumb_offset_ms: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "access_token": self.config.page_access_token,
            "is_ai_generated": IS_AI_GENERATED,
        }
        if share_to_feed is not None:
            payload["share_to_feed"] = "true" if share_to_feed else "false"
        if cover_url:
            payload["cover_url"] = cover_url
        if thumb_offset_ms is not None:
            payload["thumb_offset"] = str(int(thumb_offset_ms))
        response = self._request_json(
            "POST",
            self._url(f"{self.config.ig_user_id}/media"),
            data=payload,
        )
        container_id = response.get("id")
        upload_uri = response.get("uri") or response.get("upload_uri")
        if not container_id or not upload_uri:
            raise GraphAPIError(
                "Container creation response did not include id and upload uri: "
                + self._redact(json.dumps(response, ensure_ascii=False)[:500])
            )
        return response

    def upload_video(
        self,
        upload_uri: str,
        *,
        video_path: Path,
        offset: int,
        file_size: int,
    ) -> dict[str, Any]:
        if not str(upload_uri).startswith("https://"):
            raise GraphAPIError("Upload URI must be HTTPS")
        if offset < 0 or offset > file_size:
            raise GraphAPIError(f"Invalid upload offset {offset} for size {file_size}")
        remaining = file_size - offset
        headers = {
            "Authorization": f"OAuth {self.config.upload_access_token}",
            "offset": str(offset),
            "file_size": str(file_size),
            "Content-Length": str(remaining),
        }
        try:
            with Path(video_path).open("rb") as handle:
                handle.seek(offset)
                response = self.session.post(
                    upload_uri,
                    data=handle,
                    headers=headers,
                    timeout=(15.0, 900.0),
                )
        except requests.RequestException as exc:
            raise GraphAPIError(
                f"Network error uploading video bytes: {self._redact(exc)}",
                transient=True,
                retryable=True,
            ) from None
        status_code = _coerce_int(getattr(response, "status_code", None)) or 0
        parsed: Any = None
        try:
            parsed = response.json()
        except Exception:
            parsed = None
        if status_code >= 400 or (
            isinstance(parsed, dict) and parsed.get("error")
        ):
            raise self._parse_error_response(response)
        if isinstance(parsed, dict) and parsed.get("success") is False:
            raise GraphAPIError(
                "Meta rejected the binary upload: "
                + self._redact(json.dumps(parsed, ensure_ascii=False)[:500])
            )
        if isinstance(parsed, dict):
            return parsed
        try:
            raw = response.text or ""
        except Exception:
            raw = ""
        return {"success": True, "raw": self._redact(raw[:500])}

    def get_container_status(self, container_id: str) -> dict[str, Any]:
        return self._request_json(
            "GET",
            self._url(container_id),
            params={
                "fields": "id,status,status_code,video_status",
                "access_token": self.config.page_access_token,
            },
        )

    @staticmethod
    def uploaded_bytes_from_status(container: dict[str, Any]) -> int:
        video_status = container.get("video_status")
        if isinstance(video_status, list):
            video_status = video_status[0] if video_status else {}
        if not isinstance(video_status, dict):
            return 0
        uploading = video_status.get("uploading_phase") or {}
        if not isinstance(uploading, dict):
            return 0
        for key in ("bytes_transfered", "bytes_transferred", "bytes_uploaded"):
            value = _coerce_int(uploading.get(key))
            if value is not None:
                return max(0, value)
        return 0

    def get_publishing_limit(self) -> dict[str, Any]:
        response = self._request_json(
            "GET",
            self._url(f"{self.config.ig_user_id}/content_publishing_limit"),
            params={
                "fields": "config,quota_usage",
                "access_token": self.config.page_access_token,
            },
        )
        return response

    def publish_reel(self, container_id: str) -> dict[str, Any]:
        response = self._request_json(
            "POST",
            self._url(f"{self.config.ig_user_id}/media_publish"),
            data={
                "creation_id": container_id,
                "access_token": self.config.page_access_token,
            },
            retry=False,
        )
        if not response.get("id"):
            raise GraphAPIError(
                "media_publish response did not include a media id: "
                + self._redact(json.dumps(response, ensure_ascii=False)[:500])
            )
        return response

    def get_media_receipt(self, media_id: str) -> dict[str, Any]:
        return self._request_json(
            "GET",
            self._url(media_id),
            params={
                "fields": "id,permalink,thumbnail_url,media_type,media_product_type,timestamp",
                "access_token": self.config.page_access_token,
            },
        )

    def get_ig_account(self) -> dict[str, Any]:
        return self._request_json(
            "GET",
            self._url(self.config.ig_user_id),
            params={
                "fields": "id,username",
                "access_token": self.config.page_access_token,
            },
        )

    def debug_token(self, token: str) -> dict[str, Any]:
        if not self.config.app_id or not self.config.app_secret:
            raise GraphAPIError(
                "META_APP_ID and META_APP_SECRET are required for debug_token"
            )
        response = self._request_json(
            "GET",
            self._url("debug_token"),
            params={
                "input_token": token,
                "access_token": f"{self.config.app_id}|{self.config.app_secret}",
            },
        )
        data = response.get("data")
        if not isinstance(data, dict):
            raise GraphAPIError("debug_token response did not include data")
        return data
