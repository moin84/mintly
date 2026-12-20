from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.domain.models import UserConnection
from app.infrastructure.vault import FernetVault


@dataclass(frozen=True)
class SetupToken:
    chat_id: int
    user_id: int
    google_refresh_token: str | None = None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS connections (
    chat_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    spreadsheet_id TEXT NOT NULL,
    google_refresh_token_enc TEXT NOT NULL,
    gemini_key_enc TEXT NOT NULL,
    gemini_key_hint TEXT NOT NULL DEFAULT '',
    voice_provider TEXT NOT NULL DEFAULT 'gemini',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_updates (
    chat_id INTEGER NOT NULL,
    update_id INTEGER NOT NULL,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (chat_id, update_id)
);

CREATE TABLE IF NOT EXISTS setup_tokens (
    token_hash TEXT PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    google_refresh_token_enc TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SqliteStore:
    def __init__(self, path: str | Path, vault: FernetVault):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._vault = vault
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    async def get_connection(self, chat_id: int) -> UserConnection | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM connections WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        if row is None:
            return None
        return UserConnection(
            chat_id=row["chat_id"],
            user_id=row["user_id"],
            spreadsheet_id=row["spreadsheet_id"],
            google_refresh_token=self._vault.decrypt(row["google_refresh_token_enc"]),
            gemini_api_key=self._vault.decrypt(row["gemini_key_enc"]),
            voice_provider=row["voice_provider"],
            gemini_key_hint=row["gemini_key_hint"],
        )

    async def save_connection(self, connection: UserConnection) -> None:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO connections (
                    chat_id, user_id, spreadsheet_id, google_refresh_token_enc,
                    gemini_key_enc, gemini_key_hint, voice_provider, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    spreadsheet_id = excluded.spreadsheet_id,
                    google_refresh_token_enc = excluded.google_refresh_token_enc,
                    gemini_key_enc = excluded.gemini_key_enc,
                    gemini_key_hint = excluded.gemini_key_hint,
                    voice_provider = excluded.voice_provider,
                    updated_at = excluded.updated_at
                """,
                (
                    connection.chat_id,
                    connection.user_id,
                    connection.spreadsheet_id,
                    self._vault.encrypt(connection.google_refresh_token),
                    self._vault.encrypt(connection.gemini_api_key),
                    connection.gemini_key_hint,
                    connection.voice_provider,
                    now,
                    now,
                ),
            )

    async def delete_connection(self, chat_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM connections WHERE chat_id = ?", (chat_id,))

    async def mark_processed(self, chat_id: int, update_id: int) -> bool:
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO processed_updates (chat_id, update_id, processed_at) VALUES (?, ?, ?)",
                    (chat_id, update_id, _now()),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    async def release_processed(self, chat_id: int, update_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM processed_updates WHERE chat_id = ? AND update_id = ?",
                (chat_id, update_id),
            )

    def create_token(self, chat_id: int, user_id: int, ttl_seconds: int) -> str:
        token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO setup_tokens
                    (token_hash, chat_id, user_id, google_refresh_token_enc, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    _hash(token),
                    chat_id,
                    user_id,
                    None,
                    now.isoformat(),
                    (now + timedelta(seconds=ttl_seconds)).isoformat(),
                ),
            )
        return token

    def get_setup_token(self, token: str) -> SetupToken | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM setup_tokens WHERE token_hash = ?", (_hash(token),)
            ).fetchone()
        if row is None or row["used_at"] is not None:
            return None
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
            return None
        refresh = None
        if row["google_refresh_token_enc"]:
            refresh = self._vault.decrypt(row["google_refresh_token_enc"])
        return SetupToken(chat_id=row["chat_id"], user_id=row["user_id"], google_refresh_token=refresh)

    def update_google_token(self, token: str, refresh_token: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE setup_tokens SET google_refresh_token_enc = ? WHERE token_hash = ? AND used_at IS NULL",
                (self._vault.encrypt(refresh_token), _hash(token)),
            )
        return cursor.rowcount == 1

    def consume_setup_token(self, token: str) -> SetupToken | None:
        now = _now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM setup_tokens WHERE token_hash = ? AND used_at IS NULL",
                (_hash(token),),
            ).fetchone()
            if row is None:
                return None
            if datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
                return None
            if row["google_refresh_token_enc"] is None:
                return None
            conn.execute(
                "UPDATE setup_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                (now, _hash(token)),
            )
            refresh = self._vault.decrypt(row["google_refresh_token_enc"])
            return SetupToken(chat_id=row["chat_id"], user_id=row["user_id"], google_refresh_token=refresh)
