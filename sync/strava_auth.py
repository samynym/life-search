#!/usr/bin/env python3
"""One-time Strava authorisation. Run via: ./run.sh-style env with STRAVA_CLIENT_ID/SECRET set, then open the printed link."""
import http.server, json, os, urllib.parse, urllib.request
from pathlib import Path
CID, SEC = os.environ["STRAVA_CLIENT_ID"], os.environ["STRAVA_CLIENT_SECRET"]
TOK = Path(__file__).resolve().parent / "strava_token.json"
url = "https://www.strava.com/oauth/authorize?" + urllib.parse.urlencode({"client_id": CID, "redirect_uri": "http://localhost:8765/cb",
      "response_type": "code", "approval_prompt": "auto", "scope": "read,activity:read_all"})
print("Open this link and click Authorize:\n" + url)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("code", [None])[0]
        if not code: self.send_response(400); self.end_headers(); return
        data = urllib.parse.urlencode({"client_id": CID, "client_secret": SEC, "code": code, "grant_type": "authorization_code"}).encode()
        t = json.load(urllib.request.urlopen("https://www.strava.com/oauth/token", data))
        TOK.write_text(json.dumps({k: t[k] for k in ("access_token", "refresh_token", "expires_at")})); TOK.chmod(0o600)
        self.send_response(200); self.end_headers(); self.wfile.write(b"Strava connected. You can close this tab.")
        print("Saved", TOK); raise SystemExit
http.server.HTTPServer(("localhost", 8765), H).handle_request()
