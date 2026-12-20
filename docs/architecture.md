# Mintly architecture

Mintly is a Telegram webhook service that writes expenses to each user's own Google Sheet and
generates reports from that sheet. It uses a clean layered design so domain rules and use cases
do not depend on FastAPI, Google, or Gemini details.

## High-level flow

```
Telegram user
    |  voice note / text / command
    v
Telegram Bot API
    |  HTTPS webhook (secret token)
    v
Nginx (TLS, reverse proxy)
    |
    v
FastAPI bot (Docker/EC2)
    |-- Telegram API: download voice, send replies
    |-- Google OAuth: per-user refresh token -> user's spreadsheet
    |-- Gemini API: per-user API key -> gemini-3.5-flash-lite
    |-- Optional STT providers: Cloudflare Whisper, Groq Whisper, Nemotron
    |-- Private SQLite DB: chat_id -> sheet + encrypted tokens/keys + idempotency
    `-- Reply to user

Onboarding
    /start or /setup -> setup page
      -> Google OAuth consent -> select/verify sheet
      -> one-time HTTPS page -> paste/test Gemini key
      -> encrypt and store credentials
      -> confirm

/report [week|month|all]
    |
    v
Read the user's spreadsheet with their OAuth token
    |
    v
Compute totals/categories/largest expense in code
    |
    +--> zero expenses or short response: readable template
    +--> otherwise: Gemini narrative using only the computed facts
    |
    v
