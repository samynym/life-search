"""Medical claims, on the Mac only: finds invoices in personal Gmail and WhatsApp, checks them, saves a Gmail draft for
each good one, and follows it until the refund. You send every draft yourself. Data stays in claims_state.json.
claims_config.json: {"membership_number", "people": [...], "from", "mode": "list" or "draft", "start": "YYYY-MM-DD",
  "invoice_date_is_service": [practice numbers that print no treatment date]}
  mode "list" shows what it would draft and saves no draft. Invoices older than "start" are listed, never drafted."""
import hashlib, json, os, re, subprocess, time
from datetime import date
from pathlib import Path
import claim_prep, claim_track, filetext, gmail_box

HERE = Path(__file__).resolve().parent
CONFIG, STATE = HERE / "claims_config.json", HERE / "claims_state.json"
PASSWORD_ITEM = "recall-discovery-pdf"
DISCOVERY_IN = ("claims@discovery.co.za", "claimsadjustments@discovery.co.za")
STATEMENTS = "from:(dailyclaims_noreply@discovery.co.za OR dailyclaims@discovery.co.za) has:attachment newer_than:6m"
INVOICES = "has:attachment newer_than:5m -in:spam -in:trash -in:drafts -from:discovery.co.za -from:me"
SENT = "from:me to:(claims@discovery.co.za OR claimsadjustments@discovery.co.za) newer_than:6m"

class FormatUnknown(Exception): pass

def passwords():
    """Discovery PDF password from Keychain, in memory only. Some providers use its first 6 digits."""
    import sync
    pw = sync.keychain(PASSWORD_ITEM)
    return (pw, pw[:6]) if pw else ()

def load():
    s = json.loads(STATE.read_text()) if STATE.exists() else {}
    for k, v in (("next", 1), ("claims", {}), ("seen", []), ("lines", []), ("statements", {}), ("notified", [])): s.setdefault(k, v)
    return s

def save(s):
    tmp = STATE.with_suffix(".tmp"); tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1)); os.chmod(tmp, 0o600); tmp.replace(STATE)

def parse_statement(text):
    """Lines of a Discovery claims statement: provider, service, charged, paid, paid_to, statement, statement_date, payment_ref.
    Not written yet: no statement has been opened, and a guess would give wrong amounts. Waits for the first real one."""
    raise FormatUnknown()

def read_statements(m, s, pws):
    done = {g for g, v in s["statements"].items() if v == "read"}
    for gid, t, e in gmail_box.search(m, STATEMENTS, skip=done):
        for name, data in gmail_box.attachments(e):
            text, st = filetext.file_text(data, name, pws)
            if st != "ok": s["statements"][gid] = st; continue
            try: s["lines"] += parse_statement(text); s["statements"][gid] = "read"
            except FormatUnknown: s["statements"][gid] = "format not known yet"

def add(s, cfg, data, name, sender, t, origin, pws, sent_to_discovery=False):
    """Checks one file and records it when it is a medical invoice. False = look at it again next time."""
    text, st = filetext.file_text(data, name, pws)
    h = hashlib.sha1(data).hexdigest()
    if st == "locked":
        if not re.search(r"(?i)invoice|statement|account|receipt", name): return True
        c = {"provider": re.sub(r"<.*?>|\"", "", sender).strip(), "practice": "", "patient": "", "service": "", "last_service": "", "amount": None, "deadline": "", "problems": ["locked with a password recall does not have"]}
    elif st == "slow": return False
    elif st != "ok" or not claim_prep.is_medical(text): return True
    else: c = claim_prep.check(text, cfg, sender)
    k = claim_prep.key(c, h); old = s["claims"].get(k); seen_on = date.fromtimestamp(t).isoformat()
    s["claims"].pop(h[:16], None) if st == "ok" and h[:16] != k else None   # it was locked before, now it opens
    if sent_to_discovery or c.get("provider_claimed"):
        if old and old["state"] == "drafted" and not old.get("sent"): old["problems"] = ["the provider already sent this one: delete the draft"]
        else: s["claims"][k] = {**(old or {}), **c, "problems": [], "state": "sent by provider", "sent": (old or {}).get("sent") or seen_on, "arrived": (old or {}).get("arrived", seen_on), "file": name, "origin": origin}
    elif not old or old["state"] == "flagged" and not c["problems"]:
        s["claims"][k] = {**c, "state": "flagged" if c["problems"] else "ready", "arrived": seen_on, "file": name, "origin": origin}
    return st != "locked"

