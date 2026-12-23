from __future__ import annotations

import stat
from pathlib import Path

import pytest

from instagram_publisher.config import MetaConfig
from instagram_publisher.errors import GraphAPIError
from instagram_publisher import oauth


def _config(tmp_path: Path) -> MetaConfig:
    return MetaConfig(
        api_version="v27.0",
        app_id="app-id",
        app_secret="app-secret",
        page_id="",
        ig_user_id="",
        page_access_token="",
        upload_access_token="",
        oauth_redirect_uri="http://localhost:8765/callback",
        ledger_path=tmp_path / "state.sqlite3",
        ffprobe_path=tmp_path / "ffprobe",
    )


def test_build_auth_url_contains_required_parameters() -> None:
    url, state = oauth.build_auth_url(
        api_version="v27.0",
        app_id="12345",
        redirect_uri="http://localhost:8765/callback",
        state="fixed-state",
    )
    assert url.startswith("https://www.facebook.com/v27.0/dialog/oauth?")
    assert "client_id=12345" in url
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8765%2Fcallback" in url
    assert "state=fixed-state" in url
    assert "instagram_content_publish" in url
    assert "pages_show_list" in url
    assert "response_type=code" in url
    assert state == "fixed-state"


def test_select_page_handles_single_multiple_and_explicit_page() -> None:
    pages = [
        {"id": "p1", "name": "Page One", "access_token": "t1"},
        {"id": "p2", "name": "Page Two", "access_token": "t2"},
    ]
    assert oauth.select_page([pages[0]])["id"] == "p1"
    assert oauth.select_page(pages, page_id="p2")["id"] == "p2"
    with pytest.raises(GraphAPIError) as excinfo:
        oauth.select_page(pages)
    assert "Multiple Facebook Pages" in str(excinfo.value)
    with pytest.raises(GraphAPIError):
        oauth.select_page(pages, page_id="missing")


def test_write_env_file_updates_preserves_other_keys_and_sets_mode(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=keep-me\nMETA_IG_USER_ID=old\n", encoding="utf-8")
    oauth.write_env_file(
        env_file,
        {
            "META_IG_USER_ID": "new-id",
            "META_PAGE_ACCESS_TOKEN": "token with space",
            "META_GRAPH_API_VERSION": "v27.0",
        },
    )
    text = env_file.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=keep-me" in text
    assert "META_IG_USER_ID=new-id" in text
    assert 'META_PAGE_ACCESS_TOKEN="token with space"' in text
    assert "META_GRAPH_API_VERSION=v27.0" in text
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_complete_oauth_discovers_page_and_ig_account(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(
        oauth,
        "exchange_code_for_user_token",
        lambda *a, **k: {"access_token": "short-token"},
    )
    monkeypatch.setattr(
        oauth,
        "exchange_for_long_lived_user_token",
        lambda *a, **k: {"access_token": "long-token", "expires_in": 5184000},
    )
    monkeypatch.setattr(
        oauth,
        "list_pages",
        lambda *a, **k: [
            {
                "id": "page-1",
                "name": "My Page",
                "access_token": "page-token",
                "instagram_business_account": {
                    "id": "1784",
                    "username": "my_ig",
                },
            }
        ],
    )
    credentials = oauth.complete_oauth(
        config,
        code="code-1",
        redirect_uri="http://localhost:8765/callback",
    )
    assert credentials["page_id"] == "page-1"
    assert credentials["page_access_token"] == "page-token"
    assert credentials["ig_user_id"] == "1784"
    assert credentials["ig_username"] == "my_ig"
    assert credentials["user_token_expires_in"] == 5184000


def test_env_values_for_credentials_contains_meta_keys(tmp_path: Path) -> None:
    config = _config(tmp_path)
    values = oauth.env_values_for_credentials(
        config,
        {
            "page_id": "page-1",
            "page_access_token": "page-token",
            "ig_user_id": "1784",
        },
        redirect_uri="http://localhost:8765/callback",
    )
    assert values["META_APP_ID"] == "app-id"
    assert values["META_APP_SECRET"] == "app-secret"
    assert values["META_PAGE_ID"] == "page-1"
    assert values["META_IG_USER_ID"] == "1784"
    assert values["META_PAGE_ACCESS_TOKEN"] == "page-token"
    assert values["META_GRAPH_API_VERSION"] == "v27.0"


def test_build_auth_url_with_config_id_replaces_scope() -> None:
    url, _ = oauth.build_auth_url(
        api_version="v27.0",
        app_id="12345",
        redirect_uri="http://localhost:8765/callback",
        state="fixed-state",
        config_id="config-9",
    )
    assert "config_id=config-9" in url
    assert "override_default_response_type=true" in url
    assert "scope=" not in url
