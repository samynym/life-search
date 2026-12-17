#!/usr/bin/env python3
"""One-time Garmin Connect login. Saves session tokens to .garmin_tokens so the nightly sync needs no password.
Usage: GARMIN_EMAIL=you@x.com .venv/bin/python garmin_login.py   (password from Keychain service recall-garmin, else prompted)"""
import getpass, os, subprocess
from pathlib import Path
from garminconnect import Garmin
tok = Path(__file__).resolve().parent / ".garmin_tokens"
email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ")
pw = subprocess.run(["security", "find-generic-password", "-s", "recall-garmin", "-w"], capture_output=True, text=True).stdout.strip() \
     or getpass.getpass("Garmin password: ")
g = Garmin(email, pw, prompt_mfa=lambda: input("Garmin MFA code: "))
g.login(str(tok))
os.chmod(tok, 0o700) if tok.is_dir() else None
print("Garmin login OK, tokens saved in", tok)
