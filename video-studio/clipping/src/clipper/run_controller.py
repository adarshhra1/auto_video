"""Manual bounded run controller: discovery -> capture/intake -> features -> candidates -> rank -> render -> manifest."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clipper import __version__
from clipper.config import Config
from clipper.detection.candidate_windows import (
    detections_from_features,
    generate_candidates,
    keyword_hits,
)
from clipper.detection.game_profiles import ProfileRegistry
from clipper.intake.live_capture import (
    LiveCaptureManager,
    LocalFileLiveAdapter,
    StreamlinkLiveAdapter,
)
from clipper.intake.segment_buffer import SegmentBuffer
from clipper.intake.vod_acquisition import (
    CommandVodAdapter,
    LocalFileVodAdapter,
    VodBudget,
    process_vod,
)
from clipper.media import index as media_index
from clipper.media.preflight import preflight_candidate_quality
from clipper.media.probe import probe_media
from clipper.media.render import DEFAULT_TEMPLATE, render_candidate
from clipper.media.tools import ffmpeg_bin, run_cmd
from clipper.paths import PROJECT_ROOT, atomic_write_json, iso_utc, parse_utc, utcnow
from clipper.ranking.diversity import select_diverse, selection_summary
from clipper.ranking.score import rank_pre_diversity, score_candidate
from clipper.review.approvals import review_statistics
from clipper.rights import evaluate_rights
from clipper.storage import db as dbmod
from clipper.storage.manifests import sha256_file, write_manifest
from clipper.storage.repositories import Repository
from clipper.telemetry.resource_monitor import ResourceGate, ResourceSample
from clipper.telemetry.structured_log import StructuredLog
from clipper.twitch.auth import AuthForbidden, AuthRequired
from clipper.twitch.chat import aggregate_chat, load_chat_jsonl, write_chat_aggregates
from clipper.twitch.eventsub import EventSubChatRecorder
from clipper.twitch.discovery import DiscoveryService
from clipper.twitch.helix import HelixClient


def new_run_id(now: datetime | None = None) -> str:
    now = now or utcnow()
    return f"run-{now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


class RunCancelled(RuntimeError):
    pass


class RunController:
    def __init__(
        self,
        config: Config,
        base_dir: Path | None = None,
        repo: Repository | None = None,
        conn: sqlite3.Connection | None = None,
        helix: HelixClient | None = None,
        discovery: DiscoveryService | None = None,
        clock=utcnow,
        monotonic=time.monotonic,
        log: StructuredLog | None = None,
        secrets: dict[str, str] | None = None,
        fixture_dir: Path | None = None,
        rights_policy: dict[str, Any] | None = None,
        resource_gate: ResourceGate | None = None,
        pause_waiter=None,
        vod_chunk_seconds: float = 300.0,
        cancel_event: threading.Event | None = None,
        profile_registry: ProfileRegistry | None = None,
        source_ids: list[str] | None = None,
        auth=None,
        secrets_file: Path | None = None,
        chat_replay_fetcher=None,
    ):
        self.config = config
        self.base_dir = base_dir or (PROJECT_ROOT / "data")
        self._owns_conn = conn is None and repo is None
        if repo is not None:
            self.repo = repo
        else:
            self.conn = conn or dbmod.connect(self.base_dir / "state.sqlite")
            self.repo = Repository(self.conn)
        self.helix = helix
        self.discovery = discovery
        self.clock = clock
        self.monotonic = monotonic
        self.log = log or StructuredLog(PROJECT_ROOT / "logs" / "clipper.jsonl", secrets=secrets)
        self.secrets = secrets or {}
        self.fixture_dir = Path(fixture_dir) if fixture_dir else None
        self.rights_policy = rights_policy
        self.resource_gate = resource_gate or ResourceGate(config, self.base_dir)
        self.pause_waiter = pause_waiter
        self.vod_chunk_seconds = vod_chunk_seconds
        self.cancel_event = cancel_event or threading.Event()
        self.profile_registry = profile_registry or ProfileRegistry(PROJECT_ROOT / "games" / "registry.yaml")
        self.source_ids = {str(s) for s in (source_ids or []) if str(s)}
        self.auth = auth
        self.secrets_file = Path(secrets_file).expanduser() if secrets_file else None
        self._last_resource_sample: dict[str, Any] | None = None

    # ---- resource backpressure ----------------------------------------
    def _sample_and_gate_optional(self, run_id: str, queue_depth: int = 0) -> bool:
        sample = self.resource_gate.sample()
        self._last_resource_sample = sample.as_dict()
        self._record_resource(run_id, sample, queue_depth)
        if sample.state in {"disk_reserve", "pause_new_work"} or sample.memory_pressure in {"critical"}:
            self.repo.add_event(run_id, "warning", "resource_pause",
                                {"state": sample.state, "sample": sample.as_dict()})
            return False
        return self.resource_gate.can_start_optional_work()

    def _wait_for_resources(self, run_id: str, queue_depth: int = 0) -> bool:
        if self.pause_waiter is not None:
            proceed = self.pause_waiter(self.resource_gate)
            if not proceed:
                return False
        else:
            time.sleep(1.0)
        return self._sample_and_gate_optional(run_id, queue_depth)

    def _record_resource(self, run_id: str, sample: Any, queue_depth: int = 0) -> None:
        data = sample.as_dict() if hasattr(sample, "as_dict") else dict(sample)
        self.repo.add_resource_sample(
            run_id, free_disk_gb=data.get("free_disk_gb"), memory_used_gb=data.get("memory_used_gb"),
            memory_pressure=data.get("memory_pressure"), cpu_load=data.get("cpu_load"),
            thermal=data.get("thermal"), queue_depth=queue_depth, throughput=None,
            state=data.get("state", "ok"),
        )

    # ---- fixture mode ---------------------------------------------------
    def _load_fixture(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        assert self.fixture_dir is not None
        manifest_path = self.fixture_dir / "sources.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"fixture sources.json not found: {manifest_path}")
        raw = json.loads(manifest_path.read_text())
        sources = raw.get("sources", raw) if isinstance(raw, dict) else raw
        live: list[dict[str, Any]] = []
        vods: list[dict[str, Any]] = []
        for item in sources:
            src = dict(item)
            local = src.get("local_source_path")
            if local and not Path(local).is_absolute():
                src["local_source_path"] = str((self.fixture_dir / local).resolve())
            src.setdefault("rights_status", "unknown")
            src.setdefault("platform", "twitch")
            if src.get("local_source_path") and Path(src["local_source_path"]).exists():
                try:
                    probe = probe_media(Path(src["local_source_path"]))
                    src.setdefault("duration_seconds", probe.get("duration"))
                except Exception:
                    pass
            if src.get("source_type") == "live":
                live.append(src)
            else:
                vods.append(src)
            # Optional fixture chat replay aligned to source timestamps
            chat_src = self.fixture_dir / "chat" / f"{src.get('source_id')}.jsonl"
            if chat_src.exists():
                dest = self.base_dir / "chat" / f"{src.get('source_id')}.jsonl"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(chat_src.read_bytes())
        # Deterministic priority for fixture live sources.
        for idx, src in enumerate(sorted(live, key=lambda s: str(s.get("source_id")))):
            src.setdefault("priority", round(100.0 - idx, 4))
        live.sort(key=lambda s: (-float(s.get("priority", 0)), str(s.get("source_id"))))
        selected_ids = {s["source_id"] for s in live[: self.config.max_concurrent_live_captures]}
        for idx, src in enumerate(live):
            src["selected"] = src["source_id"] in selected_ids
            src.setdefault("selection_reason",
                           "selected by deterministic priority with category/creator diversity"
                           if src["selected"] else "lower priority, skipped for bounded live capture")
        for idx, src in enumerate(sorted(vods, key=lambda s: str(s.get("source_id")))):
            src.setdefault("priority", round(len(vods) - idx, 4))
        return live, vods

    # ---- main run -------------------------------------------------------
    def run(self, run_id: str | None = None) -> dict[str, Any]:
        run_id = run_id or new_run_id()
        mode = "offline_fixture" if self.fixture_dir else "twitch"
        self.repo.create_run(run_id, self.config.config_hash(), self.config.score_version, mode=mode)
        started = self.clock()
        self.log.run_id = run_id
        self.log.info("run_started", config_hash=self.config.config_hash(), mode=mode)
        summary: dict[str, Any] = {
            "run_id": run_id, "mode": mode, "started_at": iso_utc(started),
            "counts": {
                "discovered_live": 0, "discovered_vod": 0, "live_captured": 0, "live_blocked": 0,
                "live_failed": 0, "vod_processed": 0, "vod_partial": 0, "vod_deferred": 0,
                "vod_blocked": 0, "vod_failed": 0, "candidates_generated": 0, "candidates_suppressed": 0,
                "candidates_rejected": 0, "pre_render_rejected": 0,
                "selected": 0, "rendered": 0, "quarantined": 0,
                "render_failed": 0, "render_blocked_rights": 0,
            },
            "status": "running",
        }
        live_sources: list[dict[str, Any]] = []
        vod_sources: list[dict[str, Any]] = []
        discovery_coverage: dict[str, Any] = {}
        try:
            existing_sources = self.repo.list_sources(run_id) if self.source_ids else []
            if existing_sources:
                # Resume an existing run id from persisted sources (e.g. after an
                # interrupted render or once a VOD ages out of the discovery window).
                live_sources = [dict(r) for r in existing_sources if r.get("source_type") == "live"]
                vod_sources = [dict(r) for r in existing_sources if r.get("source_type") == "vod"]
                discovery_coverage = {
                    "mode": "resumed_existing_run",
                    "live": {"resumed_sources": len(live_sources), "truncated": False},
                    "vod": {"resumed_sources": len(vod_sources), "truncated": False},
                }
            elif self.fixture_dir is not None:
                live_sources, vod_sources = self._load_fixture()
                coverage_live = {
                    "mode": "fixture", "unique_streams": len(live_sources),
                    "selected": sum(1 for s in live_sources if s.get("selected")),
                    "truncated": False,
                }
                coverage_vod = {
                    "mode": "fixture", "total_eligible": len(vod_sources), "truncated": False,
                    "duplicates_removed": 0, "lookback_hours": self.config.vod_lookback_hours,
                    "type_filter": self.config.vod_type,
                }
                discovery_coverage = {"live": coverage_live, "vod": coverage_vod}
                self._write_fixture_snapshots(run_id, live_sources, vod_sources, discovery_coverage)
            else:
                if self.discovery is None:
                    if self.helix is not None:
                        self.discovery = DiscoveryService(self.helix, self.config, self.base_dir, self.clock)
                    else:
                        raise AuthRequired("Twitch Helix client not configured; run through CLI with credentials")
                live_result = self.discovery.discover_live(run_id)
                live_sources = live_result.streams
                vod_result = self.discovery.discover_vods(
                    run_id, live_creators=[s for s in live_sources if s.get("selected")]
                )
                vod_sources = vod_result["vods"]
                discovery_coverage = {"live": live_result.coverage, "vod": vod_result["coverage"]}

            if self.source_ids:
                live_sources = [s for s in live_sources if str(s.get("source_id")) in self.source_ids]
                vod_sources = [s for s in vod_sources if str(s.get("source_id")) in self.source_ids]
                if not live_sources and not vod_sources:
                    raise RuntimeError(
                        f"source filter matched no discovered sources: {sorted(self.source_ids)}"
                    )

            # Apply the explicit rights policy (if provided) to discovered metadata
            # before persisting, so acquisition/render gates evaluate the same basis.
            for src in live_sources + vod_sources:
                decision = evaluate_rights(src, self.rights_policy)
                src["rights_status"] = decision.status
                src["rights_reason"] = decision.reason
                if decision.allowed and not src.get("rights_permission"):
                    permission = (self.rights_policy or {}).get("permission")
                    if permission:
                        src["rights_permission"] = permission

            summary["counts"]["discovered_live"] = len(live_sources)
            summary["counts"]["discovered_vod"] = len(vod_sources)

            # Persist sources in SQLite (deduplicated identities)
            live_uids: list[str] = []
            vod_uids: list[str] = []
            for src in live_sources:
                uid = self.repo.upsert_source(
                    run_id, platform="twitch", source_type="live", source_id=str(src["source_id"]),
                    creator_id=src.get("creator_id"), creator_login=src.get("creator_login"),
                    title=src.get("title"), game_id=src.get("game_id"), game_name=src.get("game_name"),
                    url=src.get("url"), language=src.get("language"), viewer_count=src.get("viewer_count"),
                    source_started_at=src.get("source_started_at"), priority=src.get("priority"),
                    selection_reason=src.get("selection_reason"),
                    rights_status=str(src.get("rights_status", "unknown")),
                    rights_reason=src.get("rights_reason"),
                    rights_permission=src.get("rights_permission"),
                    acquisition_method=src.get("acquisition_method") or (
                        "local_file" if src.get("local_source_path") else "streamlink"
                    ),
                    acquisition_status="selected" if src.get("selected") else "not_selected",
                    disposition="not_selected" if not src.get("selected") else "queued",
                    skip_reason=None if src.get("selected") else src.get("selection_reason"),
                )
                src["source_uid"] = uid
                src["selected"] = bool(src.get("selected"))
                if src.get("selected"):
                    live_uids.append(uid)
            for src in vod_sources:
                uid = self.repo.upsert_source(
                    run_id, platform="twitch", source_type="vod", source_id=str(src["source_id"]),
                    creator_id=src.get("creator_id"), creator_login=src.get("creator_login"),
                    title=src.get("title"), game_id=src.get("game_id"), game_name=src.get("game_name"),
                    url=src.get("url"), language=src.get("language"),
                    created_at=src.get("created_at"), published_at=src.get("published_at"),
                    timestamp_qualified_by=src.get("timestamp_qualified_by"),
                    duration_seconds=src.get("duration_seconds"), priority=src.get("priority"),
                    rights_status=str(src.get("rights_status", "unknown")),
                    rights_reason=src.get("rights_reason"),
                    rights_permission=src.get("rights_permission"),
                    acquisition_method=src.get("acquisition_method") or (
                        "local_file" if src.get("local_source_path") else "yt_dlp"
                    ),
                    acquisition_status="queued", disposition="queued",
                )
                src["source_uid"] = uid
                vod_uids.append(uid)

            # ---- Phase: live capture (bounded concurrency + monotonic 2h deadline)
            if live_sources:
                selected_live = [s for s in live_sources if s.get("selected")]
                adapters: dict[str, Any] = {}
                for src in selected_live:
                    uid = src["source_uid"]
                    if src.get("local_source_path"):
                        adapters[uid] = LocalFileLiveAdapter(Path(src["local_source_path"]),
                                                             segment_seconds=self.config.segment_seconds)
                    else:
                        adapters[uid] = StreamlinkLiveAdapter(
                            url=str(src.get("url") or ""),
                            quality=self.config.capture_quality,
                            segment_seconds=self.config.segment_seconds,
                        )
                    rights = evaluate_rights(
                        {"source_id": src["source_id"], "rights_status": src.get("rights_status", "unknown"),
                         "rights_reason": src.get("rights_reason"),
                         "rights_permission": src.get("rights_permission")},
                        self.rights_policy,
                    )
                    if not rights.allowed:
                        adapters[uid] = None
                        self.repo.update_source(uid, run_id, acquisition_status="blocked_rights",
                                                rights_status=rights.status, rights_reason=rights.reason,
                                                disposition="blocked", skip_reason=rights.reason)
                # Start EventSub live chat recorders for real Twitch captures when authorized.
                chat_recorders: dict[str, EventSubChatRecorder] = {}
                capture_start_dt = utcnow()
                capture_start_wall = time.time()
                if (not self.fixture_dir and self.config.eventsub_enabled and self.auth is not None
                        and self.auth.user_access_token):
                    try:
                        user_token = self.auth.validate_user_token()
                        for src in selected_live:
                            if src.get("local_source_path") or not src.get("creator_id"):
                                continue
                            output_path = self.base_dir / "chat" / f"{src['source_id']}.jsonl"
                            if output_path.exists():
                                output_path.unlink()
                            recorder = EventSubChatRecorder(
                                client_id=self.auth.client_id,
                                user_access_token=self.auth.user_access_token,
                                user_id=user_token.user_id or str(src.get("creator_id")),
                                broadcaster_user_id=str(src.get("creator_id")),
                                output_path=output_path,
                                start_wall=capture_start_wall,
                            )
                            recorders_key = src["source_uid"]
                            recorder.start()
                            chat_recorders[recorders_key] = recorder
                    except (AuthRequired, AuthForbidden, Exception) as exc:
                        self.log.warn("eventsub_chat_unavailable", error=str(exc)[:240])
                        summary.setdefault("warnings", []).append(f"eventsub_chat_unavailable: {str(exc)[:200]}")
                manager = LiveCaptureManager(self.repo, self.config, self.base_dir, self.resource_gate,
                                             self.monotonic, self.cancel_event)
                live_results = manager.capture_sources(run_id, selected_live, adapters)
                for recorder in chat_recorders.values():
                    recorder.stop()
                for uid, result in live_results.items():
                    if result.status in {"blocked", "blocked_chat_or_capture"}:
                        summary["counts"]["live_blocked"] += 1
                    elif result.status == "failed":
                        summary["counts"]["live_failed"] += 1
                    elif result.segments > 0:
                        summary["counts"]["live_captured"] += 1
                        assembled = self._assemble_live(run_id, uid)
                        if assembled:
                            src_info = next((s for s in selected_live if s["source_uid"] == uid), {})
                            live_result = live_results.get(uid)
                            media_start_dt = capture_start_dt
                            if live_result is not None and live_result.first_segment_wall is not None:
                                media_start_dt = datetime.fromtimestamp(
                                    live_result.first_segment_wall, tz=timezone.utc
                                )
                            self.repo.update_source(uid, run_id, local_path=assembled["path"],
                                                    checksum=assembled["checksum"],
                                                    duration_seconds=assembled["duration"],
                                                    probe_json=json.dumps(assembled["probe"]),
                                                    source_started_at=iso_utc(media_start_dt))
                            indexed = media_index.index_media(
                                self.repo, self.config, uid, run_id, Path(assembled["path"])
                            )
                            if not indexed.get("available"):
                                self.repo.add_failure(run_id, uid, "live_index", "IndexError",
                                                      str(indexed.get("missing_reason")))
                            recorder = chat_recorders.get(uid)
                            chat_path = self.base_dir / "chat" / f"{src_info.get('source_id')}.jsonl"
                            if recorder is not None:
                                self.log.info(
                                    "eventsub_chat_recording",
                                    source_uid=uid, status=recorder.status,
                                    subscribed=recorder.subscribed,
                                    events=recorder.events_written,
                                    error=recorder.error,
                                )
                                self.repo.add_feature(
                                    uid, "chat_live_meta", "eventsub-v1", 0.0,
                                    float(assembled["duration"]),
                                    {"status": recorder.status, "subscribed": recorder.subscribed,
                                     "events": recorder.events_written, "error": recorder.error},
                                    confidence=1.0 if recorder.subscribed else None,
                                    missing_reason=None if recorder.subscribed else (recorder.error or recorder.status),
                                )
                                if not recorder.subscribed:
                                    summary.setdefault("warnings", []).append(
                                        f"eventsub_chat_failed: {recorder.status}: {recorder.error}"
                                    )
                            if chat_path.exists():
                                events = load_chat_jsonl(chat_path)
                                aggregates = aggregate_chat(
                                    events, bucket_seconds=1.0,
                                    source_start_ts=iso_utc(media_start_dt),
                                )
                                if aggregates.get("available"):
                                    for bucket in aggregates["buckets"]:
                                        self.repo.add_chat_bucket(
                                            uid,
                                            float(bucket.get("media_time", bucket["bucket_start"])),
                                            bucket["messages"], bucket["unique_chatters"],
                                            bucket["emote_diversity"],
                                        )
                                    write_chat_aggregates(
                                        self.base_dir / "chat" / "aggregates" / f"{uid}.json",
                                        aggregates,
                                    )
                        else:
                            self.repo.update_source(uid, run_id, acquisition_status="failed",
                                                    disposition="failed",
                                                    skip_reason="live segment assembly failed")
                            summary["counts"]["live_failed"] += 1

            # ---- Phase: VOD queue (continues after live capture window ends)
            if vod_sources:
                budget = VodBudget(self.config.max_vod_source_hours_per_run * 3600.0)
                if self.fixture_dir:
                    fixture_paths = {
                        str(s["source_id"]): Path(s["local_source_path"])
                        for s in vod_sources if s.get("local_source_path")
                    }
                    adapter = LocalFileVodAdapter(fixture_paths)
                else:
                    adapter = CommandVodAdapter(
                        self.config.vod_max_quality,
                        max_download_seconds=self.config.vod_download_max_seconds,
                    )
                queue = sorted(vod_sources, key=lambda s: (-float(s.get("priority", 0)), str(s["source_id"])))
                for idx, src in enumerate(queue):
                    if self.cancel_event.is_set():
                        raise RunCancelled("cancelled by user")
                    uid = src["source_uid"]
                    remaining_queue = len(queue) - idx
                    if not self._sample_and_gate_optional(run_id, queue_depth=remaining_queue):
                        if not self._wait_for_resources(run_id, queue_depth=remaining_queue):
                            summary["counts"]["vod_deferred"] += 1
                            self.repo.update_source(uid, run_id, acquisition_status="deferred",
                                                    disposition="deferred",
                                                    skip_reason="paused by resource backpressure (disk/memory)")
                            continue
                    while True:
                        result = process_vod(
                            self.repo, self.config, run_id, uid, adapter, budget,
                            chunk_seconds=self.vod_chunk_seconds, rights_policy=self.rights_policy,
                            base_dir=self.base_dir,
                        )
                        if result.warnings:
                            self.log.warn("vod_warnings", source_uid=uid, warnings=result.warnings)
                        if result.status == "partial" and budget.remaining_seconds > 0.05:
                            continue
                        break
                    if result.status == "blocked":
                        summary["counts"]["vod_blocked"] += 1
                    elif result.status == "failed":
                        summary["counts"]["vod_failed"] += 1
                        self.repo.add_failure(run_id, uid, "vod_processing", "VodError",
                                              result.error or "unknown", retryable=True)
                    elif result.status == "deferred":
                        summary["counts"]["vod_deferred"] += 1
                    elif result.status == "partial":
                        summary["counts"]["vod_partial"] += 1
                        summary["counts"]["vod_deferred"] += 1 if result.deferred_seconds > 0.05 else 0
                    elif result.status in {"processed", "already_complete"}:
                        summary["counts"]["vod_processed"] += 1

            # ---- Phase: feature signals already persisted per source; generate candidates
            all_candidates: list[dict[str, Any]] = []
            rejected_all: list[dict[str, Any]] = []
            features_by_source: dict[str, list[dict[str, Any]]] = {}
            for src in live_sources + vod_sources:
                uid = src["source_uid"]
                source_row = self.repo.get_source(uid, run_id)
                if not source_row:
                    continue
                features = self.repo.list_features(uid)
                features_by_source[uid] = features
                chat_buckets = self.repo.list_chat_buckets(uid)
                detections = detections_from_features(features, chat_buckets)
                if not detections:
                    rejected_all.append({"source_uid": uid, "reason": "no_detections_or_missing_signals"})
                    continue
                duration = source_row.get("duration_seconds")
                if not duration and source_row.get("probe_json"):
                    try:
                        duration = json.loads(source_row["probe_json"]).get("duration")
                    except Exception:
                        duration = None
                candidates, rejected = generate_candidates(
                    source_row, detections, self.config, source_duration=duration,
                )
                rejected_all.extend(rejected)
                profile = self.profile_registry.get(source_row.get("game_name"))
                profile_events = profile.detect_events({"features": features}, source_row)
                if profile.status == "validated" and profile_events.get("events"):
                    for ev in profile_events["events"]:
                        self.repo.add_feature(uid, "game_event", profile.version,
                                              float(ev.get("t", 0.0)), float(ev.get("t_end", ev.get("t", 0.0)) + 1.0),
                                              ev, confidence=float(ev.get("confidence", 0.5)),
                                              profile_version=profile.version)
                    detections = detections_from_features(self.repo.list_features(uid), chat_buckets)
                    if detections:
                        candidates, rejected = generate_candidates(
                            source_row, detections, self.config, source_duration=duration,
                        )
                for cand in candidates:
                    payload = {
                        "candidate_uid": cand["candidate_uid"],
                        "signals": cand["signals"],
                        "create_reason": cand["create_reason"],
                        "boundary_confidence": cand["boundary_confidence"],
                        "status": cand["status"],
                        "merged_into": cand["merged_into"],
                        "suppress_reason": cand["suppress_reason"],
                        "source_start_ts": cand.get("source_start_ts"),
                        "source_end_ts": cand.get("source_end_ts"),
                    }
                    self.repo.insert_candidate(run_id, uid, cand["start_seconds"], cand["end_seconds"], payload)
                    cand["run_id"] = run_id
                    cand["source_uid"] = uid
                    cand["raw_metrics"] = self._build_metrics(
                        cand, source_row, features, chat_buckets, profile
                    )
                    all_candidates.append(cand)
                    if cand["status"] == "suppressed":
                        summary["counts"]["candidates_suppressed"] += 1
                    else:
                        summary["counts"]["candidates_generated"] += 1

            # ---- Phase: deterministic ranking + diversity
            ranked = rank_pre_diversity(all_candidates)
            for cand in ranked:
                self.repo.update_candidate(
                    cand["candidate_uid"],
                    raw_metrics=cand["raw_metrics"],
                    score=cand["score"],
                    total_score=cand["total_score"],
                    coverage=cand["coverage"],
                    lane=cand["lane"],
                    pre_diversity_rank=cand["pre_diversity_rank"],
                )
            selected, exclusions = select_diverse(ranked, self.config)
            # Pre-render quality gate: skip windows already known silent/frozen/black
            # from persisted feature spans instead of spending an FFmpeg render.
            preflight_ok: list[dict[str, Any]] = []
            preflight_rejected: set[str] = set()
            for cand in selected:
                pf = preflight_candidate_quality(
                    features_by_source.get(cand["source_uid"], []),
                    float(cand["start_seconds"]), float(cand["end_seconds"]),
                )
                if pf["passed"]:
                    preflight_ok.append(cand)
                    continue
                uid = cand["candidate_uid"]
                preflight_rejected.add(uid)
                self.repo.update_candidate(uid, status="excluded_pre_render", warnings=pf["errors"])
                summary["counts"]["pre_render_rejected"] += 1
                exclusions.append({
                    "candidate_uid": uid,
                    "reason": "pre_render_filter: " + "; ".join(pf["errors"]),
                    "pre_diversity_rank": cand.get("pre_diversity_rank"),
                    "preflight": pf,
                })
                self.log.info("candidate_pre_render_rejected", candidate_uid=uid, errors=pf["errors"])
            selected = preflight_ok
            for idx, cand in enumerate(selected, start=1):
                cand["final_rank"] = idx
            selected_uids = {c["candidate_uid"] for c in selected}
            for cand in ranked:
                uid = cand["candidate_uid"]
                if uid in preflight_rejected:
                    continue
                if uid in selected_uids:
                    sel = next(c for c in selected if c["candidate_uid"] == uid)
                    self.repo.update_candidate(uid, status="selected", final_rank=sel["final_rank"])
                elif cand.get("status") not in {"suppressed"}:
                    self.repo.update_candidate(uid, status="excluded")
            summary["ranking"] = selection_summary(selected, exclusions)
            summary["ranking"]["selection_exclusions_sample"] = exclusions[:20]
            summary["rejected_candidates"] = rejected_all[:50]
            summary["counts"]["candidates_rejected"] = len(rejected_all)
            summary["counts"]["selected"] = len(selected)

            # ---- Phase: render selected candidates (concurrency 1; resource-gated)
            render_results: list[dict[str, Any]] = []
            for cand in selected:
                if self.cancel_event.is_set():
                    raise RunCancelled("cancelled before render")
                if not self._sample_and_gate_optional(run_id, queue_depth=len(selected)):
                    if not self._wait_for_resources(run_id, queue_depth=len(selected)):
                        self.repo.add_event(run_id, "warning", "render_deferred",
                                            {"candidate_uid": cand["candidate_uid"], "reason": "resource_pause"})
                        continue
                result = render_candidate(
                    self.repo, self.config, run_id, cand, template_id=DEFAULT_TEMPLATE,
                    base_dir=self.base_dir, allow_diagnostic=False, rights_policy=self.rights_policy,
                )
                render_results.append({k: v for k, v in result.items() if k != "qc"})
                status = result.get("status")
                if status == "complete":
                    summary["counts"]["rendered"] += 1
                elif status == "quarantined":
                    summary["counts"]["quarantined"] += 1
                elif status == "blocked_rights":
                    summary["counts"]["render_blocked_rights"] += 1
                else:
                    summary["counts"]["render_failed"] += 1
            summary["renders"] = render_results
            summary["review"] = review_statistics(self.repo, run_id)["counts"]
            summary["status"] = "awaiting_review" if summary["counts"]["rendered"] > 0 else "completed_no_renders"
            summary["ended_at"] = iso_utc(self.clock())
            summary["resource_last"] = self._last_resource_sample
            summary["elapsed_wall_seconds"] = round((self.clock() - started).total_seconds(), 3)
            self._finalize_run(run_id, summary, discovery_coverage, live_sources, vod_sources)
            self.log.info("run_finished", status=summary["status"], counts=summary["counts"])
            return summary
        except RunCancelled as exc:
            summary["status"] = "cancelled"
            summary["ended_at"] = iso_utc(self.clock())
            summary["error"] = str(exc)
            self._finalize_run(run_id, summary, discovery_coverage, live_sources, vod_sources)
            return summary
        except AuthRequired as exc:
            summary["status"] = "blocked_auth"
            summary["ended_at"] = iso_utc(self.clock())
            summary["error"] = str(exc)
            self.repo.add_failure(run_id, None, "discovery_auth", "AuthRequired", str(exc), retryable=False)
            self._finalize_run(run_id, summary, discovery_coverage, live_sources, vod_sources)
            self.log.error("run_blocked_auth", error=str(exc))
            return summary
        except Exception as exc:
            summary["status"] = "failed"
            summary["ended_at"] = iso_utc(self.clock())
            summary["error"] = f"{type(exc).__name__}: {exc}"
            self.repo.add_failure(run_id, None, "run_controller", type(exc).__name__, str(exc))
            self._finalize_run(run_id, summary, discovery_coverage, live_sources, vod_sources)
            self.log.error("run_failed", error=summary["error"])
            return summary

    # ---- helpers --------------------------------------------------------
    def _write_fixture_snapshots(self, run_id: str, live: list[dict[str, Any]],
                                 vods: list[dict[str, Any]], coverage: dict[str, Any]) -> None:
        write_manifest(self.base_dir / "discovery" / run_id / "live.json", {
            "run_id": run_id, "kind": "fixture_live", "sources": live, "coverage": coverage["live"],
        })
        write_manifest(self.base_dir / "discovery" / run_id / "vod.json", {
            "run_id": run_id, "kind": "fixture_vod", "sources": vods, "coverage": coverage["vod"],
        })

    def _assemble_live(self, run_id: str, source_uid: str) -> dict[str, Any] | None:
        segments = [s for s in self.repo.list_segments(source_uid) if s["status"] == "complete"]
        if not segments:
            return None
        out_dir = self.base_dir / "sources" / "live" / source_uid
        out_dir.mkdir(parents=True, exist_ok=True)
        list_path = out_dir / "concat.txt"
        lines = []
        for seg in segments:
            path = str(Path(seg["path"]).resolve()).replace("'", "'\\''")
            lines.append(f"file '{path}'")
        list_path.write_text("\n".join(lines) + "\n")
        out_path = out_dir / "captured.mp4"
        tmp_path = out_dir / ".tmp-captured.mp4"
        res = run_cmd([
            ffmpeg_bin(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_path),
            "-c", "copy", "-movflags", "+faststart", str(tmp_path),
        ], timeout=600)
        if res.returncode != 0 or not tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
            return None
        os.replace(tmp_path, out_path)
        probe = probe_media(out_path)
        return {"path": str(out_path), "checksum": sha256_file(out_path),
                "duration": probe.get("duration") or sum(s["duration"] for s in segments), "probe": probe}

    def _build_metrics(self, cand: dict[str, Any], source: dict[str, Any],
                       features: list[dict[str, Any]], chat_buckets: list[dict[str, Any]],
                       profile) -> dict[str, Any]:
        start = float(cand["start_seconds"])
        end = float(cand["end_seconds"])
        duration = max(0.001, end - start)
        signals = cand.get("signals", [])
        categories = sorted({s.get("category") for s in signals if s.get("category")})
        cluster = cand.get("_cluster", {})
        onset = float(cluster.get("onset", start + 1.0))
        event_end = float(cluster.get("event_end", end - 1.0))
        peak = float(cluster.get("peak", onset))

        # summarize features by type for this source
        summary_by_type: dict[str, dict[str, Any]] = {}
        for row in features:
            if row.get("feature_type") in {"audio_summary", "visual_summary"}:
                summary_by_type[row["feature_type"]] = row.get("value") or {}
        audio_summary = summary_by_type.get("audio_summary")
        visual_summary = summary_by_type.get("visual_summary")

        # Audience reaction: per-source chat baseline (medium/bucket counts inside window)
        in_window_buckets = [b for b in chat_buckets if start <= float(b["bucket_start"]) <= end]
        audience = None
        if chat_buckets and in_window_buckets:
            counts = [int(b["messages"]) for b in chat_buckets]
            baseline = max(1.0, sum(counts) / len(counts))
            peak_bucket = max(in_window_buckets, key=lambda b: int(b["messages"]))
            ratio = int(peak_bucket["messages"]) / baseline
            peak_count = max(1, int(peak_bucket["messages"]))
            persistence = sum(1 for b in in_window_buckets if int(b["messages"]) >= baseline * 1.5) / max(1, len(in_window_buckets))
            avg_div = sum(float(b.get("emote_diversity") or 0.0) for b in in_window_buckets) / max(1, len(in_window_buckets))
            audience = {
                "chat_spike_ratio": round(ratio, 4),
                "unique_chatters": int(peak_bucket.get("unique_chatters") or 0),
                "emote_diversity": round(avg_div, 4),
                "persistence": round(persistence, 4),
                "source_baseline_messages_per_bucket": round(baseline, 4),
                "peak_messages": peak_count,
            }

        # Audio intensity
        audio = None
        if audio_summary is not None:
            audio_signals = [s for s in signals if s.get("category") == "audio"]
            peak_ratio = max([float(s.get("ratio", 1.0)) for s in audio_signals], default=1.0)
            onset_strength = max([float(s.get("intensity", 0.0)) for s in audio_signals], default=0.0)
            audio = {
                "peak_rms_ratio": round(peak_ratio, 4),
                "onset_strength": round(min(1.0, onset_strength), 4),
                "sustained_energy": round(max(0.0, 1.0 - float(audio_summary.get("silence_ratio", 1.0))), 4),
                "peak_dbfs": audio_summary.get("peak_level_dbfs"),
                "clipping_ratio": float(audio_summary.get("clipping_ratio", 0.0)),
            }

        # Gameplay / event evidence
        gameplay = None
        if visual_summary is not None:
            visual_signals = [s for s in signals if s.get("category") == "visual"]
            gameplay = {
                "visual_activity": round(float(visual_summary.get("mean_motion", 0.0)), 5),
                "motion_peak": round(float(visual_summary.get("max_motion", 0.0)), 5),
                "game_event_confidence": None if profile.status != "validated" else max(
                    [float(s.get("intensity", 0.0)) for s in signals if s.get("category") == "game_event"],
                    default=None,
                ),
                "validated_profile": profile.status == "validated",
                "profile_status": profile.status,
                "profile_reason": profile.reason,
            }

        # Event structure
        build_up = min(1.0, max(0.0, (onset - start) / 2.0))
        pre_context = min(1.0, max(0.0, (onset - start) / 1.0))
        post_context = min(1.0, max(0.0, (end - event_end) / 1.0))
        context_completeness = (pre_context + post_context) / 2.0
        post_signals = [s for s in signals if float(s.get("t", 0.0)) > peak]
        post_reaction = (sum(float(s.get("intensity", 0.0)) for s in post_signals) / len(post_signals)) if post_signals else 0.15
        if duration < self.config.candidate_min_seconds:
            duration_fit = duration / max(1.0, float(self.config.candidate_min_seconds))
        elif duration <= self.config.candidate_target_max_seconds:
            duration_fit = 1.0
        else:
            duration_fit = max(0.0, 1.0 - (duration - self.config.candidate_target_max_seconds) / 90.0)
        structure = {
            "build_up": round(build_up, 4),
            "onset_confidence": round(float(cluster.get("max_intensity", 0.3)), 4),
            "duration_fit": round(duration_fit, 4),
            "post_event_reaction": round(min(1.0, post_reaction), 4),
            "context_completeness": round(context_completeness, 4),
        }

        # Cross-signal agreement: independent categories coinciding within window
        if len(categories) >= 2:
            coincidence = sum(float(s.get("intensity", 0.0)) for s in signals) / max(1, len(signals))
            cross = {"coinciding_categories": categories, "coincidence_strength": round(min(1.0, coincidence), 4)}
        else:
            cross = {"coinciding_categories": categories, "coincidence_strength": None}

        # Local ASR evidence: confident transcript inside the candidate window
        transcript_rows = [r for r in features if r.get("feature_type") == "transcript_segment"]
        speech_segments = []
        for row in transcript_rows:
            val = row.get("value") or {}
            if val.get("confident") is False:
                continue
            seg_start = float(val.get("start", row.get("t_start", 0.0)))
            seg_end = float(val.get("end", row.get("t_end", seg_start + 1.0)))
            if seg_end < start or seg_start > end:
                continue
            speech_segments.append((row, val, seg_start, seg_end))
        speech_evidence = None
        laughter_signal = None
        if speech_segments:
            combined_text = " ".join(str(v.get("text") or "") for _, v, _, _ in speech_segments).strip()
            reactions = [sg for sg in signals if sg.get("category") == "speech"]
            speech_conf = sum(float(v.get("confidence", 0.0)) for _, v, _, _ in speech_segments) / len(speech_segments)
            reaction_hits, laughter_hits = keyword_hits(combined_text)
            reaction_strength = 0.0
            if reactions:
                reaction_strength = max(float(r.get("intensity", 0.0)) for r in reactions)
            speech_evidence = {
                "segments": len(speech_segments),
                "mean_confidence": round(speech_conf, 4),
                "reaction_strength": round(reaction_strength, 4),
                "keyword_hits": reaction_hits,
                "text_preview": combined_text[:220],
            }
            if laughter_hits:
                laughter_signal = {
                    "confidence": round(min(1.0, speech_conf * 0.7 + 0.15 * len(laughter_hits)), 4),
                    "keywords": laughter_hits,
                    "supporting_text": combined_text[:160],
                }

        # Clip quality
        coverage_fraction = 0.0
        for sig in signals:
            coverage_fraction += 1.0 / max(1, len(signals))
        dead_space = max(0.0, 1.0 - coverage_fraction * min(1.0, len(signals) / max(1.0, duration / 8.0)))
        media_integrity = 1.0
        if source.get("probe_json"):
            try:
                pr = json.loads(source["probe_json"])
                if not pr.get("has_video") or not pr.get("has_audio"):
                    media_integrity = 0.5
            except Exception:
                media_integrity = 0.5
        clip_quality = {
            "boundary_confidence": round(float(cand.get("boundary_confidence", 0.5)), 4),
            "dead_space_ratio": round(min(1.0, dead_space), 4),
            "media_integrity": media_integrity,
            "duration_fit": round(duration_fit, 4),
            "crop_suitability": 1.0,
        }
        return {
            "audience_reaction": audience,
            "audio_intensity": audio,
            "gameplay_event": gameplay,
            "event_structure": structure,
            "cross_signal": cross,
            "clip_quality": clip_quality,
            "speech_evidence": speech_evidence,
            "laughter_signal": laughter_signal,
            "profile_status": profile.status,
        }

    def _finalize_run(self, run_id: str, summary: dict[str, Any], discovery_coverage: dict[str, Any],
                      live_sources: list[dict[str, Any]], vod_sources: list[dict[str, Any]]) -> None:
        ended = summary.get("ended_at") or iso_utc(self.clock())
        self.repo.update_run(run_id, ended_at=ended, status=summary["status"],
                             summary_json=summary)
        sources = self.repo.list_sources(run_id)
        candidates = self.repo.list_candidates(run_id)
        renders = self.repo.list_renders(run_id)
        features = {s["source_uid"]: len(self.repo.list_features(s["source_uid"])) for s in sources}
        manifest = {
            "run_id": run_id,
            "app_version": __version__,
            "git_commit": _git_commit(),
            "started_at": summary.get("started_at"),
            "ended_at": ended,
            "timezone": self.config.timezone,
            "config_hash": self.config.config_hash(),
            "score_version": self.config.score_version,
            "mode": summary.get("mode"),
            "status": summary["status"],
            "discovery": discovery_coverage,
            "sources": [
                {
                    "source_uid": s["source_uid"], "source_type": s["source_type"],
                    "platform": s["platform"], "source_id": s["source_id"],
                    "creator_id": s["creator_id"], "creator_login": s["creator_login"],
                    "url": s["url"], "game_id": s["game_id"], "game_name": s["game_name"],
                    "title": s["title"], "timestamps": {
                        "source_started_at": s["source_started_at"], "created_at": s["created_at"],
                        "published_at": s["published_at"],
                        "qualified_by": s["timestamp_qualified_by"],
                    },
                    "duration_seconds": s["duration_seconds"],
                    "acquisition_status": s["acquisition_status"],
                    "acquisition_method": s["acquisition_method"],
                    "rights_status": s["rights_status"], "rights_reason": s["rights_reason"],
                    "rights_permission": s.get("rights_permission"),
                    "checksum": s["checksum"], "local_path": s["local_path"],
                    "probe": json.loads(s["probe_json"]) if s.get("probe_json") else None,
                    "segments": len(self.repo.list_segments(s["source_uid"])),
                    "feature_rows": features.get(s["source_uid"], 0),
                    "selected": bool(s.get("selection_reason") and s.get("disposition") != "not_selected"),
                    "selection_reason": s.get("selection_reason"),
                    "disposition": s.get("disposition"), "skip_reason": s.get("skip_reason"),
                    "acquired_seconds": s.get("acquired_seconds"),
                    "processed_seconds": s.get("processed_seconds"),
                    "deferred_seconds": s.get("deferred_seconds"),
                    "chat": {
                        "available": len(self.repo.list_chat_buckets(s["source_uid"])) > 0,
                        "buckets": len(self.repo.list_chat_buckets(s["source_uid"])),
                        "note": "VOD chat replay is not assumed; aggregates only where authorized.",
                    },
                }
                for s in sources
            ],
            "extractors": {
                "index_version": media_index.INDEX_VERSION,
                "profiles": self.profile_registry.status_report(),
                "offline_models": [],
                "offline_ml_enabled": self.config.offline_ml_enabled,
                "llm_enabled": False, "hosted_ai_enabled": False,
            },
            "candidates": [
                {
                    "candidate_uid": c["candidate_uid"], "source_uid": c["source_uid"],
                    "start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"],
                    "status": c["status"], "merged_into": c["merged_into"],
                    "suppress_reason": c["suppress_reason"], "create_reason": c["create_reason"],
                    "signals": c.get("signals"), "raw_metrics": c.get("raw_metrics"),
                    "score": c.get("score"), "total_score": c["total_score"],
                    "coverage": c["coverage"], "lane": c["lane"],
                    "pre_diversity_rank": c["pre_diversity_rank"], "final_rank": c["final_rank"],
                }
                for c in candidates
            ],
            "renders": [
                {
                    "render_uid": r["render_uid"], "candidate_uid": r["candidate_uid"],
                    "render_identity": r["render_identity"], "template_id": r["template_id"],
                    "template_version": r["template_version"], "output_path": r["output_path"],
                    "poster_path": r["poster_path"], "sidecar_path": r["sidecar_path"],
                    "output_checksum": r["output_checksum"], "qc_status": r["qc_status"],
                    "status": r["status"], "error": r["error"],
                    "render_command": r.get("render_command"),
                }
                for r in renders
            ],
            "approvals": self.repo.list_approvals(run_id),
            "review_statistics": summary.get("review"),
            "failures": self.repo.list_failures(run_id),
            "resource_samples": [
                dict(r) for r in self.repo.conn.execute(
                    "SELECT * FROM resource_samples WHERE run_id = ? ORDER BY sampled_at", (run_id,)
                ).fetchall()
            ],
            "summary": summary,
        }
        path = self.base_dir / "reports" / run_id / "manifest.json"
        digest = write_manifest(path, manifest)
        summary["manifest_path"] = str(path)
        summary["manifest_sha256"] = digest
        self.repo.update_run(run_id, summary_json=summary)


def _git_commit() -> str | None:
    try:
        res = run_cmd(["git", "-C", str(PROJECT_ROOT), "rev-parse", "HEAD"], timeout=5)
        return res.stdout.strip() if res.returncode == 0 else None
    except Exception:
        return None


def retry_failed(repo: Repository, config: Config, base_dir: Path, run_id: str | None = None,
                 rights_policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Retry eligible transient failed renders without duplicating completed work."""
    target = run_id or (repo.latest_run() or {}).get("run_id")
    if not target:
        return {"run_id": None, "retried": [], "error": "no runs found"}
    failures = repo.list_failures(target, retryable_only=True)
    retried: list[dict[str, Any]] = []
    for failure in failures:
        if failure["stage"] in {"render", "render_qc"}:
            renders = [r for r in repo.list_renders(target) if r["candidate_uid"]]
            failed_renders = [r for r in renders if r.get("status") == "failed" or r.get("status") == "quarantined"]
            for render in failed_renders:
                cand = repo.get_candidate(render["candidate_uid"])
                if not cand:
                    continue
                result = render_candidate(
                    repo, config, target, cand, template_id=render["template_id"],
                    base_dir=base_dir, rights_policy=rights_policy,
                )
                retried.append({"candidate_uid": cand["candidate_uid"], "status": result.get("status")})
                if result.get("status") == "complete":
                    repo.mark_failure_resolved(failure["failure_uid"])
            if not failed_renders:
                repo.mark_failure_resolved(failure["failure_uid"])
        elif failure["stage"] == "vod_processing" and failure["source_uid"]:
            source = repo.get_source(failure["source_uid"], target)
            if source and source.get("local_path") and Path(source["local_path"]).exists():
                indexed = media_index.index_media(repo, config, source["source_uid"], target,
                                                  Path(source["local_path"]),
                                                  offset_seconds=repo.get_vod_offset(source["source_uid"])["next_offset"])
                if indexed.get("available"):
                    repo.mark_failure_resolved(failure["failure_uid"])
                retried.append({"source_uid": source["source_uid"], "status": "indexed" if indexed.get("available") else "failed"})
    return {"run_id": target, "retried": retried, "remaining_retryable": len(repo.list_failures(target, retryable_only=True))}


def load_rights_policy(path: Path | None) -> dict[str, Any] | None:
    if not path:
        return None
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("rights policy must be a JSON object")
    return data
