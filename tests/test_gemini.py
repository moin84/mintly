import json
from datetime import UTC, datetime

import httpx
import pytest

from app.domain.models import ExtractionContext
from app.infrastructure.providers.gemini import GeminiExtractor


@pytest.mark.asyncio
async def test_gemini_extractor_uses_per_user_key_and_parses_json() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(request.headers)
        payload = {
            "intent": "expense",
            "expenses": [
                {
                    "amount": "3.00",
                    "currency": "USD",
                    "merchant": "Bus",
                    "description": "fare",
                    "purchase_date": "2026-12-20",
                    "category": "Transport",
                    "confidence": 0.8,
                }
            ],
        }
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
        )

    context = ExtractionContext(
        chat_id=1,
        user_id=1,
        now=datetime(2026, 12, 20, tzinfo=UTC),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await GeminiExtractor(http).extract(
            "Bus fare 3 dollars",
            context,
            api_key="user-key",
        )

    assert seen_headers["x-goog-api-key"] == "user-key"
    assert result.intent.value == "expense"
    assert result.expenses[0].amount == 3
