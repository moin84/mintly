from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.domain.models import CategoryTotal, Expense, ReportFacts


def period_bounds(period: str, now: datetime) -> tuple[date, date]:
    today = now.date()
    if period == "month":
        return today.replace(day=1), today
    if period == "all":
        return date(1970, 1, 1), today
    if period != "week":
        raise ValueError("period must be week, month, or all")
    return today - timedelta(days=today.weekday()), today


def build_report_facts(
    period: str,
    expenses: list[Expense],
    now: datetime,
) -> ReportFacts:
    start, end = period_bounds(period, now)
    selected = [expense for expense in expenses if start <= expense.purchase_date <= end]
    totals: dict[str, Decimal] = {}
    counts: dict[str, int] = {}
    for expense in selected:
        totals[expense.category] = totals.get(expense.category, Decimal(0)) + expense.amount
        counts[expense.category] = counts.get(expense.category, 0) + 1
    by_category = tuple(
        CategoryTotal(category=category, total=total, count=counts[category])
        for category, total in totals.items()
    )
    largest = max(selected, key=lambda expense: expense.amount) if selected else None
    return ReportFacts(
        period=period,
        start=start,
        end=end,
        total=sum((expense.amount for expense in selected), Decimal(0)),
        count=len(selected),
        by_category=by_category,
        largest=largest,
    )


def _money(value: Decimal) -> str:
    return f"${value:,.2f}"


def render_report_template(facts: ReportFacts) -> str:
    lines = [f"Your {facts.period} report ({facts.start.isoformat()} to {facts.end.isoformat()})"]
    if facts.count == 0:
        lines.append("No expenses recorded for this period.")
        return "\n".join(lines)

    lines.append(f"Total: {_money(facts.total)} across {facts.count} expense(s).")
    for category in facts.top_categories(5):
        share = (category.total / facts.total * 100) if facts.total else Decimal(0)
        lines.append(f"- {category.category}: {_money(category.total)} ({share:.1f}%)")
    if facts.largest:
        lines.append(f"Largest expense: {_money(facts.largest.amount)} to {facts.largest.merchant or facts.largest.description}")

    suggestions: list[str] = []
    top = facts.top_categories(1)
    if top:
        share = (top[0].total / facts.total * 100) if facts.total else Decimal(0)
        if share >= 30:
            suggestions.append(
                f"{top[0].category} is {share:.0f}% of spending; look for one recurring charge or a cheaper alternative."
            )
    if facts.largest and facts.largest.amount >= facts.total / 4:
        suggestions.append("Your largest single expense is worth a second look for a lower-cost option.")
    if not suggestions:
        suggestions.append("Keep tracking for a few more weeks to spot a recurring pattern.")
    lines.append("Suggestion: " + " ".join(suggestions))
    return "\n".join(lines)


def normalize_report_text(text: str, facts: ReportFacts) -> str:
    """Convert a JSON-ish model response into readable prose when needed."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].startswith("```"):
            stripped = "\n".join(lines[1:-1]).strip()

    if not stripped.startswith(("{", "[")):
        return text

    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return text
    if not isinstance(payload, dict):
        return text

    observations = payload.get("observations") or []
    suggestions = payload.get("savings_suggestions") or []
    if not observations and not suggestions:
        return render_report_template(facts)

    lines = [
        (
            f"Here is your spending report for the {facts.period} of "
            f"{facts.start.isoformat()} to {facts.end.isoformat()}."
        )
    ]
    if facts.count == 0:
        lines.append("You had 0 transactions recorded for this period.")
    else:
        lines.append(f"Total: ${facts.total:,.2f} across {facts.count} transaction(s).")
        for category in facts.top_categories(3):
            share = (category.total / facts.total * 100) if facts.total else Decimal(0)
            lines.append(f"- {category.category}: ${category.total:,.2f} ({share:.1f}%)")
        if facts.largest:
            lines.append(
                f"- Largest: ${facts.largest.amount:,.2f} to "
                f"{facts.largest.merchant or facts.largest.description}"
            )

    if observations:
        lines.extend(["", "Observations:"])
        lines.extend(f"- {item}" for item in observations)
    if suggestions:
        lines.extend(["", "Savings suggestions:"])
        lines.extend(f"- {item}" for item in suggestions)
    return "\n".join(lines)
