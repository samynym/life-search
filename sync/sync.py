#!/usr/bin/env python3
"""Nightly sync for Recall: pulls new items from local sources and upserts them to turbopuffer.
Run: TURBOPUFFER_API_KEY=... python3 sync.py [--days N]   (install.sh sets this up with 1Password + launchd)"""
import email, imaplib, re, html as htmllib
import json, os, sqlite3, shutil, subprocess, sys, tempfile, time, hashlib
from pathlib import Path
import urllib.request
import turbopuffer

HERE = Path(__file__).resolve().parent
STATE = HERE / "state.json"
NS = os.environ.get("RECALL_NAMESPACE", "recall")
REGION = os.environ.get("TPUF_REGION", "gcp-us-central1")
# who owns what: two people by default (bank rows, balances); names are lower-case labels, not real names
OWNER = os.environ.get("RECALL_OWNER", "me")
PARTNER = os.environ.get("RECALL_PARTNER", "partner")
# Enable Banking account holder names that mean the partner (regex, case-insensitive); empty = never
PARTNER_HOLDER = os.environ.get("RECALL_PARTNER_HOLDER", "")
MODEL = "voyage/voyage-4-lite"
WA_DB = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"
SCHEMA = {"text": {"type": "string", "embed": MODEL, "full_text_search": True}, "source": {"type": "string"},
          "area": {"type": "string"}, "time": {"type": "int"}, "title": {"type": "string", "full_text_search": True},
          "people": {"type": "[]string"}, "chat": {"type": "string"}, "amount": {"type": "float"},
          "currency": {"type": "string"}, "account": {"type": "string"}, "zar_value": {"type": "float"}, "owner": {"type": "string"},
          "sport": {"type": "string"}, "thumb": {"type": "string", "filterable": False}, "distance_km": {"type": "float"}, "moving_min": {"type": "float"},
          # numeric garmin attributes for trend aggregations; floats must be declared or tpuf infers int and rejects 141.5
          "kind": {"type": "string"}, "month": {"type": "string"}, "resting_hr": {"type": "float"}, "stress": {"type": "float"},
          "sleep_score": {"type": "float"}, "hrv": {"type": "float"}, "steps": {"type": "int"}, "bb_min": {"type": "int"}, "bb_max": {"type": "int"},
          "duration_min": {"type": "float"}, "avg_hr": {"type": "float"}, "max_hr": {"type": "float"}, "elev_m": {"type": "float"}, "pace_s_km": {"type": "float"},
          "provider": {"type": "string"}, "status": {"type": "string"}, "flag": {"type": "string"}, "paid_to": {"type": "string"},
          "amount_claimed": {"type": "float"}, "amount_paid": {"type": "float"}}

def log(*a): print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)

def keychain(service):
    """Secret by Keychain service name. In the cloud job there is no Keychain: RECALL_KEYCHAIN_JSON holds
    {service: value} for the same names. On the Mac nothing sets it, so the login Keychain is read as before."""
    cloud = os.environ.get("RECALL_KEYCHAIN_JSON")
    if cloud: return (json.loads(cloud).get(service) or "").strip()
    if not shutil.which("security"): return ""
    return subprocess.run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True).stdout.strip()

def selected(names):
    """RECALL_ONLY / RECALL_SKIP (comma lists) pick the sources: the cloud job runs only the sources that need
    no Mac, and the Mac skips those once the cloud job is live, so each source has one writer."""
    only = {x.strip() for x in os.environ.get("RECALL_ONLY", "").split(",") if x.strip()}
    skip = {x.strip() for x in os.environ.get("RECALL_SKIP", "").split(",") if x.strip()}
    unknown = (only | skip) - set(names)
    if unknown: raise SystemExit(f"unknown source(s) in RECALL_ONLY/RECALL_SKIP: {', '.join(sorted(unknown))}")
    return [n for n in names if (not only or n in only) and n not in skip]

