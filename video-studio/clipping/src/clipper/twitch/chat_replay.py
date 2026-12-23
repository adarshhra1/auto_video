"""Twitch VOD chat replay fetch via the public web GraphQL persisted query.

No authentication is required for public VOD chat replay. The query returns a
bounded page of comments near `contentOffsetSeconds`; scanning offsets with a
step smaller than the returned page span gives complete coverage without an
integrity token. Missing/empty chat is reported honestly as unavailable.
"""
from __future__ import annotations

import time
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import httpx

from clipper.paths import iso_utc, parse_utc

GQL_URL = "https://gql.twitch.tv/gql"
GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
COMMENTS_SHA256 = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"


def _query_comments(video_id: str, offset_seconds: float, client: httpx.Client) -> list[dict[str, Any]]:
    body = {
        "operationName": "VideoCommentsByOffsetOrCursor",
        "variables": {"videoID": str(video_id), "contentOffsetSeconds": int(max(0, offset_seconds))},
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": COMMENTS_SHA256}},
    }
    try:
        resp = client.post(
            GQL_URL,
            headers={"Client-ID": GQL_CLIENT_ID, "Content-Type": "application/json"},
            json=body,
            timeout=20.0,
        )
    except httpx.HTTPError:
        return []
    if resp.status_code != 200:
        return []
    try:
        payload = resp.json()
    except Exception:
        return []
    comments = ((payload.get("data") or {}).get("video") or {}).get("comments")
    if not comments:
        return []
    out = []
    for edge in comments.get("edges") or []:
        node = edge.get("node") or {}
        if node:
            out.append(node)
    return out


def node_to_event(node: dict[str, Any], base_ts_iso: str | None = None) -> dict[str, Any] | None:
    offset = node.get("contentOffsetSeconds")
    if offset is None:
        return None
    try:
        offset_f = float(offset)
    except (TypeError, ValueError):
        return None
    message = node.get("message") or {}
    fragments = message.get("fragments") or []
    text = "".join(str(f.get("text") or "") for f in fragments).strip()
    if not text:
        return None
    emotes = []
    for frag in fragments:
        emote = frag.get("emote")
        if isinstance(emote, dict):
            emotes.append(str(emote.get("id") or emote.get("name") or "emote"))
        elif emote:
            emotes.append(str(emote))
    commenter = node.get("commenter") or {}
    ts_iso = None
    if base_ts_iso:
        try:
            ts_iso = iso_utc(parse_utc(base_ts_iso) + timedelta(seconds=offset_f))
        except Exception:
            ts_iso = None
    if not ts_iso:
        created = node.get("createdAt")
        ts_iso = str(created) if created else None
    return {
        "id": node.get("id"),
        "ts": ts_iso,
        "offset_seconds": round(offset_f, 3),
        "user": commenter.get("login") or commenter.get("displayName") or "anonymous",
        "text": text,
        "emotes": emotes,
        "source": "twitch_vod_chat_replay",
    }


def fetch_vod_chat(
    video_id: str,
    start_seconds: float = 0.0,
    end_seconds: float | None = None,
    base_ts_iso: str | None = None,
    step_seconds: float = 25.0,
    max_requests: int = 240,
    empty_streak_stop: int = 3,
    http_client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    request_pause: float = 0.12,
) -> dict[str, Any]:
    """Fetch VOD chat replay events plus honest coverage metadata.

    Returns {"available", "events", "requests", "empty_pages", "truncated", "reason"}.
    """
    if not video_id:
        return {"available": False, "events": [], "requests": 0, "empty_pages": 0,
                "truncated": False, "reason": "missing_video_id"}
    client = http_client or httpx.Client()
    try:
        events_by_id: dict[str, dict[str, Any]] = {}
        offset = max(0.0, float(start_seconds))
        stop_at = float(end_seconds) if end_seconds is not None else None
        requests = 0
        empty_pages = 0
        empty_streak = 0
        truncated = False
        while requests < max_requests:
            if stop_at is not None and offset > stop_at:
                break
            nodes = _query_comments(str(video_id), offset, client)
            requests += 1
            if request_pause:
                sleep(request_pause)
            if not nodes:
                empty_pages += 1
                empty_streak += 1
                if empty_streak >= empty_streak_stop:
                    break
                offset += step_seconds
                continue
            empty_streak = 0
            offsets = []
            for node in nodes:
                try:
                    node_offset = float(node.get("contentOffsetSeconds"))
                except (TypeError, ValueError):
                    continue
                offsets.append(node_offset)
                if stop_at is not None and node_offset > stop_at:
                    continue
                event = node_to_event(node, base_ts_iso=base_ts_iso)
                if event is None:
                    continue
                key = str(event.get("id") or f"{event['offset_seconds']}:{event['user']}:{event['text']}")
                events_by_id[key] = event
            max_offset = max(offsets) if offsets else offset
            # Advance so the next page slightly overlaps the last returned comment.
            offset = max(offset + step_seconds, max_offset - 5.0)
            if len(nodes) == 0:
                offset = max_offset + step_seconds
            if stop_at is not None and offset > stop_at:
                break
        else:
            truncated = True
        events = sorted(events_by_id.values(), key=lambda e: (float(e.get("offset_seconds", 0.0)),
                                                              str(e.get("id") or "")))
        return {
            "available": bool(events),
            "events": events,
            "requests": requests,
            "empty_pages": empty_pages,
            "truncated": truncated,
            "reason": None if events else ("no_chat_events" if not truncated else "truncated_no_events"),
        }
    finally:
        if http_client is None:
            client.close()


def save_chat_jsonl(path: Path, events: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    import json

    lines = [json.dumps(e, ensure_ascii=False, sort_keys=True) for e in events]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path
