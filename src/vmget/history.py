"""Local download history and duplicate detection."""

import hashlib
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from vmget.utils import redact_url


def _media_key(media_id: str | None, extractor_key: str | None) -> str | None:
    if not media_id or not extractor_key:
        return None
    return hashlib.sha256(f"{extractor_key}:{media_id}".encode("utf-8")).hexdigest()


def get_history_path() -> Path:
    """Return the platform-appropriate local history database path."""
    appdata = os.environ.get("APPDATA")
    if sys.platform == "win32" and appdata:
        return Path(appdata) / "vmget" / "history.sqlite3"
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home else Path.home() / ".config"
    return base / "vmget" / "history.sqlite3"


def _connect() -> sqlite3.Connection:
    path = get_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS downloads (
            url_hash TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            media_id TEXT,
            media_key TEXT,
            title TEXT,
            output_path TEXT,
            downloaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(downloads)")
    }
    if "media_key" not in columns:
        connection.execute("ALTER TABLE downloads ADD COLUMN media_key TEXT")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_downloads_media_key ON downloads(media_key)"
    )
    return connection


def is_downloaded(
    url: str, media_id: str | None = None, extractor_key: str | None = None
) -> bool:
    """Return whether this URL or the identified media has a history entry."""
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    media_key = _media_key(media_id, extractor_key)
    with closing(_connect()) as connection, connection:
        if media_key:
            return connection.execute(
                "SELECT 1 FROM downloads WHERE url_hash = ? OR media_key = ?",
                (url_hash, media_key),
            ).fetchone() is not None
        return connection.execute(
            "SELECT 1 FROM downloads WHERE url_hash = ?", (url_hash,)
        ).fetchone() is not None


def record_download(
    url: str,
    media_id: str | None,
    title: str | None,
    output_path: str,
    extractor_key: str | None = None,
) -> None:
    """Record a completed download without retaining sensitive URL parameters."""
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    media_key = _media_key(media_id, extractor_key)
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO downloads
                (url_hash, url, media_id, media_key, title, output_path, downloaded_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (url_hash, redact_url(url), media_id, media_key, title, output_path),
        )


def list_downloads(limit: int = 100) -> list[dict[str, Any]]:
    """Return the most recent download history entries."""
    with closing(_connect()) as connection, connection:
        rows = connection.execute(
            """
            SELECT url, media_id, title, output_path, downloaded_at
            FROM downloads
            ORDER BY downloaded_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
