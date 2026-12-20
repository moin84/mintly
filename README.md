# Mintly

A Telegram expense bot: a user sends a voice note or text, the bot extracts an expense with
Gemini, and appends it to the user's own Google Sheet. Reports aggregate that sheet and use the
user's Gemini key to write a summary. Each user has an isolated sheet and isolated credentials.

The project is implemented as a clean-architecture MVP:

- `app/domain`: entities, value rules, and port interfaces (no framework/HTTP/SDK coupling).
- `app/application`: use cases for processing input, building reports, and provider routing.
- `app/infrastructure`: SQLite credential store, Google OAuth/Sheets, Telegram, Gemini,
  Cloudflare Whisper, Groq Whisper, and Nemotron adapters.
- `app/interfaces`: FastAPI webhook and self-serve setup pages.

## Quick start with Docker

1. Create `.env` from `.env.example` and set at least:
   - `MINTLY_TELEGRAM_BOT_TOKEN` from BotFather.
   - `MINTLY_ENCRYPTION_KEY`: run
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
   - `MINTLY_PUBLIC_BASE_URL`: public HTTPS URL of the bot (for setup links).
   - `MINTLY_WEBHOOK_SECRET`: long random string.
2. Configure Google OAuth in a Google Cloud project: enable the Sheets API, create a web OAuth
   client, add `MINTLY_GOOGLE_REDIRECT_URI` (`.../auth/callback`), and complete the consent
   screen. Google's verification/refresh-token rules apply.
3. Optional provider credentials for fallbacks: Cloudflare account/token, Groq key, Nemotron/
   OpenRouter key. Users supply their own Gemini key in the setup page.
4. Build and run:

   ```bash
   docker compose up --build
   ```

5. Register the webhook (replace values):

   ```bash
   curl -X POST "https://api.telegram.org/bot$MINTLY_TELEGRAM_BOT_TOKEN/setWebhook" \
     -d "url=$MINTLY_PUBLIC_BASE_URL/webhook" \
     -d "secret_token=$MINTLY_WEBHOOK_SECRET"
   ```

6. Send `/start` to the bot. The bot replies with a one-time setup link. Open it, connect the
   Google Sheet, and paste a Gemini API key created in Google AI Studio or the user's own Google
   Cloud project. The bot verifies the sheet and key, then stores encrypted credentials per
   Telegram chat.

Use HTTPS in production. Put Nginx (or another TLS proxy) in front; the app listens on
`0.0.0.0:8000` inside the container.

## Google OAuth setup (operator)

Mintly uses per-user Google OAuth, not a service account. The user signs in and authorizes the
app to access the one sheet they choose.

1. Create/select a Google Cloud project.
2. Enable the **Google Sheets API** (APIs & Services > Library).
3. Configure the OAuth consent screen (Google Auth Platform / APIs & Services > OAuth consent
   screen). Choose External for personal Gmail accounts or Internal for Google Workspace. Add the
   scope `https://www.googleapis.com/auth/spreadsheets` only. While in Testing, add every user's
   Google account as a test user. External production use may require Google verification; testing
   mode can also cause refresh tokens to expire (often after 7 days), so users may need to
   reconnect.
4. Create credentials > OAuth client ID > **Web application**. Add the exact redirect URI:
   `https://your-domain/auth/callback` (or `http://localhost:8000/auth/callback` only for local
   development; Telegram users need public HTTPS). Do not add a trailing slash or use http in
   production. Copy the client ID and secret.
5. Set these in `.env` and recreate the container:
   ```env
   MINTLY_PUBLIC_BASE_URL=https://your-domain
   MINTLY_GOOGLE_CLIENT_ID=your-client-id
   MINTLY_GOOGLE_CLIENT_SECRET=your-client-secret
   MINTLY_GOOGLE_REDIRECT_URI=https://your-domain/auth/callback
   ```
   `MINTLY_PUBLIC_BASE_URL` must be the public HTTPS origin. The app does not load `.env` for
   local `uvicorn` runs; export the variables or use your process manager's environment.
6. Ensure your reverse proxy routes `/auth/callback` and `/setup/` to the app. The included
   Nginx config does. Telegram must also be able to reach `/webhook` over HTTPS.
7. Send `/start` to the bot, open the setup link, click **Connect Google Sheet**, sign in, allow
   the Sheets permission, then return to the page. Paste the Google Sheet URL/ID and the user's
   Gemini API key, then verify/save. The sheet must be named `Expenses` and the user must have
   edit access.

