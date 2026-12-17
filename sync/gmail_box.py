"""Your personal Gmail over IMAP, for the claims steps: read messages, and save a draft.
It cannot send: there is no SMTP here, and tests/test_claims.py fails if anybody adds a way to send."""
import email, email.policy, imaplib, json, os, re, time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
# the Gmail account the claims steps use: RECALL_CLAIMS_GMAIL, else the first one in gmail_accounts.json
ADDRESS = os.environ.get("RECALL_CLAIMS_GMAIL", "")

@contextmanager
def open_gmail():
    import sync
    accts = json.loads((HERE / "gmail_accounts.json").read_text())
    acct = next((a for a in accts if a["address"] == ADDRESS), None) if ADDRESS else (accts or [None])[0]
    addr = (acct or {}).get("address", ADDRESS)
    ref = (acct or {}).get("password_ref", "")
    pw = sync.keychain(ref[9:]) if ref.startswith("keychain:") else ""
    if not pw: raise RuntimeError("no Gmail app password in Keychain for the personal address")
    m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=60)
    try:
        try: m.login(addr, pw.replace(" ", ""))
        except imaplib.IMAP4.error: raise RuntimeError("Gmail login refused") from None
        yield m
    finally:
        try: m.logout()
        except Exception: pass

def folder(m, flag):
    """Folder names depend on the Gmail language, the flags do not: \\All, \\Sent, \\Drafts."""
    for l in m.list()[1]:
        if flag.encode() in l: return l.decode().rsplit(' "/" ', 1)[1]
    raise RuntimeError(f"Gmail folder {flag} not found")

def search(m, query, box="\\All", skip=()):
    """(message id, time, message) for a Gmail search, oldest first. Opens the folder read only: nothing is marked as read."""
    if m.select(folder(m, box), readonly=True)[0] != "OK": raise RuntimeError("cannot open the Gmail folder")
    q = query.replace("\\", "").replace('"', '\\"')
    uids = m.uid("search", None, "X-GM-RAW", f'"{q}"')[1][0].split()
    ids = {}
    for i in range(0, len(uids), 500):
        for l in m.uid("fetch", b",".join(uids[i:i + 500]), "(X-GM-MSGID)")[1]:
            g, u = re.search(rb"X-GM-MSGID (\d+)", l or b""), re.search(rb"UID (\d+)", l or b"")
            if g and u: ids[u.group(1)] = g.group(1).decode()
    for uid, gid in ids.items():
        if gid in skip: continue
        for item in m.uid("fetch", uid, "(BODY.PEEK[])")[1]:
            if not isinstance(item, tuple): continue
            e = email.message_from_bytes(item[1], policy=email.policy.default)
            try: t = int(email.utils.parsedate_to_datetime(str(e["Date"])).timestamp())
            except Exception: t = 0
            yield gid, t, e

def one(m, gid):
    """One message by its Gmail id."""
    if m.select(folder(m, "\\All"), readonly=True)[0] != "OK": raise RuntimeError("cannot open the Gmail folder")
    uid = m.uid("search", None, "X-GM-MSGID", str(int(gid)))[1][0].split()[0]
    return next(email.message_from_bytes(i[1], policy=email.policy.default) for i in m.uid("fetch", uid, "(BODY.PEEK[])")[1] if isinstance(i, tuple))

def save_draft(m, msg):
    """Puts a message in the Drafts folder. You open it, check it and send it yourself."""
    ok, _ = m.append(folder(m, "\\Drafts"), "(\\Draft)", imaplib.Time2Internaldate(time.time()), msg.as_bytes(policy=email.policy.SMTP))
    if ok != "OK": raise RuntimeError("Gmail did not save the draft")

def attachments(e):
    for p in e.walk():
        name = p.get_filename()
        if not name or p.is_multipart(): continue
        data = p.get_payload(decode=True) or b""
        if len(data) > 5000: yield name, data
