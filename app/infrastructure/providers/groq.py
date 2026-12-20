from __future__ import annotations

import httpx

from app.domain.models import ProviderError
from app.domain.ports import Transcriber


class GroqTranscriber(Transcriber):
    name = "groq"

    def __init__(
        self,
        api_key: str,
        http: httpx.AsyncClient,
        model: str = "whisper-large-v3-turbo",
    ):
        self._api_key = api_key
        self._http = http
        self._model = model

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        api_key: str | None = None,
    ) -> str:
        response = await self._http.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            files={"file": (filename or "audio.ogg", audio, content_type or "audio/ogg")},
            data={"model": self._model, "response_format": "json"},
        )
        if response.status_code >= 400:
            raise ProviderError(f"Groq transcription failed: {response.status_code}")
        try:
            text = response.json().get("text", "")
        except ValueError as exc:
            raise ProviderError("unexpected Groq response") from exc
        if not text.strip():
            raise ProviderError("empty Groq transcript")
        return text.strip()
