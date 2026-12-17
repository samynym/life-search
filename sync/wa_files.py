#!/usr/bin/env python3
"""Files people sent on WhatsApp (documents and images), read from WhatsApp's local data on this Mac. Reads a copy of
the database: no WhatsApp API or client. Text is kept in wa_files.json so each file is read once. Files stay on the Mac.
  wa_files.py --sample 30    read 30 files and write wa_sample.html; uploads nothing
  wa_files.py                read every file not read yet; uploads nothing (sync.py uploads)"""
import hashlib, html, json, os, random, shutil, sqlite3, sys, tempfile, time
from contextlib import contextmanager
from pathlib import Path
import filetext

HERE = Path(__file__).resolve().parent
WA = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared"
CACHE, SKIP = HERE / "wa_files.json", HERE / "wa_skip_chats.json"   # SKIP: ["chat name", ...] to leave out
E0, PART, MAX_PARTS = 978307200, 3500, 8

@contextmanager
def chat_db():
    """A copy of the chat database. os.listdir, not glob: glob hides a macOS privacy block as an empty folder."""
    tmp = Path(tempfile.mkdtemp())
    try:
        for n in os.listdir(WA):
            if n.startswith("ChatStorage.sqlite"): shutil.copy(WA / n, tmp / n)
        c = sqlite3.connect(tmp / "ChatStorage.sqlite")
        try: yield c
        finally: c.close()
    finally: shutil.rmtree(tmp, ignore_errors=True)

def listing(since):
    """Documents and images other people sent after `since`, newest first."""
    skip = {s.strip().lower() for s in json.loads(SKIP.read_text())} if SKIP.exists() else set()
    with chat_db() as c:
        rows = c.execute("""select m.ZSTANZAID, m.ZCHATSESSION, m.ZMESSAGEDATE, m.ZMESSAGETYPE, s.ZSESSIONTYPE, coalesce(s.ZPARTNERNAME, s.ZCONTACTJID, '?'),
                coalesce(g.ZCONTACTNAME, g.ZFIRSTNAME, m.ZPUSHNAME, g.ZMEMBERJID), mi.ZTITLE, m.ZTEXT, mi.ZMEDIALOCALPATH, mi.ZVCARDSTRING
            from ZWAMESSAGE m join ZWAMEDIAITEM mi on mi.ZMESSAGE=m.Z_PK join ZWACHATSESSION s on s.Z_PK=m.ZCHATSESSION
            left join ZWAGROUPMEMBER g on g.Z_PK=m.ZGROUPMEMBER
            where m.ZMESSAGETYPE in (1,8) and m.ZISFROMME=0 and s.ZSESSIONTYPE in (0,1) and m.ZMESSAGEDATE > ? order by m.ZMESSAGEDATE desc""", (since - E0,)).fetchall()
    out = []
    for sid, chat_pk, d, mt, stype, chat, member, title, text, path, mime in rows:
        if chat.strip().lower() in skip or (mime or "").startswith("audio/"): continue
        words = list(dict.fromkeys(x.strip() for x in (title, text) if x and x.strip()))
        out.append({"id": "waf-" + hashlib.sha1(f"{chat_pk}|{sid}".encode()).hexdigest()[:24], "time": int(d + E0), "chat": chat,
                    "sender": (member or "?") if stype == 1 else chat, "words": words, "path": path, "image": mt == 1})
    return out

def load_cache(): return json.loads(CACHE.read_text()) if CACHE.exists() else {}
def save_cache(cache):
    tmp = CACHE.with_suffix(".tmp"); tmp.write_text(json.dumps(cache, ensure_ascii=False)); os.chmod(tmp, 0o600); tmp.replace(CACHE)

def local(item):
    """The file on disk, or None when WhatsApp never downloaded it."""
    if not item["path"]: return None
    root = (WA / "Message").resolve(); p = (root / item["path"]).resolve()
    return p if p.is_relative_to(root) and p.is_file() else None

