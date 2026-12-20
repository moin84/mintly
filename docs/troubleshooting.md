# Troubleshooting

Use these checks in order. Logs can contain Telegram/Google request metadata but should not contain
user secrets; Mintly avoids logging request bodies, keys, and transcripts.

## Quick health checks

On the server:

```bash
cd /opt/mintly
docker compose ps
curl -fsS http://127.0.0.1:8000/health
curl -fsS https://YOUR_DOMAIN/health
sudo nginx -t
docker compose logs --tail=200 mintly
```

From outside:

```bash
dig +short YOUR_DOMAIN
curl -I http://YOUR_DOMAIN/
curl -I https://YOUR_DOMAIN/health
```

A public `/health` `200 {"status":"ok"}` means Nginx, TLS, and the app are reachable. A `502`
usually means the app container is down or not listening on `127.0.0.1:8000`.

## The bot says "I couldn't save that. Try again in a moment."

This is a Google Sheets append failure, not an extraction failure. Check the sheet and logs:

```bash
cd /opt/mintly
docker compose logs --since=30m --tail=200 mintly
```

Common causes:

- **No tab named `Expenses`.** The app appends to `Expenses!A1:M`. Rename the tab containing the
  data to exactly `Expenses`; don't create an empty tab if the data is elsewhere. The setup flow
  now checks for this tab, but an already-connected user must rename it manually.
- **Wrong sheet/connection.** The user may be connected to the wrong spreadsheet. Use
  `/disconnect`, then `/setup` to connect the correct sheet.
- **Sheet permissions.** The user must be able to edit the tab; the bot uses their OAuth token.
  Restricted/view-only access can cause writes to fail.
- **Malformed rows.** The reader skips rows with invalid dates/amounts and logs a warning. Check the
  sheet columns and date/amount values. Google Sheets serial dates are supported; malformed text
  dates or missing required columns can still cause skipped rows.
- **Google quota/rate limit.** Look for 429/500 responses in logs; retry later. Google Sheets
  quotas are per project.
- **Stale container.** After code changes, rebuild/recreate:
  ```bash
  docker compose up -d --build
  ```

Then retry. The failed update is released, so resending is safe; it should not duplicate a row
that was never written.

## Voice/model service unavailable

Message: "The voice/model service is unavailable. Try again or send text."

Check logs:

```bash
cd /opt/mintly
docker compose logs --since=30m --tail=200 mintly
```

Common causes:

- **Stale container/code.** After deploying a provider or transcriber fix, rebuild:
  ```bash
  docker compose up -d --build
  ```
- **Gemini key invalid/expired/quota.** Users see a key/quota error or the provider fails. Ask them
  to replace the key or raise/change their Google Cloud quota. The bot uses their key, so another
  user's key cannot be substituted.
- **Provider not configured.** If `MINTLY_VOICE_TRANSCRIBER` or fallbacks reference a provider
  without credentials, that provider is omitted. Check `.env` and restart/recreate.
- **Audio/free-tier limits.** Gemini free-tier audio support and quotas change; Cloudflare/Groq
  caps apply. Try text; configure a different provider/fallback; verify current limits.
- **Transient provider/network error.** Retry; if persistent, check provider status and logs.

Text input still goes to Gemini extraction; if text also fails, the Gemini key/quota or service
is the issue. If only voice fails, it is the STT provider/audio path.

## Report shows zero transactions

Check:

1. The connected sheet has a tab named exactly `Expenses`.
2. The tab has the expected headers in order:
   `timestamp, update_id, chat_id, user_id, amount, currency, merchant, description, purchase_date, category, confidence, raw_text, status`.
3. Rows have valid dates/amounts. Google serial dates are supported; text dates should be
   parseable. The reader skips malformed rows and logs warnings.
4. The user is connected to the intended sheet (`/disconnect` then `/setup` if unsure).
5. The report period includes the purchase dates. `/report week` is Monday through today;
   `/report month` is the first of the month through today; `/report all` is broad.

The reader handles both ISO dates and Google serial dates. If rows still show as malformed, inspect
the sheet values and logs; a date like `20/12/2026` may not parse depending on locale/format.

## Report shows JSON or only a partial message

The formatter converts JSON-shaped reports to prose and falls back to a template for very short
output. If the user still sees JSON or a partial message:

- Confirm the running container includes the latest code:
  ```bash
  cd /opt/mintly
  docker compose up -d --build
  docker compose logs --tail=100 mintly
  ```
- Check the response length/logs. A legitimate report should be several hundred characters; a
  very short response triggers the template.
- If the model returns an unexpected JSON shape, the formatter uses the template when there are
  no observations/suggestions; check logs for the model response status.

## Google OAuth

### `redirect_uri_mismatch`

The Authorized redirect URI in Google Cloud must exactly match
`MINTLY_GOOGLE_REDIRECT_URI`, including scheme, host, path, and no trailing slash. For example:

```text
https://mintly-moin84.duckdns.org/auth/callback
```

Update Google Cloud, `.env`, and recreate the container. DNS/TLS must already work.

### "Access blocked" / user not allowed

In Testing mode, add the user's Google account under Test users. For public use, publish/verify the
OAuth app as required by Google; otherwise only test users can authorize. Internal Workspace apps
have different rules.

### No refresh token

The consent flow may not return a refresh token if consent was previously granted. Have the user
revoke prior access at `myaccount.google.com/permissions`, then retry with prompt/consent. The app
requests offline access and consent.

