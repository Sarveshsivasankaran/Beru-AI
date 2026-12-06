"""
Database and persistence manager for Beru AI.
Uses Supabase + PostgreSQL when configured and reachable, and transparently
falls back to local SQLite persistence when cloud credentials are absent or unreachable.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, List, Optional, Sequence
from urllib.parse import urlparse

import httpx
import psycopg
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import BaseMessage, message_to_dict, messages_from_dict
from langchain_postgres import PostgresChatMessageHistory
from psycopg_pool import ConnectionPool
from supabase import Client, create_client

from config import Config

logger = logging.getLogger(__name__)

_NAMESPACE_BERU = uuid.UUID("12345678-1234-5678-1234-567812345678")
_CLOUD_RETRY_COOLDOWN_SECONDS = 60.0


def normalize_pg_session_id(session_id: str) -> str:
    """Convert any session_id deterministically to a UUID string for PostgresChatMessageHistory."""
    try:
        return str(uuid.UUID(session_id))
    except ValueError:
        return str(uuid.uuid5(_NAMESPACE_BERU, session_id))


class SQLiteChatMessageHistory(BaseChatMessageHistory):
    """Persistent LangChain chat message history backed by local SQLite."""

    def __init__(self, session_id: str, db_path: str):
        self.session_id = session_id
        self.db_path = db_path
        DatabaseManager.ensure_sqlite_schema(db_path)

    @property
    def messages(self) -> List[BaseMessage]:
        with DatabaseManager.sqlite_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT message_json FROM message_store WHERE session_id = ? ORDER BY id ASC",
                (self.session_id,),
            ).fetchall()
        dicts = [json.loads(r["message_json"]) for r in rows]
        return messages_from_dict(dicts)

    def add_messages(self, messages: Sequence[BaseMessage]) -> None:
        if not messages:
            return
        serialized = [json.dumps(message_to_dict(m)) for m in messages]
        with DatabaseManager.sqlite_connection(self.db_path) as conn:
            conn.executemany(
                "INSERT INTO message_store (session_id, message_json) VALUES (?, ?)",
                [(self.session_id, item) for item in serialized],
            )
            conn.commit()

    def clear(self) -> None:
        with DatabaseManager.sqlite_connection(self.db_path) as conn:
            conn.execute(
                "DELETE FROM message_store WHERE session_id = ?",
                (self.session_id,),
            )
            conn.commit()


class DatabaseManager:
    _pool: Optional[ConnectionPool] = None
    _supabase_client: Optional[Client] = None
    _sqlite_lock = threading.Lock()
    _initialized_sqlite_paths: set[str] = set()
    _cloud_status: Optional[bool] = None
    _cloud_checked_at: float = 0.0

    @classmethod
    def _reset_cloud_cache(cls) -> None:
        cls._cloud_status = None
        cls._cloud_checked_at = 0.0

    @classmethod
    def mark_cloud_unavailable(cls, reason: str) -> None:
        if cls._cloud_status is not False:
            logger.warning(
                "Cloud persistence unavailable (%s). Switching to local SQLite (%s).",
                reason,
                Config.LOCAL_DB_PATH,
            )
        cls._cloud_status = False
        cls._cloud_checked_at = time.monotonic()
        cls.close_pool()

    @classmethod
    def is_cloud_available(cls, force_check: bool = False) -> bool:
        """Check whether Supabase REST + Postgres are configured and reachable."""
        if not (Config.SUPABASE_URL and Config.SUPABASE_SERVICE_KEY and Config.DATABASE_URL):
            return False

        now = time.monotonic()
        if (
            not force_check
            and cls._cloud_status is not None
            and (now - cls._cloud_checked_at) < _CLOUD_RETRY_COOLDOWN_SECONDS
        ):
            return cls._cloud_status

        try:
            parsed = urlparse(Config.SUPABASE_URL)
            if not parsed.scheme or not parsed.netloc:
                cls.mark_cloud_unavailable("invalid SUPABASE_URL")
                return False

            # Fast preflight check against Supabase REST root before initializing blocking pools
            with httpx.Client(timeout=3.0) as client:
                client.get(
                    f"{Config.SUPABASE_URL.rstrip('/')}/rest/v1/",
                    headers={"apikey": Config.SUPABASE_SERVICE_KEY},
                )

            with psycopg.connect(
                Config.DATABASE_URL, connect_timeout=3, prepare_threshold=None
            ) as conn:
                conn.execute("SELECT 1")

            cls._cloud_status = True
            cls._cloud_checked_at = now
            return True
        except Exception as exc:
            cls.mark_cloud_unavailable(str(exc))
            return False

    @classmethod
    def get_backend_mode(cls) -> str:
        return "supabase" if cls.is_cloud_available() else "local_sqlite"

    @classmethod
    def ensure_sqlite_schema(cls, db_path: Optional[str] = None) -> None:
        path = db_path or Config.LOCAL_DB_PATH
        with cls._sqlite_lock:
            if path in cls._initialized_sqlite_paths:
                return
            conn = sqlite3.connect(path, timeout=15.0)
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA foreign_keys=ON;")
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        user_id TEXT PRIMARY KEY,
                        name TEXT,
                        email TEXT,
                        picture TEXT,
                        created_at TEXT DEFAULT (datetime('now'))
                    );

                    CREATE TABLE IF NOT EXISTS sessions (
                        session_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                        title TEXT DEFAULT 'New Mission',
                        interests TEXT DEFAULT '[]',
                        created_at TEXT DEFAULT (datetime('now')),
                        updated_at TEXT DEFAULT (datetime('now'))
                    );

                    CREATE TABLE IF NOT EXISTS user_master_profile (
                        user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                        interests TEXT DEFAULT '[]'
                    );

                    CREATE TABLE IF NOT EXISTS message_store (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL,
                        message_json TEXT NOT NULL,
                        created_at TEXT DEFAULT (datetime('now'))
                    );

                    CREATE INDEX IF NOT EXISTS idx_message_store_session_id ON message_store(session_id);
                    CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
                    """
                )
                conn.commit()
                cls._initialized_sqlite_paths.add(path)
                logger.info("Local SQLite persistence ready at %s", path)
            finally:
                conn.close()

    @classmethod
    @contextmanager
    def sqlite_connection(cls, db_path: Optional[str] = None):
        path = db_path or Config.LOCAL_DB_PATH
        cls.ensure_sqlite_schema(path)
        conn = sqlite3.connect(path, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
        finally:
            conn.close()

    @classmethod
    def get_pool(cls) -> Optional[ConnectionPool]:
        if not cls.is_cloud_available():
            return None
        if cls._pool is None and Config.DATABASE_URL:
            try:
                cls._pool = ConnectionPool(
                    conninfo=Config.DATABASE_URL,
                    min_size=Config.DB_POOL_MIN,
                    max_size=Config.DB_POOL_MAX,
                    kwargs={
                        "autocommit": True,
                        "prepare_threshold": None,
                        "connect_timeout": 10,
                    },
                )
                logger.info("Database connection pool initialized.")
            except Exception as exc:
                cls.mark_cloud_unavailable(str(exc))
                return None
        return cls._pool

    @classmethod
    def get_supabase(cls) -> Optional[Client]:
        if not cls.is_cloud_available():
            return None
        if cls._supabase_client is None and Config.SUPABASE_URL and Config.SUPABASE_SERVICE_KEY:
            try:
                cls._supabase_client = create_client(
                    Config.SUPABASE_URL, Config.SUPABASE_SERVICE_KEY
                )
                logger.info("Supabase client initialized.")
            except Exception as exc:
                cls.mark_cloud_unavailable(str(exc))
                return None
        return cls._supabase_client

    @classmethod
    def init_storage(cls) -> str:
        """Initialize the active storage backend (cloud Postgres or local SQLite)."""
        cls.ensure_sqlite_schema(Config.LOCAL_DB_PATH)
        if cls.is_cloud_available(force_check=True):
            try:
                with psycopg.connect(
                    Config.DATABASE_URL, connect_timeout=5, prepare_threshold=None
                ) as conn:
                    PostgresChatMessageHistory.create_tables(conn, "message_store")
                logger.info("Cloud Postgres schema initialized successfully.")
                return "supabase"
            except Exception as exc:
                cls.mark_cloud_unavailable(str(exc))
        return "local_sqlite"

    @classmethod
    def close_pool(cls) -> None:
        if cls._pool:
            try:
                cls._pool.close()
                logger.info("Database connection pool closed.")
            except Exception as exc:
                logger.warning("Error closing database pool: %s", exc)
            finally:
                cls._pool = None


class StorageRepository:
    """Unified CRUD repository for users, sessions, master profile, and message history."""

    @staticmethod
    def ensure_user(user_id: str, name: str, email: str, picture: str) -> None:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                supabase.table("users").upsert(
                    {
                        "user_id": user_id,
                        "name": name,
                        "email": email,
                        "picture": picture,
                    }
                ).execute()
                return
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, name, email, picture)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    name = excluded.name,
                    email = excluded.email,
                    picture = excluded.picture
                """,
                (user_id, name, email, picture),
            )
            conn.commit()

    @staticmethod
    def save_session(
        session_id: str,
        user_id: str,
        title: Optional[str] = None,
        interests: Optional[list] = None,
    ) -> None:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                data: dict[str, Any] = {"session_id": session_id, "user_id": user_id}
                if title is not None:
                    data["title"] = title
                if interests is not None:
                    data["interests"] = interests
                supabase.table("sessions").upsert(data).execute()
                return
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        now_iso = datetime.now(timezone.utc).isoformat()
        with DatabaseManager.sqlite_connection() as conn:
            # Ensure foreign-key user row exists even if user signed in before DB fallback switched
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, name, email, picture) VALUES (?, ?, ?, ?)",
                (user_id, "User", user_id, ""),
            )
            existing = conn.execute(
                "SELECT title, interests FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            final_title = title if title is not None else (existing["title"] if existing else "New Mission")
            final_interests = (
                json.dumps(interests)
                if interests is not None
                else (existing["interests"] if existing else "[]")
            )
            conn.execute(
                """
                INSERT INTO sessions (session_id, user_id, title, interests, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    title = excluded.title,
                    interests = excluded.interests,
                    updated_at = excluded.updated_at
                """,
                (session_id, user_id, final_title, final_interests, now_iso, now_iso),
            )
            conn.commit()

    @staticmethod
    def get_session_owner(session_id: str) -> Optional[str]:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                res = (
                    supabase.table("sessions")
                    .select("user_id")
                    .eq("session_id", session_id)
                    .execute()
                )
                return res.data[0]["user_id"] if res.data else None
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            row = conn.execute(
                "SELECT user_id FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return row["user_id"] if row else None

    @staticmethod
    def get_all_sessions(user_id: str) -> List[dict[str, Any]]:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                res = (
                    supabase.table("sessions")
                    .select("*")
                    .eq("user_id", user_id)
                    .order("updated_at", desc=True)
                    .execute()
                )
                return [
                    {
                        "id": r["session_id"],
                        "title": r["title"],
                        "interests": r["interests"],
                        "updated_at": r["updated_at"],
                    }
                    for r in res.data
                ]
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            rows = conn.execute(
                """
                SELECT session_id, title, interests, updated_at
                FROM sessions
                WHERE user_id = ?
                ORDER BY updated_at DESC, rowid DESC
                """,
                (user_id,),
            ).fetchall()
            return [
                {
                    "id": r["session_id"],
                    "title": r["title"],
                    "interests": json.loads(r["interests"] or "[]"),
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    @staticmethod
    def delete_session(session_id: str, user_id: str) -> bool:
        owner = StorageRepository.get_session_owner(session_id)
        if owner is not None and owner != user_id:
            return False

        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                supabase.table("sessions").delete().eq("session_id", session_id).eq(
                    "user_id", user_id
                ).execute()
                StorageRepository.clear_messages(session_id)
                return True
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE session_id = ? AND user_id = ?",
                (session_id, user_id),
            )
            conn.execute("DELETE FROM message_store WHERE session_id = ?", (session_id,))
            conn.commit()
        return True

    @staticmethod
    def get_master_profile(user_id: str) -> List[str]:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                res = (
                    supabase.table("user_master_profile")
                    .select("interests")
                    .eq("user_id", user_id)
                    .execute()
                )
                return res.data[0]["interests"] if res.data else []
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            row = conn.execute(
                "SELECT interests FROM user_master_profile WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return json.loads(row["interests"]) if row and row["interests"] else []

    @staticmethod
    def update_master_profile(user_id: str, new_interests: List[str]) -> List[str]:
        current = StorageRepository.get_master_profile(user_id)
        combined = list(dict.fromkeys([*current, *[i.strip() for i in new_interests if i.strip()]]))[:30]

        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                supabase.table("user_master_profile").upsert(
                    {"user_id": user_id, "interests": combined}
                ).execute()
                return combined
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, name, email, picture) VALUES (?, ?, ?, ?)",
                (user_id, "User", user_id, ""),
            )
            conn.execute(
                """
                INSERT INTO user_master_profile (user_id, interests)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET interests = excluded.interests
                """,
                (user_id, json.dumps(combined)),
            )
            conn.commit()
        return combined

    @staticmethod
    def clear_master_profile(user_id: str) -> None:
        supabase = DatabaseManager.get_supabase()
        if supabase:
            try:
                supabase.table("user_master_profile").upsert(
                    {"user_id": user_id, "interests": []}
                ).execute()
                return
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        with DatabaseManager.sqlite_connection() as conn:
            conn.execute(
                "DELETE FROM user_master_profile WHERE user_id = ?",
                (user_id,),
            )
            conn.commit()

    @staticmethod
    def get_messages(session_id: str) -> List[BaseMessage]:
        pool = DatabaseManager.get_pool()
        if pool:
            try:
                with pool.connection() as conn:
                    history = PostgresChatMessageHistory(
                        "message_store",
                        normalize_pg_session_id(session_id),
                        sync_connection=conn,
                    )
                    return history.messages
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        return SQLiteChatMessageHistory(session_id, Config.LOCAL_DB_PATH).messages

    @staticmethod
    def clear_messages(session_id: str) -> None:
        pool = DatabaseManager.get_pool()
        if pool:
            try:
                with pool.connection() as conn:
                    history = PostgresChatMessageHistory(
                        "message_store",
                        normalize_pg_session_id(session_id),
                        sync_connection=conn,
                    )
                    history.clear()
                    return
            except Exception as exc:
                DatabaseManager.mark_cloud_unavailable(str(exc))

        SQLiteChatMessageHistory(session_id, Config.LOCAL_DB_PATH).clear()


def get_pool():
    return DatabaseManager.get_pool()


def get_supabase():
    return DatabaseManager.get_supabase()
