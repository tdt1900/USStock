"""Atomic JSON/text I/O, advisory cross-process file locks, and repository path constants."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"
DAILY_DIR = DATA_DIR / "daily"
PREMARKET_DIR = DATA_DIR / "premarket"
BATTLE_DIR = DATA_DIR / "battle"
WEEKLY_DIR = DATA_DIR / "weekly"
BACKTEST_DIR = DATA_DIR / "backtest"
JOURNAL_DIR = DATA_DIR / "journal"
CACHE_DIR = DATA_DIR / "cache"
TEMPLATES_DIR = REPO_ROOT / ".agents" / "templates"
TOS_DIR = REPO_ROOT / "tos"
SCHEMAS_DIR = REPO_ROOT / "schemas"


@contextlib.contextmanager
def file_lock(lock_path: Path, *, blocking: bool = True) -> Iterator[None]:
    """Cross-process advisory exclusive lock using fcntl.flock."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, flags)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> Path:
    """Atomically write UTF-8 text via same-directory temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def atomic_write_json(
    path: Path,
    payload: Any,
    *,
    indent: int | None = 2,
    allow_nan: bool = False,
) -> Path:
    """Atomically write strict UTF-8 JSON (rejects NaN/Infinity by default)."""
    text = json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=allow_nan) + "\n"
    return atomic_write_text(path, text)


def read_json(path: Path, default: Any = None) -> Any:
    """Safely read UTF-8 JSON file, returning default if missing or corrupt."""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return default


def atomic_write_guarded_json(
    path: Path,
    payload: Any,
    *,
    validator: Callable[[Any], tuple[str, list[str]]],
    allow_downgrade: bool = False,
) -> tuple[bool, list[str]]:
    """Write JSON atomically unless a degraded payload would overwrite an existing healthy file."""
    new_status, new_issues = validator(payload)
    if not allow_downgrade and path.exists() and new_status in ("degraded", "anomaly"):
        old_doc = read_json(path)
        if old_doc is not None:
            old_status, _ = validator(old_doc)
            if old_status == "ok":
                degraded_path = path.with_suffix(".degraded.json")
                atomic_write_json(degraded_path, payload)
                return False, new_issues
    atomic_write_json(path, payload)
    return True, new_issues


_DATE_STEM_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def list_json_dates(directory: Path) -> list[str]:
    """Return sorted descending YYYY-MM-DD stems from a JSON directory (excludes .degraded.json)."""
    if not directory.exists():
        return []
    dates = [p.stem for p in directory.glob("*.json") if _DATE_STEM_RE.fullmatch(p.stem)]
    return sorted(set(dates), reverse=True)
