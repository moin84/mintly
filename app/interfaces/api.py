from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html import escape

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.application.use_cases import (
    ProcessVoiceUseCase,
    ReportUseCase,
    TranscriberRouter,
)
from app.config import Settings
from app.domain.models import UserConnection
from app.infrastructure.db import SqliteStore
from app.infrastructure.google_oauth import GoogleOAuth
from app.infrastructure.providers.cloudflare import CloudflareTranscriber
from app.infrastructure.providers.gemini import (
    GeminiExtractor,
    GeminiKeyValidator,
    GeminiReportGenerator,
    GeminiTranscriber,
)
from app.infrastructure.providers.groq import GroqTranscriber
from app.infrastructure.providers.nemotron import NemotronTranscriber
from app.infrastructure.sheets import GoogleSheetsRepository
from app.infrastructure.telegram import TelegramClient


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


_SPREADSHEET_ID = re.compile(r"/spreadsheets/d/([A-Za-z0-9-_]+)")


def spreadsheet_id_from(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"[A-Za-z0-9-_]{20,}", value):
        return value
    match = _SPREADSHEET_ID.search(value)
    if not match:
        raise ValueError("invalid Google Sheet URL")
    return match.group(1)


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title>"
        "<style>body{font-family:system-ui;max-width:42rem;margin:2rem auto;padding:0 1rem;line-height:1.5}"
        "input,button{font:inherit;padding:.6rem;margin:.25rem 0;width:100%;box-sizing:border-box}"
        ".err{color:#b00020}.ok{color:#0a5}</style></head><body>"
        f"<h1>{escape(title)}</h1>{body}</body></html>"
    )


def _setup_page(
    settings: Settings,
    token: str,
    *,
    has_google: bool,
    oauth_configured: bool,
    connected: bool = False,
    error: str = "",
) -> HTMLResponse:
    if connected:
        return _page("Connected", "<p class='ok'>Your Google Sheet and Gemini key are connected. "
                     "Return to Telegram and send a voice note.</p>")
    if error:
        error_html = f"<p class='err'>{escape(error)}</p>"
    else:
        error_html = ""
    google_button = ""
    form = ""
    if has_google:
        form = (
            "<form method='post' action='/setup/"
            f"{escape(token, quote=True)}'>"
            "<label>Google Sheet URL or ID<input name='spreadsheet_url' required "
            "placeholder='https://docs.google.com/spreadsheets/d/...'></label>"
            "<label>Gemini API key<input type='password' name='gemini_key' required "
            "autocomplete='off' placeholder='Create a key in Google AI Studio'></label>"
            "<button type='submit'>Verify and save</button></form>"
        )
    elif oauth_configured:
        google_button = (
            "<form action='/auth/google' method='get'>"
            f"<input type='hidden' name='token' value={escape(token, quote=True)}>"
            "<button>Connect Google Sheet</button></form>"
        )
    else:
        error_html += "<p class='err'>Google OAuth is not configured. Set MINTLY_GOOGLE_CLIENT_ID and SECRET.</p>"
    return _page(
        "Connect Mintly",
        error_html
        + "<p>Mintly uses your own Google Sheet and your own Gemini key. Nobody else's data is shared.</p>"
        + google_button
        + form
        + "<p style='font-size:.9rem;color:#555'>The setup link expires in 15 minutes and can be used once.</p>",
    )


def _lifespan(client: httpx.AsyncClient, owned: bool):
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if owned:
            await client.aclose()

    return lifespan


