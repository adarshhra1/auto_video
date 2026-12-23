"""Twitch auth/Helix/discovery and chat aggregation (fully mocked network)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from clipper.config import load_config
from clipper.twitch.auth import AuthForbidden, AuthRequired, TwitchApiError, TwitchAuth
from clipper.twitch.chat import aggregate_chat, is_spam, load_chat_jsonl
from clipper.twitch.discovery import DiscoveryService, parse_twitch_duration
from clipper.twitch.helix import HelixClient


class FakeAuth:
    def __init__(self) -> None:
        self.client_id = "client-id"
        self.refreshes = 0
        self.valid_token = True
        self.auth_calls = 0

    def auth_headers(self) -> dict[str, str]:
        self.auth_calls += 1
        if not self.valid_token:
            raise AuthRequired("missing")
        return {"Client-Id": self.client_id, "Authorization": "Bearer app-token"}

    def get_app_token(self, force_refresh: bool = False):
        self.refreshes += 1
        return type("Tok", (), {"value": "app-token"})()

    def validate_user_token(self):
        return type("Tok", (), {"user_id": "999", "scopes": ("user:read:chat",)})()


def test_auth_missing_credentials_and_successful_app_token(tmp_path: Path) -> None:
    missing = TwitchAuth(None, None)
    with pytest.raises(AuthRequired):
        missing.get_app_token()
    with pytest.raises(AuthRequired):
        missing.validate_user_token()
    assert "client_id=missing" in repr(missing)
    assert "secret" not in repr(missing).lower()

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url == "https://id.twitch.tv/oauth2/token"
        body = parse_qs(request.content.decode())
        assert body["grant_type"] == ["client_credentials"]
        return httpx.Response(200, json={"access_token": "app-token-secret", "expires_in": 3600})

    now = [100.0]
    cache = tmp_path / "token.json"
    auth = TwitchAuth("client-id", "client-secret", http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                      clock=lambda: now[0], cache_path=cache)
    token = auth.get_app_token()
    assert token.value == "app-token-secret"
    assert auth.auth_headers()["Authorization"] == "Bearer app-token-secret"
    assert auth.get_app_token().value == "app-token-secret"  # cached
    assert len(calls) == 1
    assert cache.exists()
    assert oct(cache.stat().st_mode & 0o777) == "0o600"
    # Cached token is reused by a new instance before expiry, and refreshed after expiry.
    auth2 = TwitchAuth("client-id", "client-secret", http_client=auth.http, clock=lambda: now[0], cache_path=cache)
    assert auth2.get_app_token().value == "app-token-secret"
    assert len(calls) == 1
    now[0] = 5000.0
    auth2.get_app_token()
    assert len(calls) == 2
    assert "app-token-secret" not in json.dumps(auth.redacted_state())


def test_auth_user_token_scope_validation() -> None:
    responses = []

    def handler(request: httpx.Request) -> httpx.Response:
        responses.append(request)
        if request.headers.get("Authorization") == "OAuth bad":
            return httpx.Response(401, json={"message": "invalid"})
        if request.headers.get("Authorization") == "OAuth narrow":
            return httpx.Response(200, json={"scopes": ["user:read:follows"], "expires_in": 3600, "user_id": "7"})
        return httpx.Response(200, json={"scopes": ["user:read:chat"], "expires_in": 3600, "user_id": "7", "login": "me"})

    transport = httpx.MockTransport(handler)
    with pytest.raises(AuthRequired):
        TwitchAuth("c", "s", user_access_token="bad", http_client=httpx.Client(transport=transport)).validate_user_token()
    with pytest.raises(AuthForbidden):
        TwitchAuth("c", "s", user_access_token="narrow", http_client=httpx.Client(transport=transport)).validate_user_token()
    ok = TwitchAuth("c", "s", user_access_token="good", http_client=httpx.Client(transport=transport)).validate_user_token()
    assert ok.scopes == ("user:read:chat",)
    assert ok.user_id == "7" and ok.login == "me"


def test_helix_retry_401_refresh_403_and_pagination() -> None:
    statuses = [401, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        status = statuses.pop(0)
        if status == 401:
            return httpx.Response(401, headers={"Ratelimit-Remaining": "799"})
        return httpx.Response(200, headers={"Ratelimit-Remaining": "798"},
                              json={"data": [{"id": "1"}], "pagination": {"cursor": "abc"}})

    auth = FakeAuth()
    client = HelixClient(auth, http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                         sleep=lambda s: None)
    payload = client.get("/streams", params={"first": 100})
    assert payload["data"] == [{"id": "1"}]
    assert auth.refreshes == 1
    assert client.last_rate_limit == {"ratelimit-remaining": "798"}
    assert client.request_log[-1]["status"] == 200

    def forbidden(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "forbidden"})

    client403 = HelixClient(FakeAuth(), http_client=httpx.Client(transport=httpx.MockTransport(forbidden)))
    with pytest.raises(AuthForbidden):
        client403.get("/streams")

    # 429 retries honor small Retry-After and eventually fail after max_retries.
    attempts = []

    def limited(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "2"})

    sleeps: list[float] = []
    client429 = HelixClient(FakeAuth(), http_client=httpx.Client(transport=httpx.MockTransport(limited)),
                            max_retries=2, sleep=sleeps.append)
    with pytest.raises(TwitchApiError) as exc:
        client429.get("/games")
    assert exc.value.status == 429 and exc.value.retryable
    assert len(attempts) == 3
    assert sleeps == [2.0, 2.0]

    # Pagination follows cursors within page/result budgets and records truncation.
    pages = [
        {"data": [{"id": "1"}, {"id": "2"}], "pagination": {"cursor": "c1"}},
        {"data": [{"id": "3"}, {"id": "4"}], "pagination": {"cursor": "c2"}},
    ]

    def paged(request: httpx.Request) -> httpx.Response:
        assert "after=c1" in str(request.url) if pages and len(pages) == 1 else True
        return httpx.Response(200, json=pages.pop(0) if pages else {"data": []})

    client_p = HelixClient(FakeAuth(), http_client=httpx.Client(transport=httpx.MockTransport(paged)))
    items, meta = client_p.paginate("/videos", params={"first": 100}, max_pages=1, max_results=100)
    assert items == [{"id": "1"}, {"id": "2"}]
    assert meta["truncated"] is True
    assert meta["pages"] == 1
    assert meta["queries"][0]["params"]["first"] == 100

    # Query params supplied as a list of pairs (e.g. /games?name=...) must be logged without crashing.
    def list_params(request: httpx.Request) -> httpx.Response:
        assert "name=Counter-Strike+2" in str(request.url) or "name=Counter-Strike%202" in str(request.url)
        return httpx.Response(200, json={"data": [{"id": "509658", "name": "Counter-Strike 2"}]})

    client_list = HelixClient(FakeAuth(), http_client=httpx.Client(transport=httpx.MockTransport(list_params)))
    payload = client_list.get("/games", params=[("name", "Counter-Strike 2")])
    assert payload["data"][0]["id"] == "509658"
    assert client_list.request_log[-1]["params_keys"] == ["name"]


def test_chat_aggregation_spam_bots_timestamps_baseline_and_missing() -> None:
    recent = [("u", "spam spam", 100.0), ("u", "spam spam", 101.0)]
    assert is_spam({"user": "u", "text": "spam spam"}, recent, 102.0) is True
    assert is_spam({"user": "u", "text": ""}, [], 100.0) is True
    assert is_spam({"user": "u", "text": "THIS IS A VERY LOUD MESSAGE"}, [], 100.0) is True
    assert is_spam({"user": "u", "text": "hello chat"}, [], 100.0) is False

    events = []
    start = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    for sec in range(30):
        burst = 20 <= sec <= 22
        for i in range(8 if burst else 1):
            events.append({
                "ts": (start + timedelta(seconds=sec, milliseconds=i * 5)).isoformat().replace("+00:00", "Z"),
                "user": f"u{(sec * 3 + i) % 15}",
                "text": f"msg {sec} {i}",
                "emotes": ["PogChamp"] if i % 2 == 0 else ["LUL"],
            })
    events.append({"ts": "2026-12-20T10:01:00Z", "user": "somebot", "text": "beep"})
    events.append({"ts": "2026-12-20T10:01:01Z", "user": "u1", "text": ""})
    events.append({"user": "u2", "text": "no timestamp"})
    # Out of order event
    events.insert(0, events.pop(5))
    result = aggregate_chat(events, bucket_seconds=1.0, source_start_ts="2026-12-20T10:00:00Z")
    assert result["available"]
    assert result["bots_filtered"] == 1
    assert result["skipped_missing_ts"] == 1
    assert result["spam_filtered"] >= 1
    times = [b["media_time"] for b in result["buckets"]]
    assert times == sorted(times)
    assert min(times) >= 0.0
    burst_bucket = next(b for b in result["buckets"] if b["media_time"] == 20.0)
    assert burst_bucket["messages"] == 8
    assert burst_bucket["unique_chatters"] == 8
    assert result["peaks"] and any(abs(p["bucket_start"] - start.timestamp() - 20.0) < 0.01 for p in result["peaks"])
    assert result["baseline_mean"] > 0
    # Missing chat is explicitly unavailable (never zero-negative signal).
    missing = aggregate_chat([], bucket_seconds=1.0)
    assert missing["available"] is False and missing["buckets"] == []
    invalid = aggregate_chat([{"text": "no ts"}])
    assert invalid["available"] is False and invalid["reason"] == "no_valid_timestamps"


def test_chat_alignment_and_jsonl_loader(tmp_path: Path) -> None:
    path = tmp_path / "chat.jsonl"
    rows = [
        {"ts": "2026-12-20T10:05:00Z", "user": "a", "text": "hello"},
        {"ts": "2026-12-20T10:05:02Z", "user": "b", "text": "world"},
        "not-json",
    ]
    path.write_text("\n".join(json.dumps(r) if isinstance(r, dict) else r for r in rows) + "\n")
    loaded = load_chat_jsonl(path)
    assert len(loaded) == 2
    agg = aggregate_chat(loaded, bucket_seconds=1.0, source_start_ts="2026-12-20T10:00:00Z")
    assert [b["media_time"] for b in agg["buckets"]] == [300.0, 302.0]
    # Events before the source anchor are dropped rather than producing negative media times.
    early = aggregate_chat(loaded, bucket_seconds=1.0, source_start_ts="2026-12-20T10:06:00Z")
    assert early["buckets"] == []


class FakeDiscoveryHelix:
    def __init__(self, games, streams=None, vods_by_query=None, top_games=None):
        self.games = games
        self.streams = streams or []
        self.vods_by_query = vods_by_query or {}
        self.top_games_data = top_games or []
        self.calls: list[dict] = []

    def get(self, path, params=None, **kwargs):
        self.calls.append({"path": path, "params": params})
        if path == "/games":
            name = dict(params or [])["name"]
            return {"data": [g for g in self.games if g["name"].lower() == name.lower()]}
        if path == "/games/top":
            return {"data": self.top_games_data}
        raise AssertionError(f"unexpected GET {path}")

    def paginate(self, path, params=None, max_pages=10, max_results=1000, stop_when=None):
        self.calls.append({"path": path, "params": params, "max_pages": max_pages, "max_results": max_results})
        if path == "/streams":
            p = params if isinstance(params, dict) else {}
            if "game_id" in p:
                return list(self.streams), {"pages": 1, "queries": [{"path": path, "params": p}], "truncated": False, "rate_limit": {}}
            # unfiltered catch-all: empty to keep counts predictable
            if isinstance(params, list):
                # Handle list-form params by converting to dict of first value / list
                pd: dict = {}
                for k, v in params:
                    if k in pd:
                        pd[k] = pd[k] + [v] if isinstance(pd[k], list) else [pd[k], v]
                    else:
                        pd[k] = v
                if "game_id" in pd:
                    return list(self.streams), {"pages": 1, "queries": [{"path": path, "params": pd}], "truncated": False, "rate_limit": {}}
            return [], {"pages": 1, "queries": [{"path": path, "params": params}], "truncated": False, "rate_limit": {}}
        if path == "/videos":
            pd = dict(params or [])
            key = ("game_id", pd.get("game_id")) if "game_id" in pd else ("user_id", pd.get("user_id"))
            items = list(self.vods_by_query.get(key, []))
            return items, {"pages": 1, "queries": [{"path": path, "params": pd}],
                           "truncated": False, "rate_limit": {}}
        raise AssertionError(f"unexpected paginate {path}")


def test_discovery_live_categories_dedupe_and_selection() -> None:
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    cfg = load_config().model_copy(update={"initial_games": ["Game A", "Game B"], "discover_top_games": True})
    fake = FakeDiscoveryHelix(
        games=[
            {"id": "1", "name": "Game A", "box_art_url": "a"},
            {"id": "2", "name": "Game B", "box_art_url": "b"},
            {"id": "3", "name": "Trending", "box_art_url": "c"},
        ],
        streams=[
            {"id": "s1", "user_id": "u1", "user_login": "alpha", "user_name": "Alpha", "game_id": "1",
             "game_name": "Game A", "title": "A1", "language": "en", "viewer_count": 1000,
             "started_at": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")},
            {"id": "s1", "user_id": "u1", "user_login": "alpha", "game_id": "1", "viewer_count": 1000,
             "started_at": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")},
            {"id": "s2", "user_id": "u2", "user_login": "beta", "user_name": "Beta", "game_id": "2",
             "game_name": "Game B", "title": "B1", "language": "en", "viewer_count": 50,
             "started_at": (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z")},
            {"id": "s3", "user_id": "u3", "user_login": "gamma", "user_name": "Gamma", "game_id": "1",
             "game_name": "Game A", "title": "A2", "language": "es", "viewer_count": 2000,
             "started_at": (now - timedelta(hours=5)).isoformat().replace("+00:00", "Z")},
            {"id": "s4", "user_id": "u4", "user_login": "delta", "user_name": "Delta", "game_id": "3",
             "game_name": "Trending", "title": "T1", "language": "fr", "viewer_count": 500,
             "started_at": (now - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")},
        ],
        top_games=[{"id": "3", "name": "Trending", "box_art_url": "c"}],
    )
    service = DiscoveryService(fake, cfg, clock=lambda: now)
    result = service.discover_live(run_id="run1")
    assert result.coverage["raw_results"] == 5
    assert result.coverage["unique_streams"] == 4
    assert result.coverage["duplicates_removed"] == 1
    names = {s["source_id"]: s for s in result.streams}
    assert set(names) == {"s1", "s2", "s3", "s4"}
    assert names["s1"]["game_name"] == "Game A"
    selected = [s for s in result.streams if s["selected"]]
    assert len(selected) == 2
    # Both selected sources should come from different categories when comparable.
    assert len({s["game_name"] for s in selected}) == 2
    # Snapshot contains coverage and selection reasons; category resolution cached.
    snap = json.loads((Path(service.data_dir or ".") / "discovery" / "run1" / "live.json").read_text()) if service.data_dir else None
    assert snap is None  # no data_dir passed -> no snapshot written
    for s in result.streams:
        assert s["selection_reason"]
    assert parse_twitch_duration("1h2m3s") == 3723.0
    assert parse_twitch_duration("45s") == 45.0


def test_discovery_vods_window_archive_dedupe_and_priority(tmp_path: Path) -> None:
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    iso = lambda dt: dt.isoformat().replace("+00:00", "Z")
    cfg = load_config().model_copy(update={"initial_games": ["Game A", "Game B"]})
    vods_a = [
        {"id": "v1", "user_id": "u1", "user_login": "alpha", "user_name": "Alpha", "title": "Recent",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v1", "language": "en",
         "created_at": iso(now - timedelta(hours=2)), "published_at": None, "duration": "1h00m00s", "view_count": 10},
        {"id": "v2", "user_id": "u1", "user_login": "alpha", "title": "Published qualifies",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v2",
         "created_at": iso(now - timedelta(hours=30)), "published_at": iso(now - timedelta(hours=5)),
         "duration": "30m", "view_count": 5},
        {"id": "v3", "user_id": "u1", "user_login": "alpha", "title": "Too old",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v3",
         "created_at": iso(now - timedelta(hours=30)), "published_at": iso(now - timedelta(hours=25)),
         "duration": "10m", "view_count": 1},
        {"id": "v4", "user_id": "u2", "user_login": "beta", "title": "Dup",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v4",
         "created_at": iso(now - timedelta(hours=3)), "published_at": None, "duration": "1h", "view_count": 2},
        {"id": "v6", "user_id": "u9", "user_login": "future", "title": "Future",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v6",
         "created_at": iso(now + timedelta(hours=1)), "published_at": None, "duration": "1h", "view_count": 2},
    ]
    vods_b = [
        {"id": "v4", "user_id": "u2", "user_login": "beta", "title": "Dup",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v4",
         "created_at": iso(now - timedelta(hours=3)), "published_at": None, "duration": "1h", "view_count": 2},
        {"id": "v5", "user_id": "u3", "user_login": "gamma", "title": "B recent",
         "game_id": "2", "game_name": "Game B", "url": "https://twitch.tv/videos/v5",
         "created_at": iso(now - timedelta(hours=1)), "published_at": None, "duration": "45m", "view_count": 3},
    ]
    user_vods = [
        {"id": "v7", "user_id": "u1", "user_login": "alpha", "title": "Live creator VOD",
         "game_id": "1", "game_name": "Game A", "url": "https://twitch.tv/videos/v7",
         "created_at": iso(now - timedelta(hours=4)), "published_at": None, "duration": "20m", "view_count": 1},
    ]
    fake = FakeDiscoveryHelix(
        games=[{"id": "1", "name": "Game A"}, {"id": "2", "name": "Game B"}],
        vods_by_query={("game_id", "1"): vods_a, ("game_id", "2"): vods_b, ("user_id", "u1"): user_vods},
    )
    service = DiscoveryService(fake, cfg, data_dir=tmp_path, clock=lambda: now)
    result = service.discover_vods(
        run_id="run2", now=now,
        live_creators=[{"creator_id": "u1", "creator_login": "alpha"}],
    )
    ids = [v["source_id"] for v in result["vods"]]
    assert set(ids) == {"v1", "v2", "v4", "v5", "v7"}
    assert len(ids) == len(set(ids)) == 5
    v2 = next(v for v in result["vods"] if v["source_id"] == "v2")
    assert v2["timestamp_qualified_by"] == "published_at"
    v1 = next(v for v in result["vods"] if v["source_id"] == "v1")
    assert v1["timestamp_qualified_by"] == "created_at"
    assert v1["duration_seconds"] == 3600.0
    coverage = result["coverage"]
    assert coverage["duplicates_removed"] == 1
    assert coverage["type_filter"] == "archive"
    assert not coverage["truncated"]
    # Every video query used type=archive and exactly one dimension (game_id XOR user_id).
    video_calls = [c for c in fake.calls if c["path"] == "/videos"]
    assert len(video_calls) == 3
    for call in video_calls:
        params = dict(call["params"])
        assert params["type"] == "archive"
        assert ("game_id" in params) != ("user_id" in params)
    snap = tmp_path / "discovery" / "run2" / "vod.json"
    assert snap.exists()
    snapshot = json.loads(snap.read_text())
    assert len(snapshot["sources"]) == 5
    assert snapshot["coverage"]["lookback_hours"] == 24

    # A capped (500-result) first category must not starve later categories/creators.
    now2 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    capped_items = [
        {"id": f"cap{i}", "user_id": "u1", "user_login": "alpha", "title": "x",
         "game_id": "1", "game_name": "Game A", "url": f"https://twitch.tv/videos/cap{i}",
         "created_at": iso(now2 - timedelta(hours=1)), "published_at": None,
         "duration": "10m", "view_count": 1}
        for i in range(500)
    ]

    class CappedHelix(FakeDiscoveryHelix):
        def paginate(self, path, params=None, max_pages=10, max_results=1000, stop_when=None):
            self.calls.append({"path": path, "params": params, "max_pages": max_pages,
                               "max_results": max_results})
            if path == "/videos":
                pd = dict(params or [])
                if pd.get("game_id") == "1":
                    return capped_items, {"pages": 5, "queries": [], "truncated": True, "rate_limit": {}}
                if pd.get("game_id") == "2":
                    return [{
                        "id": "gameb-1", "user_id": "u2", "user_login": "beta", "title": "B",
                        "game_id": "2", "game_name": "Game B", "url": "https://twitch.tv/videos/gameb-1",
                        "created_at": iso(now2 - timedelta(hours=1)), "published_at": None,
                        "duration": "10m", "view_count": 1,
                    }], {"pages": 1, "queries": [], "truncated": False, "rate_limit": {}}
                return [], {"pages": 1, "queries": [], "truncated": False, "rate_limit": {}}
            return super().paginate(path, params=params, max_pages=max_pages, max_results=max_results,
                                    stop_when=stop_when)

    capped = CappedHelix(games=[{"id": "1", "name": "Game A"}, {"id": "2", "name": "Game B"}])
    service2 = DiscoveryService(capped, cfg, clock=lambda: now2)
    capped_result = service2.discover_vods(run_id="run3", now=now2)
    ids2 = {v["source_id"] for v in capped_result["vods"]}
    assert "gameb-1" in ids2
    assert len(capped_result["vods"]) == 501
    assert capped_result["coverage"]["truncated"] is True
    game_a = next(q for q in capped_result["coverage"]["queries"] if q.get("value") == "1")
    assert game_a["cap_reached"] is True and game_a["fetched"] == 500
    assert all("skipped" not in q for q in capped_result["coverage"]["queries"])
