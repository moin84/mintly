from __future__ import annotations

import base64

import httpx

from app.domain.models import ProviderError
from app.domain.ports import Transcriber


class NemotronTranscriber(Transcriber):
    name = "nemotron"

    def __init__(
        self,
        api_key: str,
        http: httpx.AsyncClient,
        model: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        base_url: str = "https://openrouter.ai/api/v1",
    ):
        self._api_key = api_key
        self._http = http
        self._model = model
        self._base_url = base_url.rstrip("/")

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        api_key: str | None = None,
    ) -> str:
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Transcribe this audio verbatim. Return only the transcript.",
                        },
                        {
                            "type": "audio_input",
                            "audio": {
                                "data": base64.b64encode(audio).decode(),
                                "format": (content_type or "audio/ogg").split("/")[-1],
                            },
                        },
                    ],
                }
            ],
            "temperature": 0,
        }
        response = await self._http.post(
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        if response.status_code >= 400:
            raise ProviderError(f"Nemotron transcription failed: {response.status_code}")
        try:
            data = response.json()
            message = data["choices"][0]["message"]["content"]
            if isinstance(message, list):
                text = "".join(
                    part.get("text", "")
                    for part in message
                    if isinstance(part, dict)
                )
            else:
                text = message
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("unexpected Nemotron response") from exc
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("empty Nemotron transcript")
        return text.strip()