def find_invoices(m, s, cfg, pws):
    seen = set(s["seen"])
    for gid, t, e in gmail_box.search(m, INVOICES, skip=seen):
        sender, to = str(e["From"] or ""), f"{e['To']} {e['Cc']}".lower()
        done = True
        if "discovery.co.za" not in sender.lower():
            for name, data in gmail_box.attachments(e):
                done &= add(s, cfg, data, name, sender, t, f"gmail {gid}", pws, any(a in to for a in DISCOVERY_IN))
        if done: s["seen"].append(gid)
    import wa_files
    if not wa_files.SKIP.exists(): return
    cache = wa_files.load_cache()
    for i in wa_files.listing(time.time() - 150 * 86400):
        p = wa_files.local(i); known = cache.get(i["path"] or "")
        if i["id"] in seen or not p: continue
        if known and known["status"] != "locked" and not claim_prep.is_medical(known["text"]): s["seen"].append(i["id"]); continue
        if add(s, cfg, p.read_bytes(), next((w for w in i["words"] if "." in w[-6:]), p.name), i["sender"], i["time"], f"whatsapp {i['path']}", pws): s["seen"].append(i["id"])

def find_sent(m, s, cfg):
    """Drafts you sent (by the reference in the subject), and invoices you sent without recall."""
    refs = {c["ref"]: c for c in s["claims"].values() if c.get("ref")}
    for gid, t, e in gmail_box.search(m, SENT, "\\Sent", skip={x[5:] for x in s["seen"] if x.startswith("sent-")}):
        hit = next((c for r, c in refs.items() if r in str(e["Subject"])), None); when = date.fromtimestamp(t).isoformat()
        if hit: hit["sent"] = when; hit["state"] = "sent"
        else:
            for name, data in gmail_box.attachments(e):
                text, st = filetext.file_text(data, name, passwords())
                if st == "ok" and claim_prep.is_medical(text):
                    c = claim_prep.check(text, cfg); k = claim_prep.key(c, hashlib.sha1(data).hexdigest()); old = s["claims"].get(k, {})
                    if not old.get("sent"): s["claims"][k] = {**c, **old, "problems": [], "state": "sent", "sent": when, "arrived": old.get("arrived", when), "file": name, "origin": f"gmail {gid}"}
        s["seen"].append(f"sent-{gid}")

def original(m, origin, name, pws):
    """The invoice file again, unlocked so Discovery can open it."""
    kind, ref = origin.split(" ", 1)
    if kind == "whatsapp":
        import wa_files
        data = wa_files.local({"path": ref}).read_bytes()
    else:
        data = next(d for n, d in gmail_box.attachments(gmail_box.one(m, ref)) if n == name)
    return filetext.unlock_pdf(data, pws) if data[:5] == b"%PDF-" else data

def make_drafts(m, s, cfg, pws):
    for k, c in s["claims"].items():
        if c["state"] == "drafting":   # the last run stopped half way: look before saving a second one
            if any(True for _ in gmail_box.search(m, f'subject:{c["ref"]}')): c["state"] = "drafted"; continue
        elif not (c["state"] == "ready" and cfg.get("mode") == "draft" and c["arrived"] >= cfg["start"]): continue
        c.setdefault("ref", f"CL-{date.today().year}-{s['next']:04d}")
        if c["state"] == "ready": s["next"] += 1
        c["state"] = "drafting"; save(s)
        gmail_box.save_draft(m, claim_prep.draft(c, c["ref"], cfg, c["file"], original(m, c["origin"], c["file"], pws)))
        c["state"] = "drafted"; save(s)

def bank_refunds():
    import sync, turbopuffer
    ns = turbopuffer.Turbopuffer(region="gcp-us-central1").namespace(sync.NS)
    r = ns.query(rank_by=("time", "desc"), top_k=200, filters=("And", (("source", "Eq", "bank"), ("title", "ContainsAllTokens", "DISC MEMB"), ("time", "Gte", int(time.time()) - 200 * 86400))), include_attributes=["title", "amount", "time"])
    return [{"id": x.id, "title": x.title, "amount": x.amount, "date": date.fromtimestamp(x.time).isoformat()} for x in r.rows or [] if x.amount > 0 and x.title.startswith("DISC MEMB")]

