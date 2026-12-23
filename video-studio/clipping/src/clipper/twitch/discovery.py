"""Twitch live stream and archive VOD discovery with dedupe, windows and snapshots."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from clipper.config import Config
from clipper.paths import atomic_write_json, iso_utc, parse_utc, utcnow
from clipper.storage.manifests import write_manifest
from clipper.twitch.helix import HelixClient

VOD_API_CAP = 500


@dataclass
class LiveDiscoveryResult:
    streams: list[dict[str, Any]]
    categories: list[dict[str, Any]]
    coverage: dict[str, Any]


class DiscoveryService:
    def __init__(self, helix: HelixClient, config: Config, data_dir: Path | None = None,
                 clock=utcnow, game_cache_ttl_hours: float = 24.0, selection_history: list[str] | None = None):
        self.helix = helix
        self.config = config
        self.data_dir = data_dir
        self.clock = clock
        self.game_cache_ttl = timedelta(hours=game_cache_ttl_hours)
        self._game_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}
        self.selection_history = selection_history or []

    # ---- games ---------------------------------------------------------
    def resolve_games(self, names: list[str]) -> dict[str, dict[str, Any]]:
        resolved: dict[str, dict[str, Any]] = {}
        now = self.clock()
        for name in names:
            key = name.lower().strip()
            cached = self._game_cache.get(key)
            if cached and now - cached[0] < self.game_cache_ttl:
                resolved[name] = cached[1]
                continue
            # Get Games endpoint supports repeated name= params (URL-encoded spaces).
            payload = self.helix.get("/games", params=[("name", name)])
            data = payload.get("data", [])
            match = next((g for g in data if str(g.get("name", "")).lower() == key), None)
            if match:
                self._game_cache[key] = (now, match)
                resolved[name] = match
        return resolved

    def top_games(self, limit: int = 20) -> list[dict[str, Any]]:
        payload = self.helix.get("/games/top", params={"first": max(1, min(limit, 100))})
        rows = []
        for idx, item in enumerate(payload.get("data", []), start=1):
            rows.append({
                "id": str(item["id"]),
                "name": item["name"],
                "rank": idx,
                "box_art_url": item.get("box_art_url"),
            })
        return rows

    # ---- live discovery ------------------------------------------------
    def discover_live(self, run_id: str | None = None, max_pages_per_batch: int = 2,
                      max_results_per_batch: int = 200) -> LiveDiscoveryResult:
        initial = self.resolve_games(self.config.initial_games)
        initial_priority = {str(g["id"]): idx + 1 for idx, g in enumerate(initial.values())}
        initial_names = {str(g["id"]): name for name, g in initial.items()}
        top_games = self.top_games(20) if self.config.discover_top_games else []
        categories: list[dict[str, Any]] = []
        seen_cat: set[str] = set()
        for name in self.config.initial_games:
            game = initial.get(name)
            if game:
                gid = str(game["id"])
                seen_cat.add(gid)
                rank = next((t["rank"] for t in top_games if t["id"] == gid), None)
                categories.append({"id": gid, "name": game["name"], "source": "initial",
                                   "priority": initial_priority.get(gid), "top_rank": rank})
        for top in top_games:
            if top["id"] not in seen_cat:
                seen_cat.add(top["id"])
                categories.append({"id": top["id"], "name": top["name"], "source": "top_games",
                                   "priority": None, "top_rank": top["rank"]})

        game_ids = [c["id"] for c in categories]
        queries: list[dict[str, Any]] = []
        pagination_meta: list[dict[str, Any]] = []
        coverage = {"truncated": False, "batches": [], "unfiltered": None}

        # Get Streams supports at most 100 game_ids per request.
        batch_size = 100
        raw_streams: list[dict[str, Any]] = []
        for start in range(0, len(game_ids), batch_size):
            batch = game_ids[start:start + batch_size]
            items, meta = self.helix.paginate(
                "/streams",
                params=[("first", "100")] + [("game_id", gid) for gid in batch],
                max_pages=max_pages_per_batch,
                max_results=max_results_per_batch,
            )
            raw_streams.extend(items)
            pagination_meta.append(meta)
            queries.extend(meta["queries"])
            coverage["batches"].append({"game_ids": len(batch), "results": len(items),
                                        "pages": meta["pages"], "truncated": meta["truncated"]})
            if meta["truncated"]:
                coverage["truncated"] = True

        if self.config.dynamic_category_refresh:
            # Unfiltered discovery catches popular streams outside the shortlist within a small budget.
            items, meta = self.helix.paginate(
                "/streams", params={"first": "100"}, max_pages=1, max_results=100
            )
            raw_streams.extend(items)
            pagination_meta.append(meta)
            queries.extend(meta["queries"])
            coverage["unfiltered"] = {"results": len(items), "pages": meta["pages"],
                                       "truncated": meta["truncated"]}
            if meta["truncated"]:
                coverage["truncated"] = True

        # Deduplicate by stream ID (Twitch can duplicate/miss while viewer counts change).
        by_id: dict[str, dict[str, Any]] = {}
        duplicates = 0
        for item in raw_streams:
            sid = str(item.get("id"))
            if sid in by_id:
                duplicates += 1
                continue
            by_id[sid] = item
        coverage["raw_results"] = len(raw_streams)
        coverage["unique_streams"] = len(by_id)
        coverage["duplicates_removed"] = duplicates

        # Viewer percentiles are computed within each category, not cross-creator raw counts.
        category_viewers: dict[str, list[int]] = {}
        for item in by_id.values():
            gid = str(item.get("game_id", ""))
            category_viewers.setdefault(gid, []).append(int(item.get("viewer_count", 0) or 0))
        for gid in category_viewers:
            category_viewers[gid].sort()

        cat_prio = {c["id"]: c for c in categories}
        now = self.clock()
        streams: list[dict[str, Any]] = []
        for item in by_id.values():
            gid = str(item.get("game_id", ""))
            viewers = int(item.get("viewer_count", 0) or 0)
            viewers_list = category_viewers.get(gid, [0])
            pct = 0.5 if len(viewers_list) <= 1 else (
                sum(1 for v in viewers_list if v <= viewers) / len(viewers_list)
            )
            started = item.get("started_at")
            age_hours = 0.0
            if started:
                try:
                    age_hours = max(0.0, (now - parse_utc(started)).total_seconds() / 3600.0)
                except Exception:
                    age_hours = 0.0
            cat = cat_prio.get(gid, {})
            initial_rank = cat.get("priority") or 999
            top_rank = cat.get("top_rank") or 999
            prior_penalty = 1.0 if str(item.get("user_id")) in self.selection_history else 0.0
            # Deterministic policy score; viewer count is priority metadata only.
            priority = (
                (100.0 if initial_rank < 999 else 0.0)
                + (20.0 if str(item.get("language", "")).lower() == "en" else 0.0)
                + 15.0 * pct
                + (10.0 if top_rank < 999 else 0.0)
                - 2.0 * min(age_hours, 12.0) / 12.0
                - prior_penalty
            )
            streams.append({
                "source_type": "live",
                "source_id": str(item["id"]),
                "creator_id": str(item.get("user_id", "")),
                "creator_login": item.get("user_login"),
                "creator_name": item.get("user_name"),
                "title": item.get("title"),
                "game_id": gid,
                "game_name": item.get("game_name") or initial_names.get(gid) or cat.get("name"),
                "url": f"https://www.twitch.tv/{item.get('user_login')}",
                "language": item.get("language"),
                "viewer_count": viewers,
                "source_started_at": started,
                "is_mature": item.get("is_mature"),
                "category_rank": top_rank if top_rank < 999 else None,
                "initial_game_priority": initial_rank if initial_rank < 999 else None,
                "category_viewer_percentile": round(pct, 4),
                "stream_age_hours": round(age_hours, 3),
                "priority": round(priority, 4),
            })
        streams.sort(key=lambda s: (-s["priority"], s["source_id"]))
        selected = self._select_live_sources(streams)
        for s in streams:
            s["selected"] = s["source_id"] in {x["source_id"] for x in selected}
            s["selection_reason"] = (
                "selected by deterministic priority with category/creator diversity"
                if s["selected"] else "lower priority, skipped for this bounded run"
            )
        coverage["pagination"] = pagination_meta
        if run_id and self.data_dir is not None:
            self._write_snapshot(run_id, "live", streams, categories, coverage)
        return LiveDiscoveryResult(streams=streams, categories=categories, coverage=coverage)

    def _select_live_sources(self, streams: list[dict[str, Any]]) -> list[dict[str, Any]]:
        limit = self.config.max_concurrent_live_captures
        chosen: list[dict[str, Any]] = []
        used_categories: set[str] = set()
        used_creators: set[str] = set()
        remaining = list(streams)
        # First pass prefers category + creator diversity among comparable priorities.
        while len(chosen) < limit:
            pool = remaining
            if not pool:
                break
            top_priority = pool[0]["priority"] if pool else 0.0
            diverse = [
                s for s in pool
                if s["priority"] >= top_priority - 15.0
                and s["game_id"] not in used_categories
                and s["creator_id"] not in used_creators
            ]
            pick = diverse[0] if diverse else next(
                (s for s in pool if s["creator_id"] not in used_creators), pool[0]
            )
            chosen.append(pick)
            used_categories.add(pick["game_id"])
            used_creators.add(pick["creator_id"])
            remaining = [s for s in remaining if s is not pick]
        return chosen

    # ---- VOD discovery -------------------------------------------------
    def discover_vods(self, run_id: str | None = None,
                      live_creators: list[dict[str, Any]] | None = None,
                      now: datetime | None = None,
                      max_pages_per_query: int = 5) -> dict[str, Any]:
        now = now or self.clock()
        cutoff = now - timedelta(hours=self.config.vod_lookback_hours)
        initial = self.resolve_games(self.config.initial_games)
        categories = list(initial.values())
        # Every Get Videos request uses exactly one dimension: game_id OR user_id.
        queries_spec: list[dict[str, Any]] = [
            {"dimension": "game_id", "value": str(g["id"]), "label": g["name"]} for g in categories
        ]
        seen_users: set[str] = set()
        for creator in live_creators or []:
            uid = str(creator.get("creator_id") or "")
            if uid and uid not in seen_users:
                seen_users.add(uid)
                queries_spec.append({"dimension": "user_id", "value": uid,
                                     "label": creator.get("creator_login") or uid})

        by_id: dict[str, dict[str, Any]] = {}
        duplicates = 0
        query_reports: list[dict[str, Any]] = []
        for spec in queries_spec:
            params: list[tuple[str, str]] = [
                (spec["dimension"], spec["value"]),
                ("type", "archive"),
                ("first", "100"),
            ]
            # The ~500-result API cap is per Get Videos query (e.g. per game_id),
            # not global; every eligible query must still be attempted so one large
            # category cannot starve the rest of the inventory.
            items, meta = self.helix.paginate(
                "/videos", params=params,
                max_pages=max_pages_per_query,
                max_results=VOD_API_CAP,
            )
            truncated = meta["truncated"] or len(items) >= VOD_API_CAP
            eligible_count = 0
            for item in items:
                vid = str(item["id"])
                created_at = item.get("created_at")
                published_at = item.get("published_at")
                qualified_by = None
                for label, raw in (("created_at", created_at), ("published_at", published_at)):
                    if raw:
                        try:
                            ts = parse_utc(raw)
                        except Exception:
                            continue
                        if cutoff <= ts <= now + timedelta(minutes=5):
                            qualified_by = label
                            break
                if not qualified_by:
                    continue
                eligible_count += 1
                if vid in by_id:
                    duplicates += 1
                    continue
                duration_raw = item.get("duration") or "0s"
                by_id[vid] = {
                    "source_type": "vod",
                    "source_id": vid,
                    "creator_id": str(item.get("user_id", "")),
                    "creator_login": item.get("user_login"),
                    "creator_name": item.get("user_name"),
                    "title": item.get("title"),
                    "game_id": str(item.get("game_id", "")),
                    "game_name": item.get("game_name") or spec.get("label") if spec["dimension"] == "game_id" else item.get("game_name"),
                    "url": item.get("url"),
                    "language": item.get("language"),
                    "created_at": created_at,
                    "published_at": published_at,
                    "timestamp_qualified_by": qualified_by,
                    "duration_seconds": parse_twitch_duration(duration_raw),
                    "view_count": item.get("view_count"),
                    "discovered_query": f"{spec['dimension']}={spec['value']}",
                    "stream_id": item.get("stream_id"),
                }
            query_reports.append({
                **spec, "fetched": len(items), "eligible": eligible_count,
                "pages": meta["pages"], "truncated": truncated,
                "cap_reached": len(items) >= VOD_API_CAP,
            })

        vods = list(by_id.values())
        vods.sort(key=lambda v: (parse_utc(v["created_at"]) if v.get("created_at") else cutoff), reverse=True)
        # Round-robin across categories for priority ties while keeping newest-first within category.
        by_game: dict[str, list[dict[str, Any]]] = {}
        for vod in vods:
            by_game.setdefault(vod["game_id"], []).append(vod)
        for seq in by_game.values():
            seq.sort(key=lambda v: parse_utc(v["created_at"]) if v.get("created_at") else cutoff, reverse=True)
        ordered: list[dict[str, Any]] = []
        keys = sorted(by_game.keys())
        round_idx = 0
        while any(by_game[k] for k in keys):
            for key in keys:
                if by_game[key]:
                    ordered.append(by_game[key].pop(0))
            round_idx += 1
            if round_idx > 100000:
                break
        for idx, vod in enumerate(ordered):
            vod["priority"] = round(len(ordered) - idx, 4)
        summary = {
            "discovered_at": iso_utc(now),
            "cutoff_utc": iso_utc(cutoff),
            "lookback_hours": self.config.vod_lookback_hours,
            "type_filter": self.config.vod_type,
            "total_eligible": len(ordered),
            "duplicates_removed": duplicates,
            "truncated": any(r.get("cap_reached") for r in query_reports),
            "cap_per_query": VOD_API_CAP,
            "queries": query_reports,
            "coverage_note": "Get Videos by game_id is capped around 500; truncated categories are not exhaustive.",
        }
        if run_id and self.data_dir is not None:
            self._write_snapshot(run_id, "vod", ordered, None, summary, raw=True)
        return {"vods": ordered, "coverage": summary}

    def _write_snapshot(self, run_id: str, kind: str, sources: list[dict[str, Any]],
                        categories: list[dict[str, Any]] | None, coverage: dict[str, Any],
                        raw: bool = False) -> None:
        if self.data_dir is None:
            return
        path = self.data_dir / "discovery" / run_id / f"{kind}.json"
        if raw:
            atomic_write_json(path, {"sources": sources, "coverage": coverage})
        else:
            write_manifest(path, {
                "run_id": run_id,
                "kind": kind,
                "sources": sources,
                "categories": categories or [],
                "coverage": coverage,
            })


def parse_twitch_duration(text: str) -> float:
    """Parse Twitch VOD duration strings like '1h2m3s' or '45m10s'."""
    if not text:
        return 0.0
    total = 0.0
    number = ""
    for ch in str(text):
        if ch.isdigit() or ch == ".":
            number += ch
        elif ch in "hms":
            if number:
                val = float(number)
                total += val * {"h": 3600.0, "m": 60.0, "s": 1.0}[ch]
                number = ""
        else:
            continue
    if number:
        total += float(number)
    return round(total, 3)


def snapshot_digest(sources: list[dict[str, Any]]) -> str:
    raw = "|".join(sorted(str(s.get("source_id")) for s in sources))
    return hashlib.sha256(raw.encode()).hexdigest()
