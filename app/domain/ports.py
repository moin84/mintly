from __future__ import annotations

from datetime import date, datetime
from typing import Protocol, runtime_checkable

from app.domain.models import (
    Expense,
    ExtractionContext,
    ExtractionResult,
    ReportFacts,
    UserConnection,
)


@runtime_checkable
class Transcriber(Protocol):
    name: str

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        api_key: str | None = None,
    ) -> str:
        ...


@runtime_checkable
class Extractor(Protocol):
    name: str

    async def extract(
        self,
        text: str,
        context: ExtractionContext,
        api_key: str,
    ) -> ExtractionResult:
        ...


@runtime_checkable
class ReportGenerator(Protocol):
    name: str

    async def generate(
        self,
        facts: ReportFacts,
        language: str = "en",
        api_key: str = "",
    ) -> str:
        ...


@runtime_checkable
class SheetRepository(Protocol):
    async def verify_sheet(self, spreadsheet_id: str, refresh_token: str) -> str:
        ...

    async def append_expense(self, connection: UserConnection, expense: Expense) -> None:
        ...

    async def read_expenses(
        self,
        connection: UserConnection,
        start: date,
        end: date,
    ) -> list[Expense]:
        ...


@runtime_checkable
class CredentialStore(Protocol):
    async def get_connection(self, chat_id: int) -> UserConnection | None:
        ...

    async def save_connection(self, connection: UserConnection) -> None:
        ...

    async def delete_connection(self, chat_id: int) -> None:
        ...

    async def mark_processed(self, chat_id: int, update_id: int) -> bool:
        ...

    async def release_processed(self, chat_id: int, update_id: int) -> None:
        ...


@runtime_checkable
class SetupTokenStore(Protocol):
    def create_token(self, chat_id: int, user_id: int, ttl_seconds: int) -> str:
        ...

    def get(self, token: str) -> dict | None:
        ...

    def update_google_token(self, token: str, refresh_token: str) -> bool:
        ...

    def consume(self, token: str) -> dict | None:
        ...


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime:
        ...
