from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any


class Intent(str, Enum):
    EXPENSE = "expense"
    NOT_EXPENSE = "not_expense"
    CLARIFY = "clarify"


class ProcessingError(Exception):
    pass


class ProviderError(ProcessingError):
    pass


class CredentialError(ProcessingError):
    pass


class SheetError(ProcessingError):
    pass


@dataclass(frozen=True)
class Expense:
    amount: Decimal
    currency: str
    merchant: str
    description: str
    purchase_date: date
    category: str
    confidence: float = 0.0
    raw_text: str = ""
    status: str = "confirmed"
    chat_id: int = 0
    user_id: int = 0
    update_id: int = 0
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ValueError("amount must be positive")
        if not self.currency or len(self.currency) != 3:
            raise ValueError("currency must be a three-letter ISO code")
        if not self.category:
            raise ValueError("category is required")
        if not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")


@dataclass(frozen=True)
class ExtractionResult:
    intent: Intent
    expenses: tuple[Expense, ...] = field(default_factory=tuple)
    reply: str = ""
    missing: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.intent is Intent.EXPENSE and not self.expenses:
            raise ValueError("expense intent requires at least one expense")


@dataclass(frozen=True)
class ExtractionContext:
    chat_id: int
    user_id: int
    now: datetime
    default_currency: str = "USD"
    locale: str = "en"


@dataclass(frozen=True)
class CategoryTotal:
    category: str
    total: Decimal
    count: int


@dataclass(frozen=True)
class ReportFacts:
    period: str
    start: date
    end: date
    total: Decimal
    count: int
    by_category: tuple[CategoryTotal, ...]
    largest: Expense | None = None

    def top_categories(self, limit: int = 3) -> tuple[CategoryTotal, ...]:
        return tuple(sorted(self.by_category, key=lambda item: (-item.total, item.category))[:limit])


@dataclass(frozen=True)
class UserConnection:
    chat_id: int
    user_id: int
    spreadsheet_id: str
    google_refresh_token: str
    gemini_api_key: str
    voice_provider: str = "gemini"
    gemini_key_hint: str = ""

    def public_summary(self) -> str:
        return f"chat={self.chat_id} sheet={self.spreadsheet_id} provider={self.voice_provider}"


def parse_expense_payload(payload: dict[str, Any]) -> ExtractionResult:
    intent_value = str(payload.get("intent", "expense")).lower()
    try:
        intent = Intent(intent_value)
    except ValueError as exc:
        raise ValueError(f"unknown intent: {intent_value}") from exc

    if intent is not Intent.EXPENSE:
        return ExtractionResult(
            intent=intent,
            reply=str(payload.get("reply", "")).strip(),
            missing=tuple(str(item) for item in payload.get("missing", [])),
        )

    expenses: list[Expense] = []
    raw_expenses = payload.get("expenses")
    if not isinstance(raw_expenses, list) or not raw_expenses:
        raise ValueError("expense intent requires a non-empty expenses list")

    for index, raw in enumerate(raw_expenses):
        if not isinstance(raw, dict):
            raise TypeError(f"expense {index} must be an object")
        try:
            amount = Decimal(str(raw["amount"]).replace(",", "").replace("$", ""))
        except (InvalidOperation, KeyError) as exc:
            raise ValueError(f"expense {index} has an invalid amount") from exc
        if amount <= 0:
            raise ValueError(f"expense {index} amount must be positive")
        currency = str(raw.get("currency", "USD")).upper()
        if len(currency) != 3:
            raise ValueError(f"expense {index} has an invalid currency")
        try:
            purchase_date = date.fromisoformat(str(raw["purchase_date"]))
        except (KeyError, ValueError) as exc:
            raise ValueError(f"expense {index} has an invalid purchase_date") from exc
        category = str(raw.get("category", "Other")).strip() or "Other"
        confidence = raw.get("confidence")
        try:
            confidence_value = float(confidence) if confidence is not None else 0.0
        except (TypeError, ValueError) as exc:
            raise ValueError(f"expense {index} has an invalid confidence") from exc
        confidence_value = max(0.0, min(1.0, confidence_value))
        expenses.append(
            Expense(
                amount=amount,
                currency=currency,
                merchant=str(raw.get("merchant", "")).strip(),
                description=str(raw.get("description", "")).strip(),
                purchase_date=purchase_date,
                category=category,
                confidence=confidence_value,
                raw_text=str(raw.get("raw_text", "")),
            )
        )
    return ExtractionResult(intent=Intent.EXPENSE, expenses=tuple(expenses))