def review(s, bank, today):
    """Status and flag of every claim, plus the refunds with two possible answers."""
    got = claim_track.confirm(s["claims"], s["lines"]); paid, unsure = claim_track.refunds(s["lines"], bank)
    for k, c in s["claims"].items(): c["status"], c["flag"] = claim_track.status(c, got.get(k), s["lines"], paid, today)
    # claims sent before recall started were confirmed in another inbox: their silence means nothing
    for c in s["claims"].values():
        if c["status"] == "sent" and c["sent"] < s["start"]: c["flag"] = ""
    return got, paid, unsure

def rows(s, cfg, got, paid):
    out = []
    for k, c in s["claims"].items():
        lines = [s["lines"][n] for n in got.get(k, [])]; when = c["service"] or c["arrived"]
        extra = {"amount_claimed": float(c["amount"])} if c["amount"] else {}
        if lines: extra |= {"amount_paid": float(sum(l["paid"] for l in lines)), "paid_to": ", ".join(sorted({l["paid_to"] for l in lines}))}
        out.append({"id": f"claim-{k}", "source": "claims", "area": "health", "kind": "claim", "title": f"Claim · {c['provider'] or 'unknown provider'} · {when}", "time": int(time.mktime(time.strptime(when, "%Y-%m-%d"))),
                    "people": [c["patient"]] if c["patient"] else [], "provider": c["provider"], "status": c["status"], "flag": c["flag"], **extra,
                    "text": " · ".join(x for x in (f"Medical claim {c.get('ref', '')}".strip(), c["provider"], f"patient {c['patient']}" if c["patient"] else "", f"service date {when}", f"claimed R{c['amount']:,.2f}" if c["amount"] else "",
                                                     f"Discovery paid R{extra['amount_paid']:,.2f} to {extra['paid_to']}" if lines else "", f"status: {c['status']}", f"FLAG: {c['flag']}" if c["flag"] else "", f"sent {c['sent']}" if c.get("sent") else "") if x)})
    for n, l in enumerate(s["lines"]):
        out.append({"id": "claimline-" + hashlib.sha1(f"{l['statement']}|{n}".encode()).hexdigest()[:20], "source": "claims", "area": "health", "kind": "line", "title": f"Discovery · {l['provider']} · {l['service']}", "provider": l["provider"],
                    "time": int(time.mktime(time.strptime(l["service"], "%Y-%m-%d"))), "amount_claimed": float(l["charged"]), "amount_paid": float(l["paid"]), "paid_to": l["paid_to"], "status": "refunded" if n in paid else "",
                    "text": f"Discovery claim line · {l['provider']} · {l['service']} · charged R{l['charged']:,.2f} · paid R{l['paid']:,.2f} to {l['paid_to']} · statement {l['statement']}"})
    return out

def notify(s):
    new = [k for k, c in s["claims"].items() if c["flag"] and c["arrived"] >= s.get("start", "") and f"{k}|{c['flag']}" not in s["notified"]]
    ready = [k for k, c in s["claims"].items() if c["state"] == "drafted" and f"{k}|drafted" not in s["notified"]]
    s["notified"] += [f"{k}|{s['claims'][k]['flag']}" for k in new] + [f"{k}|drafted" for k in ready]
    if new or ready: subprocess.run(["/usr/bin/osascript", "-e", f'display notification "{len(ready)} claim draft(s) to check and send, {len(new)} new flag(s)" with title "Recall: medical claims"'], capture_output=True)

def claims(since=0):
    import sync
    if not CONFIG.exists(): raise RuntimeError("claims_config.json not found, skipped")
    cfg = json.loads(CONFIG.read_text()); s = load(); s["start"] = cfg["start"]; pws = passwords()
    try:
        with gmail_box.open_gmail() as m:
            read_statements(m, s, pws); find_invoices(m, s, cfg, pws); find_sent(m, s, cfg); make_drafts(m, s, cfg, pws)
    finally: save(s)
    got, paid, unsure = review(s, bank_refunds(), date.today())
    waiting = [v for v in s["statements"].values() if v != "read"]
    if waiting: sync.log(f"claims: {len(waiting)} Discovery statement(s) not read: {', '.join(sorted(set(waiting)))}")
    if unsure: sync.log(f"claims: {len(unsure)} refund(s) with two possible answers, left unmatched")
    notify(s); save(s)
    return rows(s, cfg, got, paid)