def whatsapp(since):
    E0 = 978307200
    tmp = Path(tempfile.mkdtemp())
    # os.listdir (not glob) so a macOS privacy block shows up as an error instead of "no such table"
    for n in os.listdir(WA_DB.parent):
        if n.startswith("ChatStorage.sqlite"): shutil.copy(WA_DB.parent / n, tmp / n)
    c = sqlite3.connect(tmp / "ChatStorage.sqlite")
    chats = {r[0]: (r[1] or r[3] or "?", r[2]) for r in c.execute("select Z_PK,ZPARTNERNAME,ZSESSIONTYPE,ZCONTACTJID from ZWACHATSESSION")}
    gm = {r[0]: (r[1] or r[2] or (r[3] or "").split("@")[0]) for r in c.execute("select Z_PK,ZCONTACTNAME,ZFIRSTNAME,ZMEMBERJID from ZWAGROUPMEMBER")}
    # re-read 1 day before `since` so a conversation that continued is re-chunked with the same id
    # voice notes: text comes from transcripts.json (written by transcribe.py), keyed by media path
    tr = json.loads((HERE / "transcripts.json").read_text()) if (HERE / "transcripts.json").exists() else {}
    rows = c.execute("""select m.ZCHATSESSION,m.ZMESSAGEDATE,m.ZISFROMME,m.ZGROUPMEMBER,m.ZPUSHNAME,
            case when m.ZMESSAGETYPE=3 then mi.ZMEDIALOCALPATH else m.ZTEXT end, m.ZMESSAGETYPE
        from ZWAMESSAGE m left join ZWAMEDIAITEM mi on mi.ZMESSAGE=m.Z_PK and m.ZMESSAGETYPE=3
        where ((m.ZTEXT is not null and length(trim(m.ZTEXT))>0) or m.ZMESSAGETYPE=3) and m.ZCHATSESSION is not null and m.ZMESSAGEDATE > ?
        order by m.ZCHATSESSION,m.ZMESSAGEDATE""", (since - 86400 - E0,)).fetchall()
    rows = [(a, b, me, g, pu, (f"(voice note) {tr[x]}" if mt == 3 else x), mt) for a, b, me, g, pu, x, mt in rows if mt != 3 or (x and tr.get(x))]
    c.close(); shutil.rmtree(tmp)
    out, cur = [], None
    def flush():
        if cur and cur["lines"]:
            txt = "\n".join(cur["lines"])
            out.append({"id": f"wa-{cur['pk']}-{int(cur['t0'])}", "source": "whatsapp", "area": "personal", "chat": cur["chat"],
                        "title": cur["chat"], "time": int(cur["t0"]), "time_end": int(cur["t1"]), "people": sorted(cur["people"])[:30],
                        "n_msgs": len(cur["lines"]), "text": (f"WhatsApp chat: {cur['chat']}\n" + txt)[:6000]})
    for chat, d, me, g, push, text, _mt in rows:
        t = d + E0; name, stype = chats.get(chat, ("?", 0)); group = stype == 1
        who = "Me" if me else ((gm.get(g) or push or name) if group else name)
        if cur and (cur["pk"] != chat or t - cur["t1"] > 3 * 3600 or len("\n".join(cur["lines"])) > 1500):
            flush(); cur = None
        if not cur: cur = {"pk": chat, "chat": name, "t0": t, "t1": t, "lines": [], "people": set()}
        cur["lines"].append(f"{who}: {text.strip()}"); cur["t1"] = t; cur["people"].add(who)
    flush()
    return out

def whatsapp_file(since):
    import wa_files   # Mac only: needs Apple's OCR, which the cloud job does not have
    return wa_files.whatsapp_file(since)

def claims(since):
    import claims as c   # Mac only: Keychain password for Discovery PDFs, WhatsApp files, Gmail drafts
    return c.claims(since)

def investec(days):
    # read-only Investec keys come from the login Keychain (store_keychain.sh)
    d = HERE / "investec"
    names = ("INVESTEC_CLIENT_ID", "INVESTEC_CLIENT_SECRET", "INVESTEC_API_KEY")
    out, errs = [], []
    for owner, prefix, envfile in ((OWNER.title(), "", "op.env"), (PARTNER.title(), "partner-", "op-partner.env")):
        keys = {n: keychain(f"recall-investec-{prefix}{n}") for n in names}
        ok = all(keys.values())
        cmd = (["node", "transactions.mjs", str(days)] if ok else ["op", "run", f"--env-file={envfile}", "--", "node", "transactions.mjs", str(days)])
        r = subprocess.run(cmd, cwd=d, env={**os.environ, "RECALL_JSON": "1", **(keys if ok else {})}, capture_output=True, text=True, timeout=300)
        line = next((l for l in r.stdout.splitlines() if l.startswith("RECALL_JSON:")), None)
        if not line: errs.append(f"{owner}: " + ((r.stderr or "no output").strip().splitlines() or ["no output"])[-1]); continue
        seen = {}
        for x in json.loads(line[len("RECALL_JSON:"):]):
            key = ("" if owner == OWNER.title() else "partner|") + f"{x['account']}|{x['date']}|{x['description']}|{x['amount']}"
            # two identical purchases on the same day are two rows: the 2nd gets "#2" (the 1st keeps its old id)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1: key += f"#{seen[key]}"
            t = int(time.mktime(time.strptime(x["date"][:10], "%Y-%m-%d")))
            out.append({"id": "bank-" + hashlib.sha1(key.encode()).hexdigest()[:20], "source": "bank", "area": "money", "owner": owner.lower(),
                        "title": x["description"], "account": f"Investec {owner} {x['account']}", "amount": float(x["amount"]), "currency": "ZAR",
                        "time": t, "text": f"{x['description']} · {x['amount']:+.2f} ZAR · Investec {owner} {x['account']} · {x['date'][:10]} · {x.get('kind') or ''}"})
    if errs and not out: raise RuntimeError("; ".join(errs))
    if errs: log("investec partial:", "; ".join(errs))
    return out

