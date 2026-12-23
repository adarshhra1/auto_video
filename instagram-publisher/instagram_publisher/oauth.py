"""Facebook Login for Business OAuth helpers for one-time setup."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from .config import MetaConfig, redact_secrets
from .errors import GraphAPIError

DEFAULT_SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
)


def build_auth_url(
    *,
    api_version: str,
    app_id: str,
    redirect_uri: str,
    state: str | None = None,
    scopes: list[str] | tuple[str, ...] | None = None,
    config_id: str | None = None,
) -> tuple[str, str]:
    if not app_id:
        raise GraphAPIError("META_APP_ID is required to build the login URL")
    if not redirect_uri:
        raise GraphAPIError("--redirect-uri is required")
    chosen_state = state or secrets.token_urlsafe(16)
    params: dict[str, str] = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "state": chosen_state,
        "response_type": "code",
    }
    if config_id:
        # Facebook Login for Business configurations carry the permissions
        # and token type; config_id replaces scope in the dialog URL.
        params["config_id"] = config_id
        params["override_default_response_type"] = "true"
    else:
        scope_list = list(scopes) if scopes else list(DEFAULT_SCOPES)
        params["scope"] = ",".join(scope_list)
    query = urlencode(params)
    url = f"https://www.facebook.com/{api_version}/dialog/oauth?{query}"
    return url, chosen_state


def _graph_url(config: MetaConfig, path: str) -> str:
    return f"https://graph.facebook.com/{config.api_version}/{path.lstrip('/')}"


def _get_json(
    url: str,
    params: dict[str, Any],
    *,
    secrets_to_redact: tuple[str, ...] | list[str],
) -> dict[str, Any]:
    try:
        response = requests.get(url, params=params, timeout=(15, 60))
    except requests.RequestException as exc:
        raise GraphAPIError(
            "Network error during OAuth: "
            + redact_secrets(str(exc), secrets_to_redact),
            transient=True,
            retryable=True,
        ) from None
    try:
        payload = response.json()
    except Exception:
        payload = None
    if response.status_code >= 400 or (
        isinstance(payload, dict) and payload.get("error")
    ):
        message = "OAuth request failed"
        code = None
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            error = payload["error"]
            message = str(error.get("message") or message)
            code = error.get("code")
        else:
            try:
                message = (response.text or message)[:500]
            except Exception:
                pass
        message = redact_secrets(message, secrets_to_redact)
        raise GraphAPIError(
            f"{message} (http={response.status_code}"
            + (f", code={code}" if code is not None else "")
            + ")",
            status_code=response.status_code,
            code=code,
        )
    if not isinstance(payload, dict):
        raise GraphAPIError("OAuth endpoint returned invalid JSON")
    return payload


def exchange_code_for_user_token(
    config: MetaConfig,
    *,
    code: str,
    redirect_uri: str,
) -> dict[str, Any]:
    if not config.app_id or not config.app_secret:
        raise GraphAPIError("META_APP_ID and META_APP_SECRET are required")
    if not code:
        raise GraphAPIError("Authorization code is required")
    if not redirect_uri:
        raise GraphAPIError("Redirect URI is required")
    return _get_json(
        _graph_url(config, "oauth/access_token"),
        {
            "client_id": config.app_id,
            "client_secret": config.app_secret,
            "redirect_uri": redirect_uri,
            "code": code,
        },
        secrets_to_redact=(config.app_secret, code),
    )


def exchange_for_long_lived_user_token(
    config: MetaConfig,
    *,
    user_token: str,
) -> dict[str, Any]:
    if not config.app_id or not config.app_secret:
        raise GraphAPIError("META_APP_ID and META_APP_SECRET are required")
    return _get_json(
        _graph_url(config, "oauth/access_token"),
        {
            "grant_type": "fb_exchange_token",
            "client_id": config.app_id,
            "client_secret": config.app_secret,
            "fb_exchange_token": user_token,
        },
        secrets_to_redact=(config.app_secret, user_token),
    )


def list_pages(config: MetaConfig, *, user_token: str) -> list[dict[str, Any]]:
    payload = _get_json(
        _graph_url(config, "me/accounts"),
        {
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": user_token,
        },
        secrets_to_redact=(user_token,),
    )
    data = payload.get("data")
    if not isinstance(data, list):
        raise GraphAPIError("me/accounts response did not contain a data list")
    return [item for item in data if isinstance(item, dict)]


def select_page(
    pages: list[dict[str, Any]],
    *,
    page_id: str | None = None,
) -> dict[str, Any]:
    if not pages:
        raise GraphAPIError(
            "No Facebook Pages returned for this user; connect the Instagram account to a Page"
        )
    if page_id:
        for page in pages:
            if str(page.get("id")) == str(page_id):
                return page
        available = ", ".join(
            f"{page.get('name', '?')} ({page.get('id', '?')})" for page in pages
        )
        raise GraphAPIError(
            f"Page id {page_id} not found in accessible pages: {available}"
        )
    if len(pages) == 1:
        return pages[0]
    available = ", ".join(
        f"{page.get('name', '?')} ({page.get('id', '?')})" for page in pages
    )
    raise GraphAPIError(
        f"Multiple Facebook Pages found; pass --page-id. Available: {available}"
    )


def resolve_page_credentials(
    config: MetaConfig,
    *,
    user_token: str,
    page_id: str | None = None,
) -> dict[str, Any]:
    pages = list_pages(config, user_token=user_token)
    selected = select_page(pages, page_id=page_id)
    page_id_value = str(selected.get("id"))
    page_name = str(selected.get("name") or "")
    page_token = str(selected.get("access_token") or "")
    ig_account = selected.get("instagram_business_account")
    if not isinstance(ig_account, dict):
        ig_account = {}
    if not page_token or not ig_account.get("id"):
        detail = _get_json(
            _graph_url(config, page_id_value),
            {
                "fields": "id,name,access_token,instagram_business_account{id,username}",
                "access_token": user_token,
            },
            secrets_to_redact=(user_token,),
        )
        page_name = str(detail.get("name") or page_name)
        page_token = str(detail.get("access_token") or page_token)
        ig_account = detail.get("instagram_business_account") or ig_account
    if not page_token:
        raise GraphAPIError(f"Could not retrieve a Page access token for Page {page_id_value}")
    if not isinstance(ig_account, dict) or not ig_account.get("id"):
        raise GraphAPIError(
            f"Page {page_id_value} has no connected instagram_business_account; "
            "connect the Instagram Professional account to this Page first"
        )
    return {
        "page_id": page_id_value,
        "page_name": page_name,
        "page_access_token": page_token,
        "ig_user_id": str(ig_account["id"]),
        "ig_username": str(ig_account.get("username") or ""),
    }


def complete_oauth(
    config: MetaConfig,
    *,
    code: str,
    redirect_uri: str,
    page_id: str | None = None,
) -> dict[str, Any]:
    short = exchange_code_for_user_token(
        config,
        code=code,
        redirect_uri=redirect_uri,
    )
    short_token = short.get("access_token")
    if not short_token:
        raise GraphAPIError("OAuth token exchange did not return an access_token")
    long = exchange_for_long_lived_user_token(config, user_token=str(short_token))
    user_token = long.get("access_token") or short_token
    credentials = resolve_page_credentials(
        config,
        user_token=str(user_token),
        page_id=page_id,
    )
    credentials["user_token_expires_in"] = long.get("expires_in")
    # Meta's resumable-upload examples use the user access token in the
    # rupload Authorization header, while container/publish use the Page
    # token. Keep both so each stage can use its documented token type.
    credentials["user_access_token"] = str(user_token)
    return credentials


def _format_env_value(value: str) -> str:
    text = str(value)
    if not text or re.search(r"[\s#\"']", text):
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text


def write_env_file(path: Path | str, values: dict[str, str]) -> Path:
    env_path = Path(path).expanduser()
    env_path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    output: list[str] = []
    for line in existing_lines:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=", line)
        if match and match.group(1) in values:
            key = match.group(1)
            output.append(f"{key}={_format_env_value(values[key])}")
            seen.add(key)
        else:
            output.append(line)
    for key, value in values.items():
        if key not in seen:
            output.append(f"{key}={_format_env_value(value)}")
    env_path.write_text("\n".join(output).rstrip("\n") + "\n", encoding="utf-8")
    os.chmod(env_path, 0o600)
    return env_path


def env_values_for_credentials(
    config: MetaConfig,
    credentials: dict[str, Any],
    *,
    redirect_uri: str,
) -> dict[str, str]:
    values = {
        "META_GRAPH_API_VERSION": config.api_version,
        "META_APP_ID": config.app_id,
        "META_APP_SECRET": config.app_secret,
        "META_PAGE_ID": str(credentials["page_id"]),
        "META_IG_USER_ID": str(credentials["ig_user_id"]),
        "META_IG_USERNAME": str(credentials.get("ig_username") or ""),
        "META_PAGE_ACCESS_TOKEN": str(credentials["page_access_token"]),
        "META_OAUTH_REDIRECT_URI": redirect_uri,
    }
    if credentials.get("user_access_token"):
        values["META_UPLOAD_ACCESS_TOKEN"] = str(credentials["user_access_token"])
    if config.oauth_config_id:
        values["META_OAUTH_CONFIG_ID"] = config.oauth_config_id
    return values
