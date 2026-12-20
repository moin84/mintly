import json
from datetime import UTC, date, datetime
from decimal import Decimal

from app.application.reporting import (
    build_report_facts,
    normalize_report_text,
    period_bounds,
    render_report_template,
)
from app.domain.models import Expense


def expense(day: str, amount: str, category: str = "Food & Dining") -> Expense:
    return Expense(
        amount=Decimal(amount),
        currency="USD",
        merchant="Store",
        description="item",
        purchase_date=date.fromisoformat(day),
        category=category,
        confidence=0.9,
        chat_id=1,
        user_id=1,
        update_id=1,
        timestamp=datetime(2026, 12, 20, tzinfo=UTC),
    )


def test_period_bounds_week_and_month() -> None:
    now = datetime(2026, 12, 20, 23, 0, tzinfo=UTC)
    assert period_bounds("week", now) == (date(2026, 12, 14), date(2026, 12, 20))
    assert period_bounds("month", now) == (date(2026, 12, 1), date(2026, 12, 20))


def test_facts_and_template() -> None:
    expenses = [expense("2026-12-18", "10", "Food & Dining"), expense("2026-12-19", "5", "Transport")]
    facts = build_report_facts("week", expenses, datetime(2026, 12, 20, tzinfo=UTC))
    assert facts.total == Decimal(15)
    assert facts.count == 2
    assert facts.largest is not None and facts.largest.amount == Decimal(10)
    text = render_report_template(facts)
    assert "$15.00" in text
    assert "Food & Dining" in text
    assert "Suggestion:" in text


def test_normalize_json_report_to_readable_text() -> None:
    now = datetime(2026, 12, 20, tzinfo=UTC)
    facts = build_report_facts("week", [], now)
    payload = {
        "message": "Here is your report.",
        "observations": ["You had 0 transactions."],
        "savings_suggestions": ["Keep tracking."],
    }
    text = normalize_report_text(json.dumps(payload), facts)
    assert not text.startswith("{")
    assert "Here is your spending report" in text
    assert "You had 0 transactions recorded for this period." in text
    assert "Observations:" in text
    assert "Savings suggestions:" in text
    assert "- Keep tracking." in text


def test_normalize_plain_report_unchanged() -> None:
    now = datetime(2026, 12, 20, tzinfo=UTC)
    facts = build_report_facts("week", [], now)
    text = "Here is your report."
    assert normalize_report_text(text, facts) == text
