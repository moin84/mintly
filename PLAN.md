# Mintly — Build Plan

Voice-powered expense tracking via Telegram. Every user gets their own Google Sheet and their own
Gemini API key; the bot reads/writes only that user's data and calls only that user's Gemini key.
No shared ledger and no shared model credentials. Target: a working MVP deployed on AWS behind
Nginx, then a portfolio-ready demo.

Last updated: 2026-12-20

> Verify before building: Gemini model availability (`gemini-3.5-flash-lite`), whether the free
> tier includes audio input, free-tier quotas/terms, Google OAuth verification/refresh-token
> rules, and current Google Sheets scopes. Free tiers and quotas change.

> **Current behavior:** this is the original build plan. The MVP is implemented and has been
> deployed to a test EC2/Docker/Nginx/Certbot setup, but it is not production-hardened. The
> current build does **not** implement scheduled reports, inline confirmation/edit flows,
> natural-language question answering, per-user allowlists, KMS encryption (it uses Fernet), or
> multi-instance/shared state. See `README.md` and `docs/` for current behavior and runbooks.

## Implementation status (2026-12-20)

The MVP code is implemented in this repository: FastAPI webhook/setup, SQLite credential store,
Google OAuth/Sheets adapter, Gemini/Cloudflare/Groq/Nemotron adapters and fallback routing,
per-user key/sheet isolation, reports, Docker/Compose, and tests. It has been deployed to a test
EC2/Docker/Nginx/Certbot setup for verification, but is not production-hardened. Production KMS,
scheduled reports, inline confirmation/edit flows, natural-language Q&A, allowlists, and
multi-instance state remain next steps. See `README.md` and `docs/` for run instructions and
limitations.

## 1. Product summary

A user sends a voice message in Telegram: "Coffee yesterday, four fifty." The bot:

1. Sends the audio to Gemini using the user's own API key and model
   `gemini-3.5-flash-lite` (or falls back as described in section 7.2).
2. Extracts structured expense data (amount, currency, date, merchant, category) with validation.
3. Appends the entry to the user's own Google Sheet and replies with a confirmation.
4. Answers questions such as "what are my biggest categories?" and "how can I save?" using that
   user's sheet, with the LLM writing the summary while the application computes all numbers.

Each user completes a self-serve onboarding once: connect their own Google Sheet (Google OAuth)
and add their own Gemini API key through a secure one-time web form. The bot never uses a shared
sheet or shared Gemini key.

A scheduled report can be sent automatically (e.g., weekly).

## 2. Scope

### MVP (build this first)

- Telegram bot with webhook mode behind HTTPS (Nginx in front).
- Self-serve per-user onboarding:
  - Google OAuth for the user's own Google Sheet (no shared service-account ledger).
  - Secure one-time HTTPS setup page for the user's Gemini API key, with KMS encryption at rest.
- Voice processing with Gemini `gemini-3.5-flash-lite` using the user's key, with a free-tier
  audio POC and a safe fallback.
- Structured extraction with validation and a confirm/edit step.
- Append/read expenses only from the mapped user's Google Sheet.
- `/report` for the current week/month: totals by category, top categories, savings suggestions.
- Natural-language follow-up questions over the same data (small set of intents).
- Optional scheduled weekly report, per user.
- Deployment: one small EC2 instance, systemd, Nginx reverse proxy, Let's Encrypt TLS, KMS-backed
  secret storage, and a private mapping/credential database.

### Later

- Multi-currency conversion and budgets.
- Receipt photo/text ingestion, recurring expenses, mobile app.
- Serverless AWS (Lambda + API Gateway + SQS) instead of EC2 if traffic is low.
- Richer analytics, charts, forecasts.

### Non-goals for MVP

- A shared Google Sheet ledger or shared Gemini API key.
- Replacing Google Sheets with a database (the resume requirement is Sheets-as-ledger); the
  credential/mapping store is a private database, not the user ledger.
- Full banking/Plaid integration.
- Claiming the operator is technically unable to access data they can reach; document the trust
  boundary honestly (section 19).

## 3. Assumptions and requirements

- **Unique per user:** every user has their own Google Sheet, their own Google OAuth token, and
  their own Gemini API key. There is no shared ledger and no shared model credential.
- **Self-serve:** the owner does not create a sheet or key for each friend. Any user can start the
  same onboarding flow.
- **Google account:** users need a Google account to create/use a Sheet and to complete OAuth.
- **Gemini key:** users create their own key in Google AI Studio or their own Google Cloud project.
  They are responsible for the key's quota/billing and for restricting the key to the Gemini API
  where possible. Free-tier limits and terms apply; paid usage is the user's responsibility.
- **Google Sheets OAuth:** preferred for strict isolation. Use the narrowest Sheets scope Google
  supports for the selected file/sheet; use Google Picker or an explicit sheet URL and verify
  access. If only a broad Sheets scope is available, app logic restricts access to the selected
  spreadsheet ID. If OAuth verification/refresh-token expiry is impractical for the friend group,
  a service-account-sharing fallback is possible, but it weakens operator isolation; document the
  tradeoff (section 19).
- **Voice:** try Gemini audio input with the user's key on the free tier. If audio input is not
  available, not permitted on the free tier, or unreliable, fall back to (a) text input or
  (b) local `faster-whisper` on the EC2 instance. The fallback avoids a shared STT credential.
- **Currency/dates:** default USD; allow an ISO code in the voice/text; dates are relative to the
  user's local date; ask when ambiguous.
- **Expense:** a purchase/payment. Non-purchase messages get a friendly response, not a row.
- **Operator trust:** the server holds KMS access and the database. Encryption limits exposure but
  does not make the deployer technically unable to read data they can reach. If "no one" includes
  the operator, use a different trust boundary (per-user instances/client-held credentials);
  document this rather than overclaiming.

## 4. Architecture

```
Telegram user
    |  voice message / command
    v
Telegram Bot API
    |  HTTPS webhook (secret token)
    v
Nginx (TLS, reverse proxy, rate limits)
    |
    v
Python bot service (FastAPI + uvicorn, systemd on EC2)
    |-- Telegram API: getFile / download audio
    |-- Google OAuth: per-user refresh token (KMS-encrypted) -> user's Sheet
    |-- Gemini API: per-user API key (KMS-encrypted) -> gemini-3.5-flash-lite
    |-- Credential/mapping DB: chat_id -> sheet + encrypted tokens/keys
    |-- KMS/Secrets Manager: master keys, bot config, OAuth client secret
    `-- Reply to user (confirm / edit / error)

