"""
db.py — single SQLite data layer for the Steam Wishlist Notifier.

Three tables replace the three JSON state files:
  wishlist_cache  ← wishlist_cache.json
  price_history   ← price_history.json
  chat_history    ← chat_history.json

All public functions are thread-safe via a module-level lock.
"""

import json
import os
import sqlite3
import threading
from datetime import datetime

from services.paths import resolve_data_path

# Configured for Docker (/app/...) but resolved to the project root when running
# on a host, so local runs don't create a stray C:\app database.
DB_PATH = resolve_data_path(os.environ.get("DB_PATH"), "steam_data.db")

_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create all tables and indexes on first run (idempotent)."""
    with _lock:
        conn = _connect()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS wishlist_cache (
                appid      INTEGER PRIMARY KEY,
                data       TEXT    NOT NULL,
                updated_at TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS price_history (
                appid        INTEGER PRIMARY KEY,
                lowest_price TEXT    NOT NULL,
                updated_at   TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    TEXT    NOT NULL,
                role       TEXT    NOT NULL,
                content    TEXT    NOT NULL,
                created_at TEXT    NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chat_user_time
                ON chat_history (user_id, created_at);
        """)
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# Wishlist cache
# ---------------------------------------------------------------------------

def get_wishlist_cache() -> list:
    """Return all cached wishlist items ordered by appid."""
    with _lock:
        conn = _connect()
        rows = conn.execute(
            "SELECT data FROM wishlist_cache ORDER BY appid"
        ).fetchall()
        conn.close()
    return [json.loads(row["data"]) for row in rows]


def count_wishlist_cache() -> int:
    """Return the number of items currently in the cache."""
    with _lock:
        conn = _connect()
        count = conn.execute("SELECT COUNT(*) FROM wishlist_cache").fetchone()[0]
        conn.close()
    return count


def set_wishlist_cache(items: list) -> None:
    """Atomically replace the entire wishlist cache."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        conn.execute("DELETE FROM wishlist_cache")
        conn.executemany(
            "INSERT INTO wishlist_cache (appid, data, updated_at) VALUES (?, ?, ?)",
            [
                (item["appid"], json.dumps(item, ensure_ascii=False), now)
                for item in items
                if item.get("appid")
            ],
        )
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# Price history
# ---------------------------------------------------------------------------

def get_price_low(appid: int) -> str | None:
    """Return the stored all-time-low price string for appid, or None."""
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT lowest_price FROM price_history WHERE appid = ?", (appid,)
        ).fetchone()
        conn.close()
    return row["lowest_price"] if row else None


def set_price_low(appid: int, price: str) -> None:
    """Upsert the historical low price for appid."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        conn.execute(
            """
            INSERT INTO price_history (appid, lowest_price, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(appid) DO UPDATE
                SET lowest_price = excluded.lowest_price,
                    updated_at   = excluded.updated_at
            """,
            (appid, price, now),
        )
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# Chat history
# ---------------------------------------------------------------------------

def get_chat_history(user_id: str, limit: int = 14) -> list:
    """Return the last `limit` messages for user_id as [{role, content}]."""
    with _lock:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT role, content FROM (
                SELECT role, content, created_at
                FROM   chat_history
                WHERE  user_id = ?
                ORDER  BY created_at DESC
                LIMIT  ?
            ) ORDER BY created_at ASC
            """,
            (user_id, limit),
        ).fetchall()
        conn.close()
    return [{"role": row["role"], "content": row["content"]} for row in rows]


def append_chat_message(user_id: str, role: str, content: str) -> None:
    """Append a single message to the chat history."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        conn.execute(
            "INSERT INTO chat_history (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (user_id, role, content, now),
        )
        conn.commit()
        conn.close()


def clear_chat_history(user_id: str) -> None:
    """Delete all stored chat history for user_id."""
    with _lock:
        conn = _connect()
        conn.execute("DELETE FROM chat_history WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()