def read(items, cache, progress=False):
    todo = [(i, p) for i in items if i["path"] not in cache and (p := local(i))]
    if progress: print(f"{len(todo)} files to read", flush=True)
    for n, (i, p) in enumerate(todo, 1):
        text, status = filetext.file_text(p.read_bytes(), next((w for w in i["words"] if "." in w[-6:]), p.name))
        cache[i["path"]] = {"text": filetext.mask(text), "status": status}
        if n % 100 == 0 or n == len(todo):
            save_cache(cache)
            if progress: print(f"{n}/{len(todo)}", flush=True)
    return cache

def rows(items, cache):
    out = []
    for i in items:
        got = cache.get(i["path"] or "") or {}; text = got.get("text", "")
        if i["image"] and len(text) < 20: continue   # a plain photo: its caption is already in the chat rows
        name = i["words"][0] if i["words"] else ("image" if i["image"] else "document")
        note = {"locked": "locked with a password", "unsupported": "file type not read", "slow": "not readable", "broken": "not readable",
                "empty": "no text inside"}.get(got.get("status"), "" if got else "not downloaded on the Mac")
        day = time.strftime("%d %b %Y", time.localtime(i["time"]))
        head = filetext.mask(f"WhatsApp {'image' if i['image'] else 'file'}: {' · '.join(i['words'])[:500] or name}\nFrom {i['sender']} in {i['chat']} on {day}" + (f" ({note})" if note else ""))
        parts = [text[k:k + PART] for k in range(0, len(text), PART)][:MAX_PARTS] or [""]
        for k, part in enumerate(parts):
            out.append({"id": i["id"] + (f"-{k + 1}" if k else ""), "source": "whatsapp_file", "area": "personal", "chat": i["chat"], "time": i["time"],
                        "title": filetext.mask(name)[:200], "people": [i["sender"]], "kind": "image" if i["image"] else "document", "text": f"{head}\n{part}".strip()})
    return out

def whatsapp_file(since):
    # nothing is uploaded until you have chosen the chats to leave out ([] means none)
    if not SKIP.exists(): raise RuntimeError("wa_skip_chats.json not found, skipped")
    items = listing(since - 14 * 86400)   # 14 days back: WhatsApp often downloads a file days after it arrived
    return rows(items, read(items, load_cache()))

def sample(n):
    items = [i for i in listing(0) if local(i)]; docs = [i for i in items if not i["image"]]; pics = [i for i in items if i["image"]]
    random.seed(1); pick = random.sample(docs, min(n // 2, len(docs))); pick += random.sample(pics, min(n - len(pick), len(pics)))
    cache = read(pick, load_cache()); e = html.escape
    body = "".join(f"<article><h2>{e(i['words'][0] if i['words'] else '(no name)')}</h2><p>{e(i['sender'])} · {e(i['chat'])} · {time.strftime('%d %b %Y', time.localtime(i['time']))} · "
                   f"{'image' if i['image'] else 'document'} · {cache[i['path']]['status']}</p><pre>{e(cache[i['path']]['text'][:1500]) or '(no text)'}</pre></article>" for i in pick)
    f = HERE / "wa_sample.html"
    f.write_text(f"<!doctype html><meta charset=utf-8><title>WhatsApp sample</title><style>body{{background:#F0EEE6;color:#262624;font:16px/1.5 system-ui;max-width:820px;margin:40px auto;padding:0 20px}}article{{background:#fff;border-radius:10px;padding:16px 20px;margin:16px 0}}h2{{font-size:17px;margin:0;overflow-wrap:anywhere}}p{{color:#6b6a63;margin:4px 0}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;max-height:260px;overflow:auto}}</style><h1>{len(pick)} WhatsApp files, as recall reads them</h1>{body}")
    os.chmod(f, 0o600); return f, pick, cache

if __name__ == "__main__":
    if "--sample" in sys.argv: print(sample(int(sys.argv[sys.argv.index("--sample") + 1]))[0])
    else: read(listing(0), load_cache(), progress=True)
