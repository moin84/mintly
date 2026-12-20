import asyncio

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import Settings
from app.infrastructure.db import SqliteStore
from app.infrastructure.vault import FernetVault
from app.interfaces.api import create_app


class FakeTelegram:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send_message(self, chat_id: int, text: str) -> None:
        self.messages.append(text)


@pytest.fixture
def env(tmp_path):
    key = Fernet.generate_key().decode()
    settings = Settings(
        telegram_bot_token="123:token",
        encryption_key=key,
        database_path=str(tmp_path / "db.sqlite3"),
        public_base_url="https://bot.example",
        webhook_secret="secret",
        google_client_id="client-id",
        google_client_secret="client-secret",
        google_redirect_uri="https://bot.example/auth/callback",
    )
    store = SqliteStore(settings.database_path, FernetVault(key))
    telegram = FakeTelegram()
    app = create_app(settings, store=store, telegram=telegram)
    with TestClient(app) as client:
        yield settings, store, telegram, client


def update(text: str, update_id: int = 1) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 0,
            "chat": {"id": 1, "type": "private"},
            "from": {"id": 1},
            "text": text,
        },
    }


def test_webhook_requires_secret(env) -> None:
    _, _, telegram, client = env
    assert client.post("/webhook", json=update("/start")).status_code == 403
    response = client.post(
        "/webhook",
        json=update("/start", update_id=2),
        headers={"x-telegram-bot-api-secret-token": "secret"},
    )
    assert response.status_code == 200
    assert any("/setup/" in message for message in telegram.messages)


def test_setup_link_page(env) -> None:
    _, store, _telegram, client = env
    token = store.create_token(1, 1, 600)
    response = client.get(f"/setup/{token}")
    assert response.status_code == 200
    assert "Connect Google Sheet" in response.text


def test_health(env) -> None:
    _, _, _telegram, client = env
    assert client.get("/health").json() == {"status": "ok"}


def test_save_setup_creates_connection(env, monkeypatch) -> None:
    _, store, _telegram, client = env
    token = store.create_token(1, 1, 600)
    assert store.update_google_token(token, "refresh-token") is True

    async def fake_verify(spreadsheet_id: str, refresh_token: str) -> str:
        return "Test sheet"

    async def fake_validate(self, api_key: str) -> None:
        return None

    monkeypatch.setattr(client.app.state.sheets, "verify_sheet", fake_verify)
    monkeypatch.setattr("app.interfaces.api.GeminiKeyValidator.validate", fake_validate)

    response = client.post(
        f"/setup/{token}",
        data={
            "spreadsheet_url": "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxY/edit",
            "gemini_key": "test-key",
        },
    )
    assert response.status_code == 200
    assert "Connected" in response.text
    connection = asyncio.run(store.get_connection(1))
    assert connection is not None
    assert connection.spreadsheet_id == "1AbCdEfGhIjKlMnOpQrStUvWxY"
    assert store.consume_setup_token(token) is None
