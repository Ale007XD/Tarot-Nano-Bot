"""Production operational helpers: WAL-safe SQLite backups and RotatingFileHandler logging."""

from __future__ import annotations

import asyncio
import logging
import shutil
import sqlite3
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from bot import config as bot_config

__all__ = [
    "LOG_FORMAT",
    "create_db_snapshot",
    "create_sqlite_backup",
    "flush_log_handlers",
    "read_log_tail_bytes",
    "resolve_log_path",
    "setup_logging",
]

LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def _sanitize_snapshot_secrets(conn: sqlite3.Connection) -> None:
    """Strip LLM provider API keys from an exported DB snapshot."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'llm_providers'"
    ).fetchone()
    if row is not None:
        conn.execute("UPDATE llm_providers SET api_key = '' WHERE api_key != ''")
        conn.commit()


def create_sqlite_backup(
    source_path: str | Path,
    dest_path: str | Path,
    *,
    sanitize_secrets: bool = True,
) -> Path:
    """Create a transactionally consistent SQLite snapshot (including WAL frames).

    When ``sanitize_secrets`` is True (default), ``llm_providers.api_key`` is wiped
    inside the backup copy so provider keys are never exported over Telegram.
    """
    src_path = Path(source_path)
    if not src_path.exists():
        raise FileNotFoundError(f"Database file not found: {src_path}")

    dst_path = Path(dest_path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(src_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(dst_path))
        src_conn.backup(dst_conn)
        if sanitize_secrets:
            _sanitize_snapshot_secrets(dst_conn)
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()
    return dst_path


async def create_db_snapshot(
    source_path: str | Path | None = None,
    *,
    sanitize_secrets: bool = True,
) -> tuple[Path, Path]:
    """Build an isolated temporary WAL-safe SQLite backup file.

    Returns ``(temp_dir, snapshot_path)``; callers must remove ``temp_dir`` when finished.
    """
    src = Path(source_path) if source_path is not None else Path(bot_config.DB_PATH)
    tmp_dir = Path(tempfile.mkdtemp(prefix="tarot_db_backup_"))
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
    snapshot_path = tmp_dir / f"tarot_backup_{stamp}.db"
    try:
        await asyncio.to_thread(
            create_sqlite_backup,
            src,
            snapshot_path,
            sanitize_secrets=sanitize_secrets,
        )
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    return tmp_dir, snapshot_path


def _resolve_log_level(level: str | None) -> int:
    raw = (level or str(getattr(bot_config, "LOG_LEVEL", "INFO"))).strip().upper()
    candidate = getattr(logging, raw, None)
    return int(candidate) if isinstance(candidate, int) else logging.INFO


def setup_logging(
    log_file: str | Path | None = None,
    *,
    level: str | None = None,
    max_bytes: int | None = None,
    backup_count: int | None = None,
    logger: logging.Logger | None = None,
) -> Path:
    """Configure console + idempotent RotatingFileHandler logging and return resolved log path."""
    raw_file = (
        Path(log_file)
        if log_file is not None
        else Path(str(getattr(bot_config, "LOG_FILE", "bot.log")))
    )
    resolved_path = raw_file.expanduser().resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)

    target_logger = logger if logger is not None else logging.getLogger()
    target_logger.setLevel(_resolve_log_level(level))
    formatter = logging.Formatter(LOG_FORMAT)

    has_console = any(type(h) is logging.StreamHandler for h in target_logger.handlers)
    if not has_console:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        target_logger.addHandler(console)

    has_rotating = any(
        isinstance(h, RotatingFileHandler) and Path(h.baseFilename).resolve() == resolved_path
        for h in target_logger.handlers
    )
    if not has_rotating:
        resolved_max = max(
            1024,
            int(
                max_bytes
                if max_bytes is not None
                else getattr(bot_config, "LOG_MAX_BYTES", 5 * 1024 * 1024)
            ),
        )
        resolved_backups = max(
            1,
            int(
                backup_count
                if backup_count is not None
                else getattr(bot_config, "LOG_BACKUP_COUNT", 3)
            ),
        )
        file_handler = RotatingFileHandler(
            str(resolved_path),
            maxBytes=resolved_max,
            backupCount=resolved_backups,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        target_logger.addHandler(file_handler)

    return resolved_path


def flush_log_handlers(logger: logging.Logger | None = None) -> None:
    """Flush all handlers attached to root (or supplied) logger."""
    target_logger = logger if logger is not None else logging.getLogger()
    for handler in target_logger.handlers:
        try:
            handler.flush()
        except Exception:
            pass


def resolve_log_path(candidates: Sequence[str | Path] | None = None) -> Path | None:
    """Return the first existing log file path from config/candidates, or None."""
    default_candidates: list[str | Path] = [
        str(getattr(bot_config, "LOG_FILE", "bot.log")),
        "bot.log",
        "/app/bot.log",
        "/tmp/bot.log",
        "logs/bot.log",
    ]
    raw_list = list(candidates) if candidates is not None else default_candidates
    seen: set[str] = set()
    for item in raw_list:
        p = Path(item)
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        if p.exists() and p.is_file():
            return p
    return None


def read_log_tail_bytes(
    log_path: str | Path,
    *,
    max_lines: int = 500,
    logger: logging.Logger | None = None,
) -> tuple[bytes, int]:
    """Flush logs and return `(tail_bytes, line_count)` for the last `max_lines` lines."""
    flush_log_handlers(logger)
    data = Path(log_path).read_bytes()
    safe_limit = max(1, int(max_lines))
    lines = data.splitlines()[-safe_limit:]
    return b"\n".join(lines), len(lines)