If the callback says `redirect_uri_mismatch`, the URI in Google Console must exactly match
`MINTLY_GOOGLE_REDIRECT_URI`. If Google did not return a refresh token, retry the consent flow
(revoke prior access at `myaccount.google.com/permissions` if needed). If the sheet fails, check
the URL/ID and that the user can edit it.

## Provider choice

All four adapters are implemented:

- `gemini` — Gemini audio transcription with the user's Gemini key (default).
- `cloudflare` — Cloudflare Workers AI Whisper using a bot-side token.
- `groq` — Groq Whisper using a bot-side key.
- `nemotron` — Nemotron 3 Nano Omni via OpenRouter using a bot-side key.

Voice processing tries the user's configured provider first, then the configured fallback order.
Configure with:

```env
MINTLY_VOICE_TRANSCRIBER=gemini
MINTLY_VOICE_FALLBACKS=cloudflare,groq,nemotron
```

To compare providers on a real recording:

```bash
python scripts/benchmark_voice.py sample.ogg \
  --gemini-key "$GEMINI_KEY" \
  --cloudflare-account-id "$CF_ACCOUNT_ID" \
  --cloudflare-api-token "$CF_TOKEN" \
  --groq-api-key "$GROQ_KEY" \
  --nemotron-api-key "$NEMOTRON_KEY"
```

The script reports latency, transcript length, and failures. Choose the provider based on your
audio volume, quota, accuracy, and data terms. Free-tier limits change: Gemini's free project
limits, Cloudflare's 10,000 neurons/day, and Groq's 100 requests/day/2-hour audio cap should be
verified before launch. Gemini free-tier data may be used to improve products; paid does not.
Cloudflare Whisper documents zero data retention/no training; Groq states no training. Nemotron
free-endpoint terms and English-only support need review.

## Google Sheet

Create a sheet named `Expenses` with these columns in this order (the app appends/read by header):

`timestamp, update_id, chat_id, user_id, amount, currency, merchant, description, purchase_date, category, confidence, raw_text, status`

The user owns the sheet. Mintly uses that user's Google OAuth refresh token and only the spreadsheet
selected during setup. There is no shared ledger.

## Run tests / lint

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m ruff check app tests
```

The tests cover expense parsing, report calculations, provider fallback, idempotent update
handling, credential round-trips, setup tokens, webhook secrets, and setup persistence.

## Docker / production notes

- `Dockerfile` runs as a non-root user and persists SQLite at `/app/data`.
- `docker-compose.yml` mounts a named volume. For multiple replicas, move SQLite to PostgreSQL
  and make setup/state shared; the current single-instance design assumes one container.
- Production TLS: terminate at Nginx/Alb/Cloudflare, keep the webhook secret, restrict the setup
  page, and back up the database.
- `deploy/nginx/mintly.conf` is a complete Nginx server block for
  `mintly-moin84.duckdns.org`, expecting the certificate at
  `/etc/letsencrypt/live/mintly-moin84.duckdns.org/`. Before the first certificate exists, use
  a temporary HTTP-only proxy and run `certbot --nginx -d mintly-moin84.duckdns.org`; then install
  the full config. Replace the hostname and cert paths if you use a different domain or an IP
  certificate.
- The local implementation encrypts secrets with Fernet using `MINTLY_ENCRYPTION_KEY`. For
- Scheduled reports, inline edit/confirm callbacks, and multi-instance coordination are documented
  as next steps; this MVP processes each message immediately and logs expenses without a pending
  confirmation step.

## Security notes

- Telegram webhook secret is verified when configured.
- Setup tokens are single-use-ish, chat-bound, hashed at rest, and short-lived. The Google OAuth
  callback is bound by token state.
- Gemini keys and Google refresh tokens are encrypted at rest with Fernet in this MVP. Never log
  them; the code avoids logging request bodies, keys, and transcripts.
- Each user's Google Sheet and Gemini key are separate. The app resolves credentials per chat and
  does not use one user's key for another.
- The operator can still access decrypted data in the running server; Fernet/KMS protect storage,
  not a compromised server or a malicious operator. Use KMS, least privilege, audit logging, and
  a clear trust boundary for a strict threat model.
- Free-tier providers may have different data-use terms. Check before sending personal audio.
