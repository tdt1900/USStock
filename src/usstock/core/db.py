"""Lightweight SQLite audit database for scheduled job runs (adapted from fuppan)."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from usstock.core.io import DATA_DIR

DEFAULT_DB_PATH = DATA_DIR / "usstock.db"
NY_TZ = ZoneInfo("America/New_York")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS job_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_sec REAL,
    summary TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job_date ON job_runs (job, trade_date DESC);
"""


def connect_db(db_path: Path | None = None) -> sqlite3.Connection:
    p = db_path or DEFAULT_DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(_SCHEMA_SQL)
    return conn


def start_job_run(job: str, trade_date: str, *, db_path: Path | None = None) -> int:
    now = datetime.now(NY_TZ).isoformat(timespec="seconds")
    conn = connect_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO job_runs (job, trade_date, status, started_at) VALUES (?, ?, 'running', ?)",
            (job, trade_date, now),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


def finish_job_run(
    run_id: int,
    status: str,
    *,
    duration_sec: float = 0.0,
    summary: str = "",
    error: str = "",
    db_path: Path | None = None,
) -> None:
    now = datetime.now(NY_TZ).isoformat(timespec="seconds")
    conn = connect_db(db_path)
    try:
        conn.execute(
            """
            UPDATE job_runs
            SET status = ?, finished_at = ?, duration_sec = ?, summary = ?, error = ?
            WHERE id = ?
            """,
            (status, now, round(duration_sec, 2), summary[:1000], error[:1000], run_id),
        )
        conn.commit()
    finally:
        conn.close()


def recent_job_runs(limit: int = 20, *, db_path: Path | None = None) -> list[dict[str, Any]]:
    p = db_path or DEFAULT_DB_PATH
    if not p.exists():
        return []
    conn = connect_db(p)
    try:
        rows = conn.execute(
            """
            SELECT id, job, trade_date, status, started_at, finished_at, duration_sec, summary, error
            FROM job_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def has_successful_run(job: str, trade_date: str, *, db_path: Path | None = None) -> bool:
    p = db_path or DEFAULT_DB_PATH
    if not p.exists():
        return False
    conn = connect_db(p)
    try:
        row = conn.execute(
            "SELECT 1 FROM job_runs WHERE job = ? AND trade_date = ? AND status = 'success' LIMIT 1",
            (job, trade_date),
        ).fetchone()
        return row is not None
    finally:
        conn.close()
