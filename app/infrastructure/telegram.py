from __future__ import annotations

import httpx


class TelegramError(Exception):
    pass


class TelegramClient:
    def __init__(self, token: str, http: httpx.AsyncClient | None = None):
        self._token = token
        self._http = http or httpx.AsyncClient(timeout=20)
        self._owns_http = http is None

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def get_file(self, file_id: str) -> bytes:
        response = await self._http.get(
            f"https://api.telegram.org/bot{self._token}/getFile",
            params={"file_id": file_id},
        )
        payload = response.json()
        if not payload.get("ok"):
            raise TelegramError(payload.get("description", "getFile failed"))
        file_path = payload["result"]["file_path"]
        download = await self._http.get(
            f"https://api.telegram.org/file/bot{self._token}/{file_path}"
        )
        if download.status_code >= 400 or not download.content:
            raise TelegramError("could not download Telegram file")
        return download.content

    async def send_message(self, chat_id: int, text: str) -> None:
        response = await self._http.post(
            f"https://api.telegram.org/bot{self._token}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000]},
        )
        payload = response.json()
        if not payload.get("ok"):
            raise TelegramError(payload.get("description", "sendMessage failed"))
