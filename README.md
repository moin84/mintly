# Mintly

Mintly is a Telegram expense bot. A user sends a voice note or text; the bot extracts the
purchase with Gemini and appends it to that user's own Google Sheet. `/report` reads only that
sheet, computes totals/categories in code, and optionally asks Gemini to add observations and
savings suggestions. Each user has their own Google Sheet and their own Gemini API key; there is
no shared ledger or shared model key.

Current build: FastAPI webhook, self-serve per-user Google OAuth + secure Gemini key setup,
SQLite credential store, Gemini/Cloudflare/Groq/Nemotron adapters, Docker/EC2/Nginx/Certbot
deployment, and 29 tests. It is an MVP, not a production-hardened multi-tenant service. See
[Current limitations](#current-limitations) before public/commercial use.

## Documentation map

- [User guide](docs/user-guide.md) — what to do as a Mintly user.
- [Architecture](docs/architecture.md) — layers, flows, data model, providers, security, tests.
- [Server deployment](docs/deployment.md) — full EC2/VPS runbook, `.env`, Nginx/Certbot, webhook,
  backups, updates, AWS notes.
- [Troubleshooting](docs/troubleshooting.md) — common errors and commands.
- [Build plan](PLAN.md) — original design/roadmap; it includes planned items that are not yet
  implemented. Treat this README and `docs/` as the current behavior.

## Quick start (local development)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'

cp .env.example .env
# edit .env: Telegram token, generated Fernet key, public URL, webhook secret,
# and Google OAuth client ID/secret/redirect URI

docker compose up --build
# or, without Docker:
uvicorn app.main:app --reload --port 8000
```

Register the webhook when the app is reachable:

```bash
curl -X POST "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${MINTLY_PUBLIC_BASE_URL}/webhook" \
  --data-urlencode "secret_token=${MINTLY_WEBHOOK_SECRET}"
```

Local development needs a public HTTPS URL for Telegram webhooks; use a tunnel or a test server.
The app container binds `127.0.0.1:8000` on the host in Docker Compose, so Nginx/proxy should
forward to it. Do not expose 8000 publicly.

## Server deployment (production), step by step

For the full runbook, including AWS/EC2 notes, backups, updates, and troubleshooting, see
[deployment.md](docs/deployment.md).

1. **Prepare the server.** Use Ubuntu LTS (22.04/24.04) with 1–2 GB RAM; 2 GB is more comfortable
   for builds. Allow SSH from your admin address, HTTP 80, and HTTPS 443. Do not expose 8000.
2. **DNS.** Point your domain (or a DuckDNS subdomain) at the server/public IP. DuckDNS is
   DNS-only; it does not provide HTTPS. Verify with `dig +short YOUR_DOMAIN`.
3. **Install Docker/Compose.** Install Docker and the Compose plugin using the official method.
   Copy the project to `/opt/mintly` (or another path) and ensure the deploy user can read it.
4. **Create `.env`.** Set the Telegram token, a generated Fernet key, public HTTPS base URL, and a
   long webhook secret. Add Google OAuth client ID/secret/redirect URI and optional provider
   credentials. Back up the Fernet key with the database. See
   [deployment.md](docs/deployment.md#2-create-and-configure-env) for the full reference.
5. **Build/start:**
   ```bash
   docker compose up -d --build
   docker compose ps
   curl http://127.0.0.1:8000/health
   ```
6. **Google OAuth.** Enable the Sheets API, configure the OAuth consent screen, create a Web
   application client, add the exact redirect URI `https://YOUR_DOMAIN/auth/callback`, and set
   the client ID/secret in `.env`. For public users, publish/verify the app as Google requires;
   Testing mode only allows added test users.
7. **Nginx/TLS.** Put Nginx in front of `127.0.0.1:8000`. Request the certificate with a temporary
   HTTP-only config/webroot, then install the full HTTPS config from `deploy/nginx/mintly.conf`
   (replace the example hostname/cert paths). Validate with `nginx -t`, reload, and test
   `https://YOUR_DOMAIN/health`. Ensure renewal reloads Nginx.
8. **Telegram webhook.** With the token/secret loaded, call `setWebhook` for
   `https://YOUR_DOMAIN/webhook` and check `getWebhookInfo`. Use a secret token and ensure only
   one bot poller/webhook exists.
9. **Test end to end.** Use a second Telegram account: `/start`, complete Google OAuth and Gemini
   key setup, send a text/voice purchase, check the user's `Expenses` tab, run `/report week`,
   test `/disconnect`, and verify isolation with another sheet/key.
10. **Operate.** Back up the SQLite volume and `MINTLY_ENCRYPTION_KEY`; monitor `/health`, logs,
    webhook errors, quota/429s, and certificate expiry. Update with `docker compose up -d --build`.
    See [deployment.md](docs/deployment.md) and [troubleshooting.md](docs/troubleshooting.md).

The current example deployment uses `mintly-moin84.duckdns.org` and `3.110.42.180`; replace those
values with your own domain/IP. DuckDNS is DNS-only and does not provide HTTPS by itself.

## Google OAuth (operator summary)

Mintly uses per-user Google OAuth, not a shared service-account ledger.

1. Create/select a Google Cloud project and enable the Google Sheets API.
2. Configure the OAuth consent screen. Add the scope
   `https://www.googleapis.com/auth/spreadsheets` only. In Testing mode, add every user as a test
   user; public/production use may require Google verification and can have refresh-token expiry.
3. Create a Web application OAuth client and add the exact redirect URI
   `https://YOUR_DOMAIN/auth/callback`.
4. Put the client ID/secret in `.env` and recreate the container.
5. Ensure Nginx routes `/auth/callback` and `/setup/` to the app.

Users sign in, allow the Sheets permission, choose/paste their sheet, and add their own Gemini key.
The bot verifies the sheet/tab and key, then stores encrypted credentials against the Telegram
chat. If the callback says `redirect_uri_mismatch`, the Console URI must match exactly. If Google
did not return a refresh token, retry consent after revoking prior access.

## Providers

All four adapters are implemented:

- `gemini` — Gemini audio transcription and text extraction/summarization with the user's key
  (default).
- `cloudflare` — Cloudflare Workers AI Whisper using a bot-side token.
- `groq` — Groq Whisper using a bot-side key.
- `nemotron` — Nemotron 3 Nano Omni via OpenRouter using a bot-side key.

Voice processing tries the user's configured provider first, then the configured fallback order.
Configure with:

```env
MINTLY_VOICE_TRANSCRIBER=gemini
MINTLY_VOICE_FALLBACKS=cloudflare,groq,nemotron
```

Compare providers on a real recording:

```bash
python scripts/benchmark_voice.py sample.ogg \
  --gemini-key "$GEMINI_KEY" \
  --cloudflare-account-id "$CF_ACCOUNT_ID" \
  --cloudflare-api-token "$CF_TOKEN" \
  --groq-api-key "$GROQ_KEY" \
  --nemotron-api-key "$NEMOTRON_KEY"
```

Free-tier limits and data terms change. Gemini free data may be used to improve products; paid
does not. Cloudflare Whisper documents zero retention/no training; Groq states no training.
Nemotron free-endpoint terms and English-only support need review. Verify current limits.

## Google Sheet

Create a sheet named `Expenses` with these columns in this order. The app appends/reads by header
and handles ISO dates or Google serial date numbers:

```text
timestamp, update_id, chat_id, user_id, amount, currency, merchant, description, purchase_date, category, confidence, raw_text, status
```

The user owns the sheet. Mintly uses that user's Google OAuth refresh token and only the
spreadsheet selected during setup. There is no central ledger. Malformed rows are skipped with a
warning; the `Expenses` tab must exist. See [troubleshooting.md](docs/troubleshooting.md) if
appends return `Unable to parse range`.

## Reports

Use `/report` (default week), `/report week`, `/report month`, or `/report all`. The current week
is Monday through today; `month` is the first of the month through today; `all` is broad.

The app computes totals/categories in code. With expenses present, Gemini adds observations and
savings suggestions from those facts. Zero-expense reports and very short/JSON responses fall back
to a readable template. Reports sum amounts without currency conversion; mixed currencies can
produce misleading totals. Natural-language questions are not implemented in this build; use
`/report`.

## Run tests / lint

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m ruff check app tests
```

There are 29 tests covering parsing, reports/JSON normalization, provider fallback, serial dates,
idempotent updates, credential round-trips, setup tokens, webhook secrets, and setup persistence.

## Docker / production notes

- `Dockerfile` runs as a non-root user and persists SQLite at `/app/data`.
- `docker-compose.yml` mounts a named volume and binds the app to `127.0.0.1:8000` on the host;
  Nginx proxies it. Do not expose 8000 publicly.
- The current implementation encrypts secrets with Fernet using `MINTLY_ENCRYPTION_KEY`. AWS KMS
  is a documented production upgrade, not the current code path.
- Production TLS: terminate at Nginx/Alb/Cloudflare, keep the webhook secret, restrict the setup
  page, and back up the database and encryption key.
- `deploy/nginx/mintly.conf` is a complete server block for the example DuckDNS host, including
  HTTP-80 ACME challenges and HTTPS. Replace the hostname/cert paths for your deployment.
- The current build has no scheduled reports, inline confirm/edit flows, or natural-language Q&A.
  It writes expenses immediately and has no per-user allowlist.

## Security notes / trust boundary

- Telegram webhook secret is verified when configured.
- Setup tokens are random, chat-bound, hashed at rest, short-lived, and consumed on final save.
- Google OAuth uses a state bound to the setup token and requests only the Sheets scope.
- Gemini keys and Google refresh tokens are encrypted at rest with Fernet in this MVP. Never log
  them; the code avoids logging request bodies, keys, and transcripts.
- Each user's Google Sheet and Gemini key are separate. The app resolves credentials per chat and
  does not use one user's key for another.
- The operator can still access decrypted data in the running server. Fernet/KMS protect storage,
  not a compromised server or a malicious operator. Use KMS, least privilege, audit logging, and a
  clear trust boundary for a strict threat model.
- Google permissions remain the outer boundary: users can share/deny access to their sheets.
- Free-tier providers may have different data-use terms. Check before sending personal audio.

## Current limitations

Not implemented in this build:

- Scheduled reports.
- Inline confirmation/edit/undo flows.
- Natural-language question answering.
- Per-user allowlists (the bot is open to anyone who finds the username).
- AWS KMS/Secrets Manager integration (uses Fernet in code).
- Multi-instance/shared state (SQLite single container); PostgreSQL for scale.
- Multi-currency conversion.

Planned/possible: scheduled reports, confirm/edit, Q&A intents, allowlists, PostgreSQL, KMS,
richer analytics, and production provider benchmarks.

## License

Proprietary / All Rights Reserved. Copyright (c) 2026 Moin. All rights reserved.

No permission is granted to use, copy, modify, merge, publish, distribute, sublicense, and/or
sell copies of this software, or to use accompanying marks/designs, without prior written
permission from the copyright holder. See [LICENSE](LICENSE).

This license covers original code only; third-party components, APIs, data, and assets remain
subject to their own licenses and terms. This is not legal advice; consult a lawyer for
commercial use.

## Documentation

- [User guide](docs/user-guide.md)
- [Architecture](docs/architecture.md)
- [Server deployment](docs/deployment.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Build plan](PLAN.md) — original design/roadmap, including planned features not yet built.
