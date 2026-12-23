"""Twitch user OAuth helper tests (local callback + mocked token/validate)."""
from __future__ import annotations

import socket
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from clipper.twitch.oauth import (
    TOKEN_URL,
    VALIDATE_URL,
    build_authorize_url,
    exchange_code,
    run_user_oauth_login,
    update_secrets_file,
    validate_local_redirect,
)


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_authorize_url_and_redirect_validation() -> None:
    url = build_authorize_url("client-id", "http://localhost:17563", "state-1")
    query = parse_qs(urlparse(url).query)
    assert url.startswith("https://id.twitch.tv/oauth2/authorize?")
    assert query["client_id"] == ["client-id"]
    assert query["redirect_uri"] == ["http://localhost:17563"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["user:read:chat"]
    assert query["state"] == ["state-1"]
    with pytest.raises(ValueError):
        build_authorize_url("client-id", "http://localhost:17563", "state-1", scopes=("user:read:follows",))
    assert validate_local_redirect("http://127.0.0.1:3000/callback") == ("127.0.0.1", 3000, "/callback")
    with pytest.raises(ValueError):
        validate_local_redirect("https://example.com/callback")
    with pytest.raises(ValueError):
        validate_local_redirect("http://localhost/callback")


def test_update_secrets_file_merges_and_keeps_mode(tmp_path: Path) -> None:
    path = tmp_path / "secrets.env"
    path.write_text("# local secrets\nTWITCH_CLIENT_ID=abc\nTWITCH_CLIENT_SECRET=def\n")
    path.chmod(0o600)
    update_secrets_file(path, {
        "TWITCH_USER_ACCESS_TOKEN": "tok",
        "TWITCH_USER_LOGIN": "me",
    })
    text = path.read_text()
    assert "# local secrets" in text
    assert "TWITCH_CLIENT_ID=abc" in text and "TWITCH_CLIENT_SECRET=def" in text
    assert "TWITCH_USER_ACCESS_TOKEN=tok" in text
    assert "TWITCH_USER_LOGIN=me" in text
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_exchange_and_validate_functions() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            body = parse_qs(request.content.decode())
            assert body["grant_type"] == ["authorization_code"]
            assert body["code"] == ["code-1"]
            assert body["redirect_uri"] == ["http://localhost:17563"]
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == VALIDATE_URL:
            assert request.headers["Authorization"] == "OAuth tok"
            return httpx.Response(200, json={"login": "me", "user_id": "42", "scopes": ["user:read:chat"]})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    payload = exchange_code("client", "secret", "code-1", "http://localhost:17563", http_client=client)
    assert payload["access_token"] == "tok"


def test_interactive_login_callback_and_secret_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    port = _free_port()
    redirect = f"http://localhost:{port}/callback"
    secrets_file = tmp_path / "secrets.env"
    secrets_file.write_text("TWITCH_CLIENT_ID=client\nTWITCH_CLIENT_SECRET=secret\n")
    secrets_file.chmod(0o600)

    opened: list[str] = []

    def fake_open(url: str) -> bool:
        opened.append(url)
        state = parse_qs(urlparse(url).query)["state"][0]

        def hit_callback() -> None:
            time.sleep(0.05)
            with urllib.request.urlopen(f"{redirect}?code=code-1&state={state}", timeout=5) as response:
                assert response.status == 200

        threading.Thread(target=hit_callback, daemon=True).start()
        return True

    monkeypatch.setattr("clipper.twitch.oauth.webbrowser.open", fake_open)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            body = parse_qs(request.content.decode())
            assert body["code"] == ["code-1"]
            return httpx.Response(200, json={
                "access_token": "user-token-secret",
                "refresh_token": "refresh-secret",
                "expires_in": 14400,
            })
        if str(request.url) == VALIDATE_URL:
            assert request.headers["Authorization"] == "OAuth user-token-secret"
            return httpx.Response(200, json={
                "login": "tester",
                "user_id": "42",
                "scopes": ["user:read:chat"],
                "expires_in": 14399,
            })
        return httpx.Response(404)

    result = run_user_oauth_login(
        client_id="client",
        client_secret="secret",
        redirect_uri=redirect,
        secrets_file=secrets_file,
        open_browser=True,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        log=lambda _: None,
        timeout_seconds=5,
    )
    assert len(opened) == 1
    assert result.login == "tester"
    assert result.scopes == ("user:read:chat",)
    assert result.refresh_token_saved is True
    assert result.expires_in == 14400
    text = secrets_file.read_text()
    assert "TWITCH_USER_ACCESS_TOKEN=user-token-secret" in text
    assert "TWITCH_USER_LOGIN=tester" in text
    assert "TWITCH_USER_REFRESH_TOKEN=refresh-secret" in text
    assert oct(secrets_file.stat().st_mode & 0o777) == "0o600"
    assert "user-token-secret" not in repr(result)
