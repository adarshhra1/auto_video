"""SQLite connection and schema for the clipping pipeline."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    status TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    score_version TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'live',
    snapshot_json TEXT,
    summary_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS sources (
    source_uid TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'twitch',
    source_type TEXT NOT NULL CHECK (source_type IN ('live', 'vod')),
    source_id TEXT NOT NULL,
    creator_id TEXT,
    creator_login TEXT,
    title TEXT,
    game_id TEXT,
    game_name TEXT,
    url TEXT,
    language TEXT,
    viewer_count INTEGER,
    source_started_at TEXT,
    created_at TEXT,
    published_at TEXT,
    timestamp_qualified_by TEXT,
    duration_seconds REAL,
    acquisition_status TEXT NOT NULL DEFAULT 'discovered',
    acquisition_method TEXT,
    rights_status TEXT NOT NULL DEFAULT 'unknown',
    rights_reason TEXT,
    rights_permission TEXT,
    local_path TEXT,
    checksum TEXT,
    probe_json TEXT,
    disposition TEXT,
    skip_reason TEXT,
    priority REAL,
    selection_reason TEXT,
    discovered_query TEXT,
    acquired_seconds REAL NOT NULL DEFAULT 0,
    processed_seconds REAL NOT NULL DEFAULT 0,
    deferred_seconds REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE (source_type, source_id, run_id)
);
CREATE TABLE IF NOT EXISTS segments (
    segment_uid TEXT PRIMARY KEY,
    source_uid TEXT NOT NULL,
    seq INTEGER NOT NULL,
    start_offset REAL NOT NULL,
    duration REAL NOT NULL,
    path TEXT NOT NULL,
    checksum TEXT NOT NULL,
    probe_json TEXT,
    status TEXT NOT NULL DEFAULT 'complete',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (source_uid, seq)
);
CREATE TABLE IF NOT EXISTS vod_offsets (
    source_uid TEXT PRIMARY KEY,
    next_offset REAL NOT NULL DEFAULT 0,
    committed_media_seconds REAL NOT NULL DEFAULT 0,
    analysed_seconds REAL NOT NULL DEFAULT 0,
    budget_charged_seconds REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS features (
    feature_uid TEXT PRIMARY KEY,
    source_uid TEXT NOT NULL,
    feature_type TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    t_start REAL NOT NULL,
    t_end REAL NOT NULL,
    value_json TEXT NOT NULL,
    confidence REAL,
    missing_reason TEXT,
    profile_version TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (source_uid, feature_type, extractor_version, t_start, t_end)
);
CREATE TABLE IF NOT EXISTS chat_buckets (
    source_uid TEXT NOT NULL,
    bucket_start REAL NOT NULL,
    messages INTEGER NOT NULL,
    unique_chatters INTEGER,
    emote_diversity REAL,
    spam_filtered INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (source_uid, bucket_start)
);
CREATE TABLE IF NOT EXISTS candidates (
    candidate_uid TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    source_uid TEXT NOT NULL,
    start_seconds REAL NOT NULL,
    end_seconds REAL NOT NULL,
    source_start_ts TEXT,
    source_end_ts TEXT,
    created_at TEXT NOT NULL,
    signals_json TEXT NOT NULL,
    create_reason TEXT,
    boundary_confidence REAL,
    status TEXT NOT NULL DEFAULT 'generated',
    merged_into TEXT,
    suppress_reason TEXT,
    raw_metrics_json TEXT,
    score_json TEXT,
    total_score REAL,
    coverage REAL,
    lane TEXT,
    pre_diversity_rank INTEGER,
    final_rank INTEGER,
    warnings_json TEXT
);
CREATE TABLE IF NOT EXISTS renders (
    render_uid TEXT PRIMARY KEY,
    candidate_uid TEXT NOT NULL,
    run_id TEXT NOT NULL,
    render_identity TEXT NOT NULL,
    template_id TEXT NOT NULL,
    template_version TEXT NOT NULL,
    source_checksum TEXT NOT NULL,
    output_path TEXT,
    poster_path TEXT,
    sidecar_path TEXT,
    output_checksum TEXT,
    qc_status TEXT NOT NULL DEFAULT 'pending',
    qc_json TEXT,
    render_command_json TEXT,
    settings_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_uid TEXT PRIMARY KEY,
    candidate_uid TEXT NOT NULL,
    render_uid TEXT NOT NULL,
    output_checksum TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    reviewer TEXT NOT NULL,
    reason TEXT,
    rights_warning TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (render_uid, output_checksum, decision)
);
CREATE TRIGGER IF NOT EXISTS approvals_no_update
BEFORE UPDATE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals are append-only and immutable');
END;
CREATE TRIGGER IF NOT EXISTS approvals_no_delete
BEFORE DELETE ON approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals are append-only and immutable');
END;
CREATE TABLE IF NOT EXISTS failures (
    failure_uid TEXT PRIMARY KEY,
    run_id TEXT,
    source_uid TEXT,
    stage TEXT NOT NULL,
    error_class TEXT NOT NULL,
    message TEXT NOT NULL,
    transient INTEGER NOT NULL DEFAULT 0,
    retryable INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 1,
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS resource_samples (
    sample_uid TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    sampled_at TEXT NOT NULL,
    free_disk_gb REAL,
    memory_used_gb REAL,
    memory_pressure TEXT,
    cpu_load REAL,
    thermal TEXT,
    queue_depth INTEGER,
    throughput REAL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_events (
    event_uid TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    event TEXT NOT NULL,
    payload_json TEXT
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    target = str(path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    # Shared across FastAPI review threads and bounded live-capture workers; SQLite serialized mode.
    conn = sqlite3.connect(target, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.executescript(SCHEMA)
    return conn
