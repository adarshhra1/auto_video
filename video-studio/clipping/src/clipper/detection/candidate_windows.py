"""Candidate-window generation: baseline peaks, context boundaries, merge and overlap suppression."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from clipper.config import Config
from clipper.paths import iso_utc, parse_utc


@dataclass
class Detection:
    t: float
    kind: str
    intensity: float
    ratio: float = 1.0
    meta: dict[str, Any] | None = None

    @property
    def category(self) -> str:
        if self.kind.startswith("chat"):
            return "chat"
        if self.kind.startswith("audio"):
            return "audio"
        if self.kind.startswith("game"):
            return "game_event"
        if self.kind.startswith("speech") or self.kind.startswith("transcript"):
            return "speech"
        return "visual"

    def as_dict(self) -> dict[str, Any]:
        out = {"t": round(self.t, 4), "kind": self.kind, "intensity": round(self.intensity, 4),
               "ratio": round(self.ratio, 4), "category": self.category}
        if self.meta:
            out["meta"] = self.meta
        return out


def chat_bucket_peaks(buckets: list[dict[str, Any]], window: float = 15.0, min_ratio: float = 2.0,
                      min_messages: int = 3) -> list[Detection]:
    if not buckets:
        return []
    counts = [int(b.get("messages", 0)) for b in buckets]
    times = [float(b.get("media_time", b.get("bucket_start", 0.0))) for b in buckets]
    peaks: list[Detection] = []
    for idx, bucket in enumerate(buckets):
        if counts[idx] < min_messages:
            continue
        # Baseline window is measured in seconds, not bucket indices, so sparse chat
        # with long silent gaps cannot masquerade as a local spike.
        t = times[idx]
        window_vals = [counts[j] for j in range(len(buckets))
                       if j != idx and abs(times[j] - t) <= window]
        local = sum(window_vals) / len(window_vals) if window_vals else 1.0
        local = max(local, 1.0)
        ratio = counts[idx] / local
        unique = int(bucket.get("unique_chatters") or 0)
        diversity = float(bucket.get("emote_diversity") or 0.0)
        if ratio >= min_ratio:
            intensity = min(1.0, max(0.0, (ratio - 1.0) / 5.0) * 0.6
                            + min(1.0, unique / 15.0) * 0.25 + diversity * 0.15)
            peaks.append(Detection(
                t=t,
                kind="chat_peak", intensity=round(intensity, 4), ratio=round(ratio, 4),
                meta={"messages": counts[idx], "unique_chatters": unique, "emote_diversity": diversity,
                      "baseline": round(local, 3)},
            ))
    return peaks


REACTION_KEYWORDS = (
    "wait", "what", "no way", "oh my", "oh my god", "omg", "let's go", "lets go", "nice",
    "nice shot", "good shot", "clutch", "insane", "crazy", "whoa", "bro", "stop", "win",
    "won", "gg", "ggs", "died", "killed", "got him", "one shot", "clip that", "clip it",
    "holy", "damn", "shit", "fuck", "haha", "hahaha", "hahahaha", "lol", "lmao", "hehe",
    "hah", "are you kidding", "are you serious", "you're kidding", "youre kidding",
    "i can't believe", "cant believe", "can't believe", "unbelievable", "impossible",
    "look at that", "oh no", "no shot", "no chance", "that's crazy", "thats crazy",
    "did you see", "hold on", "wait what", "what the", "oof", "yikes", "sheesh",
    "what the hell", "what the heck", "what the fuck", "what was that",
    "what just happened",
)
LAUGHTER_KEYWORDS = ("haha", "hahaha", "hahahaha", "lol", "lmao", "hehe", "hah")
# Ambiguous words that show up in ordinary commentary/questions. They only count
# as a reaction detection when the utterance is short, exclamatory, or reinforced.
WEAK_REACTION_KEYWORDS = frozenset({
    "wait", "what", "nice", "bro", "stop", "win", "won", "gg", "died", "killed",
    "got him", "holy", "damn", "shit", "fuck", "look at that", "oh no",
    "that's crazy", "thats crazy", "did you see", "hold on", "what the",
})


def keyword_hits(text: str) -> tuple[list[str], list[str]]:
    """Return (reaction keywords, laughter keywords) with word boundaries."""
    lowered = str(text or "").lower().replace("\u2019", "'")
    matched: list[str] = []
    laughter: list[str] = []
    for kw in REACTION_KEYWORDS:
        hit = re.search(rf"\b{re.escape(kw)}\b", lowered) is not None
        if hit:
            matched.append(kw)
            if kw in LAUGHTER_KEYWORDS:
                laughter.append(kw)
    return matched, laughter


def transcript_reaction_detections(features: list[dict[str, Any]]) -> list[Detection]:
    detections: list[Detection] = []
    for row in features:
        if row.get("feature_type") != "transcript_segment":
            continue
        value = row.get("value") or {}
        if value.get("confident") is False:
            continue
        text = str(value.get("text") or "").strip()
        lowered = text.lower()
        if not lowered:
            continue
        matched, laughter = keyword_hits(text)
        strong = [kw for kw in matched if kw not in WEAK_REACTION_KEYWORDS]
        words = len(lowered.split())
        weak_only = not strong and not laughter
        if not matched and not laughter:
            continue
        if weak_only and words > 5 and "!" not in text:
            # e.g. "You don't know what the crown does" is not a reaction.
            continue
        conf = float(value.get("confidence", 0.0))
        start = float(value.get("start", row.get("t_start", 0.0)))
        end = float(value.get("end", row.get("t_end", start + 1.0)))
        if conf < 0.35:
            continue
        boost = min(0.25, (0.08 if strong else 0.05) * len(matched) + (0.1 if "!" in text else 0.0))
        if laughter:
            boost += min(0.15, 0.04 * len(laughter))
        intensity = min(1.0, conf * 0.75 + boost + min(0.1, words / 80.0))
        detections.append(Detection(
            t=start, kind="speech_reaction", intensity=round(intensity, 4), ratio=round(intensity, 4),
            meta={"text": text[:200], "keywords": matched, "laughter": laughter,
                  "confidence": round(conf, 4), "start": start, "end": end},
        ))
    return detections


def detections_from_features(features: list[dict[str, Any]], chat_buckets: list[dict[str, Any]]) -> list[Detection]:
    detections: list[Detection] = []
    for row in features:
        ftype = row.get("feature_type")
        value = row.get("value") or {}
        if ftype == "audio_peak":
            detections.append(Detection(
                t=float(row["t_start"]), kind="audio_peak",
                intensity=float(value.get("intensity", 0.5)),
                ratio=float(value.get("ratio_vs_baseline", 1.0)),
                meta={"ratio_vs_baseline": value.get("ratio_vs_baseline")},
            ))
        elif ftype == "visual_peak":
            detections.append(Detection(
                t=float(row["t_start"]), kind="visual_peak",
                intensity=float(value.get("intensity", 0.5)),
                ratio=float((value.get("intensity") or 0.5)),
                meta={"scene_cut": value.get("scene_cut", False)},
            ))
        elif ftype == "game_event":
            detections.append(Detection(
                t=float(row["t_start"]), kind="game_event",
                intensity=float(value.get("confidence", 0.5)),
                ratio=float(value.get("confidence", 0.5)),
                meta=value,
            ))
    detections.extend(transcript_reaction_detections(features))
    detections.extend(chat_bucket_peaks(chat_buckets))
    detections.sort(key=lambda d: (d.t, d.kind))
    return detections


def merge_detections(detections: list[Detection], merge_gap_seconds: float = 4.0) -> list[dict[str, Any]]:
    if not detections:
        return []
    ordered = sorted(detections, key=lambda d: (d.t, d.kind))
    clusters: list[dict[str, Any]] = []
    current: dict[str, Any] = {
        "start": ordered[0].t, "end": ordered[0].t, "peak": ordered[0].t,
        "max_intensity": ordered[0].intensity, "detections": [ordered[0].as_dict()],
        "categories": {ordered[0].category},
    }
    for det in ordered[1:]:
        if det.t - current["end"] <= merge_gap_seconds:
            current["end"] = max(current["end"], det.t)
            if det.intensity > current["max_intensity"]:
                current["max_intensity"] = det.intensity
                current["peak"] = det.t
            current["detections"].append(det.as_dict())
            current["categories"].add(det.category)
        else:
            clusters.append(current)
            current = {
                "start": det.t, "end": det.t, "peak": det.t,
                "max_intensity": det.intensity, "detections": [det.as_dict()],
                "categories": {det.category},
            }
    clusters.append(current)
    for cluster in clusters:
        cluster["categories"] = sorted(cluster["categories"])
        cluster["mean_intensity"] = round(
            sum(d["intensity"] for d in cluster["detections"]) / len(cluster["detections"]), 4
        )
    return clusters


def generate_candidates(
    source: dict[str, Any],
    detections: list[Detection],
    config: Config,
    pre_roll_seconds: float = 3.0,
    post_roll_seconds: float = 2.0,
    merge_gap_seconds: float = 4.0,
    source_duration: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (candidates, rejected) with source-media and UTC timestamps."""
    duration = float(source_duration if source_duration is not None else (source.get("duration_seconds") or 0.0))
    if duration <= 0:
        return [], [{"reason": "unknown_source_duration", "source_uid": source.get("source_uid")}]
    if not detections:
        return [], [{"reason": "no_detections", "source_uid": source.get("source_uid")}]
    clusters = merge_detections(detections, merge_gap_seconds)
    base_ts_raw = source.get("source_started_at") or source.get("created_at") or source.get("published_at")
    base_ts = None
    if base_ts_raw:
        try:
            base_ts = parse_utc(str(base_ts_raw))
        except Exception:
            base_ts = None
    candidates: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for idx, cluster in enumerate(clusters):
        onset = cluster["start"]
        peak = cluster["peak"]
        event_end = cluster["end"]
        start = max(0.0, onset - pre_roll_seconds)
        end = min(duration, event_end + post_roll_seconds)
        min_len = float(config.candidate_min_seconds)
        target_max = float(config.candidate_target_max_seconds)
        hard_max = float(config.candidate_hard_max_seconds)
        if end - start < min_len:
            deficit = min_len - (end - start)
            start = max(0.0, start - deficit / 2.0)
            end = min(duration, start + min_len)
            start = max(0.0, end - min_len)
        if end - start < min_len - 0.05:
            rejected.append({
                "reason": "insufficient_pre_post_context",
                "cluster_start": round(onset, 3), "cluster_end": round(event_end, 3),
                "available_duration": round(end - start, 3), "min_required": min_len,
                "source_uid": source.get("source_uid"),
            })
            continue
        if end - start > target_max:
            # Keep payoff/context centered around cluster, trim dead tail first.
            desired = min(target_max, hard_max)
            end = min(end, start + desired)
            if end - start < min_len:
                start = max(0.0, end - min_len)
        end = max(start + min_len, min(end, duration))
        if end - start > hard_max:
            end = start + hard_max
        edge_margin = min(start, max(0.0, duration - end))
        boundary_conf = min(1.0, 0.55 + min(edge_margin, 5.0) * 0.06 + cluster["max_intensity"] * 0.2)
        signal_list = [d for d in cluster["detections"] if start <= d["t"] <= end]
        categories = sorted({d["category"] for d in signal_list})
        reason = (
            f"cluster {idx + 1}: {len(cluster['detections'])} detections across "
            f"{', '.join(categories)} near {peak:.2f}s; pre={pre_roll_seconds:.1f}s post={post_roll_seconds:.1f}s"
        )
        start_ts = iso_utc(base_ts + timedelta(seconds=start)) if base_ts else None
        end_ts = iso_utc(base_ts + timedelta(seconds=end)) if base_ts else None
        candidates.append({
            "source_uid": source.get("source_uid"),
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "source_start_ts": start_ts,
            "source_end_ts": end_ts,
            "signals": signal_list,
            "create_reason": reason,
            "boundary_confidence": round(boundary_conf, 4),
            "status": "generated",
            "merged_into": None,
            "suppress_reason": None,
            # internal ranking evidence inputs
            "_cluster": {
                "onset": onset, "event_end": event_end, "peak": peak,
                "max_intensity": cluster["max_intensity"],
                "mean_intensity": cluster["mean_intensity"],
                "categories": categories,
            },
        })
    # Suppress duplicate/overlapping windows from the same source before ranking.
    priority_order = sorted(
        candidates,
        key=lambda c: (-c["_cluster"]["mean_intensity"], -c["_cluster"]["max_intensity"],
                       -(c["end_seconds"] - c["start_seconds"]), c["start_seconds"]),
    )
    suppressed: set[str] = set()
    for i, winner in enumerate(priority_order):
        if id(winner) in suppressed:
            continue
        for loser in priority_order[i + 1:]:
            if id(loser) in suppressed:
                continue
            overlap = min(winner["end_seconds"], loser["end_seconds"]) - max(winner["start_seconds"], loser["start_seconds"])
            if overlap <= 0:
                continue
            shorter = min(winner["end_seconds"] - winner["start_seconds"],
                          loser["end_seconds"] - loser["start_seconds"])
            if shorter > 0 and overlap / shorter >= 0.5:
                suppressed.add(id(loser))
                loser["status"] = "suppressed"
                loser["suppress_reason"] = "duplicate_overlap: overlaps a stronger candidate window on the same source"
                loser["_merged_into_key"] = (winner["start_seconds"], winner["end_seconds"])
    # Assign stable keys for merge links
    key_to_uid: dict[tuple[float, float], str] = {}
    final: list[dict[str, Any]] = []
    import hashlib

    for cand in candidates:
        uid = "cand_" + hashlib.sha256(
            f"{cand['source_uid']}:{cand['start_seconds']:.2f}:{cand['end_seconds']:.2f}".encode()
        ).hexdigest()[:20]
        cand["candidate_uid"] = uid
        key_to_uid[(cand["start_seconds"], cand["end_seconds"])] = uid
        final.append(cand)
    for cand in final:
        key = cand.pop("_merged_into_key", None)
        if key:
            cand["merged_into"] = key_to_uid.get(key)
    return final, rejected
