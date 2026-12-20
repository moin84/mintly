from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx

from app.domain.models import (
    ExtractionContext,
    ExtractionResult,
    ProviderError,
    parse_expense_payload,
)
from app.domain.ports import Extractor, ReportGenerator, Transcriber

logger = logging.getLogger(__name__)


class GeminiError(ProviderError):
    pass


class GeminiTranscriber(Transcriber):
    name = "gemini"

    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str = "gemini-3.5-flash-lite",
    ):
        self._http = http
        self._model = model

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        api_key: str | None = None,
    ) -> str:
        if not api_key:
            raise GeminiError("missing Gemini API key")
        mime = content_type or "audio/ogg"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": "Transcribe this audio verbatim. Return only the transcript, no commentary."},
                        {
                            "inline_data": {
                                "mimeType": mime,
                                "data": base64.b64encode(audio).decode(),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {"temperature": 0},
        }
        text = await self._generate(payload, api_key)
        if not text.strip():
            raise GeminiError("empty transcript")
        return text.strip()

    async def _generate(self, payload: dict[str, Any], api_key: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent"
        )
        response = await self._http.post(
            url,
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
        if response.status_code >= 400:
            raise GeminiError(f"Gemini request failed: {response.status_code}")
        try:
            candidates = response.json().get("candidates", [])
            text = candidates[0]["content"]["parts"][0].get("text", "")
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("unexpected Gemini response") from exc
        if not text:
            raise GeminiError("empty Gemini response")
        return text

    async def _generate(self, payload: dict[str, Any]) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent"
        )
        response = await self._http.post(
            url,
            headers={"x-goog-api-key": self._api_key},
            json=payload,
        )
        if response.status_code >= 400:
            raise GeminiError(f"Gemini request failed: {response.status_code}")
        try:
            candidates = response.json().get("candidates", [])
            text = candidates[0]["content"]["parts"][0].get("text", "")
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("unexpected Gemini response") from exc
        if not text:
            raise GeminiError("empty Gemini response")
        return text


class GeminiExtractor(Extractor):
    name = "gemini"

    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str = "gemini-3.5-flash-lite",
    ):
        self._http = http
        self._model = model

    async def extract(
        self,
        text: str,
        context: ExtractionContext,
        api_key: str,
    ) -> ExtractionResult:
        prompt = (
            "Extract purchase information from the transcript. "
            f"Current date: {context.now.date().isoformat()}. "
            f"Default currency: {context.default_currency}. "
            "Return JSON only with this shape: "
            '{"intent":"expense|not_expense|clarify",'
            '"expenses":[{"amount":0.00,"currency":"USD","merchant":"",'
            '"description":"","purchase_date":"YYYY-MM-DD","category":"",'
            '"confidence":0.0}],"reply":"","missing":[]}. '
            "Use categories Food & Dining, Transport, Shopping, Bills & Utilities, "
            "Health, Entertainment, Other. Do not invent amounts, merchants, or dates. "
            "If an essential detail is missing, use intent clarify and list it in missing. "
            f"Transcript:\n{text}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "response_mime_type": "application/json",
            },
        }
        raw = await self._generate(payload, api_key)
        try:
            payload_data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GeminiError("Gemini returned invalid JSON") from exc
        try:
            return parse_expense_payload(payload_data)
        except ValueError as exc:
            raise GeminiError(str(exc)) from exc

    async def _generate(self, payload: dict[str, Any], api_key: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent"
        )
        response = await self._http.post(
            url,
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
        if response.status_code >= 400:
            raise GeminiError(f"Gemini request failed: {response.status_code}")
        try:
            candidates = response.json().get("candidates", [])
            text = candidates[0]["content"]["parts"][0].get("text", "")
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("unexpected Gemini response") from exc
        if not text:
            raise GeminiError("empty Gemini response")
        return text


class GeminiReportGenerator(ReportGenerator):
    name = "gemini"

    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str = "gemini-3.5-flash-lite",
    ):
        self._http = http
        self._model = model

    async def generate(
        self,
        facts,
        language: str = "en",
        api_key: str = "",
    ) -> str:
        from app.domain.models import ReportFacts

        if not isinstance(facts, ReportFacts):
            raise TypeError("facts must be ReportFacts")
        if not api_key:
            raise GeminiError("missing Gemini API key")
        payload = {
            "period": facts.period,
            "start": facts.start.isoformat(),
            "end": facts.end.isoformat(),
            "total": str(facts.total),
            "count": facts.count,
            "categories": [
                {"category": item.category, "total": str(item.total), "count": item.count}
                for item in facts.by_category
            ],
            "largest": None
            if facts.largest is None
            else {
                "amount": str(facts.largest.amount),
                "merchant": facts.largest.merchant,
                "category": facts.largest.category,
            },
        }
        prompt = (
            "Write a concise, friendly spending report using only these numbers. "
            "Do not add or calculate new totals. Include 1-3 observations and 1-3 concrete "
            f"savings suggestions. Language: {language}. JSON data:\n{json.dumps(payload, ensure_ascii=False)}"
        )
        request = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        text = await self._generate(request, api_key)
        return text

    async def _generate(self, request: dict, api_key: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent"
        )
        response = await self._http.post(
            url,
            headers={"x-goog-api-key": api_key},
            json=request,
        )
        if response.status_code >= 400:
            raise GeminiError(f"Gemini report request failed: {response.status_code}")
        try:
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("unexpected Gemini report response") from exc
        return text.strip()


class GeminiKeyValidator:
    name = "gemini"

    def __init__(
        self,
        http: httpx.AsyncClient,
        model: str = "gemini-3.5-flash-lite",
    ):
        self._http = http
        self._model = model

    async def validate(self, api_key: str) -> None:
        payload = {
            "contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}],
            "generationConfig": {"temperature": 0},
        }
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._model}:generateContent"
        )
        response = await self._http.post(
            url,
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
        if response.status_code >= 400:
            raise GeminiError("Gemini key rejected")