def uber(since):
    """Uber + Uber Eats receipts from a personal Gmail over IMAP (app password)."""
    user, pw = os.environ.get("GMAIL_PERSONAL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not (user and pw): raise RuntimeError("GMAIL_PERSONAL_ADDRESS / GMAIL_APP_PASSWORD not set, skipped")
    m = imaplib.IMAP4_SSL("imap.gmail.com"); m.login(user, pw); m.select('"[Gmail]/All Mail"', readonly=True)
    after = time.strftime("%Y/%m/%d", time.gmtime(since - 86400))
    _, data = m.search(None, "X-GM-RAW", f'"from:uber.com after:{after} -subject:invites"')
    out = []
    for num in data[0].split():
        _, msg = m.fetch(num, "(X-GM-MSGID RFC822)")
        gid = re.search(rb"X-GM-MSGID (\d+)", msg[0][0]).group(1).decode()
        e = email.message_from_bytes(msg[0][1])
        subj = str(email.header.make_header(email.header.decode_header(e.get("Subject", ""))))
        body = ""
        for part in e.walk():
            if part.get_content_type() in ("text/plain", "text/html") and not part.get_filename():
                raw = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
                body = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"(?s)<(style|script).*?</\1>|<[^>]+>", " ", raw))).strip()
                if part.get_content_type() == "text/plain": break
        t = int(email.utils.parsedate_to_datetime(e["Date"]).timestamp())
        eats = "eats" in (subj + body[:300]).lower()
        amt = re.search(r"Total\s*(R|ZAR|€|\$|£)\s?([\d\s.,]+\d)", body)
        row = {"id": f"uber-{gid}", "source": "uber", "area": "money", "title": subj, "time": t, "account": "Uber Eats" if eats else "Uber",
               "text": f"{'Uber Eats order' if eats else 'Uber trip'} · {subj} · {body[:2500]}"}
        if amt:
            v = amt.group(2).replace(" ", ""); v = v[:-3].replace(",", "").replace(".", "") + "." + v[-2:] if re.search(r"[.,]\d\d$", v) else v.replace(",", "").replace(".", "")
            row["amount"] = -float(v)
            row["currency"] = {"R": "ZAR", "€": "EUR", "$": "USD", "£": "GBP"}.get(amt.group(1), amt.group(1))
        out.append(row)
    m.logout()
    return out

IM_DB = Path.home() / "Library/Messages/chat.db"

def _digits(x): return re.sub(r"\D", "", x or "")[-9:]

def _wa_names():
    """phone (last 9 digits) -> name, borrowed from WhatsApp so iMessage shows names, not numbers."""
    try:
        tmp = Path(tempfile.mkdtemp())
        for f in WA_DB.parent.glob("ChatStorage.sqlite*"): shutil.copy(f, tmp / f.name)
        c = sqlite3.connect(tmp / "ChatStorage.sqlite")
        m = {_digits(j.split("@")[0]): n for j, n in c.execute("select ZCONTACTJID,ZPARTNERNAME from ZWACHATSESSION where ZSESSIONTYPE=0") if j and n}
        c.close(); shutil.rmtree(tmp); return m
    except Exception: return {}

def _attributed_text(blob):
    """Newer macOS stores message text only in attributedBody (an NSArchiver typedstream)."""
    if not blob: return None
    try:
        b = blob.split(b"NSString", 1)[1][5:]
        if b[0] == 0x81: n, b = int.from_bytes(b[1:3], "little"), b[3:]
        elif b[0] == 0x82: n, b = int.from_bytes(b[1:5], "little"), b[5:]
        else: n, b = b[0], b[1:]
        return b[:n].decode("utf-8", "ignore")
    except Exception: return None

def imessage(since):
    E0 = 978307200
    tmp = Path(tempfile.mkdtemp())
    # os.listdir (not glob) so a macOS privacy block shows up as an error instead of an empty copy
    for n in os.listdir(IM_DB.parent):
        if n.startswith("chat.db"): shutil.copy(IM_DB.parent / n, tmp / n)
    c = sqlite3.connect(tmp / "chat.db")
    names = _wa_names()
    nm = lambda h: names.get(_digits(h)) or h or "?"
    chats = {r[0]: (r[1], r[2]) for r in c.execute("select ROWID, display_name, chat_identifier from chat")}
    rows = c.execute("""select cmj.chat_id, m.date/1000000000 + ?, m.is_from_me, h.id, m.text, m.attributedBody, m.service
        from message m join chat_message_join cmj on cmj.message_id = m.ROWID left join handle h on h.ROWID = m.handle_id
        where m.date/1000000000 + ? > ? and m.associated_message_type = 0 order by cmj.chat_id, m.date""",
        (E0, E0, since - 86400)).fetchall()
    c.close(); shutil.rmtree(tmp)
    out, cur = [], None
    def flush():
        if cur and cur["lines"]:
            out.append({"id": f"im-{cur['pk']}-{int(cur['t0'])}", "source": "imessage", "area": "personal", "chat": cur["chat"],
                        "title": cur["chat"], "time": int(cur["t0"]), "time_end": int(cur["t1"]), "people": sorted(cur["people"])[:30],
                        "n_msgs": len(cur["lines"]), "text": (f"iMessage chat: {cur['chat']}\n" + "\n".join(cur["lines"]))[:6000]})
    for chat, t, me, h, text, ab, svc in rows:
        text = (text or _attributed_text(ab) or "").replace("￼", "").strip()
        if not text: continue
        dn, ident = chats.get(chat, (None, None))
        name = dn or nm(ident)
        who = "Me" if me else nm(h)
        if cur and (cur["pk"] != chat or t - cur["t1"] > 3 * 3600 or len("\n".join(cur["lines"])) > 1500):
            flush(); cur = None
        if not cur: cur = {"pk": chat, "chat": name, "t0": t, "t1": t, "lines": [], "people": set()}
        cur["lines"].append(f"{who}: {text}"); cur["t1"] = t; cur["people"].add(who)
    flush()
    return out