def create_app(
    settings: Settings,
    *,
    store: SqliteStore | None = None,
    telegram: TelegramClient | None = None,
    process: ProcessVoiceUseCase | None = None,
    report: ReportUseCase | None = None,
    http: httpx.AsyncClient | None = None,
) -> FastAPI:
    owned_http = http is None
    client = http or httpx.AsyncClient(timeout=30)
    store = store or SqliteStore(settings.database_path, _vault(settings))
    telegram = telegram or TelegramClient(settings.telegram_bot_token, client)
    sheets = GoogleSheetsRepository(client, settings.google_client_id, settings.google_client_secret)
    oauth = (
        GoogleOAuth(
            settings.google_client_id,
            settings.google_client_secret,
            settings.google_redirect_uri or f"{settings.public_base_url}/auth/callback",
            client,
        )
        if settings.google_client_id and settings.google_client_secret
        else None
    )

    transcribers = {"gemini": GeminiTranscriber(client)}
    if settings.cloudflare_account_id and settings.cloudflare_api_token:
        transcribers["cloudflare"] = CloudflareTranscriber(
            settings.cloudflare_account_id,
            settings.cloudflare_api_token,
            client,
        )
    if settings.groq_api_key:
        transcribers["groq"] = GroqTranscriber(settings.groq_api_key, client)
    if settings.nemotron_api_key:
        transcribers["nemotron"] = NemotronTranscriber(settings.nemotron_api_key, client)

    order = [name for name in [settings.voice_transcriber, *settings.voice_fallbacks] if name in transcribers]
    router = TranscriberRouter(transcribers, order)
    extractor = GeminiExtractor(client)
    narrator = GeminiReportGenerator(client)

    if process is None:
        process = ProcessVoiceUseCase(
            router,
            extractor,
            sheets,
            store,
            SystemClock(),
            settings.default_currency,
        )
    if report is None:
        report = ReportUseCase(sheets, store, narrator, SystemClock())

    app = FastAPI(title="Mintly", lifespan=_lifespan(client, owned_http))
    app.state.settings = settings
    app.state.store = store
    app.state.telegram = telegram
    app.state.sheets = sheets
    app.state.oauth = oauth
    app.state.http = client
    app.state.process = process
    app.state.report = report
    app.state.owned_http = owned_http

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook")
    async def webhook(request: Request) -> dict[str, bool]:
        settings: Settings = app.state.settings
        if settings.webhook_secret:
            supplied = request.headers.get("x-telegram-bot-api-secret-token", "")
            if not _constant_equals(supplied, settings.webhook_secret):
                raise HTTPException(status_code=403, detail="invalid webhook secret")
        update = await request.json()
        await _handle_update(app, update)
        return {"ok": True}

    @app.get("/setup/{token}")
    async def setup_page(token: str, request: Request) -> HTMLResponse:
        settings: Settings = app.state.settings
        store: SqliteStore = app.state.store
        item = store.get_setup_token(token)
        if item is None:
            return _page("Setup expired", "<p>This link is invalid or expired. Send /start in Telegram for a new one.</p>")
        if item.google_refresh_token:
            return _setup_page(
                settings,
                token,
                has_google=True,
                oauth_configured=bool(
                    settings.google_client_id and settings.google_client_secret
                ),
            )
        return _setup_page(
            settings,
            token,
            has_google=False,
            oauth_configured=bool(
                settings.google_client_id and settings.google_client_secret
            ),
        )

    @app.get("/auth/google")
    async def auth_google(token: str) -> RedirectResponse:
        store: SqliteStore = app.state.store
        if app.state.oauth is None:
            raise HTTPException(status_code=400, detail="Google OAuth is not configured")
        if store.get_setup_token(token) is None:
            raise HTTPException(status_code=404, detail="invalid setup link")
        return RedirectResponse(app.state.oauth.authorization_url(token))

    @app.get("/auth/callback")
    async def auth_callback(code: str, state: str) -> RedirectResponse:
        store: SqliteStore = app.state.store
        if store.get_setup_token(state) is None:
            return RedirectResponse(f"/setup/{state}?error=invalid+link")
        oauth: GoogleOAuth = app.state.oauth
        try:
            tokens = await oauth.exchange_code(code)
            refresh = tokens.get("refresh_token")
            if not refresh:
                return RedirectResponse(f"/setup/{state}?error=Google+did+not+return+refresh+token")
            if not store.update_google_token(state, refresh):
                return RedirectResponse(f"/setup/{state}?error=invalid+link")
        except Exception:  # noqa: BLE001
            return RedirectResponse(f"/setup/{state}?error=Google+auth+failed")
        return RedirectResponse(f"/setup/{state}")

    @app.post("/setup/{token}")
    async def save_setup(token: str, request: Request) -> HTMLResponse:
        settings: Settings = app.state.settings
        store: SqliteStore = app.state.store
        form = await request.form()
        item = store.get_setup_token(token)
        if item is None or item.google_refresh_token is None:
            return _page("Setup expired", "<p>This link is invalid or expired. Send /start in Telegram for a new one.</p>")
        try:
            spreadsheet_id = spreadsheet_id_from(str(form.get("spreadsheet_url", "")))
            api_key = str(form.get("gemini_key", ""))
            if not spreadsheet_id or not api_key:
                raise ValueError("missing sheet URL or Gemini key")
            await app.state.sheets.verify_sheet(spreadsheet_id, item.google_refresh_token)
            await GeminiKeyValidator(app.state.http).validate(api_key)
        except Exception as exc:  # noqa: BLE001
            return _setup_page(
                settings,
                token,
                has_google=item.google_refresh_token is not None,
                oauth_configured=bool(
                    settings.google_client_id and settings.google_client_secret
                ),
                error=str(exc),
            )

        connection = UserConnection(
            chat_id=item.chat_id,
            user_id=item.user_id,
            spreadsheet_id=spreadsheet_id,
            google_refresh_token=item.google_refresh_token,
            gemini_api_key=api_key,
            voice_provider=settings.voice_transcriber,
            gemini_key_hint=api_key[-4:],
        )
        await store.save_connection(connection)
        store.consume_setup_token(token)
        return _setup_page(
            settings,
            token,
            has_google=True,
            oauth_configured=bool(
                settings.google_client_id and settings.google_client_secret
            ),
            connected=True,
        )

    return app


