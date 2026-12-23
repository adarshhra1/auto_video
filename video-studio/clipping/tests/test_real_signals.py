"""Tests for OAuth refresh, VOD chat replay, EventSub live chat, ASR signals/captions."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from clipper.detection.candidate_windows import (
    chat_bucket_peaks,
    detections_from_features,
)
from clipper.config import load_config
from clipper.detection.candidate_windows import keyword_hits
from clipper.media import index as media_index
from clipper.media.asr import extract_transcript, transcript_cues_for_window
from clipper.media.preflight import coalesce_intervals, preflight_candidate_quality
from clipper.media.render import write_ass_captions
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.storage import db as dbmod
from clipper.storage.repositories import Repository
from clipper.ranking.score import score_candidate
from clipper.twitch.auth import AuthRequired, TwitchAuth
from clipper.twitch.chat_replay import fetch_vod_chat, node_to_event, save_chat_jsonl
from clipper.twitch.chat import aggregate_chat, load_chat_jsonl
from clipper.twitch.eventsub import (
    EventSubChatRecorder,
    create_chat_subscription,
    parse_chat_notification,
)


def test_user_token_refreshes_and_persists(tmp_path: Path) -> None:
    secrets_file = tmp_path / "secrets.env"
    secrets_file.write_text(
        "TWITCH_CLIENT_ID=cid\nTWITCH_CLIENT_SECRET=csec\n"
        "TWITCH_USER_ACCESS_TOKEN=expired\nTWITCH_USER_REFRESH_TOKEN=refresh-old\n"
    )
    secrets_file.chmod(0o600)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "id.twitch.tv" and request.url.path.endswith("/validate"):
            calls.append("validate:" + request.headers.get("Authorization", ""))
            if "expired" in request.headers.get("Authorization", ""):
                return httpx.Response(401)
            return httpx.Response(200, json={
                "login": "tester", "user_id": "42", "scopes": ["user:read:chat"], "expires_in": 3600,
            })
        if request.url.host == "id.twitch.tv" and request.url.path.endswith("/token"):
            calls.append("refresh:" + request.content.decode())
            return httpx.Response(200, json={
                "access_token": "fresh-token", "refresh_token": "refresh-new", "expires_in": 3600,
            })
        raise AssertionError(f"unexpected request {request.url}")

    auth = TwitchAuth(
        "cid", "csec", user_access_token="expired", user_login="",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        user_refresh_token="refresh-old", secrets_file=secrets_file,
    )
    token = auth.validate_user_token()
    assert token.value == "fresh-token"
    assert token.user_id == "42"
    assert any(c.startswith("refresh:") and "grant_type=refresh_token" in c for c in calls)
    updated = secrets_file.read_text()
    assert "TWITCH_USER_ACCESS_TOKEN=fresh-token" in updated
    assert "TWITCH_USER_REFRESH_TOKEN=refresh-new" in updated
    assert secrets_file.stat().st_mode & 0o077 == 0

    def failing_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/validate"):
            return httpx.Response(401)
        return httpx.Response(400, json={"message": "invalid refresh token"})

    bad = TwitchAuth(
        "cid", "csec", user_access_token="expired",
        http_client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
        user_refresh_token="bad-refresh",
    )
    with pytest.raises(AuthRequired):
        bad.validate_user_token()


def test_vod_chat_replay_fetch_dedupe_and_alignment(tmp_path: Path) -> None:
    node = {
        "id": "comment-1",
        "contentOffsetSeconds": 12,
        "createdAt": "2026-12-20T10:00:12Z",
        "commenter": {"login": "viewer"},
        "message": {"fragments": [{"text": "let's go "}, {"text": "Kappa", "emote": {"id": "25"}}]},
    }
    event = node_to_event(node, base_ts_iso="2026-12-20T10:00:00Z")
    assert event is not None
    assert event["offset_seconds"] == 12.0
    assert event["ts"] == "2026-12-20T10:00:12Z"
    assert event["user"] == "viewer"
    assert event["text"] == "let's go Kappa"
    assert event["emotes"] == ["25"]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        offset = int(body["variables"]["contentOffsetSeconds"])
        if offset <= 15:
            return httpx.Response(200, json={"data": {"video": {"comments": {
                "edges": [{"cursor": "c1", "node": node}], "pageInfo": {"hasNextPage": True},
            }}}})
        return httpx.Response(200, json={"data": {"video": {"comments": {
            "edges": [], "pageInfo": {"hasNextPage": False},
        }}}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = fetch_vod_chat(
        "123", 0, 120, "2026-12-20T10:00:00Z", step_seconds=10,
        http_client=client, sleep=lambda _: None,
    )
    assert result["available"] is True
    assert len(result["events"]) == 1
    assert result["events"][0]["id"] == "comment-1"
    assert result["empty_pages"] >= 1
    path = save_chat_jsonl(tmp_path / "chat.jsonl", result["events"])
    loaded = load_chat_jsonl(path)
    agg = aggregate_chat(loaded, bucket_seconds=1.0, source_start_ts="2026-12-20T10:00:00Z")
    assert agg["available"] and agg["buckets"][0]["media_time"] == 12.0


def test_eventsub_notification_and_recorder(tmp_path: Path) -> None:
    start_wall = 1000.0
    payload = {
        "metadata": {"message_type": "notification"},
        "payload": {"event": {
            "broadcaster_user_id": "42",
            "message_id": "m1",
            "chatter_user_login": "fan",
            "message": {"text": "clutch!", "fragments": [{"text": "clutch!", "emote": None}]},
        }},
    }
    event = parse_chat_notification(payload, start_wall=start_wall, received_wall=start_wall + 4.5)
    assert event is not None and event["offset_seconds"] == 4.5
    assert event["user"] == "fan" and event["text"] == "clutch!"

    seen_posts: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_posts.append(json.loads(request.content.decode()))
        return httpx.Response(202, json={"data": [{"id": "sub1", "status": "enabled"}]})

    sub = create_chat_subscription(
        "cid", "user-token", "session-1", "42", "42",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert sub["data"][0]["id"] == "sub1"
    assert seen_posts[0]["type"] == "channel.chat.message"
    assert seen_posts[0]["version"] == "1"
    assert seen_posts[0]["condition"] == {"broadcaster_user_id": "42", "user_id": "42"}
    assert seen_posts[0]["transport"]["session_id"] == "session-1"

    messages = [
        json.dumps({"metadata": {"message_type": "session_welcome"},
                    "payload": {"session": {"id": "session-1"}}}),
        json.dumps(payload),
    ]
    websocket_closed = threading.Event()

    class FakeWS:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            websocket_closed.set()
            return False

        def recv(self, timeout: float = 1.0):
            if messages:
                return messages.pop(0)
            raise TimeoutError()

    recorder = EventSubChatRecorder(
        "cid", "user-token", "42", "42", tmp_path / "chat.jsonl",
        start_wall=time.time(), http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        ws_factory=lambda *a, **k: FakeWS(), max_seconds=0.2,
    )
    recorder.start()
    recorder.join(timeout=3.0)
    assert recorder.subscribed is True
    assert recorder.events_written == 1
    rows = load_chat_jsonl(tmp_path / "chat.jsonl")
    assert len(rows) == 1 and rows[0]["text"] == "clutch!"
    assert websocket_closed.is_set()


def test_asr_helpers_confidence_and_model_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("clipper.media.asr.find_local_whisper_model", lambda: None)
    missing = extract_transcript(tmp_path / "missing.mp4")
    assert missing["available"] is False
    assert missing["missing_reason"] == "local_whisper_model_not_found"
    rows = [
        {"t_start": 5.0, "t_end": 7.0, "value": {
            "start": 5.0, "end": 7.0, "text": "no way that hit", "confidence": 0.8, "confident": True,
        }},
        {"t_start": 8.0, "t_end": 9.0, "value": {
            "start": 8.0, "end": 9.0, "text": "low confidence", "confidence": 0.2, "confident": False,
        }},
        {"t_start": 20.0, "t_end": 22.0, "value": {
            "start": 20.0, "end": 22.0, "text": "outside window", "confidence": 0.9, "confident": True,
        }},
    ]
    cues = transcript_cues_for_window(rows, 4.0, 12.0)
    assert len(cues) == 1
    assert cues[0]["start"] == 1.0 and cues[0]["end"] == 3.0
    ass_path = write_ass_captions(cues, tmp_path / "captions.ass")
    text = ass_path.read_text()
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Captions" in text
    assert "no way that hit" in text
    assert "PlayResX: 1080" in text

    detections = detections_from_features(
        [{"feature_type": "transcript_segment", **row} for row in rows],
        [],
    )
    assert any(d.kind == "speech_reaction" and d.category == "speech" for d in detections)
    score = score_candidate({
        "speech_evidence": {"segments": 1, "mean_confidence": 0.8, "reaction_strength": 0.7,
                            "keyword_hits": ["no way"]},
        "laughter_signal": {"confidence": 0.6},
        "audio_intensity": {"peak_rms_ratio": 1.0, "onset_strength": 0.1, "sustained_energy": 0.2,
                            "peak_dbfs": -12.0, "clipping_ratio": 0.0},
    })
    assert any(lane["lane"] == "streamer_reaction" for lane in score.lanes)
    assert any(lane["lane"] == "possible_humor" for lane in score.lanes)


def test_sparse_chat_is_not_a_spike() -> None:
    sparse = [{"media_time": float(t), "messages": 1, "unique_chatters": 1, "emote_diversity": 0.0}
              for t in (5, 600, 1200)]
    assert chat_bucket_peaks(sparse) == []
    dense = [{"media_time": float(t), "messages": 1, "unique_chatters": 1, "emote_diversity": 0.2}
             for t in range(0, 20)]
    dense[10] = {"media_time": 10.0, "messages": 12, "unique_chatters": 9, "emote_diversity": 0.7}
    peaks = chat_bucket_peaks(dense)
    assert len(peaks) == 1 and peaks[0].t == 10.0 and peaks[0].ratio >= 2.0


def test_preflight_rejects_silent_and_frozen_from_indexed_spans(tmp_path: Path) -> None:
    assert coalesce_intervals([(0.0, 0.5), (0.5, 1.0), (2.0, 2.5)]) == [(0.0, 1.0), (2.0, 2.5)]
    features = [
        {"feature_type": "audio_quiet", "t_start": 0.0, "t_end": 10.0},
        {"feature_type": "visual_frozen", "t_start": 1.0, "t_end": 9.0},
        {"feature_type": "visual_black", "t_start": 2.0, "t_end": 4.0},
    ]
    result = preflight_candidate_quality(features, 0.0, 10.0)
    assert result["passed"] is False
    assert result["silence_ratio"] == 1.0
    assert result["frozen_ratio"] == 0.8
    assert any(e.startswith("preflight_audio_silent") for e in result["errors"])
    assert any(e.startswith("preflight_visual_frozen") for e in result["errors"])
    normal = preflight_candidate_quality([], 0.0, 10.0)
    assert normal["passed"] is True

    # Real media indexing emits compact abnormal spans consumed by the preflight gate.
    video = tmp_path / "silent_frozen.mp4"
    res = run_cmd([
        ffmpeg_bin(), "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=12:r=30",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(video),
    ], timeout=120)
    assert res.returncode == 0
    config = load_config()
    conn = dbmod.connect(tmp_path / "state.sqlite")
    repo = Repository(conn)
    repo.create_run("run-quiet", config.config_hash(), config.score_version, mode="offline_fixture")
    uid = repo.upsert_source(
        "run-quiet", source_type="vod", source_id="quiet", creator_id="c", creator_login="creator",
        game_name="Fortnite", rights_status="allowed", acquisition_status="queued",
    )
    indexed = media_index.index_media(repo, config, uid, "run-quiet", video)
    assert indexed["available"] is True
    types = {row["feature_type"] for row in repo.list_features(uid)}
    assert "audio_quiet" in types and "visual_frozen" in types
    gate = preflight_candidate_quality(repo.list_features(uid), 0.0, 12.0)
    assert gate["passed"] is False


def test_keyword_hits_are_word_bounded_and_extended() -> None:
    matched, laughter = keyword_hits("I opened a window; no way, hahaha what the")
    assert "win" not in matched
    assert {"no way", "hahaha", "what the"} <= set(matched)
    assert "hahaha" in laughter


def test_pre_render_gate_skips_render_for_silent_frozen_candidate(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone
    import json

    from clipper.run_controller import RunController
    from clipper.telemetry.resource_monitor import ResourceGate, ResourceSample
    from clipper.telemetry.structured_log import StructuredLog

    fixture = tmp_path / "fixture"
    (fixture / "chat").mkdir(parents=True)
    video = fixture / "vod.mp4"
    res = run_cmd([
        ffmpeg_bin(), "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=40:r=30",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", "40", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(video),
    ], timeout=120)
    assert res.returncode == 0
    start = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    events = []
    for sec in range(40):
        count = 14 if 20 <= sec <= 22 else 1
        for i in range(count):
            events.append({
                "ts": (start + timedelta(seconds=sec, milliseconds=i * 9)).isoformat().replace("+00:00", "Z"),
                "user": f"user{(sec * 5 + i) % 18}",
                "text": f"msg {sec} {i}",
                "emotes": ["PogChamp"],
            })
    (fixture / "chat" / "vod1.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    (fixture / "sources.json").write_text(json.dumps({
        "sources": [{
            "source_type": "vod", "source_id": "vod1", "creator_id": "123",
            "creator_login": "tester", "creator_name": "Tester", "title": "Quiet VOD",
            "game_id": "509658", "game_name": "Counter-Strike 2",
            "url": "https://www.twitch.tv/videos/vod1", "language": "en",
            "created_at": "2026-12-20T10:00:00Z", "published_at": None,
            "duration_seconds": 40.0, "rights_status": "allowed",
            "rights_permission": "self_owned", "local_source_path": "vod.mp4",
            "acquisition_method": "local_file",
        }]
    }))
    config = load_config().model_copy(update={"minimum_candidate_score": 0.0})
    base_dir = tmp_path / "data"

    def sampler():
        return ResourceSample(
            free_disk_gb=120.0, total_disk_gb=512.0, memory_total_gb=16.0, memory_used_gb=4.0,
            memory_pressure="normal", cpu_load=0.4, thermal="nominal", state="ok",
        )

    controller = RunController(
        config, base_dir=base_dir, fixture_dir=fixture,
        log=StructuredLog(tmp_path / "logs" / "clipper.jsonl"),
        resource_gate=ResourceGate(config, base_dir, sampler=sampler),
    )
    summary = controller.run(run_id="preflight-run")
    assert summary["status"] == "completed_no_renders"
    assert summary["counts"]["selected"] == 0
    assert summary["counts"]["pre_render_rejected"] >= 1
    assert summary["counts"]["rendered"] == 0
    assert not list((base_dir / "exports" / "preflight-run").glob("review/*.mp4")) if (base_dir / "exports" / "preflight-run").exists() else True
    conn = dbmod.connect(base_dir / "state.sqlite")
    repo = Repository(conn)
    candidates = repo.list_candidates("preflight-run")
    assert candidates and all(c["status"] == "excluded_pre_render" for c in candidates)
    assert any("preflight_" in (c.get("warnings") or [])[0] for c in candidates if c.get("warnings"))


def test_asr_reaction_gating_filters_weak_words_in_long_utterances() -> None:
    from clipper.detection.candidate_windows import transcript_reaction_detections

    def seg(start: float, text: str, confidence: float = 0.7):
        return {"feature_type": "transcript_segment", "t_start": start, "t_end": start + 1.0,
                "value": {"text": text, "start": start, "end": start + 1.0, "confidence": confidence}}

    features = [
        seg(1.0, "You don't know what the crown does, right?"),
        seg(2.0, "Nice."),
        seg(3.0, "Oh my god, what the hell, let's go!"),
        seg(4.0, "I need to open the window now."),
    ]
    dets = transcript_reaction_detections(features)
    times = [d.t for d in dets]
    assert 1.0 not in times  # weak words inside an ordinary long question
    assert 2.0 in times  # short exclamation remains a mild reaction
    assert 3.0 in times
    assert 4.0 not in times  # word-boundary prevents "win" matching "window"
    strong = next(d for d in dets if d.t == 3.0)
    assert {"oh my god", "what the hell", "let's go"} <= set(strong.meta["keywords"])
