# Cloud sync

The Mac job (`run.sh`, launchd at 21:00) can only run while the Mac is awake. Four sources need no Mac, so
GitHub Actions can run them every 6 hours (`.github/workflows/cloud-sync.yml` → `sync/cloud/run_cloud.sh`).

**Run it only in your own private copy of this repo.** Actions logs in a public repo are public, and the sync logs
account addresses and row counts. The schedule is off until you set the repository variable `CLOUD_SYNC_ENABLED=true`.

| Source | Where | Why |
|---|---|---|
| gmail, investec, ebank, balances | cloud | plain APIs (IMAP, Investec, Enable Banking, IBKR Flex, Trezor Blockbook, Plaid) |
| garmin | cloud (once `GARMIN_TOKENS_TGZ` is set) | stored session tokens via `garminconnect`, an unofficial library the Mac already used; if Garmin refuses cloud IPs, delete the secret and drop garmin from `RECALL_SKIP` |
| whatsapp, imessage, photos | Mac | read local app databases; voice notes need mlx-whisper |
| strava | Mac | not authorised yet; its refresh token rotates and would need a state store |

## How it avoids duplicates
- Same `sync.py`, so the same row ids. The workflow sets `TZ` from the repository variable `RECALL_TZ` (default UTC); set it to the Mac's time zone so per-day ids (`balance-…-YYYY-MM-DD`, `networth-…`) match.
- No state: every run re-reads the last 3 days and overwrites rows by id.
- `RECALL_ONLY` / `RECALL_SKIP` pick sources. The cloud runs `RECALL_ONLY=gmail,investec,ebank,balances`;
  the Mac sets `RECALL_SKIP` to the same list (commented out in `run.sh` until the cloud job is live).

## Secrets (GitHub → Settings → Secrets and variables → Actions)
Set them all with `RECALL_SECRETS_REPO=you/your-private-recall tools/push_cloud_secrets.py --apply` from the Mac; it reads the same Keychain items and files the Mac uses.

| Secret | From |
|---|---|
| `TURBOPUFFER_API_KEY` | Keychain `recall-tpuf` |
| `RECALL_KEYCHAIN_JSON` | Keychain Investec (both profiles), IBKR, Trezor and Gmail items, as `{service: value}` |
| `GMAIL_ACCOUNTS_JSON` | `gmail_accounts.json` |
| `ENABLEBANKING_ENV` / `ENABLEBANKING_KEYS_TGZ` | `enablebanking/.env` / `enablebanking/keys/` |
| `PLAID_ENV` | `plaid/.env` |
| `GARMIN_TOKENS_TGZ` | `.garmin_tokens/` |

## On and off
- Start the schedule: repository variable `CLOUD_SYNC_ENABLED=true` (Settings → Secrets and variables → Actions → Variables). Any other value pauses it; manual runs always work.
- Hand a source back to the Mac: remove it from `RECALL_SKIP` in `run.sh` and from `RECALL_ONLY` in the workflow.
- Secrets changed (new token, re-linked bank): run `tools/push_cloud_secrets.py --apply` again on the Mac.

## Known limits
- Enable Banking sessions expire (bank consent, usually 90 to 180 days); re-link on the Mac, then re-run the secrets tool.
- IBKR Flex tokens can be IP-restricted in Client Portal; the token must allow any IP.

## Mac-only sources
`whatsapp_file` and `claims` need the Mac (WhatsApp data, Apple OCR, the medical-aid PDF password in Keychain). They are not in `RECALL_ONLY`. Never add `recall-discovery-pdf` to `tools/push_cloud_secrets.py`.
- `tools/make_python.sh` builds the job's own Python. Full Disk Access goes to that Python only.
- `wa_skip_chats.json`: chats to leave out. `whatsapp_file` uploads nothing until this file exists.
- `claims_config.json`: membership number, people on the plan, `mode` (`list` or `draft`), `start` date.
