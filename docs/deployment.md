# Server deployment runbook

This runbook deploys Mintly on a Linux VPS or AWS EC2 instance with Docker Compose, Nginx, and
Let's Encrypt. It assumes one instance and one container for the MVP. For a public/commercial
launch, review the trust, verification, and abuse notes in [architecture.md](architecture.md).

The example hostname below is `mintly-moin84.duckdns.org` and the example public IP is
`3.110.42.180`. Replace them with your own DNS name and server address. DuckDNS is DNS-only; it
does not provide HTTPS. Nginx and Let's Encrypt provide TLS.

## 1. Prepare the server

Use Ubuntu 22.04/24.04 (or a current LTS) with at least 1 GB RAM; 2 GB is more comfortable for
building the Docker image. On AWS, t3.micro may work at runtime but can be tight during builds;
t3.small is easier. The app itself is lightweight because LLM/STT calls are external.

1. Create/connect to the server and create a non-root deploy user if needed.
2. Allow SSH from your admin address, HTTP 80, and HTTPS 443. Do not expose port 8000 publicly.
   On AWS, edit the security group; on the OS, check UFW:
   ```bash
   sudo ufw allow OpenSSH
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw enable
   ```
   Only enable UFW if you are intentionally managing the host firewall.
3. Install Docker and the Compose plugin using your distribution's official method, then verify:
   ```bash
   docker --version
   docker compose version
   ```
4. Point DNS at the server. For DuckDNS, create/subscribe a subdomain and update it:
   ```bash
   curl "https://www.duckdns.org/update?domains=YOUR_SUBDOMAIN&token=YOUR_TOKEN&ip=YOUR_SERVER_IP"
   dig +short YOUR_SUBDOMAIN.duckdns.org
   ```
   For a regular domain, create an A record (and AAAA only if you actually serve IPv6) to the
   server/public IP. If you use Cloudflare proxying, understand how it affects HTTP-01 validation
   and TLS mode; DNS-only is simplest for initial issuance.
5. Copy the project to the server, for example `/opt/mintly`. Ensure the deploy user can read it
   and the data volume is writable by the container. A typical layout:
   ```
   /opt/mintly/
     .env
     docker-compose.yml
     Dockerfile
     app/
     deploy/
     ...
   ```

If you previously created `.env` with `sudo`, fix ownership before editing:
```bash
sudo chown ubuntu:ubuntu /opt/mintly/.env
chmod 600 /opt/mintly/.env
```

## 2. Create and configure `.env`

Create `.env` from `.env.example` or write it directly. Use one `KEY=value` per line. Keep it
private (`chmod 600`) and never commit it.

Minimum values:

```env
MINTLY_TELEGRAM_BOT_TOKEN=123456789:your-bot-token
MINTLY_ENCRYPTION_KEY=<generated-fernet-key>
MINTLY_PUBLIC_BASE_URL=https://mintly-moin84.duckdns.org
MINTLY_WEBHOOK_SECRET=<long-random-secret>

MINTLY_DATABASE_PATH=/app/data/mintly.db
MINTLY_DEFAULT_CURRENCY=USD
MINTLY_SETUP_TTL_SECONDS=900

MINTLY_VOICE_TRANSCRIBER=gemini
MINTLY_VOICE_FALLBACKS=cloudflare,groq,nemotron

MINTLY_GOOGLE_CLIENT_ID=
MINTLY_GOOGLE_CLIENT_SECRET=
MINTLY_GOOGLE_REDIRECT_URI=https://mintly-moin84.duckdns.org/auth/callback

MINTLY_CLOUDFLARE_ACCOUNT_ID=
MINTLY_CLOUDFLARE_API_TOKEN=
MINTLY_GROQ_API_KEY=
MINTLY_NEMOTRON_API_KEY=
```

Generate the Fernet key and webhook secret:

```bash
python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
openssl rand -hex 32
```

The first is `MINTLY_ENCRYPTION_KEY`; the second is `MINTLY_WEBHOOK_SECRET`. Back up the
encryption key with the database or you will not be able to decrypt stored credentials.

Reference:

