from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.models import ExtractionContext, Intent, parse_expense_payload


def context() -> ExtractionContext:
    return ExtractionContext(
        chat_id=1,
        user_id=1,
        now=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
    )


def test_parses_expense_payload() -> None:
    result = parse_expense_payload(
        {
            "intent": "expense",
            "expenses": [
                {
                    "amount": "4.50",
                    "currency": "usd",
                    "merchant": "Starbucks",
                    "description": "latte",
                    "purchase_date": "2026-12-19",
                    "category": "Food & Dining",
                    "confidence": 0.9,
                }
            ],
        }
    )
    assert result.intent is Intent.EXPENSE
    assert result.expenses[0].amount == Decimal("4.50")
    assert result.expenses[0].currency == "USD"
    assert result.expenses[0].purchase_date == date(2026, 12, 19)


def test_rejects_non_positive_amount() -> None:
    with pytest.raises(ValueError):
        parse_expense_payload(
            {
                "intent": "expense",
                "expenses": [
                    {
                        "amount": 0,
                        "currency": "USD",
                        "purchase_date": "2026-12-19",
                        "category": "Other",
                    }
                ],
            }
        )


def test_clarify_payload() -> None:
    result = parse_expense_payload(
        {"intent": "clarify", "reply": "How much?", "missing": ["amount"]}
    )
    assert result.intent is Intent.CLARIFY
    assert result.missing == ("amount",)