def _vault(settings: Settings):
    from app.infrastructure.vault import FernetVault

    return FernetVault(settings.encryption_key)


def _constant_equals(a: str, b: str) -> bool:
    import secrets

    return secrets.compare_digest(a, b)


async def _handle_update(app: FastAPI, update: dict) -> None:
    telegram: TelegramClient = app.state.telegram
    store: SqliteStore = app.state.store
    process: ProcessVoiceUseCase = app.state.process
    report: ReportUseCase = app.state.report

    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = int(chat.get("id", 0))
    user = message.get("from") or {}
    user_id = int(user.get("id", chat_id))
    text = message.get("text")
    voice = message.get("voice")

    if chat_id <= 0:
        return

    if text and text.startswith("/start"):
        await _send_setup_or_help(app, chat_id, user_id)
        return
    if text and text.startswith("/help"):
        await telegram.send_message(
            chat_id,
            "Send a voice note or text describing a purchase. /report week shows spending. "
            "/disconnect removes your saved sheet and key.",
        )
        return
    if text and text.startswith("/report"):
        period = text.split(maxsplit=1)[1].strip() if " " in text else "week"
        if period not in {"week", "month", "all"}:
            period = "week"
        outcome = await report.generate(chat_id, period)
        await telegram.send_message(chat_id, outcome.text)
        return
    if text and text.startswith("/disconnect"):
        await store.delete_connection(chat_id)
        await telegram.send_message(chat_id, "Disconnected. Your saved sheet and key were deleted from Mintly.")
        return
    if text and text.startswith("/setup"):
        await _send_setup_or_help(app, chat_id, user_id)
        return

    if voice is not None:
        file_id = voice.get("file_id")
        if not file_id:
            await telegram.send_message(chat_id, "Couldn't read that voice note. Try again.")
            return
        try:
            audio = await telegram.get_file(str(file_id))
        except Exception:  # noqa: BLE001
            await telegram.send_message(chat_id, "Couldn't download that voice note. Try again.")
            return
        outcome = await process.handle_audio(
            chat_id,
            user_id,
            update_id=int(update.get("update_id", 0)),
            audio=audio,
            filename="voice.ogg",
            content_type=voice.get("mime_type") or "audio/ogg",
        )
        if outcome.status == "needs_onboarding":
            await _send_setup_or_help(app, chat_id, user_id, outcome.message)
        else:
            await telegram.send_message(chat_id, outcome.message)
        return

    if text:
        outcome = await process.handle_text(
            chat_id,
            user_id,
            update_id=int(update.get("update_id", 0)),
            text=text,
        )
        if outcome.status == "needs_onboarding":
            await _send_setup_or_help(app, chat_id, user_id, outcome.message)
        else:
            await telegram.send_message(chat_id, outcome.message)


async def _send_setup_or_help(
    app: FastAPI,
    chat_id: int,
    user_id: int,
    message: str | None = None,
) -> None:
    settings: Settings = app.state.settings
    store: SqliteStore = app.state.store
    telegram: TelegramClient = app.state.telegram
    existing = await store.get_connection(chat_id)
    if existing is not None:
        await telegram.send_message(
            chat_id,
            message or "You're already connected. Send a voice note, /report week, or /disconnect.",
        )
        return
    token = store.create_token(chat_id, user_id, settings.setup_ttl_seconds)
    url = f"{settings.public_base_url}/setup/{token}"
    await telegram.send_message(
        chat_id,
        (message or "Connect your own Google Sheet and Gemini key.") + f"\n\n{url}",
    )