Send plain-text Telegram message
```

## Layers

- `app/domain`: `Expense`, `ExtractionResult`, `ReportFacts`, enums, parsing/validation, and
  port protocols. No HTTP or SDK imports.
- `app/application`: use cases for processing voice/text, building reports, and provider routing.
  This layer owns business rules such as idempotency, report periods, template fallback, and
  readable-report normalization.
- `app/infrastructure`: SQLite store/encryption, Google OAuth/Sheets, Telegram, Gemini,
  Cloudflare/Groq/Nemotron adapters, and the Fernet vault.
- `app/interfaces`: FastAPI app, webhook, health, and setup pages.

## Onboarding flow

1. User sends `/start` or `/setup` while not connected.
2. Bot creates a setup token (random, chat-bound, hashed, short-lived) and sends a link.
3. `/auth/google` starts Google OAuth with the minimal Sheets scope and a state bound to the setup
   token.
4. `/auth/callback` exchanges the code for a refresh token and stores it encrypted against the
   setup token.
5. The user pastes a Gemini API key into the HTTPS setup page. The bot validates it with a minimal
   Gemini request, then requires the spreadsheet to contain an `Expenses` tab.
6. On successful verification, the bot stores the Google refresh token and Gemini key encrypted,
   records the spreadsheet ID, and consumes the setup token.

The current build uses Fernet with `MINTLY_ENCRYPTION_KEY`, not AWS KMS. Production KMS is a
documented upgrade, not the current implementation.

## Request flows

### Voice/text expense

1. Telegram delivers an update to `/webhook`; the secret token is checked when configured.
2. `ProcessVoiceUseCase` marks the update ID processed. Duplicate updates return a duplicate
   message without writing again.
3. It loads the connection for the chat. If missing, it asks for onboarding.
4. Voice is downloaded and sent to the selected transcriber. Text goes directly to extraction.
5. Gemini returns structured expense data. The app validates amounts, currencies, dates, and
   categories; non-expenses and clarifications are handled without writing rows.
6. Each expense is appended to the user's spreadsheet with Telegram IDs, timestamp, confidence,
   raw text, and status. The update is not released on success; on failure it is released so a
   retry is safe.

The current build writes expenses immediately. It does not have inline Confirm/Edit actions.

### Report

1. `/report`, `/report week`, `/report month`, or `/report all` loads the user's sheet using their
   OAuth token.
2. `build_report_facts` filters rows by period and computes totals, category sums/counts, and the
   largest expense in code.
3. If there are zero expenses, or the model returns a very short/JSON response, the app uses a
   readable template. Otherwise Gemini writes observations/suggestions from the computed facts.
4. `normalize_report_text` converts a JSON-shaped model response into headings/bullets when needed.
5. The result is sent as plain text.

Report periods:

- `week`: Monday through today.
- `month`: first of the month through today.
- `all`: 1970-01-01 through today.

Reports sum amounts without currency conversion. Mixed currencies can produce misleading totals.

## Data stores

### User Google Sheet

One sheet per Telegram user, with a tab named `Expenses`. Columns:

`timestamp, update_id, chat_id, user_id, amount, currency, merchant, description, purchase_date, category, confidence, raw_text, status`

The app reads/writes by header positions and appends rows. It handles both ISO dates and Google
Sheets serial date numbers. Malformed rows are skipped with a warning; this is why a report can
show zero transactions even when the sheet contains rows.

### Private SQLite database

Stored at `/app/data/mintly.db` in the container (named volume in Docker Compose). It contains:

- `connections`: chat/user IDs, spreadsheet ID, encrypted Google refresh token, encrypted Gemini
  key, key hint, voice provider, timestamps.
- `processed_updates`: chat/update ID uniqueness for webhook retries.
- `setup_tokens`: hashed setup token, chat/user, optional encrypted Google refresh token,
  expiry, and use marker.

Secrets are encrypted with Fernet using `MINTLY_ENCRYPTION_KEY`. The key is a server secret; if it
is lost, stored credentials cannot be decrypted and users must reconnect. Backups must include
the database and the encryption key, with appropriate protection.

## Provider architecture

`TranscriberRouter` tries the user's configured provider first, then the configured fallback
order. The default is Gemini with the user's key. Cloudflare, Groq, and Nemotron use bot-side
credentials. If all fail, the bot returns a service-unavailable message; text input still goes to
extraction.

| Provider | Role | Credential | Notes |
|---|---|---|---|
| Gemini | Audio transcription and text extraction/summarization | User's Gemini API key | Default; per-user key |
| Cloudflare Workers AI Whisper | STT fallback | Bot-side API token | High free audio volume; STT only |
| Groq Whisper | STT fallback | Bot-side API key | Fast; low free request/audio caps |
| Nemotron 3 Nano Omni via OpenRouter | Audio transcription experiment | Bot-side API key | Free endpoint, English-only per docs, data/accuracy review needed |

Free-tier limits and data terms change. Gemini free data may be used to improve products; paid
does not. Cloudflare Whisper documents zero retention/no training; Groq states no training.
Nemotron free-endpoint terms and English-only support need review. Verify current limits before
relying on a provider.

## Security and trust

- Webhook secret is verified when configured.
- Setup tokens are random, chat-bound, hashed at rest, short-lived, and consumed on final save.
- Google OAuth uses a state bound to the setup token and requests only the Sheets scope.
- User secrets are encrypted at rest; decrypted values are used per request and avoided in logs.
- Per-user isolation is enforced by resolving the spreadsheet/key from the current chat. There is
  no shared ledger or shared Gemini key.
- The operator can still access decrypted data in the running server. Fernet/KMS protect storage,
  not a compromised server or a malicious operator. For a strict "nobody" promise, use KMS, least
  privilege, audit logging, and a different trust boundary.
- Google permissions remain the outer boundary: users can share/deny access to their sheets.
- Prompt injection is mitigated by treating transcripts as data, using structured output/validation,
  and never letting the model write directly to Sheets.

## Current limitations / roadmap

Not implemented in this build:

- Scheduled reports.
- Inline confirmation/edit/undo flows.
- Natural-language question answering; use `/report`.
- Per-user allowlists (the bot is open to anyone who finds the username).
- AWS KMS/Secrets Manager integration (uses Fernet in code).
- Multi-instance/shared state (SQLite single container); PostgreSQL for scale.
- Multi-currency conversion.

Planned/possible: scheduled reports, confirm/edit, Q&A intents, allowlists, PostgreSQL,
KMS, richer analytics, provider benchmarks in production.

## Testing

The suite covers domain parsing, report calculations/JSON normalization, provider fallback,
serial-date parsing, idempotent updates, credential round-trips, setup tokens, webhook secrets,
and setup persistence. Run:

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m ruff check app tests
```

There are 29 tests. Docker builds and the container health endpoint are also part of deployment
verification.
