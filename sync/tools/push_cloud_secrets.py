#!/usr/bin/env python3
"""Copy the cloud sync's secrets from this Mac into GitHub Actions secrets of your PRIVATE copy of this repo
(RECALL_SECRETS_REPO=owner/name). Never point this at a public repo: Actions logs there are public.

Run on the Mac, from the recall folder, once (and again whenever a key or token changes):
    .venv/bin/python tools/push_cloud_secrets.py            # shows what it would set, sets nothing
    .venv/bin/python tools/push_cloud_secrets.py --apply    # sets them

Reads the same Keychain items and files the Mac job uses. Never prints a value: each one goes to
`gh secret set` on stdin, as the active gh account (or GH_USER if set, without switching accounts)."""
import base64, io, json, os, subprocess, sys, tarfile
from pathlib import Path

REPO = os.environ.get("RECALL_SECRETS_REPO", "")
HERE = Path(__file__).resolve().parent.parent
KEYCHAIN = [f"recall-investec-{p}{n}" for p in ("", "partner-")
            for n in ("INVESTEC_CLIENT_ID", "INVESTEC_CLIENT_SECRET", "INVESTEC_API_KEY")] + \
           [f"recall-ibkr-{n}" for n in ("FLEX_TOKEN", "FLEX_QUERY_ID")] + \
           [f"recall-trezor-{n}" for n in ("BTC_XPUBS", "ETH_ADDRESSES")]


def keychain(service):
    return subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                          capture_output=True, text=True).stdout.strip()


def tgz(root, name):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add(root / name, arcname=name)
    return base64.b64encode(buf.getvalue()).decode()


def collect():
    gmail = json.loads((HERE / "gmail_accounts.json").read_text())
    services = KEYCHAIN + [a["password_ref"][9:] for a in gmail if a.get("password_ref", "").startswith("keychain:")]
    kc = {s: keychain(s) for s in services}
    missing = [s for s, v in kc.items() if not v]
    if missing:
        sys.exit("missing Keychain items (run store_keychain.sh first): " + ", ".join(missing))
    return {
        "TURBOPUFFER_API_KEY": keychain("recall-tpuf"),
        "RECALL_KEYCHAIN_JSON": json.dumps(kc),
        "GMAIL_ACCOUNTS_JSON": json.dumps(gmail),
        "ENABLEBANKING_ENV": (HERE / "enablebanking/.env").read_text(),
        "ENABLEBANKING_KEYS_TGZ": tgz(HERE / "enablebanking", "keys"),
        "PLAID_ENV": (HERE / "plaid/.env").read_text(),
        "GARMIN_TOKENS_TGZ": tgz(HERE, ".garmin_tokens"),
    }


def main():
    apply = "--apply" in sys.argv
    secrets = collect()
    empty = [k for k, v in secrets.items() if not v.strip()]
    if empty:
        sys.exit("empty: " + ", ".join(empty))
    if not REPO:
        sys.exit("set RECALL_SECRETS_REPO=owner/name (a private repo)")
    user = os.environ.get("GH_USER")
    env = {**os.environ, **({"GH_TOKEN": subprocess.run(["gh", "auth", "token", "-u", user],
                                                         capture_output=True, text=True, check=True).stdout.strip()} if user else {})}
    for name, value in secrets.items():
        if not apply:
            print(f"would set {name} ({len(value)} chars)")
            continue
        subprocess.run(["gh", "secret", "set", name, "--repo", REPO], input=value, text=True, env=env,
                       check=True, capture_output=True)
        print(f"set {name}")
    if not apply:
        print("nothing set: run again with --apply")


if __name__ == "__main__":
    main()
