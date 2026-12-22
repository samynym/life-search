# life-search

A personal search engine over your own life: chats, mail, photos, bank transactions, fitness data and medical claims,
indexed in [turbopuffer](https://turbopuffer.com) and searchable from Claude (or any MCP client).

Everything is read-only against your sources. Nothing sends messages, moves money or submits claims: where the code
prepares something to send (a medical-claim email), it saves a Gmail draft that you check and send yourself.

## What's in here

| Folder | What it does | Runs on |
|---|---|---|
| `sync/` | Pulls new items from each source and upserts them into one turbopuffer namespace | your Mac (launchd), plus an optional GitHub Actions job for the sources that need no Mac |
| `server/` | MCP server with `search_my_life`, `spending`, `fitness_trends`, `claims` and `get_photo` tools | Vercel (or any Node 22 host) |

### Sources
- **WhatsApp** (local macOS database), with voice notes transcribed on-device by `mlx-whisper`
- **WhatsApp files**: text of PDFs, scans, images and Office files people sent you (Apple Vision OCR)
- **iMessage** and **Apple Photos** (places, people, scene labels)
- **Gmail** over IMAP with an app password (one or more accounts)
- **Banks**: Investec SA (open API), any PSD2 bank through [Enable Banking](https://enablebanking.com), Plaid
- **Balances / net worth**: Investec, Enable Banking, Interactive Brokers (Flex), Trezor (public xpubs only), Shareworks via Plaid
- **Fitness**: Garmin Connect (unofficial `garminconnect`), Strava
- **Medical claims** (Discovery Health, South Africa): finds invoices, checks them, drafts the claim email, tracks refunds

Take the sources you want and drop the rest: `RECALL_ONLY` / `RECALL_SKIP` pick what runs.

## Quick start

```bash
# 1. turbopuffer API key in your Keychain (or export TURBOPUFFER_API_KEY)
security add-generic-password -a recall -s recall-tpuf -w "<your key>"

# 2. sync
cd sync
python3 -m venv .venv && .venv/bin/pip install -r requirements-mac.txt
cp gmail_accounts.example.json gmail_accounts.json      # then edit
.venv/bin/python sync.py --days 7                       # first run
bash install.sh "op://<vault>/<item>/<field>"           # optional: nightly launchd job reading the key from 1Password

# 3. server
cd ../server
cp config.example.json config.local.json                # names, currency, transfer patterns
npm install && vercel deploy                            # set the env vars from .env.example in Vercel
```

Then add `https://<your-deployment>/mcp/<MCP_TOKEN>` as a custom connector in Claude.

See `sync/.env.example` and `server/.env.example` for every setting, and `sync/CLOUD.md` for the optional cloud job.

## Privacy notes
- All personal files (`gmail_accounts.json`, `claims_config.json`, `state.json`, tokens, keys, logs, caches) are git-ignored.
  Keep it that way in your fork.
- Run the cloud job (`.github/workflows/cloud-sync.yml`) only in a **private** copy: Actions logs in a public repo are public.
  It is off until you set the repository variable `CLOUD_SYNC_ENABLED=true`.
- The MCP URL carries a secret token. Treat it like a password: anyone with it can search your archive.
- macOS sources need Full Disk Access for the Python that runs the sync (`sync/tools/make_python.sh` builds a dedicated one).

## License
MIT