def _mail_text(e):
    body = ""
    for part in e.walk():
        if part.get_content_type() in ("text/plain", "text/html") and not part.get_filename():
            try: raw = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
            except Exception: continue
            body = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"(?s)<(style|script).*?</\1>|<[^>]+>", " ", raw))).strip()
            if part.get_content_type() == "text/plain": break
    return body

def _hdr(e, k):
    try: return str(email.header.make_header(email.header.decode_header(e.get(k, "") or "")))
    except Exception: return e.get(k, "") or ""

def gmail(since):
    """Every personal Gmail account in gmail_accounts.json: [{"address": "...", "password_ref": "op://..."}].
    Skips promotions, social, spam and trash. First run goes back to GMAIL_BACKFILL_DAYS (default 3 years)."""
    cfg = HERE / "gmail_accounts.json"
    if not cfg.exists(): raise RuntimeError("gmail_accounts.json not found, skipped")
    out = []
    for acct in json.loads(cfg.read_text()):
        addr = acct["address"]
        ref = acct.get("password_ref", "")
        pw = acct.get("password") or (keychain(ref[9:]) if ref.startswith("keychain:")
                                      else subprocess.run(["op", "read", ref], capture_output=True, text=True, check=True).stdout.strip())
        if not pw: raise RuntimeError(f"no password for {addr}")
        m = imaplib.IMAP4_SSL("imap.gmail.com"); m.login(addr, pw.replace(" ", ""))
        # the All Mail folder name depends on the Gmail language ("[Gmail]/Tous les messages" in French)
        allbox = next((l.decode().rsplit(' "/" ', 1)[1] for l in m.list()[1] if b"\\All" in l), '"[Gmail]/All Mail"')
        if m.select(allbox, readonly=True)[0] != "OK": raise RuntimeError(f"cannot open {allbox}")
        after = time.strftime("%Y/%m/%d", time.gmtime(since - 86400))
        _, data = m.uid("search", None, "X-GM-RAW", f'"after:{after} -category:promotions -category:social -in:spam -in:trash"')
        uids = data[0].split()
        log("gmail", addr, len(uids), "messages to fetch")
        for i in range(0, len(uids), 100):
            _, resp = m.uid("fetch", b",".join(uids[i:i + 100]), "(X-GM-MSGID X-GM-THRID BODY.PEEK[])")
            for item in resp:
                if not isinstance(item, tuple): continue
                gid = re.search(rb"X-GM-MSGID (\d+)", item[0]).group(1).decode()
                thr = re.search(rb"X-GM-THRID (\d+)", item[0]).group(1).decode()
                e = email.message_from_bytes(item[1])
                try: t = int(email.utils.parsedate_to_datetime(e["Date"]).timestamp())
                except Exception: t = since
                subj, frm, to = _hdr(e, "Subject"), _hdr(e, "From"), _hdr(e, "To")
                people = [n or a for n, a in email.utils.getaddresses([frm, to, _hdr(e, "Cc")])][:20]
                out.append({"id": f"gm-{gid}", "source": "gmail", "area": "personal", "account": addr, "chat": thr,
                            "title": subj or "(no subject)", "time": t, "people": people,
                            "text": f"Email · {subj}\nFrom: {frm}\nTo: {to}\n{_mail_text(e)[:4000]}"})
        m.logout()
    return out

PHOTOS = Path.home() / "Pictures/Photos Library.photoslibrary"
PLACE_CATS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 1010, 1700}

