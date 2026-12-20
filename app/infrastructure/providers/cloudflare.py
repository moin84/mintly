from __future__ import annotations

import logging

import httpx

from app.domain.models import ProviderError
from app.domain.ports import Transcriber

logger = logging.getLogger(__name__)


class CloudflareTranscriber(Transcriber):
    name = "cloudflare"

    def __init__(
        self,
        account_id: str,
        api_token: str,
        http: httpx.AsyncClient,
        model: str = "@cf/openai/whisper-large-v3-turbo",
    ):
        self._account_id = account_id
        self._api_token = api_token
        self._http = http
        self._model = model

    async def transcribe(
        self,
        audio: bytes,
        filename: str,
        content_type: str,
        api_key: str | None = None,
    ) -> str:
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}"
            f"/ai/run/{self._model}"
        )
        response = await self._http.post(
            url,
            headers={"Authorization": f"Bearer {self._api_token}"},
            content=audio,
        )
        if response.status_code >= 400:
            raise ProviderError(f"Cloudflare transcription failed: {response.status_code}")
        try:
            data = response.json()
            result = data.get("result", data)
            text = result.get("text") or result.get("transcription") or ""
        except (ValueError, AttributeError) as exc:
            raise ProviderError("unexpected Cloudflare response") from exc
        if not text.strip():
            raise ProviderError("empty Cloudflare transcript")
        return text.strip()
