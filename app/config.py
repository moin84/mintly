from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    encryption_key: str
    database_path: str = "data/mintly.db"
    public_base_url: str = "http://localhost:8000"
    webhook_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    groq_api_key: str = ""
    nemotron_api_key: str = ""
    default_currency: str = "USD"
    voice_transcriber: str = "gemini"
    voice_fallbacks: tuple[str, ...] = ("cloudflare", "groq", "nemotron")
    setup_ttl_seconds: int = 900

    @classmethod
    def from_env(cls) -> Settings:
        settings = cls(
            telegram_bot_token=os.environ.get("MINTLY_TELEGRAM_BOT_TOKEN", ""),
            encryption_key=os.environ.get("MINTLY_ENCRYPTION_KEY", ""),
            database_path=os.environ.get("MINTLY_DATABASE_PATH", "data/mintly.db"),
            public_base_url=os.environ.get("MINTLY_PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/"),
            webhook_secret=os.environ.get("MINTLY_WEBHOOK_SECRET", ""),
            google_client_id=os.environ.get("MINTLY_GOOGLE_CLIENT_ID", ""),
            google_client_secret=os.environ.get("MINTLY_GOOGLE_CLIENT_SECRET", ""),
            google_redirect_uri=os.environ.get(
                "MINTLY_GOOGLE_REDIRECT_URI",
                f"{os.environ.get('MINTLY_PUBLIC_BASE_URL', 'http://localhost:8000').rstrip('/')}/auth/callback",
            ),
            cloudflare_account_id=os.environ.get("MINTLY_CLOUDFLARE_ACCOUNT_ID", ""),
            cloudflare_api_token=os.environ.get("MINTLY_CLOUDFLARE_API_TOKEN", ""),
            groq_api_key=os.environ.get("MINTLY_GROQ_API_KEY", ""),
            nemotron_api_key=os.environ.get("MINTLY_NEMOTRON_API_KEY", ""),
            default_currency=os.environ.get("MINTLY_DEFAULT_CURRENCY", "USD"),
            voice_transcriber=os.environ.get("MINTLY_VOICE_TRANSCRIBER", "gemini"),
            voice_fallbacks=tuple(
                item
                for item in os.environ.get(
                    "MINTLY_VOICE_FALLBACKS", "cloudflare,groq,nemotron"
                ).split(",")
                if item
            ),
            setup_ttl_seconds=int(os.environ.get("MINTLY_SETUP_TTL_SECONDS", "900")),
        )
        if not settings.telegram_bot_token:
            raise ValueError("MINTLY_TELEGRAM_BOT_TOKEN is required")
        if not settings.encryption_key:
            raise ValueError("MINTLY_ENCRYPTION_KEY is required")
        return settings