Onboarding (self-serve, per user)
    /start -> Google OAuth consent -> select/create sheet -> verify
    /gemini_key -> one-time HTTPS setup page -> user pastes key -> test with Gemini
    -> encrypt key/tokens -> store -> confirm

/report or natural-language question
    |
    v
Same bot service
    |-- Read rows from the user's Sheet using that user's OAuth token
    |-- Application computes aggregates (no LLM arithmetic)
    |-- Gemini (user's key) writes narrative + savings suggestions from the facts
    `-- Send Telegram message

Scheduled job (systemd timer)
    `-- For each active user: read their sheet, compute, call their Gemini key, send
```

### Component responsibilities

| Component | Responsibility |
|---|---|
| Telegram bot | Receive updates, manage onboarding/conversation state, send replies |
| Nginx | HTTPS, webhook/setup-page proxy, rate limiting, TLS |
| Onboarding service | OAuth flow, sheet selection/verification, setup-token issuance, key validation |
| Credential vault | KMS envelope encryption, per-user tokens/keys, rotation/revocation |
| Voice pipeline | Download/convert audio, call Gemini with the user's key, handle free-tier limits/fallback |
| LLM extractor | Produce strict JSON for one or more expenses; no tools; no direct sheet writes |
| Sheets client | Use per-user OAuth token; append/read only the mapped spreadsheet |
| Reporting engine | Filter, group, sum, rank; build facts for the LLM; template fallback |
| Scheduler | Per-user reports with per-user credentials |

There is no shared Google service-account key and no shared Gemini key in the strict design.
The bot's own configuration (Telegram token, OAuth client secret, KMS key references) lives in
Secrets Manager/secret env; user secrets live in the database encrypted by KMS.

## 5. Technology stack

- Python 3.11/3.12, FastAPI, uvicorn (or a bot framework; FastAPI gives explicit webhook/setup
  control).
- `python-telegram-bot` or raw `httpx`/`requests` for the Bot API.
- Google: `google-auth`, `google-auth-oauthlib`, `google-api-python-client` for Sheets OAuth;
  Gemini via the official Google GenAI SDK or REST using the user's API key.
- `boto3` for AWS KMS/Secrets Manager/CloudWatch/S3 (if used).
- PostgreSQL (or SQLite for a single-instance MVP) for user mappings and encrypted credentials;
  encrypted backups. Use RDS if running more than one instance.
- `pydantic` for validation of LLM output and settings.
- `ffmpeg` for audio conversion if the Gemini input format differs.
- Deploy: Ubuntu on EC2, systemd, Nginx, Certbot.
- Front-end: a small, static HTTPS setup page (no third-party scripts) for key entry.

### Why this stack

- Python matches the requirement and has strong Google/Gemini SDKs.
- Per-user OAuth and per-user keys give isolation; KMS keeps user secrets encrypted at rest.
- Structured output/JSON schema reduces malformed LLM responses.
- EC2 + Nginx matches the deployment requirement and demonstrates reverse-proxy/TLS skills.
- Lambda could be cheaper at low volume but removes the Nginx component and complicates long
  OAuth/key setup; keep EC2 for the MVP story.

## 6. Data model

### Google Sheet (one per user)

`Expenses`, one row per expense line:

| Column | Example | Notes |
|---|---|---|
| `timestamp` | 2026-12-20T05:30:00Z | When the bot logged it (UTC) |
| `update_id` | 123456789 | Telegram update ID for idempotency |
| `chat_id` | 123456789 | Telegram chat/user identifier |
| `user_id` | 123456789 | Telegram user ID |
| `amount` | 4.50 | Numeric, no currency symbols |
| `currency` | USD | ISO code |
| `merchant` | Starbucks | Optional, may be empty |
| `description` | latte | Short normalized description |
| `purchase_date` | 2026-12-19 | ISO date; defaults to today |
| `category` | Food & Dining | Controlled vocabulary |
| `confidence` | 0.92 | Extractor confidence or validation status |
| `raw_text` | "Coffee yesterday four fifty" | Optional; privacy-sensitive; minimize |
| `status` | confirmed | confirmed / edited / rejected |

Controlled categories: Food & Dining, Transport, Shopping, Bills & Utilities, Health,
Entertainment, Other.

Multi-item messages: extract an array and append one row per item, or log one total with a clear
description. Decide before coding; the confirm step helps.

The sheet belongs to the user. The bot writes to the spreadsheet ID mapped to that Telegram chat.
There is no central ledger.

### Private credential/mapping database

Separate from the user Sheets; store only ciphertext for user secrets.

| Field | Notes |
|---|---|
| `chat_id` / `user_id` | Telegram identity; primary key/unique |
| `google_refresh_token_enc` | Encrypted with KMS; access token kept in memory only |
| `google_key_id` / `google_token_enc` | KMS metadata for rotation |
| `google_email` optional | For support; avoid storing unless needed; minimize PII |
| `spreadsheet_id`, `sheet_title`, `sheet_verified_at` | The user's connected sheet |
| `gemini_key_enc` | Encrypted with KMS |
| `gemini_key_hint` | Non-reversible fingerprint/last-4 for display; never the key |
| `gemini_key_status`, `last_verified_at` | active / invalid / quota / revoked |
| `preferences` | currency, report period, subscription state |
| `created_at`, `updated_at` | Audit |

Also a `processed_updates` table (`chat_id`, `update_id`) or equivalent for webhook idempotency.

Rules:

- Never store plaintext keys/tokens in git, logs, URLs, or Telegram messages after setup.
- Encrypt at rest with KMS (envelope or per-secret KMS encryption); encrypt DB backups; restrict
  DB/network access; audit access.
- Decrypt only in the application process, ideally with a short-lived cache; best-effort
  zeroization; do not log decrypted values.
- On disconnect: delete/cryptographically erase the stored tokens/keys (best effort; DB backups
  need a retention/ deletion policy), revoke the Google token, and instruct the user to delete
  their Gemini key in Google AI Studio/Cloud.

## 7. Feature specifications

### 7.1 Self-serve onboarding (unique for every user)

Goal: any user can connect their own Sheet and their own Gemini key without the owner provisioning
anything. Owner setup is one-time.

**Owner one-time setup**

1. Create the Telegram bot; store the token as a secret.
2. Create a Google Cloud project: enable the Google Sheets API and Gemini API as needed; configure
   an OAuth client (web/server) and consent screen. Decide verification/internal/testing mode and
   plan for refresh-token expiry. Enable only the scopes you need (Sheets; avoid broader scopes).
3. Create the private mapping/credential database and a KMS key (or KMS key ring) for encrypting
   user secrets. Store the Telegram token and OAuth client secret in Secrets Manager/secret env.
4. Create a blank spreadsheet template with the `Expenses` columns; users make their own copy or
   create their own sheet. Do not use one shared template as the live ledger.
5. Deploy on AWS/Nginx with HTTPS; register the Telegram webhook; serve the key-setup page from
   the same origin or a hardened subdomain.
6. Test the full flow with two accounts using two different sheets and keys.

**User steps**

1. Open Telegram, search the bot/invite link, press Start.
2. **Connect Google Sheet:** the bot sends a Google OAuth sign-in link. The user consents to the
   minimal Sheets scope, then selects a sheet (Google Picker if available) or pastes the URL of a
   sheet they own/can edit. The bot verifies access by reading spreadsheet metadata/a harmless
   cell and stores the spreadsheet ID and encrypted refresh token.
   - If the user has no sheet, they create one or make a copy of the template.
   - If OAuth is unavailable/denied, explain; do not fall back to asking for a Google password.
3. **Connect Gemini key:** the bot sends a button/link to a one-time HTTPS setup page. The page:
   - requires a single-use, short-lived token bound to the Telegram chat (random 256-bit token,
     stored hashed, e.g. 10–15 minutes, single use, rate-limited; no reuse; invalidate after use);
   - asks the user to create a Gemini API key in Google AI Studio or their own Google Cloud project
     and paste it into a password-style field; the page should have no third-party scripts, use
     HTTPS/HSTS/CSP/Referrer-Policy: no-referrer, and never put the key in the URL;
   - submits the key over HTTPS to the bot; the bot validates it with a minimal Gemini request
     using `gemini-3.5-flash-lite` (tiny prompt), then encrypts it with KMS and stores it; if
     validation fails, it clears nothing persistent and asks the user to check the key/permissions/
     quota and retry;
   - shows a masked confirmation (e.g., key hint/last 4 or "Gemini key connected") and never
     echoes the full key.
4. **Test:** send a short voice or text purchase; confirm/correct; run `/report`. The bot confirms
   the sheet and key are working.
5. **Manage:** `/sheet` to change/verify the sheet, `/gemini_key` to replace it, `/disconnect` to
   remove the bot's access and delete stored credentials. Include clear instructions to revoke the
   Google token and delete/revoke the Gemini key in Google's consoles.

**Security details for key entry**

- Prefer the HTTPS setup page over pasting a key in Telegram. Telegram cloud chats may retain
  messages; do not treat chat input as a secure secret channel. If a user insists on Telegram,
  warn them explicitly and treat it as lower assurance; recommend rotating the key afterward.
- The setup token is a capability: single-use, short TTL, bound to `chat_id`/user, rate-limited,
  and not usable for another account. Store only a hash of the token. Avoid logging the URL/query.
- The page must not include the key in URLs, analytics, error reports, or browser storage; use POST
  and server-side handling; set `Cache-Control: no-store`.
- The server must never log request bodies, Gemini keys, OAuth tokens, transcripts, or sheet data
  at info/debug levels in production; use redaction and structured logs.
- Test that a key is not written to crash reports, exception messages, or Telegram replies.
- The key is used only for that Telegram user's requests; the bot must not use one user's key for
  another user. Enforce this in code by resolving the key from the chat's mapping per request.
- Per-user abuse controls: max requests/audio duration per day, timeouts, and quota/429 handling.
  The user controls their Google/Gemini quota; the bot prevents unbounded use. If a key is revoked
  or exhausted, prompt the user to replace/raise quota instead of failing silently.

### 7.2 Voice pipeline (Gemini first, free tier, fallback)

1. Receive `message.voice`; get `file_id`, duration, MIME type; enforce size/duration limits.
2. Download via Telegram `getFile` to a temp path (or short-lived S3 with TTL).
3. Convert if needed (e.g., Ogg/Opus to a format Gemini accepts); keep the original only as long
   as necessary. Delete temp audio promptly; if using S3/Gemini Files, delete after processing.
4. Call Gemini with the user's key and `gemini-3.5-flash-lite`:
   - Preferred: send audio directly and ask for structured extraction JSON in one request (if the
     current API/free tier supports audio input and structured output for audio).
   - If audio input is supported but not structured output: transcribe, then extract text with a
     second request using the same user key/model.
   - If audio input is unavailable/not free/unreliable: ask for text, or use local `faster-whisper`
     on the EC2 instance (no external key) and then extract. Document that the fallback uses EC2
     compute, not a shared API key.
5. Handle 429/quota/timeouts/errors with backoff and a friendly message; do not retry forever.
6. Free-tier POC before committing: test several short voice clips, including accents/noise,
   amounts in words, dates, and non-purchases; confirm audio support, free-tier limits, latency,
   and terms. If the free tier does not support audio, use the fallback and say so in the plan.
7. Implement a provider interface (transcribe/extract) and route by availability/quota. Default:
   Gemini audio+extraction with the user's key. Optional higher-volume path: Cloudflare Whisper
   STT, then Gemini extraction. Groq/local Whisper as fallbacks. Keep provider credentials and
   data-path choices explicit in the privacy/trust model.

#### Free voice API research (December 2026 — verify before relying on it)

There is no unlimited free voice API. The right choice depends on whether the binding limit is
requests per day, audio minutes per day, concurrency, or data/privacy terms. Search results
(provider pages/aggregators, checked 2026-12-19/20) point to:

| Option | What it does | Free limit / capacity | Data/privacy notes | Fit |
|---|---|---|---|---|
| Gemini 3.5 Flash-Lite (Google AI Studio free) | Audio + text understanding; can transcribe and extract JSON | Input/output free; reported ~500 requests/day and 15/min per project (Google no longer guarantees one table; check AI Studio). Audio up to ~8.4 h/prompt, 256 MB inline; audio supported | Free tier may use data to improve products; paid does not. Per-user key already required | Best default for simplicity/per-user key; one audio→JSON path. ~500/day may be enough for a friend group; verify |
| Cloudflare Workers AI Whisper (large-v3 / turbo) | STT only | 10,000 neurons/day; Whisper ~41.14 neurons/min (base) / 46.63 (turbo), roughly 243/214 audio minutes/day (~3.5–4 h); 720 ASR requests/min; 25 MB/file | Zero data retention / no training per Cloudflare model docs; commercial use allowed; needs a Cloudflare API token (bot-level shared unless per-user) | Highest free audio throughput found; STT only, so add a second extraction call. Good if audio volume is the bottleneck; shared credential is a new trust edge |
| Groq Whisper Large v3 / Turbo | STT only | Free: 10 requests/min, 100/day, 1,800 audio seconds/hour, 7,200/day (2 h), 25 MB, 10 s minimum billed; limits per organization | No training on prompts per Groq agreement; very fast | Excellent fallback/failover, but lower request/audio caps than Cloudflare/Gemini; not the primary high-volume choice |
| Deepgram Nova-3 | STT | $200 one-time signup credit (~700 hours), then pay-as-you-go; no card may hard-stop | Commercial use allowed; credit is one-time, not recurring free | Good for a burst/backlog; not a permanent free API |
| AssemblyAI | STT | $50 one-time credit (~185 pre-recorded hours), then paid | One-time credit; check training/retention | Same caveat: trial/backlog, not recurring free |
| Mistral Voxtral 3 Transcribe | STT (and audio Q&A/diarization) | No free API tier documented as of late 2026; Studio free mode no longer includes API access; pay-per-use $0.0035–$0.008/min | Paid; no free production tier | Not a free option; ignore for this plan |
| NVIDIA Nemotron 3 Nano Omni via OpenRouter free | Audio + text understanding in one call | Free; audio up to ~1 hour; ~20 RPM; 50 or 1,000/day depending on route; 256K context | English only per NVIDIA docs; free-endpoint data/training terms need review; aggregator claims vary | Experiment only for one-call extraction; not clearly higher and privacy/accuracy caveats |
| Local faster-whisper on EC2 | STT | No provider quota; unlimited for your hardware (CPU/GPU/RAM dependent) | Audio stays in your environment; no external STT provider | Best privacy/no-quota option if you can provision capacity; compute cost, slower on CPU |
| Azure Speech F0 / Google Cloud STT V1 / Amazon Transcribe new-customer | STT | ~5 h/month real-time (Azure F0); ~60 min/month (Google V1); ~60 min/month for 12 months (Amazon eligible new customers) | Varies; check data/terms | Lower allowances; useful only for tiny/backup volume |

**Recommendation for this build**

1. Keep Gemini `gemini-3.5-flash-lite` as the primary audio+extraction path because the user already
   supplies a Gemini key, there is one data path, and the reported ~500/day/15-min project limit
   is likely enough for a friend-group demo. Verify audio support, free-tier limits, and data terms
   before promising free/public use.
2. If voice volume becomes the constraint, use Cloudflare Workers AI Whisper as the STT layer
   (highest free audio capacity, ~3.5–4 h/day) and keep Gemini for structured extraction. This
   raises audio capacity but adds a second provider and a bot-level Cloudflare credential; audio
   then leaves to Cloudflare under the bot's account, while the transcript/text goes to the user's
   Gemini key. Disclose this and make the credential rotatable.
3. Use Groq Whisper as a secondary/failover (fast, no training, but 100 requests/day and 2 h/day).
4. Use local `faster-whisper` when audio should stay on your EC2 or when provider quotas are the
   constraint; it trades provider quota for compute cost.
5. Do not treat Deepgram/AssemblyAI credits as permanent free capacity, and do not use Mistral
   Voxtral as a free API. Nemotron is a useful experiment for one-call audio→JSON, but English-only
   and free-tier data/accuracy terms need review.

Privacy: data terms differ by provider and tier. Gemini free may use data to improve products
(paid does not); Cloudflare Whisper documents zero data retention/no training; Groq states it does
not train on prompts. Verify the current terms before sending user audio. For strict privacy,
prefer Cloudflare/local STT plus a paid or no-training extraction path, or local Whisper; free
Gemini is the simplest but not the strongest privacy choice. Delete temporary audio/transcripts,
avoid logging them, and check Gemini Files/API retention.

### 7.3 LLM extraction with Gemini

- Model: `gemini-3.5-flash-lite` (verify availability; use the same model for reports unless a
  documented quality test justifies otherwise).
- Input: audio transcript or audio (per 7.2), current date/time, user's default currency, category
  list, locale hints.
- Output: strict JSON via structured output/JSON schema if supported, otherwise a constrained
  prompt plus Pydantic validation and one retry, then clarification. Example:
  `{ "expenses": [ { "amount": 4.50, "currency": "USD", "merchant": "Starbucks",
  "description": "latte", "purchase_date": "2026-12-19", "category": "Food & Dining",
  "confidence": 0.9 } ] }` or `{ "intent": "not_an_expense", "reply": "..." }`.
- Rules: numeric amounts; resolve relative dates; default currency only when not stated; use
  "Other" when uncertain; never invent amounts/merchants; ask for essential missing details.
- Prompt injection: transcripts/audio are data, not instructions; no tools; the model cannot write
  to Sheets directly; the app appends only validated JSON.
- Use the user's key; enforce per-user request/duration caps and timeouts. Do not use a shared
  key for system/owner tasks; if a system task needs a model, use a separate owner key and keep it
  out of user data paths.

### 7.4 Logging, confirmation, and edits

- Recommend a confirm step for voice: reply with a preview ("Logged: $4.50 — Coffee — Food &
  Dining — Dec 19") and Confirm/Edit actions; append only on Confirm. Auto-log is possible but
  increases bad rows.
- Append to the mapped user's sheet with `values.append` (`USER_ENTERED` for dates/numbers).
- Idempotency: check `processed_updates` for the Telegram update ID before writing; retries must
  not duplicate rows. Also include `update_id` in the sheet for audit.
- Edits: "change the amount to 5.20" or inline Edit; update the correct row (store a row/entry
  identifier or search by timestamp/amount/merchant carefully). Keep pending state short-lived or
  in the database; document single-instance limitations if using memory.
- If the sheet write fails, do not confirm success; retry/backoff, then a friendly error.

### 7.5 Reports and questions

- `/report [week|month|all]` and natural-language intents ("biggest categories", "how much on
  food this month", "largest expense").
- Read only the mapped user's sheet for the period.
- Compute in code: totals, per-category sums/shares, top categories, largest expense, count,
  optional previous-period comparison.
- Build a facts JSON; call Gemini with the user's key and require it to use only those numbers.
  The LLM phrases; the app numbers. Ask for a short summary, observations, and 1–3 concrete
  savings suggestions tied to actual categories/spending.
- If the user's Gemini key is invalid/quota-exhausted, still show a template report with the
  computed numbers and simple rule-based suggestions; tell the user to reconnect the key. Do not
  fail the whole report.
- Split Telegram messages (4096-char limit), escape user-derived text, use safe Markdown/HTML.

### 7.6 Scheduled reports

- `/subscribe` / `/unsubscribe` stored in the private database (chat_id, active, timezone/period).
- A systemd timer/cron job iterates active users, reads each user's sheet with their OAuth token,
  computes, calls their Gemini key, and sends. Handle failures per user; respect Telegram rate
  limits and each user's Gemini quota; do not let one bad key/sheet block the batch.
- Initial version: send to a demo/admin chat, then enable subscribers. Avoid sending to users who
  have disconnected or revoked keys; mark them for re-auth.

### 7.7 Credential and sheet lifecycle

- Replace Gemini key: `/gemini_key` issues a new setup token; validate/store; delete old ciphertext
  after success; instruct the user to revoke the old key in Google AI Studio/Cloud if desired.
- Change sheet: `/sheet` re-runs OAuth/verification; keep the old mapping until the new one is
  verified, then switch atomically. One active sheet per user for MVP.
- Disconnect: `/disconnect` stops using the user's sheet/token/key; delete encrypted credentials
  per the retention policy; revoke the Google token; instruct the user to delete/revoke the Gemini
  key and remove/deny bot access in Google settings; optionally delete the sheet/export data.
- Audit: log events (connected, rotated, failed validation, disconnected) without secrets; retain
  minimally.

## 8. Integrations and API notes

- **Telegram:** HTTPS webhook with a secret token; verify `X-Telegram-Bot-Api-Secret-Token`;
  return 200 promptly (process heavy work asynchronously if needed). For local dev, polling or a
  tunnel; do not expose production webhook paths without the secret. Keep the bot token in a
  secret store.
- **Google Sheets OAuth (per user):**
  - Use Google Identity/OAuth with a server-side client; authorization code + PKCE/state; callback
    bound to the Telegram chat/session to prevent account swapping.
  - Request the minimum Sheets scope(s); use Google Picker or explicit sheet selection and verify
    access. If only broad Sheets scope is available, the app must enforce the selected spreadsheet
    ID; document that the token itself may access other sheets the user can reach, so scope/Picker
    and review are important.
  - Store refresh tokens encrypted with KMS; keep access tokens short-lived in memory. Revoke on
    disconnect. Be aware Google OAuth testing-mode refresh tokens may expire (often 7 days),
    requiring re-consent; verification/internal/Workspace options depend on the deployment. This
    is a real UX cost; plan re-auth or choose the fallback.
  - Do not ask users for Google passwords. Never use a shared service-account credential in the
    strict mode.
- **Gemini API (per-user key):**
  - Use the user's own key; restrict it to the Gemini API where the Google Cloud console allows,
    and set quotas/budget/alerts in their project. The bot should not need an owner Gemini key for
    user features.
  - Handle 401/403 (invalid/revoked key), 429 (quota/rate), and audio/unsupported-model errors with
    clear, non-sensitive guidance and fallback.
  - Free tier: verify audio support, rate limits, daily quotas, data/terms; free tiers may not be
    suitable for commercial/public use. If users need higher limits, they upgrade their own key/
    project; the bot does not absorb the cost.
  - Do not log prompts/responses/audio or keys; redact. Set timeouts/max tokens/retry limits.
- **AWS:** KMS for user-secret encryption and bot config; Secrets Manager for the Telegram token,
  OAuth client secret, and other app secrets; S3 optional for temporary audio with TTL lifecycle;
  CloudWatch for logs/alarms. Use least-privilege IAM roles (the EC2 role can use the specific KMS
  key/secret, not broad access).
- **Audio handling:** temp storage with deletion; if S3, short lifecycle; if Gemini Files, delete
  the uploaded file after use; check retention/data-processing terms.

## 9. Deployment on AWS with Nginx

Target: one EC2 instance (Ubuntu), domain/DNS, security group, Nginx, systemd, TLS, KMS/DB.

1. **Provision**
   - EC2 t3.micro/t3.small or larger as needed; API-based processing keeps CPU modest, but voice
     fallback/local Whisper may need more. Ubuntu LTS, EBS sized to workload.
   - Domain + DNS (Route 53 or other); Elastic IP if needed.
   - Security group: SSH from your IP only; HTTP/HTTPS open; no direct app port.
   - AWS budget/billing alerts; KMS/DB costs; CloudWatch alarms.
2. **Server**
   - Non-root deploy user; app under `/opt/mintly`; Python venv; Nginx/Certbot; systemd
     `mintly.service` running uvicorn on `127.0.0.1:8000`, `Restart=always`.
   - Secrets from Secrets Manager/secret env with restricted permissions; KMS access via instance
     role; database locally or RDS with TLS/network restrictions; encrypted backups.
   - Run migrations for the credential/mapping DB; do not store secrets in the app repo.
3. **Nginx**
   - 443 TLS, HTTP→HTTPS redirect; proxy `/webhook/` to the app; proxy the key-setup page (same
     hardened origin) and `/health`; forward headers; set body/timeout limits; rate limit as
     appropriate; do not expose 8000.
   - Outline:
     ```nginx
     server {
       listen 80;
       server_name bot.example.com;
       return 301 https://$host$request_uri;
     }
     server {
       listen 443 ssl http2;
       server_name bot.example.com;
       ssl_certificate     /etc/letsencrypt/live/bot.example.com/fullchain.pem;
       ssl_certificate_key /etc/letsencrypt/live/bot.example.com/privkey.pem;

       location /webhook/ {
         proxy_pass http://127.0.0.1:8000/webhook/;
         proxy_set_header Host $host;
         proxy_set_header X-Real-IP $remote_addr;
         proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
         proxy_set_header X-Forwarded-Proto $scheme;
       }
       location /setup/ {
         proxy_pass http://127.0.0.1:8000/setup/;
         proxy_set_header Host $host;
         proxy_set_header X-Forwarded-Proto $scheme;
       }
       location = /health {
         proxy_pass http://127.0.0.1:8000/health;
       }
     }
     ```
4. **Telegram registration**
   - `setWebhook` with HTTPS URL and `secret_token`; verify the header; keep the path unguessable;
     rotate if compromised.
5. **Operations**
   - Logs without secrets/PII; rotation; CloudWatch alarms; health/heartbeat; deploy via
     `git pull`/install/restart with rollback; optional GitHub Actions SSH deploy.
   - Backups: database encrypted; user Sheets are user-owned; export only if necessary and with a
     clear deletion/retention policy. Do not create a central copy of user sheets by default.
   - Monitoring: per-user error rates, Gemini 401/429 rates, OAuth failures, webhook latency; alert
     on anomalies. Do not alert with key contents.
6. **Alternative:** Lambda + API Gateway could be cheaper at low volume but conflicts with the
   Nginx/EC2 requirement and complicates OAuth/key setup; keep EC2 for the MVP story.

## 10. Security, privacy, reliability

### Credentials

- Per-user Google OAuth refresh tokens and Gemini API keys are encrypted at rest with KMS; only
  the application decrypts them, per request, with short-lived caching where practical.
- Never commit or log secrets; no keys in URLs, Telegram messages after setup, error reports, or
  analytics. Use a secret manager for bot config; least-privilege IAM.
- Enforce per-request resolution from the user's mapping; never use one user's credential for
  another user. Add tests that user A's key/token cannot be used for user B.
- Setup tokens: single-use, short-lived, chat-bound, hashed at rest, rate-limited; validate Origin/
  CSRF where applicable; no-store; no third-party scripts; POST only; no key in URLs/referrer.
- Rotation/replacement and disconnect revoke/delete; document backup deletion.
- Trust limit: the server operator can technically access anything the server can decrypt/read.
  KMS/encryption/audit reduce exposure but do not make the operator technically unable to access
  data. If that is unacceptable, the architecture needs a different trust boundary (per-user
  instances/client-held credentials); do not market it as absolute.

### Google/Telegram/privacy

- OAuth: minimal scopes, state/PKCE, callback binding, token encryption, revocation; handle testing-
  mode refresh expiry and re-consent; do not request Google passwords.
- Google Sheets: users own their sheets; keep general access Restricted; the bot should not create
  a shared ledger; users can change/deny access; verify sheet IDs; avoid broad folder/shared-drive
  access.
- Telegram: webhook secret, HTTPS, bot token secrecy; consider group privacy if groups are used
  (MVP is 1:1); no secrets in chats.
- Privacy: voice/text may contain personal data; collect/process only what is needed; delete
  temporary audio; disclose that audio/text may be processed with the user's Google/Gemini
  account and any STT provider (Cloudflare/Groq/local); check each provider's training/retention
  terms. Gemini free may be used to improve products (paid does not); Cloudflare Whisper
  documents zero data retention/no training; Groq states it does not train on prompts. Define
  retention for logs/backups; review jurisdictional/privacy requirements before public launch.
- Prompt injection: treat transcripts/audio as data; no tools/arbitrary actions; constrained JSON;
  app-side validation; model cannot write to Sheets.

### Reliability/cost/abuse

- Timeouts, retries with backoff, idempotency, graceful degradation (text fallback; template report
  without LLM if key unavailable); handle Telegram 429/5xx, Gemini 401/403/429, and STT provider
  quota/errors.
- Per-user request/duration caps, Gemini quota awareness, rate limits, anomaly alerts; free-tier
  limits; no shared-key amplification. If a user exhausts quota, ask them to raise/change key; do
  not silently use another user's key.
- Input validation: audio size/duration/MIME, sheet size, LLM schema, amount sanity, message
  length; clarify rather than guess.

## 11. Milestones and example timeline

Assumes part-time work; adjust.

| Phase | Deliverable | Rough time |
|---|---|---|
| 0. Foundations | Telegram bot, Google Cloud/OAuth client/Sheets API, KMS/DB, template, AWS/Nginx, repo | 1–2 days |
| 1. Onboarding | Self-serve Google OAuth + sheet verification; one-time secure Gemini key page; encryption/rotation/disconnect | 2–4 days (OAuth verification/UX can add time) |
| 2. Voice POC | Gemini audio input with a test key, free-tier limits, extraction or transcription+extraction; fallback | 1–3 days |
| 3. Extraction + sheet | JSON schema/validation, confirm/edit, per-user append, idempotency | 2–3 days |
| 4. Reports | `/report`, aggregation, Gemini phrasing with user key, template fallback | 2–3 days |
| 5. Hardening | Security tests, isolation tests, retries, privacy note, runbook | 2–3 days |
| 6. Deployment/observability | EC2/Nginx/TLS/KMS/Secrets, monitoring, backups, two-user test | 1–2 days |
| 7. Scheduled + demo | Per-user weekly reports, demo script, metrics/README | 1–2 days |

Total: roughly 3–4 weeks full-time or 6–8 weeks part-time, depending on OAuth verification and
Gemini audio/free-tier findings. Do the voice/free-tier POC early; it can change the design.

## 12. Testing and acceptance criteria

- Credential isolation: user A cannot read/write B's sheet or use B's key; per-request mapping is
  enforced; encrypted-at-rest tests; setup-token single-use/expiry/binding; logs contain no keys/
  tokens/transcripts (scan logs/crash reports).
- OAuth: consent/state/callback binding; token revocation; re-auth on expiry; wrong sheet/denied
  access handled; no shared service-account key in strict mode.
- Gemini: invalid/revoked key, quota/429, audio unsupported, timeout; fallback to text/template
  report; correct model name; no key leakage in requests/logs (where possible).
- Voice: simple purchase; amounts in words; merchant-only; no amount; non-purchase; ambiguous
  date; multiple items; noise/accents; short/long audio; duplicate webhook; free-tier POC results.
- Sheets: append/read only mapped spreadsheet; idempotency; confirm/edit updates the right row;
  report totals/shares/top categories correct; template fallback correct.
- Acceptance:
  - Two users with different sheets/keys: each sees/writes only their own data; `/report` for A
    never includes B's rows; no cross-user credential use.
  - A voice message produces one correct row or a clarification, never a wrong guess.
  - `/report` shows correct numbers and data-grounded suggestions; works (with template fallback)
    if the key is unavailable.
  - Duplicate delivery does not duplicate a row; disconnect revokes/deletes credentials and the
    bot no longer accesses the sheet/key.
  - TLS/webhook valid; service restarts cleanly; secrets not in git; KMS/DB access least privilege.
  - Security checklist: no secrets in logs/URLs/repos; setup token single-use; key entry over
    HTTPS; privacy notice; audio deletion.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Gemini free tier lacks audio input or changes | Early POC; text/local Whisper fallback; document; user upgrades key |
| Free provider limits/data terms change or are lower than expected | Provider abstraction; POC; primary + fallbacks; monitor quotas; do not hardcode one free provider |
| Free Gemini data use/training | For sensitive audio, use paid/no-training extraction or Cloudflare/local STT; disclose; make the tradeoff user-visible where possible |
| Shared STT provider credential (Cloudflare/Groq) | Rotate/least privilege; document that audio leaves the bot account; per-user provider keys only if practical |
| Model `gemini-3.5-flash-lite` unavailable/renamed | Verify at build; use the specified model if present; fallback policy |
| OAuth verification/refresh-token expiry/UX cost | Minimal scopes, testing/internal/Workspace plan, re-auth UX; or documented service-account fallback with weaker operator isolation |
| User Gemini key leaked/abused | Per-user key, KMS encryption, secure web form, key restriction/quota, rotation, revoke, anomaly alerts; warn against Telegram chat entry |
| Server compromise/operator access | KMS, least privilege, encryption, audit, network controls; accept/trust-limit operator access or use a different boundary |
| Audio privacy/retention | Delete temp files, avoid logging, disclose Google processing, retention policy |
| Free-tier commercial-use/terms | Check terms; use paid user key/billing if needed; do not imply free for public/commercial use without review |
| Cost/quota exhaustion | Per-user caps, quotas/budgets, 429 handling, template fallback, alerts |
| Cross-user sheet confusion | One active sheet per user, OAuth-bound identity, show sheet name/URL, re-verify on change |
| Prompt injection | Data not instructions, no tools, schema, app-side writes |
| Webhook/Telegram outages | Idempotency, retries, 200 responses, monitoring, queue if needed |

## 14. Cost sketch (verify current prices/terms)

- EC2 t3.micro/small: single digits to low tens of USD/month depending on region/size; EBS a few
  dollars; data transfer usually negligible.
- KMS/Secrets Manager/DB/cloudWatch: small for low volume; RDS more than SQLite; encrypted backups.
- Domain: roughly 10–20 USD/year if used.
- Gemini: users' own keys/quota. Free tier may cover demo usage; if a user uses paid quota, they
  pay. The bot should not absorb or pool user costs. Verify free-tier audio/terms.
- Voice providers: Gemini free is reported around ~500 requests/day/15-min per project; Cloudflare
  Workers AI is 10,000 neurons/day (roughly ~4 hours of Whisper audio/day); Groq is 100
  requests/day and ~2 hours audio/day; Deepgram/AssemblyAI are one-time signup credits, then
  paid; Mistral Voxtral has no free API tier. Local Whisper uses EC2 compute instead of a provider
  quota. All free limits change; verify before use.
- Google Sheets: free within quotas.
- Set AWS budget alerts and per-user request caps; monitor Gemini/STT 429/quota and usage.

## 15. Repository structure (suggestion)

```
Mintly/
  PLAN.md
  README.md
  pyproject.toml
  app/
    main.py                 # webhook/health/setup endpoints
    bot.py                  # Telegram updates/conversation flow
    onboarding.py           # OAuth, sheet verification, setup tokens
    credentials.py          # KMS encrypt/decrypt, key rotation/revocation
    google_oauth.py         # Google OAuth flow/token handling
    gemini_client.py        # per-user key calls, retries, errors
    voice.py                # download/convert/orchestration
    voice_providers.py      # Gemini/Cloudflare/Groq/local abstraction and routing
    extract.py              # prompts/schema/validation
    sheets.py               # per-user Sheets client/queries
    reporting.py            # aggregation/report text/fallback
    db.py                   # mappings/processed updates/credential metadata
    templates/setup.html    # hardened key-entry page
  tests/
    test_credentials.py
    test_isolation.py
    test_onboarding.py
    test_extract.py
    test_voice.py
    test_voice_providers.py
    test_reporting.py
  deploy/
    nginx/mintly.conf
    systemd/mintly.service
    scripts/deploy.sh
  data/                     # local test artifacts (gitignored)
```

## 16. First actions (in order)

1. Create the Telegram bot; store the token as a secret.
2. Create a Google Cloud project: enable Sheets API (and Gemini API if needed), configure an OAuth
   client/consent screen, and test a minimal OAuth flow. Decide verification/internal/testing mode
   and the refresh-token expiry consequence.
3. Provision AWS/KMS/DB/domain/EC2/Nginx; deploy a skeleton webhook and setup page.
4. Implement onboarding: Google OAuth → select/verify sheet → one-time Gemini key page → encrypt
   with KMS → test with a minimal Gemini request. Build the isolation/security tests early.
5. Run a provider POC with `gemini-3.5-flash-lite` and a test key: (a) Gemini audio+extraction;
   (b) Cloudflare Whisper → Gemini extraction; (c) Groq Whisper → Gemini extraction. Compare audio
   minutes/day, requests/day, accuracy, latency, cost/quota, and data/privacy terms. Choose the
   primary and fallback(s), then implement the provider interface before the full voice flow.
6. Implement extraction, confirm/edit, per-user Sheets writes, reports, and template fallback.
7. Test with two users using two sheets and two keys; verify isolation and disconnect/revocation.
8. Deploy, monitor, and record demo evidence: architecture, onboarding flow, voice→row, `/report`,
   latency/quota notes, and the threat-model/limits section.

## 17. Resume narrative after it works

- Built a self-serve Telegram bot where each user connects their own Google Sheet via OAuth and
  adds their own Gemini API key through a secure, single-use setup flow; credentials are KMS
  encrypted and isolated per user.
- Implemented voice expense capture with Gemini `gemini-3.5-flash-lite`, structured extraction,
  validation/confirmation, and a provider abstraction with free-tier/fallback strategies
  (including optional Cloudflare/Groq Whisper STT).
- Built reporting that computes aggregates in code and uses the user's Gemini key to summarize
  category spending and suggest savings, with template fallback.
- Deployed the Python service on AWS (EC2) behind Nginx with TLS, systemd, KMS/Secrets Manager,
  monitoring, and per-user isolation/security testing.

## 18. End-user guide (any user; each setup is independent)

You need: a Google account, your own Google Sheet (copy the template or create your own), and your
own Gemini API key (Google AI Studio or your own Google Cloud project). Free-tier quota/terms are
yours; the bot uses only your key and your sheet.

1. Open Telegram, search the bot username/invite link, press Start.
2. **Connect your Google Sheet:** tap the Google sign-in/connect prompt, consent to the minimal
   Sheets permission, and select a sheet (or paste the URL of a sheet you own/can edit). The bot
   verifies access and confirms the sheet name. If you don't have a sheet, create/make a copy of
   the template first.
3. **Add your Gemini key:** tap the secure setup link. Open it in your browser (HTTPS). Create a
   Gemini API key in Google AI Studio or your own Google Cloud project (restrict it to Gemini if
   possible and set quota/billing as needed). Paste it into the page and submit. The bot tests it
   and stores it encrypted; you'll see a masked confirmation. The key is not shown again and should
   not be pasted in Telegram.
4. **Test:** send a short voice note or text, e.g. "Coffee yesterday, four fifty." Confirm or
   correct the preview. The entry goes to your sheet only.
5. **Use it:** `/report week` or `/report month`; ask "What are my biggest categories?", "How much
   did I spend on food this month?", or "What's my largest expense?" Correct mistakes with
   "change the amount to 5.20" or the edit action.
6. **Manage/stop:** `/gemini_key` to replace your key, `/sheet` to change/verify your sheet,
   `/disconnect` to remove the bot's access. To revoke fully, also delete/revoke the Gemini key in
   Google AI Studio/Cloud and revoke/remove the bot's Google access in your Google account
   permissions; you can delete the sheet/export your data.

Your data is separate from other users': the bot stores your sheet ID and encrypted credentials
against your Telegram chat ID. There is no shared ledger or shared Gemini key.

### Example conversation

```
You:  /start
Bot:  Let's connect your own Google Sheet and Gemini key.
You:  (Google sign-in, select sheet)
Bot:  Sheet connected. Add your Gemini key with this secure link.
You:  (opens HTTPS page, creates/pastes key)
Bot:  Key connected. Send a voice note to try it.
You:  Coffee yesterday, four fifty.
Bot:  Logged: $4.50 — Coffee — Food & Dining — Dec 19. Confirm or edit.
You:  /report week
Bot:  Food & Dining is your top category at $X (Y%)... Idea: ...
```

### What users see when something goes wrong

- No sheet/OAuth: "Connect your Google Sheet first" with clear steps; never ask for a password.
- Invalid/revoked Gemini key: "Your Gemini key wasn't accepted. Replace it in Google AI Studio/
  Cloud and try again." No key details.
- Quota/429: "You've reached the Gemini quota/rate limit. Raise your quota or replace the key; try
  later." The bot may still show a template report.
- Audio unsupported/free-tier issue: "Voice isn't available right now. Send text or try later."
  (or use the configured fallback).
- Sheet write failure: "I couldn't save that just now. Try again." No raw errors.
- Duplicate delivery: no second row.

### Owner-side check

Run two test users with two different sheets/keys. Have A log an expense and ask for a report;
confirm it appears only in A's sheet and A's report. Do the same for B; confirm B cannot see A's
data through the bot and the bot did not use A's key/token for B. Then disconnect A and verify
access/deletion behavior. Check logs for secrets.

## 19. Isolation and trust model

**Per-user isolation (between users):**

- One Google Sheet per Telegram chat; one OAuth token per chat; one Gemini key per chat; the bot
  maps `chat_id → spreadsheet_id + encrypted credentials` in a private database.
- Every Sheets call and Gemini call resolves the credential from the current chat's mapping; there
  is no shared ledger/key and no global sheet query.
- With OAuth, a user connects using their own Google identity; if their account cannot access a
  sheet, the bot cannot use it (unless the user grants access). This reduces the risk of one user
  pointing the bot at another's sheet compared with a shared service account.
- Google permissions remain the outer boundary: users can share/deny access; the bot only acts
  with the user's granted consent.

**Trust limits (operator/server):**

- The deployer holds the bot, database, KMS access, and can technically decrypt/use stored
  credentials or read data the server can access. Encryption, least privilege, audit, and
  deletion policies reduce risk; they do not make the operator technically unable to access data.
- If "no one can access" includes the deployer, this architecture cannot guarantee that with a
  centralized bot. Options: per-user deployments/instances, credentials held client-side, or a
  different trust model; document the limitation. For a friend-group MVP, be explicit that users
  trust the operator with their connected data while other users are isolated from each other.
- A service-account fallback (users share their sheet with one bot service account) is simpler and
  avoids OAuth refresh expiry, but the service-account key can access every shared sheet and the
  operator holds it. It is weaker for strict isolation; use only if that tradeoff is accepted.
- Gemini free-tier/terms, OAuth verification, and model availability can change; verify and
  re-evaluate before a public/commercial launch.
