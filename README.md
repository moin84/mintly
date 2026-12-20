# Mintly

> Voice in. Expenses in your own Google Sheet. Reports in plain text.

Mintly is a Telegram expense bot. A user sends a voice note or short text; the bot extracts the
purchase with Gemini and appends it to that user's own Google Sheet. `/report` reads only that
sheet, computes totals and categories in code, and optionally asks Gemini to add observations and
savings suggestions. Each user has their own Google Sheet and their own Gemini API key—no shared
ledger, no shared model key.

**Stack:** Python · FastAPI · Google Sheets API · Gemini · Docker · Nginx · SQLite · optional
Cloudflare, Groq, and Nemotron providers

Current build: self-serve per-user Google OAuth + secure Gemini key setup, provider fallback
routing, readable reports, Docker/EC2/Nginx/Certbot deployment, and 29 tests. It is an MVP, not
a production-hardened multi-tenant service. See [Current limitations](#current-limitations)
before public or commercial use.

## Why it's different

| Capability | Mintly approach |
|---|---|
| Data ownership | Each user connects their own Google Sheet; no central ledger |
| Model keys | Each user adds their own Gemini key; bot does not share one key |
| Report math | Totals/categories are computed in code, not by the language model |
| Output | Plain-text reports, with JSON normalized or a template fallback |
| Onboarding | Self-serve Google OAuth + one-time HTTPS page for the Gemini key |
| Isolation | Credentials and sheet mapping are per Telegram chat; encrypted at rest |

## What works today

- Voice or text expense capture with structured extraction and validation.
- Per-user Google Sheets via OAuth; one `Expenses` tab per user.
- Per-user Gemini key setup through a one-time HTTPS page; encrypted at rest.
- `/report`, `/report week`, `/report month`, `/report all`.
- Readable reports, including a template fallback for zero/short/JSON responses.
- Optional STT fallbacks: Cloudflare Whisper, Groq Whisper, Nemotron via OpenRouter.
- Docker/EC2/Nginx/Certbot deployment path, SQLite persistence, webhook secret verification.
- 29 tests covering parsing, reports, provider fallback, serial dates, idempotency, credentials,
  setup tokens, and webhook secrets.

## What is not there yet

| Area | Status |
|---|---|
| Scheduled reports | Not implemented |
| Inline Confirm/Edit/undo | Not implemented; expenses are logged immediately |
| Natural-language Q&A | Not implemented; use `/report` |
| Per-user allowlist | Not implemented; the bot is open to anyone who finds the username |
| AWS KMS/Secrets Manager | Documented upgrade; current code uses Fernet |
| Multi-instance/shared state | Not implemented; SQLite single container, PostgreSQL for scale |
| Multi-currency conversion | Not implemented; reports sum recorded amounts |

## Documentation map

| Document | What it covers |
|---|---|
| [User guide](docs/user-guide.md) | Onboarding, daily use, commands, privacy, troubleshooting |
| [Architecture](docs/architecture.md) | Layers, flows, data model, providers, security, tests |
| [Server deployment](docs/deployment.md) | Full EC2/VPS runbook, `.env`, Nginx/Certbot, webhook, backups |
| [Troubleshooting](docs/troubleshooting.md) | Common errors and diagnostic commands |
| [Build plan](PLAN.md) | Original design/roadmap, including planned features not yet built |

## How it works

```
Telegram user
    |  voice / text / command
    v
Telegram Bot API
    |  HTTPS webhook + secret
    v
Nginx (TLS / reverse proxy)
    |
    v
FastAPI bot (Docker/EC2)
    |-- Google OAuth: per-user refresh token -> that user's spreadsheet
    |-- Gemini: per-user API key -> gemini-3.5-flash-lite
    |-- Optional STT: Cloudflare / Groq / Nemotron
    |-- SQLite: chat_id -> sheet + encrypted credentials + idempotency
    `-- Reply to user
```

Onboarding: `/start` or `/setup` → one-time HTTPS page → Google OAuth → verify the `Expenses`
tab → paste/test a Gemini key → store encrypted credentials.

Expense flow: transcribe (voice) or use text → extract/validate → append to the user's sheet →
reply. Reports: read the user's sheet → compute facts → optionally ask Gemini for narrative →
send plain text. Zero expenses, short output, or JSON responses fall back to a readable template.

## Try it locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'

cp .env.example .env
# edit .env: Telegram token, Fernet key, public URL, webhook secret,
# Google OAuth client ID/secret/redirect URI

docker compose up --build
# or: uvicorn app.main:app --reload --port 8000
```

Register the webhook when the app is reachable:

```bash
curl -X POST "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${MINTLY_PUBLIC_BASE_URL}/webhook" \
  --data-urlencode "secret_token=${MINTLY_WEBHOOK_SECRET}"
```

Local development needs a public HTTPS URL for Telegram webhooks; use a tunnel or test server.
Docker Compose binds the app to `127.0.0.1:8000` on the host; do not expose 8000 publicly.

## Deploy in production

Full runbook: [docs/deployment.md](docs/deployment.md).

1. Prepare Ubuntu LTS with 1–2 GB RAM; allow SSH, HTTP 80, HTTPS 443; do not expose 8000.
2. Point DNS (or a DuckDNS subdomain) at the server. DuckDNS is DNS-only; Nginx/Certbot provide TLS.
3. Install Docker/Compose and copy the project to `/opt/mintly`.
4. Create `.env` with the Telegram token, generated Fernet key, public HTTPS URL, webhook secret,
   Google OAuth credentials, and optional provider keys. Back up the Fernet key with the database.
5. `docker compose up -d --build`, then check `/health`.
6. Configure Google OAuth: Sheets API, consent screen, Web client, exact redirect URI, and
   publish/verify if the bot is for strangers.
7. Put Nginx in front, request a certificate, install the full HTTPS config, reload, and test.
8. Register the Telegram webhook and verify `getWebhookInfo`.
9. Test from a second Telegram account: onboarding, a purchase, `/report week`, and isolation.
10. Back up the SQLite volume and encryption key; monitor health, logs, quota/429s, and renewals.

See [deployment.md](docs/deployment.md) for the full runbook, AWS/EC2 notes, backups, updates,
and troubleshooting.

## Google Sheet

Create a sheet named `Expenses` with these columns in this order. The app handles ISO dates or
Google serial date numbers:

```text
timestamp, update_id, chat_id, user_id, amount, currency, merchant, description, purchase_date, category, confidence, raw_text, status
```

The user owns the sheet. Mintly uses that user's OAuth refresh token and only the spreadsheet
selected during setup. Malformed rows are skipped with a warning; the `Expenses` tab must exist.
See [troubleshooting.md](docs/troubleshooting.md) for `Unable to parse range`.

## Reports

Use `/report` (default week), `/report week`, `/report month`, or `/report all`.

- Current week: Monday through today.
- Month: first of the month through today.
- All: 1970 through today.

Reports sum amounts without currency conversion; mixed currencies can mislead. With expenses
present, Gemini adds observations/suggestions from computed facts. Zero expenses or very short
/JSON output falls back to a readable template. Natural-language questions are not implemented;
use `/report`.

## Providers

| Provider | Role | Credential |
|---|---|---|
| Gemini | Audio transcription, extraction, summarization | User's Gemini API key |
| Cloudflare Workers AI Whisper | STT fallback | Bot-side API token |
| Groq Whisper | STT fallback | Bot-side API key |
| Nemotron 3 Nano Omni via OpenRouter | Audio transcription experiment | Bot-side API key |

Configure the primary/fallback order:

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
Nemotron free-endpoint terms and English-only support need review.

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
- Secrets are encrypted at rest with Fernet using `MINTLY_ENCRYPTION_KEY`. AWS KMS is a documented
  production upgrade, not the current code path.
- Production TLS: terminate at Nginx/Alb/Cloudflare, keep the webhook secret, restrict the setup
  page, and back up the database and encryption key.
- `deploy/nginx/mintly.conf` is a complete server block for the example DuckDNS host, including
  HTTP-80 ACME challenges and HTTPS. Replace the hostname/cert paths for your deployment.
- Current build has no scheduled reports, inline confirm/edit flows, or natural-language Q&A.
  It writes expenses immediately and has no per-user allowlist.

## Security notes / trust boundary

- Webhook secret is verified when configured.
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

## Repository layout

```
app/
  domain/         entities, rules, ports
  application/    use cases, report facts/fallback
  infrastructure/ DB, Google, Telegram, Gemini/STT adapters, vault
  interfaces/     FastAPI webhook/setup
deploy/           Nginx config and systemd/assets
docs/             user guide, architecture, deployment, troubleshooting
tests/            pytest suite
scripts/          provider benchmark
```

## Documentation

- [User guide](docs/user-guide.md)
- [Architecture](docs/architecture.md)
- [Server deployment](docs/deployment.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Build plan](PLAN.md) — original design/roadmap, including planned features not yet built.