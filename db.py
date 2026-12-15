import os
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(os.environ.get("DB_PATH", "data.db"))


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS guilds (
                guild_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                member_count INTEGER DEFAULT 0,
                verified_role_id INTEGER,
                unverified_role_id INTEGER,
                verify_channel_id INTEGER,
                joined_at INTEGER
            );

            CREATE TABLE IF NOT EXISTS verified_users (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                display TEXT,
                avatar TEXT,
                verified_at INTEGER NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );
            """
        )


def upsert_guild(guild_id: int, name: str, member_count: int) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO guilds (guild_id, name, member_count, joined_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                name = excluded.name,
                member_count = excluded.member_count
            """,
            (guild_id, name, member_count, int(time.time())),
        )


def remove_guild(guild_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM guilds WHERE guild_id = ?", (guild_id,))
        conn.execute("DELETE FROM verified_users WHERE guild_id = ?", (guild_id,))


def set_guild_config(guild_id: int, **kwargs) -> None:
    allowed = {
        "verified_role_id",
        "unverified_role_id",
        "verify_channel_id",
    }
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if not fields:
        return

    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE guilds SET {cols} WHERE guild_id = ?",
            (*fields.values(), guild_id),
        )


def get_guild_config(guild_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM guilds WHERE guild_id = ?", (guild_id,)
        ).fetchone()
    return dict(row) if row else {}


def add_verified(
    guild_id: int,
    user_id: int,
    username: str,
    display: str,
    avatar: str,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO verified_users
                (guild_id, user_id, username, display, avatar, verified_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                username = excluded.username,
                display = excluded.display,
                avatar = excluded.avatar,
                verified_at = excluded.verified_at
            """,
            (guild_id, user_id, username, display, avatar, int(time.time())),
        )


def remove_verified(guild_id: int, user_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM verified_users WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )


def stats() -> dict:
    with connect() as conn:
        guilds = conn.execute("SELECT COUNT(*) AS c FROM guilds").fetchone()["c"]
        verified = conn.execute(
            "SELECT COUNT(*) AS c FROM verified_users"
        ).fetchone()["c"]
        today = int(time.time()) - 86400
        recent = conn.execute(
            "SELECT COUNT(*) AS c FROM verified_users WHERE verified_at >= ?",
            (today,),
        ).fetchone()["c"]
    return {"guilds": guilds, "verified": verified, "last24h": recent}


def guild_rows() -> list:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT
                g.guild_id,
                g.name,
                g.member_count,
                g.verified_role_id,
                g.unverified_role_id,
                g.verify_channel_id,
                COUNT(v.user_id) AS verified_count
            FROM guilds g
            LEFT JOIN verified_users v ON v.guild_id = g.guild_id
            GROUP BY g.guild_id
            ORDER BY verified_count DESC, g.name ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def recent_verified(limit: int = 30) -> list:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT
                v.guild_id,
                v.user_id,
                v.username,
                v.display,
                v.avatar,
                v.verified_at,
                g.name AS guild_name
            FROM verified_users v
            LEFT JOIN guilds g ON g.guild_id = v.guild_id
            ORDER BY v.verified_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
