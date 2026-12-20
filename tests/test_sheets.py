from datetime import UTC, date
from decimal import Decimal

import httpx
import pytest

from app.domain.models import SheetError, UserConnection
from app.infrastructure.sheets import GoogleSheetsRepository


def connection() -> UserConnection:
    return UserConnection(
        chat_id=1,
        user_id=1,
        spreadsheet_id="sheet",
        google_refresh_token="refresh",
        gemini_api_key="key",
    )


@pytest.mark.asyncio
async def test_reads_and_parses_expenses() -> None:
    header = [
        "timestamp",
        "update_id",
        "chat_id",
        "user_id",
        "amount",
        "currency",
        "merchant",
        "description",
        "purchase_date",
        "category",
        "confidence",
        "raw_text",
        "status",
    ]
    row = [
        "2026-12-20T00:00:00+00:00",
        "10",
        "1",
        "1",
        "4.50",
        "USD",
        "Starbucks",
        "latte",
        "2026-12-19",
        "Food & Dining",
        "0.90",
        "",
        "confirmed",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "token"})
        if "/values/Expenses" in str(request.url):
            return httpx.Response(200, json={"values": [header, row]})
        return httpx.Response(404, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        repo = GoogleSheetsRepository(http, "client", "secret")
        expenses = await repo.read_expenses(connection(), date(2026, 12, 1), date(2026, 12, 31))

    assert len(expenses) == 1
    assert expenses[0].amount == Decimal("4.50")
    assert expenses[0].category == "Food & Dining"


@pytest.mark.asyncio
async def test_appends_expected_values() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "token"})
        if ":append" in str(request.url):
            seen["body"] = request.content.decode()
            return httpx.Response(200, json={"updates": {}})
        return httpx.Response(404, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        repo = GoogleSheetsRepository(http, "client", "secret")
        from datetime import datetime

        from app.domain.models import Expense

        await repo.append_expense(
            connection(),
            Expense(
                amount=Decimal("2.25"),
                currency="USD",
                merchant="Cafe",
                description="coffee",
                purchase_date=date(2026, 12, 20),
                category="Food & Dining",
                confidence=0.8,
                chat_id=1,
                user_id=1,
                update_id=9,
                timestamp=datetime(2026, 12, 20, tzinfo=UTC),
            ),
        )

    assert "2.25" in seen["body"]  # type: ignore[operator]


@pytest.mark.asyncio
async def test_verify_sheet_requires_expenses_tab() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "token"})
        if "/values/" not in str(request.url):
            return httpx.Response(
                200,
                json={
                    "properties": {"title": "My Sheet"},
                    "sheets": [{"properties": {"title": "Sheet1"}}],
                },
            )
        return httpx.Response(404, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        repo = GoogleSheetsRepository(http, "client", "secret")
        with pytest.raises(SheetError):
            await repo.verify_sheet("sheet", "refresh")


@pytest.mark.asyncio
async def test_reads_google_serial_date() -> None:
    header = [
        "timestamp",
        "update_id",
        "chat_id",
        "user_id",
        "amount",
        "currency",
        "merchant",
        "description",
        "purchase_date",
        "category",
        "confidence",
        "raw_text",
        "status",
    ]
    row = [
        "2026-12-20T00:00:00+00:00",
        "10",
        "1",
        "1",
        "4.50",
        "BDT",
        "Cafe",
        "coffee",
        "46375",
        "Food & Dining",
        "0.90",
        "",
        "confirmed",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "token"})
        if "/values/Expenses" in str(request.url):
            return httpx.Response(200, json={"values": [header, row]})
        return httpx.Response(404, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        repo = GoogleSheetsRepository(http, "client", "secret")
        expenses = await repo.read_expenses(connection(), date(2026, 12, 1), date(2026, 12, 31))

    assert len(expenses) == 1
    assert expenses[0].purchase_date == date(2026, 12, 19)
