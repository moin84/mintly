from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.domain.models import CredentialError, Expense, SheetError, UserConnection

logger = logging.getLogger(__name__)

_HEADERS = [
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


def _cell(row: list[Any], index: int, default: str = "") -> str:
    if index >= len(row) or row[index] is None:
        return default
    return str(row[index])


def _parse_datetime(value: str) -> datetime:
    text = str(value).strip()
    if not text:
        raise SheetError("invalid timestamp in sheet")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    try:
        return datetime(1899, 12, 30) + timedelta(days=float(text))
    except ValueError as exc:
        raise SheetError("invalid timestamp in sheet") from exc


def _parse_date(value: str) -> date:
    try:
        return _parse_datetime(value).date()
    except SheetError as exc:
        raise SheetError("invalid purchase_date in sheet") from exc


class GoogleSheetsRepository:
    def __init__(
        self,
        http: httpx.AsyncClient,
        client_id: str,
        client_secret: str,
    ):
        self._http = http
        self._client_id = client_id
        self._client_secret = client_secret

    async def _access_token(self, refresh_token: str) -> str:
        response = await self._http.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        payload = response.json()
        if response.status_code >= 400 or "access_token" not in payload:
            raise CredentialError("Google refresh failed")
        return payload["access_token"]

    @staticmethod
    def _spreadsheet_url(spreadsheet_id: str) -> str:
        return f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}"

    @staticmethod
    def _values_url(spreadsheet_id: str) -> str:
        return f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/Expenses!A1:M"

    async def verify_sheet(self, spreadsheet_id: str, refresh_token: str) -> str:
        token = await self._access_token(refresh_token)
        response = await self._http.get(
            self._spreadsheet_url(spreadsheet_id),
            headers={"Authorization": f"Bearer {token}"},
            params={"fields": "sheets.properties.title,properties.title"},
        )
        if response.status_code == 401:
            raise CredentialError("Google credentials were rejected")
        if response.status_code >= 400:
            raise SheetError("could not access the Google Sheet")
        data = response.json()
        titles = [
            sheet.get("properties", {}).get("title")
            for sheet in data.get("sheets", [])
        ]
        if "Expenses" not in titles:
            raise SheetError("sheet must contain an Expenses tab")
        return data.get("properties", {}).get("title", "Google Sheet")

    async def append_expense(self, connection: UserConnection, expense: Expense) -> None:
        token = await self._access_token(connection.google_refresh_token)
        timestamp = expense.timestamp or datetime.now().astimezone()
        values = [
            timestamp.isoformat(),
            str(expense.update_id),
            str(expense.chat_id),
            str(expense.user_id),
            f"{expense.amount:.2f}",
            expense.currency,
            expense.merchant,
            expense.description,
            expense.purchase_date.isoformat(),
            expense.category,
            f"{expense.confidence:.2f}",
            expense.raw_text,
            expense.status,
        ]
        response = await self._http.post(
            f"{self._values_url(connection.spreadsheet_id)}:append",
            headers={"Authorization": f"Bearer {token}"},
            params={
                "valueInputOption": "USER_ENTERED",
                "insertDataOption": "INSERT_ROWS",
            },
            json={"values": [values]},
        )
        if response.status_code == 401:
            raise CredentialError("Google credentials were rejected")
        if response.status_code >= 400:
            raise SheetError(
                f"could not append the expense (HTTP {response.status_code})"
            )

    async def read_expenses(
        self,
        connection: UserConnection,
        start: date,
        end: date,
    ) -> list[Expense]:
        token = await self._access_token(connection.google_refresh_token)
        response = await self._http.get(
            self._values_url(connection.spreadsheet_id),
            headers={"Authorization": f"Bearer {token}"},
            params={"valueRenderOption": "UNFORMATTED_VALUE"},
        )
        if response.status_code == 401:
            raise CredentialError("Google credentials were rejected")
        if response.status_code >= 400:
            raise SheetError("could not read the Google Sheet")
        rows = response.json().get("values", [])
        if not rows:
            return []
        header = [
            _cell(rows[0], index).strip().lower()
            for index in range(len(rows[0]))
        ]
        positions = {name: index for index, name in enumerate(header)}
        required = {"timestamp", "update_id", "chat_id", "user_id", "amount", "purchase_date", "category"}
        if not required.issubset(positions):
            raise SheetError("sheet is missing required columns")

        expenses: list[Expense] = []
        for row in rows[1:]:
            try:
                amount = Decimal(_cell(row, positions["amount"]).replace(",", ""))
                if amount <= 0:
                    continue
                expense = Expense(
                    amount=amount,
                    currency=_cell(row, positions["currency"], "USD").upper(),
                    merchant=_cell(row, positions["merchant"]),
                    description=_cell(row, positions["description"]),
                    purchase_date=_parse_date(_cell(row, positions["purchase_date"])),
                    category=_cell(row, positions["category"]),
                    confidence=(
                        float(_cell(row, positions["confidence"], "0") or "0")
                        if "confidence" in positions
                        else 0.0
                    ),
                    raw_text=_cell(row, positions["raw_text"]) if "raw_text" in positions else "",
                    status=_cell(row, positions["status"], "confirmed")
                    if "status" in positions
                    else "confirmed",
                    chat_id=int(_cell(row, positions["chat_id"])),
                    user_id=int(_cell(row, positions["user_id"])),
                    update_id=int(_cell(row, positions["update_id"]) or "0"),
                    timestamp=_parse_datetime(_cell(row, positions["timestamp"])),
                )
            except (KeyError, ValueError, InvalidOperation, SheetError):
                logger.warning("skipping malformed expense row")
                continue
            if start <= expense.purchase_date <= end:
                expenses.append(expense)
        return expenses
