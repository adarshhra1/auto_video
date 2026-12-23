"""Chat aggregation: spam filtering, per-bucket metrics, baseline comparison, missing-chat handling."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

from clipper.paths import iso_utc, parse_utc


def is_spam(message: dict[str, Any], recent: list[tuple[str, str, float]], now_ts: float,
            spam_window_seconds: float = 10.0, repeat_threshold: int = 3) -> bool:
    user = str(message.get("user") or message.get("user_login") or "")
    raw_text = str(message.get("text") or "").strip()
    text = raw_text.lower()
    if not text:
        return True
    # Repeated identical message within a short window is treated as spam.
    same = [1 for u, t, ts in recent if u == user and t == text and now_ts - ts <= spam_window_seconds]
    if len(same) + 1 >= repeat_threshold:
        return True
    # Excessive caps is a weak spam indicator.
    letters = [c for c in raw_text if c.isalpha()]
    if len(letters) >= 12 and sum(1 for c in letters if c.isupper()) / len(letters) > 0.85:
        return True
    return False


def aggregate_chat(events: list[dict[str, Any]], bucket_seconds: float = 1.0,
                   bots: set[str] | None = None, spam_window_seconds: float = 10.0,
                   source_start_ts: str | None = None) -> dict[str, Any]:
    """Aggregate UTC-timestamped chat events into per-bucket metrics.

    Handles out-of-order events, UTC midnight/offset changes and missing
    timestamps. Missing chat is represented as unavailable, not zero-negative.
    """
    bots = bots or set()
    parsed: list[tuple[float, dict[str, Any]]] = []
    skipped_missing_ts = 0
    skipped_spam = 0
    skipped_bots = 0
    for event in events:
        raw_ts = event.get("ts") or event.get("timestamp") or event.get("created_at")
        if not raw_ts:
            skipped_missing_ts += 1
            continue
        try:
            ts = parse_utc(str(raw_ts)).timestamp()
        except Exception:
            skipped_missing_ts += 1
            continue
        parsed.append((ts, event))
    parsed.sort(key=lambda pair: (pair[0], str(pair[1].get("id", ""))))
    if not parsed:
        return {
            "available": False,
            "reason": "no_chat_events" if not events else "no_valid_timestamps",
            "buckets": [],
            "skipped_missing_ts": skipped_missing_ts,
        }

    buckets: dict[float, dict[str, Any]] = {}
    recent: list[tuple[str, str, float]] = []
    for ts, event in parsed:
        user = str(event.get("user") or event.get("user_login") or "anonymous")
        if user.lower() in bots or user.lower().endswith("bot"):
            skipped_bots += 1
            continue
        text = str(event.get("text") or "").strip().lower()
        recent = [(u, t, s) for u, t, s in recent if ts - s <= spam_window_seconds]
        if is_spam(event, recent, ts, spam_window_seconds=spam_window_seconds):
            skipped_spam += 1
            continue
        recent.append((user, text, ts))
        bucket_start = int(ts // bucket_seconds) * bucket_seconds
        bucket = buckets.setdefault(bucket_start, {
            "bucket_start": bucket_start,
            "messages": 0,
            "chatters": set(),
            "emotes": Counter(),
            "emote_messages": 0,
        })
        bucket["messages"] += 1
        bucket["chatters"].add(user)
        emotes = event.get("emotes") or []
        if isinstance(emotes, str):
            emotes = [e for e in emotes.replace(",", " ").split() if e]
        if emotes:
            bucket["emote_messages"] += 1
            for emote in emotes:
                bucket["emotes"][str(emote)] += 1

    out_buckets: list[dict[str, Any]] = []
    ordered = sorted(buckets.values(), key=lambda b: b["bucket_start"])
    if source_start_ts:
        source_start_epoch = parse_utc(source_start_ts).timestamp()
        anchor = int(source_start_epoch // bucket_seconds) * bucket_seconds
    else:
        anchor = int(parsed[0][0] // bucket_seconds) * bucket_seconds
    for bucket in ordered:
        span = max(1, len(bucket["emotes"]))
        diversity = round(min(1.0, len(bucket["emotes"]) / max(1, bucket["emote_messages"] or 1) * min(1.0, span / 4.0)), 4)
        media_time = round(bucket["bucket_start"] - anchor, 3)
        if media_time < 0:
            # Events before the source anchor are outside media time; drop as unaligned.
            continue
        out_buckets.append({
            "bucket_start": bucket["bucket_start"],
            "bucket_start_utc": iso_utc(parse_utc(_iso_from_ts(bucket["bucket_start"]))),
            "media_time": media_time,
            "messages": bucket["messages"],
            "unique_chatters": len(bucket["chatters"]),
            "emote_diversity": diversity,
            "emote_count": sum(bucket["emotes"].values()),
        })

    counts = [b["messages"] for b in out_buckets]
    baseline_mean = statistics.fmean(counts) if counts else 0.0
    baseline_median = statistics.median(counts) if counts else 0.0
    peaks = []
    if len(out_buckets) >= 5:
        for idx, bucket in enumerate(out_buckets):
            window = counts[max(0, idx - 15):idx] + counts[idx + 1:idx + 16]
            local = statistics.fmean(window) if window else baseline_mean
            local = max(local, 1.0)
            ratio = bucket["messages"] / local
            if ratio >= 2.0 and bucket["messages"] >= 3:
                peaks.append({"bucket_start": bucket["bucket_start"], "ratio": round(ratio, 3),
                              "messages": bucket["messages"], "unique_chatters": bucket["unique_chatters"]})
    return {
        "available": True,
        "bucket_seconds": bucket_seconds,
        "buckets": out_buckets,
        "baseline_mean": round(baseline_mean, 4),
        "baseline_median": round(baseline_median, 4),
        "peaks": peaks,
        "spam_filtered": skipped_spam,
        "bots_filtered": skipped_bots,
        "skipped_missing_ts": skipped_missing_ts,
        "events_total": len(events),
    }


def _iso_from_ts(ts: float) -> str:
    from datetime import datetime, timezone

    return iso_utc(datetime.fromtimestamp(ts, tz=timezone.utc))


def load_chat_jsonl(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not path.exists():
        return events
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def write_chat_aggregates(path: Path, aggregates: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(aggregates, indent=2, sort_keys=True) + "\n")
