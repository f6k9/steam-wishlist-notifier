"""
discord_db.py — isolated SQLite data layer for the Discord Bot service.
Manages guild configurations and server-specific wishlist subscriptions.
"""

import os
import sqlite3
import threading
from datetime import datetime

from services.app_logger import get_logger
from services.paths import resolve_data_path

logger = get_logger(__name__)

DB_PATH = resolve_data_path(os.environ.get("DISCORD_DB_PATH"), "discord_bot.db")
_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Creates the tables and indexes for the Discord bot (idempotent)."""
    with _lock:
        conn = _connect()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id   TEXT PRIMARY KEY,
                channel_id TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS discord_wishlist (
                guild_id     TEXT NOT NULL,
                appid        INTEGER NOT NULL,
                added_by     TEXT NOT NULL,
                added_at     TEXT NOT NULL,
                target_price REAL,
                PRIMARY KEY (guild_id, appid)
            );

            CREATE TABLE IF NOT EXISTS discord_game_cache (
                appid        INTEGER PRIMARY KEY,
                name         TEXT NOT NULL,
                release_date TEXT NOT NULL,
                has_demo     INTEGER NOT NULL,
                is_free      INTEGER NOT NULL,
                updated_at   TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_wishlist_appid
                ON discord_wishlist (appid);
        """)
        conn.commit()

        # Schema migration: check if target_price column exists, if not, add it
        try:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(discord_wishlist)")
            columns = [row[1] for row in cursor.fetchall()]
            if "target_price" not in columns:
                cursor.execute("ALTER TABLE discord_wishlist ADD COLUMN target_price REAL")
                conn.commit()
        except Exception as e:
            logger.warning(f"Schema migration skipped: {e}")
        
        conn.close()


def set_guild_channel(guild_id: str, channel_id: str) -> None:
    """Sets the notification channel for a given guild."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        conn.execute(
            """
            INSERT INTO guild_settings (guild_id, channel_id, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE
                SET channel_id = excluded.channel_id,
                    updated_at = excluded.updated_at
            """,
            (guild_id, channel_id, now),
        )
        conn.commit()
        conn.close()


def get_guild_channel(guild_id: str) -> str | None:
    """Retrieves the notification channel ID for a guild."""
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT channel_id FROM guild_settings WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
        conn.close()
    return row["channel_id"] if row else None


def add_to_wishlist(guild_id: str, appid: int, added_by: str, target_price: float = None) -> bool:
    """Adds or updates a game on the guild's wishlist. Returns True if successfully set/updated."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO discord_wishlist (guild_id, appid, added_by, added_at, target_price)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, appid) DO UPDATE SET
                    target_price = excluded.target_price,
                    added_by     = excluded.added_by,
                    added_at     = excluded.added_at
                """,
                (guild_id, appid, added_by, now, target_price)
            )
            conn.commit()
            success = True
        except sqlite3.Error as e:
            logger.error(f"Failed to add game to guild wishlist: {e}")
            success = False
        finally:
            conn.close()
    return success


def remove_from_wishlist(guild_id: str, appid: int) -> bool:
    """Removes a game from the guild's wishlist. Returns True if removed, False if not found."""
    with _lock:
        conn = _connect()
        cursor = conn.execute(
            "DELETE FROM discord_wishlist WHERE guild_id = ? AND appid = ?",
            (guild_id, appid)
        )
        conn.commit()
        rows_affected = cursor.rowcount
        conn.close()
    return rows_affected > 0


def get_wishlist(guild_id: str) -> list:
    """Returns the list of all appids and metadata watched by this guild."""
    with _lock:
        conn = _connect()
        rows = conn.execute(
            "SELECT appid, added_by, added_at, target_price FROM discord_wishlist WHERE guild_id = ? ORDER BY added_at DESC",
            (guild_id,)
        ).fetchall()
        conn.close()
    return [dict(r) for r in rows]


def get_all_guild_wishlists() -> list:
    """Returns all wishlist items for all guilds as a list of dicts."""
    with _lock:
        conn = _connect()
        rows = conn.execute(
            "SELECT guild_id, appid, added_by, target_price FROM discord_wishlist"
        ).fetchall()
        conn.close()
    return [dict(r) for r in rows]


def get_unique_appids() -> list:
    """Returns a list of distinct appids watched across all Discord servers."""
    with _lock:
        conn = _connect()
        rows = conn.execute("SELECT DISTINCT appid FROM discord_wishlist").fetchall()
        conn.close()
    return [row["appid"] for row in rows]


def get_game_cache(appid: int) -> dict | None:
    """Retrieves cached game metadata for delta comparison."""
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT appid, name, release_date, has_demo, is_free FROM discord_game_cache WHERE appid = ?",
            (appid,)
        ).fetchone()
        conn.close()
    return dict(row) if row else None


def set_game_cache(appid: int, name: str, release_date: str, has_demo: bool, is_free: bool) -> None:
    """Upserts metadata cache for a game appid."""
    now = datetime.utcnow().isoformat()
    with _lock:
        conn = _connect()
        conn.execute(
            """
            INSERT INTO discord_game_cache (appid, name, release_date, has_demo, is_free, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(appid) DO UPDATE SET
                name         = excluded.name,
                release_date = excluded.release_date,
                has_demo     = excluded.has_demo,
                is_free      = excluded.is_free,
                updated_at   = excluded.updated_at
            """,
            (appid, name, release_date, int(has_demo), int(is_free), now)
        )
        conn.commit()
        conn.close()
