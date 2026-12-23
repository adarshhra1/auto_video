"""Repository helpers over SQLite. All timestamps are stored as UTC ISO strings."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from clipper.paths import iso_utc, utcnow


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Repository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ---- runs / events -------------------------------------------------
    def create_run(self, run_id: str, config_hash: str, score_version: str, mode: str = "live") -> str:
        now = iso_utc(utcnow())
        self.conn.execute(
            "INSERT OR IGNORE INTO runs (run_id, started_at, status, config_hash, score_version, mode) VALUES (?,?,?,?,?,?)",
            (run_id, now, "running", config_hash, score_version, mode),
        )
        self.conn.commit()
        return run_id

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = []
        for k, v in fields.items():
            if k in {"snapshot_json", "summary_json"} and not isinstance(v, str):
                v = json.dumps(v, sort_keys=True)
            vals.append(v)
        vals.append(run_id)
        self.conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", vals)
        self.conn.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def latest_run(self) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def add_event(self, run_id: str, level: str, event: str, payload: Any = None) -> None:
        self.conn.execute(
            "INSERT INTO run_events (event_uid, run_id, ts, level, event, payload_json) VALUES (?,?,?,?,?,?)",
            (_uid("evt"), run_id, iso_utc(utcnow()), level, event, json.dumps(payload) if payload is not None else None),
        )
        self.conn.commit()

    # ---- sources -------------------------------------------------------
    @staticmethod
    def source_uid(source_type: str, source_id: str, run_id: str | None = None) -> str:
        # Source records are run-scoped: a later manual run must not collide with
        # the prior run's globally keyed source row or its feature/offset state.
        identity = f"{source_type}:{source_id}:{run_id}" if run_id else f"{source_type}:{source_id}"
        return "src_" + hashlib.sha256(identity.encode()).hexdigest()[:20]

    def upsert_source(self, run_id: str, **data: Any) -> str:
        source_type = data["source_type"]
        source_id = data["source_id"]
        uid = data.get("source_uid") or self.source_uid(source_type, source_id, run_id)
        data["source_uid"] = uid
        data["run_id"] = run_id
        data.setdefault("updated_at", iso_utc(utcnow()))
        existing = self.conn.execute("SELECT * FROM sources WHERE source_uid = ? AND run_id = ?", (uid, run_id)).fetchone()
        if existing:
            # Preserve acquisition state; update only discovery metadata fields.
            updatable = [
                k for k in data
                if k in {
                    "title", "game_id", "game_name", "viewer_count", "language", "priority",
                    "selection_reason", "discovered_query", "rights_status", "rights_reason",
                    "rights_permission",
                    "timestamp_qualified_by", "duration_seconds", "disposition", "skip_reason",
                    "updated_at", "local_path", "checksum", "probe_json", "acquisition_status",
                    "acquisition_method", "created_at", "published_at", "source_started_at",
                }
            ]
            assignments = ", ".join(f"{k} = ?" for k in updatable)
            vals = [data[k] for k in updatable] + [uid, run_id]
            self.conn.execute(f"UPDATE sources SET {assignments} WHERE source_uid = ? AND run_id = ?", vals)
        else:
            cols = list(data.keys())
            placeholders = ",".join("?" for _ in cols)
            self.conn.execute(
                f"INSERT INTO sources ({','.join(cols)}) VALUES ({placeholders})",
                [data[c] for c in cols],
            )
        self.conn.commit()
        return uid

    def get_source(self, source_uid: str, run_id: str | None = None) -> dict[str, Any] | None:
        if run_id:
            row = self.conn.execute("SELECT * FROM sources WHERE source_uid = ? AND run_id = ?", (source_uid, run_id)).fetchone()
        else:
            row = self.conn.execute("SELECT * FROM sources WHERE source_uid = ? ORDER BY updated_at DESC LIMIT 1", (source_uid,)).fetchone()
        return dict(row) if row else None

    def update_source(self, source_uid: str, run_id: str, **fields: Any) -> None:
        fields["updated_at"] = iso_utc(utcnow())
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = [fields[k] for k in fields] + [source_uid, run_id]
        self.conn.execute(f"UPDATE sources SET {cols} WHERE source_uid = ? AND run_id = ?", vals)
        self.conn.commit()

    def list_sources(self, run_id: str, source_type: str | None = None) -> list[dict[str, Any]]:
        if source_type:
            rows = self.conn.execute(
                "SELECT * FROM sources WHERE run_id = ? AND source_type = ? ORDER BY priority DESC, source_id",
                (run_id, source_type),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM sources WHERE run_id = ? ORDER BY source_type, priority DESC, source_id", (run_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- segments ------------------------------------------------------
    def add_segment(self, source_uid: str, seq: int, start_offset: float, duration: float,
                    path: str, checksum: str, probe: dict[str, Any] | None = None,
                    pinned: bool = False) -> str:
        uid = "seg_" + hashlib.sha256(f"{source_uid}:{seq}".encode()).hexdigest()[:20]
        self.conn.execute(
            """INSERT INTO segments (segment_uid, source_uid, seq, start_offset, duration, path, checksum,
               probe_json, status, pinned, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(segment_uid) DO UPDATE SET path=excluded.path, checksum=excluded.checksum,
               probe_json=excluded.probe_json, status=excluded.status, pinned=excluded.pinned""",
            (uid, source_uid, seq, start_offset, duration, path, checksum, json.dumps(probe or {}),
             "complete", int(pinned), iso_utc(utcnow())),
        )
        self.conn.commit()
        return uid

    def list_segments(self, source_uid: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM segments WHERE source_uid = ? ORDER BY seq", (source_uid,)
        ).fetchall()]

    def set_segment_pinned(self, segment_uid: str, pinned: bool) -> None:
        self.conn.execute("UPDATE segments SET pinned = ? WHERE segment_uid = ?", (int(pinned), segment_uid))
        self.conn.commit()

    # ---- VOD offsets and source-hour accounting ------------------------
    def get_vod_offset(self, source_uid: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM vod_offsets WHERE source_uid = ?", (source_uid,)).fetchone()
        if row:
            return dict(row)
        return {"source_uid": source_uid, "next_offset": 0.0, "committed_media_seconds": 0.0,
                "analysed_seconds": 0.0, "budget_charged_seconds": 0.0}

    def commit_vod_offset(self, source_uid: str, next_offset: float, committed_media_seconds: float,
                          analysed_seconds: float, budget_charged_seconds: float) -> None:
        self.conn.execute(
            """INSERT INTO vod_offsets (source_uid, next_offset, committed_media_seconds, analysed_seconds,
               budget_charged_seconds, updated_at) VALUES (?,?,?,?,?,?)
               ON CONFLICT(source_uid) DO UPDATE SET next_offset=excluded.next_offset,
               committed_media_seconds=excluded.committed_media_seconds,
               analysed_seconds=excluded.analysed_seconds,
               budget_charged_seconds=excluded.budget_charged_seconds, updated_at=excluded.updated_at""",
            (source_uid, next_offset, committed_media_seconds, analysed_seconds, budget_charged_seconds,
             iso_utc(utcnow())),
        )
        self.conn.commit()

    # ---- features ------------------------------------------------------
    def add_feature(self, source_uid: str, feature_type: str, extractor_version: str,
                    t_start: float, t_end: float, value: dict[str, Any] | float,
                    confidence: float | None = None, missing_reason: str | None = None,
                    profile_version: str | None = None) -> str:
        uid = "feat_" + hashlib.sha256(
            f"{source_uid}:{feature_type}:{extractor_version}:{t_start:.3f}:{t_end:.3f}".encode()
        ).hexdigest()[:20]
        self.conn.execute(
            """INSERT INTO features (feature_uid, source_uid, feature_type, extractor_version, t_start, t_end,
               value_json, confidence, missing_reason, profile_version, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(feature_uid) DO UPDATE SET value_json=excluded.value_json,
               confidence=excluded.confidence, missing_reason=excluded.missing_reason""",
            (uid, source_uid, feature_type, extractor_version, t_start, t_end, json.dumps(value),
             confidence, missing_reason, profile_version, iso_utc(utcnow())),
        )
        self.conn.commit()
        return uid

    def list_features(self, source_uid: str, feature_type: str | None = None) -> list[dict[str, Any]]:
        if feature_type:
            rows = self.conn.execute(
                "SELECT * FROM features WHERE source_uid = ? AND feature_type = ? ORDER BY t_start",
                (source_uid, feature_type),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM features WHERE source_uid = ? ORDER BY feature_type, t_start", (source_uid,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["value"] = json.loads(d.pop("value_json"))
            out.append(d)
        return out

    def add_chat_bucket(self, source_uid: str, bucket_start: float, messages: int,
                        unique_chatters: int | None, emote_diversity: float | None,
                        spam_filtered: int = 0) -> None:
        self.conn.execute(
            """INSERT INTO chat_buckets (source_uid, bucket_start, messages, unique_chatters, emote_diversity, spam_filtered)
               VALUES (?,?,?,?,?,?) ON CONFLICT(source_uid, bucket_start) DO UPDATE SET
               messages=excluded.messages, unique_chatters=excluded.unique_chatters,
               emote_diversity=excluded.emote_diversity, spam_filtered=excluded.spam_filtered""",
            (source_uid, bucket_start, messages, unique_chatters, emote_diversity, spam_filtered),
        )
        self.conn.commit()

    def list_chat_buckets(self, source_uid: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM chat_buckets WHERE source_uid = ? ORDER BY bucket_start", (source_uid,)
        ).fetchall()]

    # ---- candidates ----------------------------------------------------
    def insert_candidate(self, run_id: str, source_uid: str, start_seconds: float, end_seconds: float,
                         payload: dict[str, Any]) -> str:
        uid = payload.get("candidate_uid") or ("cand_" + hashlib.sha256(
            f"{run_id}:{source_uid}:{start_seconds:.2f}:{end_seconds:.2f}".encode()
        ).hexdigest()[:20])
        self.conn.execute(
            """INSERT OR IGNORE INTO candidates (candidate_uid, run_id, source_uid, start_seconds, end_seconds,
               source_start_ts, source_end_ts, created_at, signals_json, create_reason, boundary_confidence,
               status, merged_into, suppress_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, run_id, source_uid, start_seconds, end_seconds, payload.get("source_start_ts"),
             payload.get("source_end_ts"), iso_utc(utcnow()), json.dumps(payload.get("signals", [])),
             payload.get("create_reason"), payload.get("boundary_confidence", 0.5),
             payload.get("status", "generated"), payload.get("merged_into"), payload.get("suppress_reason")),
        )
        self.conn.commit()
        return uid

    def update_candidate(self, candidate_uid: str, **fields: Any) -> None:
        for key in ("signals", "raw_metrics", "score", "warnings"):
            if key in fields and not isinstance(fields[key], str):
                fields[key + "_json"] = json.dumps(fields.pop(key))
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = [fields[k] for k in fields] + [candidate_uid]
        self.conn.execute(f"UPDATE candidates SET {cols} WHERE candidate_uid = ?", vals)
        self.conn.commit()

    def list_candidates(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM candidates WHERE run_id = ? ORDER BY COALESCE(final_rank, 999999), candidate_uid",
            (run_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for key in ("signals_json", "raw_metrics_json", "score_json", "warnings_json"):
                if d.get(key):
                    d[key.replace("_json", "")] = json.loads(d[key])
            out.append(d)
        return out

    def get_candidate(self, candidate_uid: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM candidates WHERE candidate_uid = ?", (candidate_uid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        for key in ("signals_json", "raw_metrics_json", "score_json", "warnings_json"):
            if d.get(key):
                d[key.replace("_json", "")] = json.loads(d[key])
        return d

    # ---- renders / approvals -------------------------------------------
    def insert_render(self, **data: Any) -> str:
        uid = data.get("render_uid") or _uid("rnd")
        now = iso_utc(utcnow())
        self.conn.execute(
            """INSERT INTO renders (render_uid, candidate_uid, run_id, render_identity, template_id,
               template_version, source_checksum, output_path, poster_path, sidecar_path, output_checksum,
               qc_status, qc_json, render_command_json, settings_json, status, error, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, data["candidate_uid"], data["run_id"], data["render_identity"], data["template_id"],
             data["template_version"], data["source_checksum"], data.get("output_path"),
             data.get("poster_path"), data.get("sidecar_path"), data.get("output_checksum"),
             data.get("qc_status", "pending"),
             json.dumps(data["qc"]) if isinstance(data.get("qc"), dict) else data.get("qc"),
             json.dumps(data["render_command"]) if data.get("render_command") is not None else None,
             json.dumps(data["settings"]) if isinstance(data.get("settings"), dict) else data.get("settings"),
             data.get("status", "pending"), data.get("error"), now, now),
        )
        self.conn.commit()
        return uid

    def update_render(self, render_uid: str, **fields: Any) -> None:
        for key in ("qc", "render_command", "settings"):
            if key in fields and fields[key] is not None and not isinstance(fields[key], str):
                fields[key + "_json"] = json.dumps(fields.pop(key))
        fields["updated_at"] = iso_utc(utcnow())
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = [fields[k] for k in fields] + [render_uid]
        self.conn.execute(f"UPDATE renders SET {cols} WHERE render_uid = ?", vals)
        self.conn.commit()

    def get_render(self, render_uid: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM renders WHERE render_uid = ?", (render_uid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        for key in ("qc_json", "render_command_json", "settings_json"):
            if d.get(key):
                d[key.replace("_json", "")] = json.loads(d[key])
        return d

    def latest_render_for_candidate(self, candidate_uid: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM renders WHERE candidate_uid = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", (candidate_uid,)
        ).fetchone()
        if not row:
            return None
        return self.get_render(row["render_uid"])

    def list_renders(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT render_uid FROM renders WHERE run_id = ? ORDER BY created_at", (run_id,)).fetchall()
        return [self.get_render(r["render_uid"]) for r in rows]  # type: ignore[misc]

    def add_approval(self, candidate_uid: str, render_uid: str, output_checksum: str,
                     decision: str, reviewer: str, reason: str | None,
                     rights_warning: str | None) -> str:
        """Append-only immutable decision record for an exact export checksum."""
        uid = _uid("apr")
        existing = self.conn.execute(
            """SELECT approval_uid FROM approvals WHERE render_uid = ? AND output_checksum = ?
               AND decision = ? ORDER BY created_at LIMIT 1""",
            (render_uid, output_checksum, decision),
        ).fetchone()
        if existing:
            return existing["approval_uid"]
        self.conn.execute(
            """INSERT INTO approvals (approval_uid, candidate_uid, render_uid, output_checksum,
               decision, reviewer, reason, rights_warning, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (uid, candidate_uid, render_uid, output_checksum, decision, reviewer, reason,
             rights_warning, iso_utc(utcnow())),
        )
        self.conn.commit()
        return uid

    def latest_approval(self, candidate_uid: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM approvals WHERE candidate_uid = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", (candidate_uid,)
        ).fetchone()
        return dict(row) if row else None

    def list_approvals(self, run_id: str | None = None) -> list[dict[str, Any]]:
        if run_id:
            rows = self.conn.execute(
                """SELECT a.* FROM approvals a JOIN renders r ON a.render_uid = r.render_uid
                   WHERE r.run_id = ? ORDER BY a.created_at""", (run_id,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM approvals ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]

    # ---- failures / resources -----------------------------------------
    def add_failure(self, run_id: str | None, source_uid: str | None, stage: str,
                    error_class: str, message: str, transient: bool = False,
                    retryable: bool = False) -> str:
        uid = _uid("fail")
        now = iso_utc(utcnow())
        self.conn.execute(
            """INSERT INTO failures (failure_uid, run_id, source_uid, stage, error_class, message,
               transient, retryable, attempts, resolved, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, run_id, source_uid, stage, error_class, message, int(transient), int(retryable), 1, 0, now, now),
        )
        self.conn.commit()
        return uid

    def list_failures(self, run_id: str | None = None, retryable_only: bool = False) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if run_id:
            clauses.append("run_id = ?")
            params.append(run_id)
        if retryable_only:
            clauses.append("retryable = 1 AND resolved = 0")
        sql = "SELECT * FROM failures"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at"
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def mark_failure_resolved(self, failure_uid: str) -> None:
        self.conn.execute("UPDATE failures SET resolved = 1, updated_at = ? WHERE failure_uid = ?",
                          (iso_utc(utcnow()), failure_uid))
        self.conn.commit()

    def add_resource_sample(self, run_id: str, **data: Any) -> str:
        uid = _uid("res")
        self.conn.execute(
            """INSERT INTO resource_samples (sample_uid, run_id, sampled_at, free_disk_gb, memory_used_gb,
               memory_pressure, cpu_load, thermal, queue_depth, throughput, state)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, run_id, iso_utc(utcnow()), data.get("free_disk_gb"), data.get("memory_used_gb"),
             data.get("memory_pressure"), data.get("cpu_load"), data.get("thermal"),
             data.get("queue_depth"), data.get("throughput"), data.get("state", "ok")),
        )
        self.conn.commit()
        return uid