def photos(since):
    """iPhone/iCloud photos via the Mac Photos library: Apple's own on-device labels (scenes, places, people,
    text found in the photo, album/memory titles) become searchable text. No images leave the Mac."""
    import struct, uuid as uuidlib
    E0 = 978307200
    tmp = Path(tempfile.mkdtemp())
    for f in (PHOTOS / "database").glob("Photos.sqlite*"): shutil.copy(f, tmp / f.name)
    for f in (PHOTOS / "database/search").glob("psi.sqlite*"): shutil.copy(f, tmp / f.name)
    p = sqlite3.connect(tmp / "Photos.sqlite"); q = sqlite3.connect(tmp / "psi.sqlite")
    assets = {u: (pk, d, kind, fav) for pk, u, d, kind, fav in p.execute(
        "select Z_PK, ZUUID, ZDATECREATED, ZKIND, ZFAVORITE from ZASSET where ZTRASHEDSTATE=0 and ZDATECREATED + ? > ?", (E0, since - 86400))}
    people = {}
    for a, n in p.execute("""select f.ZASSETFORFACE, per.ZFULLNAME from ZDETECTEDFACE f join ZPERSON per on per.Z_PK=f.ZPERSONFORFACE
                             where per.ZFULLNAME is not null and per.ZFULLNAME != ''"""):
        people.setdefault(a, set()).add(n)
    labels = {}
    for u0, u1, cat, txt in q.execute("""select a.uuid_0, a.uuid_1, g.category, g.content_string from ga
                                        join assets a on a.rowid=ga.assetid join groups g on g.rowid=ga.groupid
                                        where g.category not in (2100, 1401)"""):
        u = str(uuidlib.UUID(bytes=struct.pack("<qq", u0, u1))).upper()
        if u in assets: labels.setdefault(u, []).append((cat, (txt or "").strip("\x00").strip()))
    p.close(); q.close(); shutil.rmtree(tmp)
    out = []
    for u, (pk, d, kind, fav) in assets.items():
        t = int(d + E0); ls = labels.get(u, [])
        place = list(dict.fromkeys(x for c, x in ls if c in PLACE_CATS))[:8]
        ocr = " ".join(dict.fromkeys(x for c, x in ls if c == 1203))[:600]
        other = list(dict.fromkeys(x for c, x in ls if c not in PLACE_CATS and c != 1203))[:40]
        who = sorted(people.get(pk, []))
        what = "Video" if kind == 1 else "Photo"
        day = time.strftime("%d %b %Y", time.localtime(t))
        text = " · ".join(x for x in [f"{what} · {day}", ", ".join(place), ("with " + ", ".join(who)) if who else "",
                                      ", ".join(other), ("text in photo: " + ocr) if ocr else "", "favourite" if fav else ""] if x)
        if len(text) <= 40: continue  # no labels at all: nothing to search on
        row_thumb = None
        for g in (f"resources/derivatives/{u[0]}/{u}_1_105_c.jpeg", f"resources/derivatives/masters/{u[0]}/{u}_4_5005_c.jpeg"):
            if (PHOTOS / g).exists():
                import base64; raw = (PHOTOS / g).read_bytes()
                if len(raw) > 60000:  # shrink big derivatives instead of dropping them (they had no thumbnail before)
                    try:
                        import io; from PIL import Image
                        im = Image.open(io.BytesIO(raw)); im.thumbnail((480, 480)); bb = io.BytesIO(); im.convert("RGB").save(bb, "JPEG", quality=70); raw = bb.getvalue()
                    except Exception: pass
                row_thumb = base64.b64encode(raw).decode(); break
        out.append({**({"thumb": row_thumb} if row_thumb and len(row_thumb) < 90000 else {}), "id": f"ph-{u}", "source": "photos", "area": "personal", "time": t, "people": who,
                    "title": f"{what} · {', '.join(place[:2]) or day}", "text": text[:3000]})
    return out

