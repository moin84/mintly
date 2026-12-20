import httpx
import pytest

from app.infrastructure.providers.gemini import GeminiTranscriber


@pytest.mark.asyncio
async def test_gemini_transcriber_sends_user_key_and_returns_text() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(request.headers)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "hello world"}]}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        text = await GeminiTranscriber(http).transcribe(
            b"audio",
            "voice.ogg",
            "audio/ogg",
            api_key="user-key",
        )

    assert text == "hello world"
    assert seen_headers["x-goog-api-key"] == "user-key"
