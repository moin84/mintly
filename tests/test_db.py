
import pytest
from cryptography.fernet import Fernet

from app.domain.models import UserConnection
from app.infrastructure.db import SqliteStore
from app.infrastructure.vault import FernetVault


@pytest.fixture
def store(tmp_path):
    vault = FernetVault(Fernet.generate_key().decode())
    return SqliteStore(tmp_path / "mintly.db", vault)


def connection() -> UserConnection:
    return UserConnection(
        chat_id=7,
        user_id=8,
        spreadsheet_id="sheet-123",
        google_refresh_token="refresh-token",
        gemini_api_key="gemini-key",
        voice_provider="gemini",
        gemini_key_hint="key",
    )


@pytest.mark.asyncio
async def test_connection_round_trip(store: SqliteStore) -> None:
    await store.save_connection(connection())
    loaded = await store.get_connection(7)
    assert loaded is not None
    assert loaded.google_refresh_token == "refresh-token"
    assert loaded.gemini_api_key == "gemini-key"
    assert loaded.spreadsheet_id == "sheet-123"
    await store.delete_connection(7)
    assert await store.get_connection(7) is None


@pytest.mark.asyncio
async def test_processed_updates_are_idempotent(store: SqliteStore) -> None:
    assert await store.mark_processed(7, 100) is True
    assert await store.mark_processed(7, 100) is False
    await store.release_processed(7, 100)
    assert await store.mark_processed(7, 100) is True


def test_setup_token_single_use_and_google_refresh(store: SqliteStore) -> None:
    token = store.create_token(7, 8, ttl_seconds=60)
    item = store.get_setup_token(token)
    assert item is not None
    assert item.chat_id == 7
    assert store.update_google_token(token, "new-refresh") is True
    item = store.get_setup_token(token)
    assert item is not None
    assert item.google_refresh_token == "new-refresh"
    consumed = store.consume_setup_token(token)
    assert consumed is not None
    assert consumed.google_refresh_token == "new-refresh"
    assert store.consume_setup_token(token) is None


def test_expired_setup_token(store: SqliteStore) -> None:
    token = store.create_token(7, 8, ttl_seconds=-1)
    assert store.get_setup_token(token) is None
    assert store.consume_setup_token(token) is None