def strava(since):
    import urllib.parse, urllib.request
    tokf = HERE / "strava_token.json"
    if not tokf.exists(): raise RuntimeError("not authorised yet (run strava_auth.py), skipped")
    tok = json.loads(tokf.read_text())
    if tok["expires_at"] < time.time() + 300:
        data = urllib.parse.urlencode({"client_id": os.environ["STRAVA_CLIENT_ID"], "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
                                       "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}).encode()
        t = json.load(urllib.request.urlopen("https://www.strava.com/oauth/token", data))
        tok = {k: t[k] for k in ("access_token", "refresh_token", "expires_at")}; tokf.write_text(json.dumps(tok))
    out, page = [], 1
    while True:
        req = urllib.request.Request(f"https://www.strava.com/api/v3/athlete/activities?after={since - 86400}&per_page=200&page={page}",
                                     headers={"Authorization": f"Bearer {tok['access_token']}"})
        acts = json.load(urllib.request.urlopen(req))
        if not acts: break
        for a in acts:
            km = (a.get("distance") or 0) / 1000; mins = (a.get("moving_time") or 0) / 60
            pace = f" · pace {int(mins / km)}:{int((mins / km % 1) * 60):02d}/km" if km > 0.5 and a.get("sport_type", "").endswith("Run") else ""
            t = int(time.mktime(time.strptime(a["start_date_local"][:19], "%Y-%m-%dT%H:%M:%S")))
            out.append({"id": f"strava-{a['id']}", "source": "strava", "area": "health", "title": a.get("name") or a.get("sport_type"),
                        "time": t, "sport": a.get("sport_type", ""), "distance_km": round(km, 2), "moving_min": round(mins, 1),
                        "text": f"{a.get('sport_type')} · {a.get('name')} · {km:.1f} km · {int(mins)} min{pace} · "
                                f"elevation {a.get('total_elevation_gain', 0):.0f} m · avg HR {a.get('average_heartrate', 'n/a')} · {a['start_date_local'][:10]}"})
        page += 1
    return out

def garmin(since):
    """Garmin Connect (unofficial garminconnect lib). Tokens live in .garmin_tokens; first login needs
    GARMIN_EMAIL + the password in Keychain service recall-garmin (run garmin_login.py once)."""
    from garminconnect import Garmin
    from datetime import date, timedelta
    tok = HERE / ".garmin_tokens"
    if not tok.exists(): raise RuntimeError("not logged in yet (run garmin_login.py), skipped")
    g = Garmin(); g.login(str(tok))
    def v(d, *ks):
        for k in ks: d = (d or {}).get(k) if isinstance(d, dict) else None
        return d
    def hm(sec): return f"{int(sec // 3600)}h{int(sec % 3600 // 60):02d}" if sec else "n/a"
    out, day, end = [], date.fromtimestamp(max(since, time.time() - 2 * 365 * 86400)), date.today()
    while day <= end:
        ds = day.isoformat()
        try: st = g.get_stats(ds) or {}
        except Exception: st = {}
        try: sl = v(g.get_sleep_data(ds), "dailySleepDTO") or {}
        except Exception: sl = {}
        try: hrv = v(g.get_hrv_data(ds), "hrvSummary") or {}
        except Exception: hrv = {}
        f = {"steps": st.get("totalSteps"), "rhr": st.get("restingHeartRate"), "stress": st.get("averageStressLevel"),
             "bb_high": st.get("bodyBatteryHighestValue"), "bb_low": st.get("bodyBatteryLowestValue"),
             "sleep_s": sl.get("sleepTimeSeconds"), "deep_s": sl.get("deepSleepSeconds"), "rem_s": sl.get("remSleepSeconds"),
             "sleep_score": v(sl, "sleepScores", "overall", "value"), "hrv": hrv.get("lastNightAvg"), "hrv_status": hrv.get("status")}
        if any(x is not None for x in f.values()):
            t = int(time.mktime(day.timetuple()))
            nums = {"resting_hr": f["rhr"], "stress": f["stress"], "sleep_score": f["sleep_score"], "hrv": f["hrv"]}
            ints = {"steps": f["steps"], "bb_min": f["bb_low"], "bb_max": f["bb_high"]}
            out.append({"id": f"garmin-day-{ds}", "source": "garmin", "area": "health", "title": f"Garmin day {ds}", "time": t,
                        "kind": "day", "month": ds[:7],  # Garmin's calendar day is already local time
                        **{k: float(x) for k, x in nums.items() if x is not None}, **{k: int(x) for k, x in ints.items() if x is not None},
                        "text": " · ".join(x for x in [f"Garmin {ds}",
                                f"sleep {hm(f['sleep_s'])} (score {f['sleep_score'] or 'n/a'}, deep {hm(f['deep_s'])}, REM {hm(f['rem_s'])})" if f["sleep_s"] else "",
                                f"resting HR {f['rhr']}" if f["rhr"] else "", f"HRV {f['hrv']} {(f['hrv_status'] or '').lower()}".strip() if f["hrv"] else "",
                                f"steps {f['steps']}" if f["steps"] is not None else "",
                                f"body battery {f['bb_low']}-{f['bb_high']}" if f["bb_high"] else "", f"stress {f['stress']}" if f["stress"] else ""] if x)})
        day += timedelta(days=1)
    start = date.fromtimestamp(max(since, time.time() - 2 * 365 * 86400)).isoformat()
    for a in g.get_activities_by_date(start, end.isoformat()) or []:
        km = (a.get("distance") or 0) / 1000; mins = (a.get("duration") or 0) / 60
        typ = v(a, "activityType", "typeKey") or "activity"
        pace = f" · pace {int(mins / km)}:{int((mins / km % 1) * 60):02d}/km" if km > 0.5 and "run" in typ else ""
        t = int(time.mktime(time.strptime(a["startTimeLocal"][:19], "%Y-%m-%d %H:%M:%S")))
        nums = {"avg_hr": a.get("averageHR"), "max_hr": a.get("maxHR"), "elev_m": a.get("elevationGain")}
        out.append({"id": f"garmin-act-{a['activityId']}", "source": "garmin", "area": "health", "title": a.get("activityName") or typ, "time": t,
                    "kind": "activity", "month": a["startTimeLocal"][:7], "sport": typ,  # startTimeLocal is local time
                    **({"distance_km": round(km, 3)} if a.get("distance") is not None else {}),
                    **({"duration_min": round(mins, 2)} if a.get("duration") is not None else {}),
                    **({"pace_s_km": round(mins * 60 / km, 1)} if km > 0 else {}),
                    **{k: float(x) for k, x in nums.items() if x is not None},
                    "text": f"Garmin {typ} · {a.get('activityName') or ''} · {km:.1f} km · {int(mins)} min{pace} · avg HR {a.get('averageHR') or 'n/a'}"
                            f" · max HR {a.get('maxHR') or 'n/a'} · elevation {a.get('elevationGain') or 0:.0f} m · {a['startTimeLocal'][:10]}"})
    return out

def run_reader(sub, script, keychain_prefix, names, args=()):
    """Runs a reader in recall/<sub> with RECALL_JSON=1. Secrets come from Keychain
    (service <keychain_prefix><VAR>), else from `op run` with <sub>/op.env. Returns the parsed JSON."""
    keys = {n: keychain(f"{keychain_prefix}{n}") for n in names}
    ok = all(keys.values())
    cmd = (["node", script, *args] if ok else ["op", "run", "--env-file=op.env", "--", "node", script, *args])
    r = subprocess.run(cmd, cwd=HERE / sub, env={**os.environ, "RECALL_JSON": "1", **(keys if ok else {})}, capture_output=True, text=True, timeout=180)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RECALL_JSON:")), None)
    if not line: raise RuntimeError(f"{sub}: " + ((r.stderr or "no output").strip().splitlines() or ["no output"])[-1])
    return json.loads(line[len("RECALL_JSON:"):])

def run_envfile_reader(sub, args, timeout=300):
    r = subprocess.run(["node", "--env-file=.env", *args], cwd=HERE / sub, env={**os.environ, "RECALL_JSON": "1"},
                       capture_output=True, text=True, timeout=timeout)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RECALL_JSON:")), None)
    if not line: raise RuntimeError(f"{sub}: " + ((r.stderr or "no output").strip().splitlines() or ["no output"])[-1])
    return json.loads(line[len("RECALL_JSON:"):])

def eb_owner(holder):
    return "joint" if " & " in (holder or "") else PARTNER if PARTNER_HOLDER and re.search(PARTNER_HOLDER, holder or "", re.I) else OWNER

def ebank(since):
    """Bank transactions from any PSD2 bank linked through Enable Banking (see enablebanking/)."""
    days = max(2, int((time.time() - since) // 86400) + 2)
    out, seen = [], {}
    for x in run_envfile_reader("enablebanking", ["transactions.mjs", str(days)]):
        owner = eb_owner(x.get("holder"))
        key = x.get("ref") or f"{x['bank']}|{x['date']}|{x['description']}|{x['amount']}"
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1 and not x.get("ref"): key += f"#{seen[key]}"
        t = int(time.mktime(time.strptime(x["date"][:10], "%Y-%m-%d")))
        desc = x["description"] or x.get("counterparty") or "?"
        out.append({"id": "bank-eb-" + hashlib.sha1(f"{x['bank']}|{key}".encode()).hexdigest()[:20], "source": "bank", "area": "money",
                    "owner": owner, "title": desc, "account": f"{x['bank']} {x['currency']}", "amount": float(x["amount"]), "currency": x["currency"],
                    "time": t, "text": f"{desc} · {x['amount']:+.2f} {x['currency']} · {x['bank']} {owner.title()} · {x['date'][:10]}"})
    return out

def balances(since):
    """One row per Investec account per day (owner and partner): current balance, plus its ZAR value."""
    d = HERE / "investec"
    names = ("INVESTEC_CLIENT_ID", "INVESTEC_CLIENT_SECRET", "INVESTEC_API_KEY")
    rates = None
    out, errs, today = [], [], time.strftime("%Y-%m-%d")
    for owner, prefix in ((OWNER, ""), (PARTNER, "partner-")):
        keys = {n: keychain(f"recall-investec-{prefix}{n}") for n in names}
        if not all(keys.values()): errs.append(f"{owner}: no Keychain keys"); continue
        r = subprocess.run(["node", "balances.mjs"], cwd=d, env={**os.environ, "RECALL_JSON": "1", **keys}, capture_output=True, text=True, timeout=120)
        line = next((l for l in r.stdout.splitlines() if l.startswith("RECALL_JSON:")), None)
        if not line: errs.append(f"{owner}: " + ((r.stderr or "no output").strip().splitlines() or ["no output"])[-1]); continue
        for a in json.loads(line[len("RECALL_JSON:"):]):
            cur, bal = a.get("currency") or "ZAR", float(a.get("current") or 0)
            if cur != "ZAR" and rates is None:
                rates = json.load(urllib.request.urlopen("https://open.er-api.com/v6/latest/ZAR"))["rates"]
            zar = bal if cur == "ZAR" else bal / rates[cur]
            acct = f"Investec {a.get('product') or a.get('name')} {a.get('number') or ''}".strip()
            slug = re.sub(r"[^a-z0-9]+", "-", acct.lower()).strip("-")
            out.append({"id": f"balance-{owner}-{slug}-{today}", "source": "balance", "area": "money", "owner": owner, "account": acct,
                        "title": f"{acct} balance", "currency": cur, "amount": bal, "zar_value": round(zar, 2), "time": int(time.time()),
                        "text": f"Balance {today} · {owner.title()} · {acct} · {bal:,.2f} {cur}" + ("" if cur == "ZAR" else f" (R{zar:,.2f})")})
    def row(owner, acct, cur, amount, extra="", source="balance"):
        nonlocal rates
        if cur != "ZAR" and rates is None:
            rates = json.load(urllib.request.urlopen("https://open.er-api.com/v6/latest/ZAR"))["rates"]
        zar = amount if cur == "ZAR" else amount / rates[cur]
        slug = re.sub(r"[^a-z0-9]+", "-", acct.lower()).strip("-")
        if len(f"balance-{owner}-{slug}-{today}") > 63:  # turbopuffer ids must stay under 64 bytes
            slug = slug[:20] + "-" + hashlib.sha1(slug.encode()).hexdigest()[:8]
        out.append({"id": f"balance-{owner}-{slug}-{today}", "source": source, "area": "money", "owner": owner, "account": acct,
                    "title": f"{acct} balance", "currency": cur, "amount": float(amount), "zar_value": round(zar, 2), "time": int(time.time()),
                    "text": f"Balance {today} · {owner.title()} · {acct} · {amount:,.2f} {cur}" + ("" if cur == "ZAR" else f" (R{zar:,.2f})") + extra})
    try:  # Interactive Brokers: one row for the account total, one per position
        for a in run_reader("ibkr", "statement.mjs", "recall-ibkr-", ("FLEX_TOKEN", "FLEX_QUERY_ID")):
            row(OWNER, f"IBKR {a['account']} total", a["currency"], a["nav"], f" · as of {a.get('date')}")
            for pos in a.get("positions", []):
                row(OWNER, f"IBKR {a['account']} {pos['symbol']}", pos["currency"], pos["value"],
                    f" · {pos['quantity']:g} x {pos['price']:g} · {htmllib.unescape(pos.get('name') or '')} · position (inside the IBKR total)", source="holding")
    except Exception as e: errs.append(f"ibkr: {e}")
    try:  # Trezor: public xpubs / addresses only
        for c in run_reader("trezor", "balances.mjs", "recall-trezor-", ("BTC_XPUBS", "ETH_ADDRESSES"))["rows"]:
            row(OWNER, f"Trezor {c['coin']} {c['key']}", "EUR", c["eur"], f" · {c['amount']:g} {c['coin']}")
    except Exception as e: errs.append(f"trezor: {e}")
    try:  # PSD2 banks through Enable Banking
        for a in run_envfile_reader("enablebanking", ["cli.mjs", "json"]):
            if a["amount"] == 0: continue
            kind = "Savings" if a.get("cashType") == "SVGS" else "Current"
            row(eb_owner(a.get("holder")), f"{a['bank']} {kind} {a['currency']} {a.get('iban') or ''}".strip(), a["currency"], a["amount"])
    except Exception as e: errs.append(f"enablebanking: {e}")
    try:  # Shareworks (employee stock) through Plaid
        for a in run_envfile_reader("plaid", ["shareworks.mjs"]):
            q = sum(h["quantity"] for h in a.get("holdings", []))
            row(OWNER, f"Shareworks {a['name']} {a.get('mask') or ''}".strip(), a.get("currency") or "USD", a["current"] or 0, f" · {q:g} shares")
    except Exception as e: errs.append(f"shareworks: {e}")
    # one net-worth summary row per day: total ZAR by owner and by asset type (holdings are already inside the IBKR total)
    kind = lambda acct: ("crypto" if acct.startswith("Trezor") else "public equities" if acct.startswith("IBKR")
                         else "private equity" if acct.startswith("Shareworks") else "cash")
    tops = [r for r in out if r["source"] == "balance"]
    if tops:
        by_owner, by_kind = {}, {}
        for r in tops:
            by_owner[r["owner"]] = by_owner.get(r["owner"], 0) + r["zar_value"]
            by_kind[kind(r["account"])] = by_kind.get(kind(r["account"]), 0) + r["zar_value"]
        total = sum(by_owner.values())
        fmt = lambda d: ", ".join(f"{k} R{v:,.0f}" for k, v in sorted(d.items(), key=lambda kv: -kv[1]))
        out.append({"id": f"networth-{today}", "source": "networth", "area": "money", "owner": "household", "account": "Net worth",
                    "title": f"Net worth {today}", "currency": "ZAR", "amount": round(total, 2), "zar_value": round(total, 2), "time": int(time.time()),
                    "text": f"Net worth {today} · household total R{total:,.2f} (not counted again in sums: this is the summary row) · "
                            f"by owner: {fmt(by_owner)} · by type: {fmt(by_kind)}" + (f" · missing: {'; '.join(errs)}" if errs else "")})
    if errs and not out: raise RuntimeError("; ".join(errs))
    if errs: log("balances partial:", "; ".join(errs))
    return out

def push(ns, rows):
    rows = list({r["id"]: r for r in rows}.values())  # turbopuffer rejects a batch with duplicate ids
    n = 0
    for i in range(0, len(rows), 128):
        for a in range(30):
            try:
                n += ns.write(upsert_rows=rows[i:i + 128], distance_metric="cosine_distance", schema=SCHEMA).rows_affected; break
            except Exception as e:
                # a 4xx (bad key, bad schema) will never succeed: fail now instead of retrying for 13 minutes
                if a == 29 or 400 <= (getattr(e, "status_code", 0) or 0) < 500 and getattr(e, "status_code", 0) != 429: raise
                time.sleep(min(30, 2 ** a))
    return n

def main():
    days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else None
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    ns = turbopuffer.Turbopuffer(region=REGION).namespace(NS)
    now = int(time.time())
    sources = {"whatsapp": lambda s: whatsapp(s), "investec": lambda s: investec(max(2, (now - s) // 86400 + 2)), "imessage": imessage,
               "gmail": gmail, "photos": photos, "strava": lambda s: strava(s if s > 0 else 0), "garmin": garmin, "ebank": ebank, "balances": balances,
               "whatsapp_file": whatsapp_file, "claims": claims}
    for name in selected(list(sources)):
        fn = sources[name]
        first = now - (int(os.environ.get("GMAIL_BACKFILL_DAYS", 3 * 365)) if name == "gmail" else 20 * 365 if name in ("imessage", "photos", "whatsapp_file") else 90) * 86400
        since = now - days * 86400 if days else state.get(name, first)
        try:
            rows = fn(since); log(name, len(rows), "items, upserted", push(ns, rows)); state[name] = now
        except Exception as e:
            log(name, "FAILED:", e)
    STATE.write_text(json.dumps(state))

if __name__ == "__main__": main()
