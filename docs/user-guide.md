# Mintly user guide

Mintly is a Telegram bot that turns voice notes or short text into expense entries in your own
Google Sheet. You can then ask for a spending report with `/report`. Each user has their own
Google Sheet and their own Gemini API key; the bot does not use a shared ledger or a shared model
key.

This guide is for people using Mintly. Operator setup is in
[deployment](deployment.md) and [architecture](architecture.md).

## What you need

- A Telegram account.
- A Google account.
- Your own Google Sheet (you can copy a template or create one). The sheet must have a tab named
  exactly `Expenses`.
- Your own Gemini API key. Create it in Google AI Studio or in your own Google Cloud project.
  Free-tier quotas and terms are yours; the bot uses only your key.
- Optional: a quota/billing setting in your Google Cloud project if you need more than the free
  tier.

You do not need to give Mintly access to your whole Google account beyond the Sheets permission
it requests. Mintly uses Google OAuth to access the one sheet you choose during setup.

## One-time setup

1. Open the bot in Telegram (or use the invite link you were given) and press Start or send
   `/start`.
2. The bot replies with a one-time setup link. Open it in your browser.
3. Connect your Google Sheet:
   - Sign in with the Google account that owns the sheet.
   - Allow the Sheets permission.
   - Choose a sheet, or paste the URL/ID of a sheet you own or can edit.
   - The sheet must contain a tab named exactly `Expenses`. If it does not, the bot will tell
     you so you can rename the tab before saving.
4. Add your Gemini API key:
   - Create a key in Google AI Studio or your own Google Cloud project.
   - If possible, restrict the key to the Gemini API and set a quota/budget.
   - Paste it into the secure setup page. The bot tests it and stores it encrypted.
   - You will see a masked confirmation. The full key is not shown again.
5. Send a short test message, such as `Coffee yesterday 4.50` or a voice note.

The setup link expires after about 15 minutes. If it expires, start the setup again. A setup link
is bound to your Telegram chat and is intended for one-time use.

If you already connected a sheet/key and want to change either one, use `/disconnect` first, then
`/setup` (or `/start` if you are not connected). This removes the old mapping so you can connect a
new sheet/key. Revoke the old Google token and delete/revoke the old Gemini key in Google's
consoles if you no longer trust them.

## Daily use

### Voice

Send a voice note describing a purchase. Examples:

- `Coffee yesterday, four fifty.`
- `Starbucks latte, 4.50, today.`
- `Bus fare yesterday two dollars.`

The bot downloads the audio, transcribes it with the configured voice provider, asks Gemini to
extract the purchase, and appends it to your sheet. It replies with a summary.

This version logs the expense immediately. It does not have an inline Confirm/Edit step yet. If
the extraction is wrong, edit the row in your Google Sheet or disconnect/reconnect. For a wrong
amount, editing the row is usually enough; for a wrong sheet/key, disconnect and reconnect.

### Text

You can also send text instead of a voice note. The same extraction and saving flow applies:

```text
Coffee yesterday 4.50
```

### Reports

Use `/report` for a report. The default is the current week.

```text
/report
/report week
/report month
/report all
```

Reports are plain text, not JSON. The app computes the totals and category breakdown from your
sheet; the language model can add observations and savings suggestions. If the model is
unavailable or returns a short/JSON response, Mintly falls back to a readable template.

The current week runs from Monday through today. `month` runs from the first of the month through
today. `all` runs from 1970 through today.

Reports sum the amounts recorded in your sheet. Multi-currency conversion is not implemented, so
keep one currency per report or expect totals to mix currencies if you enter different ones.

### Other commands

- `/help` shows a short help message.
- `/disconnect` removes your saved sheet/key mapping from Mintly.
- `/setup` opens a setup link if you are not connected. To replace your sheet/key, use
  `/disconnect` first, then `/setup`.

There is no natural-language question answering in this version. Use `/report`, `/report week`,
`/report month`, or `/report all`.

## What happens behind the scenes

1. Telegram sends your voice note or text to the bot's HTTPS webhook.
2. For voice, the bot downloads the audio and sends it to the configured voice provider (Gemini by
   default, with configurable fallbacks). For text, it goes straight to extraction.
3. Gemini extracts structured expense data: amount, currency, date, merchant/description, and
   category. The app validates the result and asks for clarification when essential details are
   missing.
4. The app appends the row to the spreadsheet connected to your Telegram chat.
5. `/report` reads only that spreadsheet, computes totals/categories in code, and optionally asks
   Gemini to write observations/suggestions from those facts.

Audio is processed by the configured provider and is not kept in Mintly's database. Temporary
files, if any, are deleted after processing. Google Sheets is the ledger.

## Privacy and security

- Each user has their own Google Sheet and Gemini key. There is no shared ledger or shared Gemini
  key.
- Google OAuth refresh tokens and Gemini keys are encrypted at rest with Fernet in this MVP, using
  `MINTLY_ENCRYPTION_KEY`. For a stricter production deployment, replace Fernet with AWS KMS
  envelope encryption and KMS-scoped permissions.
- The bot operator can technically access decrypted data on the running server. Encryption protects
  storage and accidental exposure; it does not make the operator technically unable to read data
  they can reach. If that is unacceptable for your threat model, use a different trust boundary.
- Do not paste your Gemini key into Telegram chat or share it with anyone. Use the setup page.
- Keep your Google Sheet access limited. Mintly needs edit access to write expenses; you can remove
  its access at any time through your Google account permissions.
- Audio is processed by the configured provider and is not retained in Mintly's database, but the
  provider's own data/retention terms apply. Check them before sending sensitive audio.

## Troubleshooting

See [troubleshooting.md](troubleshooting.md) for common errors. Quick checks:

- No setup link: send `/start` again if you are not connected; check that the link has not expired.
- Google says access blocked: add your account as a test user or publish/verify the OAuth app.
- Google says the sheet could not be accessed: check the URL/ID, that you own or can edit the sheet,
  and that the tab is named `Expenses`.
- "I couldn't save that": check that the `Expenses` tab exists and is editable, then retry. If it
  repeats, inspect the bot logs or reconnect.
- "Voice/model service unavailable": try text, then check the configured provider/key/quota. If
  voice consistently fails, switch the configured provider or use text.
- Report shows zero transactions: check that your sheet's tab is `Expenses` and that rows have
  valid dates/amounts. The app handles Google serial dates, but malformed rows are skipped.
- Setup link expired: start again or disconnect/reconnect.

## FAQ

**Can I use my own Google Sheet?** Yes. Each user connects their own sheet during setup.

**Can multiple people use one sheet?** The current design is one sheet per user. Do not share a
single Mintly sheet with multiple people unless you intentionally change the model; reports and
writes are keyed to the Telegram chat that connected the sheet.

**Do I need to install anything?** No. You need Telegram and a Google account. Mintly runs on a
server; you interact with it in Telegram.

**Where is my data?** In your Google Sheet, with encrypted credentials in Mintly's private
database. Mintly does not keep a central copy of your ledger.

**Can I use another currency?** The bot can extract a currency, but report totals are not
converted. Use one currency per ledger/report for meaningful totals.

**Can I edit an entry?** This version does not provide inline editing. Edit the row in Google
Sheets, or disconnect/reconnect and re-add the expense if appropriate.