### Refresh token expires

Google OAuth testing-mode refresh tokens can expire (often after ~7 days). Users may need to
reconnect. For production, choose the appropriate verification/publishing path and plan for reauth.
Do not store the refresh token unencrypted.

### Sheet access/append errors

- `403`: permission/token issue; verify the user can edit the sheet and the OAuth token is valid.
- `400 unable to parse range: Expenses!A1:M`: no `Expenses` tab; rename the data tab.
- `401`: Google credentials rejected; reconnect/reauthenticate.
- `429`: Google quota/rate limit; wait/retry; check project quota.

## Telegram webhook

### Empty webhook URL / 404

The bot token may be a placeholder or invalid, or the webhook was never set. Check:

```bash
cd /opt/mintly
set -a; . ./.env; set +a
curl -sS "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/getMe"
curl -sS "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/getWebhookInfo"
```

`getMe` returning the bot username means the token is valid. If `getWebhookInfo` has an empty URL,
set it:

```bash
curl -X POST "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=https://YOUR_DOMAIN/webhook" \
  --data-urlencode "secret_token=${MINTLY_WEBHOOK_SECRET}"
```

If `setWebhook` reports a conflict, ensure only one poller/webhook exists. `deleteWebhook` can
clear an old webhook before setting the new one.

### Webhook reaches Nginx but not the app

Check:

```bash
sudo nginx -t
sudo systemctl status nginx --no-pager
docker compose ps
curl -fsS http://127.0.0.1:8000/health
curl -fsS https://YOUR_DOMAIN/health
```

Nginx must proxy `/webhook` to `127.0.0.1:8000`. The container binds to localhost on the host;
do not publish 8000 publicly. Check security groups/firewall for 443/80 and DNS.

### Secret token mismatch

The `secret_token` in `setWebhook` must equal `MINTLY_WEBHOOK_SECRET`. Telegram returns 403 for
mismatched webhook requests. Update both and re-set the webhook.

## Nginx / TLS

### `nginx -t` fails with a missing certificate

The full HTTPS config references `/etc/letsencrypt/live/YOUR_DOMAIN/...`. Request the certificate
first (webroot or nginx plugin), then install/reload the full config. Do not copy the full config
before the cert exists.

### Certbot timeout/404

- DNS must point to the server.
- Port 80 must be reachable from the internet for HTTP-01.
- Nginx must serve `/.well-known/acme-challenge/` from `/var/www/certbot`.
- Check security groups/UFW and `/var/log/letsencrypt/letsencrypt.log`.
- For IPv6-only or proxy setups, use the validation method supported by your setup; HTTP-01 is
  simplest when port 80 is open.

### Renewal

Verify the deploy hook reloads Nginx and test:

```bash
sudo certbot renew --dry-run
```

The current server uses `/etc/letsencrypt/renewal-hooks/deploy/reload-nginx`. If you change the
hostname/cert, reissue and update `.env`/Nginx.

### Duplicate server-name warning

Nginx may warn about a conflicting `server_name` on port 80. Check `nginx -T` for duplicate
server blocks and remove/disables the stale one. A warning is not always fatal, but it indicates
ambiguous routing.

## Docker / environment

### `.env` permission or missing file

```bash
cd /opt/mintly
ls -l .env
sudo chown ubuntu:ubuntu .env
chmod 600 .env
docker compose up -d --force-recreate
```

If Compose says it cannot read `.env`, the file is missing or not readable by the Compose user.
Do not leave secrets in the repository.

### Container unhealthy/exits

```bash
cd /opt/mintly
docker compose ps
docker compose logs --tail=200 mintly
curl -fsS http://127.0.0.1:8000/health
```

Common causes: missing/placeholder required env vars, invalid encryption key, database volume
permissions, or a bad build. Rebuild after code changes:

```bash
docker compose up -d --build
```

### Rebuild/deploy notes

The SQLite database is in the Docker named volume and survives container recreation. Back up the
database and `MINTLY_ENCRYPTION_KEY` together. If the encryption key is lost, stored credentials
cannot be decrypted; users must reconnect.

For code changes, copy/update the project, then:

```bash
docker compose up -d --build
docker compose ps
curl -fsS https://YOUR_DOMAIN/health
```

## Setup/token issues

- Setup link expired: the link is short-lived and bound to the chat. Start again or
  disconnect/reconnect.
- Setup page says OAuth is not configured: set `MINTLY_GOOGLE_CLIENT_ID/SECRET` and
  `MINTLY_GOOGLE_REDIRECT_URI`, then recreate the container.
- Setup page says the sheet needs an `Expenses` tab: rename the data tab and save again.
- Google callback loop/error: check the exact redirect URI, HTTPS/DNS, and that the OAuth client
  is a Web application client.
- Key validation fails: check the Gemini key, project/quota, and that it is restricted as
  intended; create a new key if needed.

## Public/allowlist notes

The current bot is open to anyone who finds the username. If you want friends-only access, add an
allowlist/approval flow before public launch; this build does not enforce one. Also review
Google OAuth verification, privacy/terms, rate/abuse controls, and data-retention policies.

## Logs without secrets

Mintly avoids logging request bodies, keys, and transcripts. If you need to debug a specific
message, reproduce it in a test account/sheet and inspect the provider response status rather
than pasting full user content into public issue trackers.