| Variable | Purpose |
|---|---|
| `MINTLY_TELEGRAM_BOT_TOKEN` | Bot token from BotFather; required |
| `MINTLY_ENCRYPTION_KEY` | Fernet key for Google tokens/Gemini keys; required, back it up |
| `MINTLY_PUBLIC_BASE_URL` | Public HTTPS origin used in setup links; no trailing slash |
| `MINTLY_WEBHOOK_SECRET` | Telegram webhook secret; required in production |
| `MINTLY_DATABASE_PATH` | SQLite path; `/app/data/mintly.db` in Docker |
| `MINTLY_DEFAULT_CURRENCY` | Default currency hint; reports do not convert currencies |
| `MINTLY_SETUP_TTL_SECONDS` | Setup link lifetime (default 900) |
| `MINTLY_VOICE_TRANSCRIBER` | Primary provider: `gemini`, `cloudflare`, `groq`, or `nemotron` |
| `MINTLY_VOICE_FALLBACKS` | Comma-separated fallback provider order |
| `MINTLY_GOOGLE_CLIENT_ID/SECRET` | Server-side Google OAuth web client |
| `MINTLY_GOOGLE_REDIRECT_URI` | Exact `/auth/callback` URL; must match Google Console |
| Cloudflare/Groq/Nemotron vars | Optional bot-side STT credentials |

`MINTLY_GOOGLE_REDIRECT_URI` defaults to `<public base>/auth/callback` if omitted, but set it
explicitly to avoid mistakes. The app does not load `.env` for a bare local `uvicorn` run; Docker
Compose does, and local runs need exported environment variables.

## 3. Build and start

From `/opt/mintly`:

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/health
docker compose logs --tail=100 mintly
```

The container binds to `127.0.0.1:8000` on the host, so it is not directly public. Nginx proxies
it. If `/health` fails, check `.env`, the container logs, and that the database directory/volume
is writable.

## 4. Google OAuth setup (operator)

1. Create/select a Google Cloud project.
2. Enable the Google Sheets API.
3. Configure the OAuth consent screen (Google Auth Platform / APIs & Services > OAuth consent
   screen). Choose External for personal Gmail or Internal for Workspace. Add the scope
   `https://www.googleapis.com/auth/spreadsheets` only. In Testing mode, add every user as a test
   user; public/ production use may require Google verification and may still have refresh-token
   expiry considerations.
4. Create credentials > OAuth client ID > **Web application**. Add the exact redirect URI:
   `https://YOUR_DOMAIN/auth/callback`. No trailing slash; HTTPS in production. Copy client ID
   and secret.
5. Put them in `.env` and recreate the container:
   ```env
   MINTLY_GOOGLE_CLIENT_ID=...
   MINTLY_GOOGLE_CLIENT_SECRET=...
   MINTLY_GOOGLE_REDIRECT_URI=https://YOUR_DOMAIN/auth/callback
   ```
6. Ensure Nginx routes `/auth/callback` and `/setup/` to the app. The included config does.
7. Test with a second Google account: `/start`, open the setup link, connect a sheet, and add a
   Gemini key. If Google says `redirect_uri_mismatch`, the Console URI must match exactly. If it
   says access blocked, the account is not a test user or the app is not published/verified.

Mintly uses per-user Google OAuth, not a shared service-account ledger. Users authorize access to
the one sheet they choose; the bot writes only to that spreadsheet.

## 5. Nginx and TLS

Install Nginx if needed. For the first certificate, use a temporary HTTP-only config that serves
ACME challenges and proxies the app, then request the cert. Example `/etc/nginx/sites-available/mintly`:

```nginx
server {
    listen 80;
    server_name YOUR_DOMAIN;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo mkdir -p /var/www/certbot
sudo chown -R www-data:www-data /var/www/certbot
sudo ln -sf /etc/nginx/sites-available/mintly /etc/nginx/sites-enabled/mintly
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx

sudo certbot certonly \
  --webroot \
  -w /var/www/certbot \
  -d YOUR_DOMAIN
```

Then install the full HTTPS config from `deploy/nginx/mintly.conf` (or your equivalent). It
includes an HTTP-80 ACME location and a 301 redirect, plus the 443 proxy for `/webhook`,
`/auth/`, `/setup/`, and `/health`. Replace the example hostname and cert paths. Validate and
reload:

```bash
sudo nginx -t
sudo systemctl reload nginx
curl -I https://YOUR_DOMAIN/health
```

The included config is for `mintly-moin84.duckdns.org` and
`/etc/letsencrypt/live/mintly-moin84.duckdns.org/`. If you use a different domain or an IP
certificate, update both. If Certbot's nginx plugin is installed and you prefer it, you can use
`certbot --nginx -d YOUR_DOMAIN` on a valid HTTP config; otherwise the webroot flow above is
predictable.

Ensure renewal reloads Nginx. The current server has a deploy hook at
`/etc/letsencrypt/renewal-hooks/deploy/reload-nginx` that runs `systemctl reload nginx`. Verify
with:

```bash
sudo certbot renew --dry-run
```

If you change the hostname, reissue the certificate and update both Nginx and `.env`.

## 6. Telegram webhook

With the token and webhook secret loaded:

```bash
cd /opt/mintly
set -a; . ./.env; set +a

curl -X POST "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/getMe"
curl -X POST "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${MINTLY_PUBLIC_BASE_URL}/webhook" \
  --data-urlencode "secret_token=${MINTLY_WEBHOOK_SECRET}"
curl -sS "https://api.telegram.org/bot${MINTLY_TELEGRAM_BOT_TOKEN}/getWebhookInfo"
```

The webhook URL must be HTTPS and match Nginx. `getWebhookInfo` should show the URL, a zero or
small pending count, and no last error. If it reports a conflict, ensure only one bot poller/
webhook exists; `deleteWebhook` can clear an old webhook before setting the new one.

If the token is a placeholder or invalid, Telegram returns `404 Not Found`; replace it from
BotFather and recreate the container.

## 7. Providers and Gemini keys

Users add their own Gemini key in the setup page; the bot validates it and stores it encrypted.
Optional server-side fallbacks:

- Cloudflare: account ID and API token for Workers AI Whisper.
- Groq: API key for Whisper.
- Nemotron/OpenRouter: API key for Nemotron 3 Nano Omni.

Set them in `.env` and recreate the container if used. Configure
`MINTLY_VOICE_TRANSCRIBER` and `MINTLY_VOICE_FALLBACKS`. Compare providers with:

```bash
python scripts/benchmark_voice.py sample.ogg \
  --gemini-key "$GEMINI_KEY" \
  --cloudflare-account-id "$CF_ACCOUNT_ID" \
  --cloudflare-api-token "$CF_TOKEN" \
  --groq-api-key "$GROQ_KEY" \
  --nemotron-api-key "$NEMOTRON_KEY"
```

Free-tier limits and data terms change; verify before relying on a provider. Gemini free data may
be used to improve products; paid does not. Cloudflare Whisper documents zero retention/no
training; Groq states no training; Nemotron free-endpoint terms and English-only support need
review.

## 8. Updates, backups, and monitoring

Update:

```bash
cd /opt/mintly
git pull   # or copy the new release
docker compose up -d --build
docker compose ps
curl -fsS https://YOUR_DOMAIN/health
```

The SQLite database is in the `mintly-data` volume and survives container recreation. Back it up
and back up `MINTLY_ENCRYPTION_KEY` separately; without the key, encrypted credentials are
unrecoverable. A simple file backup:

```bash
mkdir -p backups
docker compose cp mintly:/app/data/mintly.db ./backups/mintly-$(date +%F).db
```

Protect backups like secrets. User Google Sheets are user-owned; Mintly does not keep a central
copy by default.

Monitor container health, `/health`, Nginx logs, webhook `last_error_message`, Gemini/Google
401/429 rates, and certificate expiry. `restart: unless-stopped` keeps the container running
across Docker restarts; use systemd/cloud monitoring for host-level monitoring.

## 9. AWS/EC2 notes

- Use an Elastic IP so the public address does not change; otherwise DNS/Let's Encrypt/webhook
  URLs can break.
- Security group: SSH from your IP, HTTP 80, HTTPS 443; do not expose 8000.
- t3.micro may run the app but can be tight during image builds; t3.small is easier.
- AWS Free Plan credits are time/credit-based and not permanent; check the current plan terms.
- The app is stateless except SQLite in the Docker volume. For multiple replicas, move SQLite to
  PostgreSQL and share setup/state; the current design assumes one container.
- This is not a production-hardened multi-instance deployment. Use KMS/Secrets Manager, centralized
  logs, alerting, and a clear operator trust model before sensitive/public use.

## 10. Troubleshooting

See [troubleshooting.md](troubleshooting.md). Quick checks:

- `nginx -t` fails about a missing cert: request the certificate first, then install the full
  HTTPS config.
- Certbot timeout: verify DNS, port 80, Nginx webroot, and firewall/security group.
- Webhook `404`: Telegram token is invalid/placeholder; replace it and recreate the container.
- `400 unable to parse range: Expenses!A1:M`: the sheet has no tab named exactly `Expenses`.
- Report shows zero transactions: check the `Expenses` tab and date/amount values; malformed rows
  are skipped.
- Voice/model unavailable: try text; check provider credentials/quota and the configured fallback
  order.
