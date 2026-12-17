#!/usr/bin/env python3
"""Transcribe WhatsApp voice notes on this Mac with Whisper (mlx-whisper, Apple Silicon). Writes transcripts.json
next to this file, keyed by WhatsApp media path; sync.py folds them into the chat chunks. Re-runs skip done files."""
import json, os, sqlite3, shutil, sys, tempfile, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
WA = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared"
OUT = HERE / "transcripts.json"
MODEL = os.environ.get("WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
import mlx_whisper
done = json.loads(OUT.read_text()) if OUT.exists() else {}
tmp = Path(tempfile.mkdtemp())
for n in os.listdir(WA):  # not glob: glob hides a macOS privacy block
    if n.startswith("ChatStorage.sqlite"): shutil.copy(WA / n, tmp / n)
c = sqlite3.connect(tmp / "ChatStorage.sqlite")
paths = [r[0] for r in c.execute("""select mi.ZMEDIALOCALPATH from ZWAMESSAGE m join ZWAMEDIAITEM mi on mi.ZMESSAGE=m.Z_PK
                                    where m.ZMESSAGETYPE=3 and mi.ZMEDIALOCALPATH is not null order by m.ZMESSAGEDATE desc""")]
c.close(); shutil.rmtree(tmp)
todo = [p for p in paths if p not in done and (WA / "Message" / p).exists()]
print(f"{len(todo)} voice notes to transcribe ({len(done)} already done)", flush=True)
t0 = time.time()
for i, p in enumerate(todo, 1):
    try:
        r = mlx_whisper.transcribe(str(WA / "Message" / p), path_or_hf_repo=MODEL)
        done[p] = r["text"].strip()
    except Exception as e:
        print("skip", p, e, flush=True); done[p] = ""
    if i % 20 == 0 or i == len(todo):
        OUT.write_text(json.dumps(done, ensure_ascii=False)); print(f"{i}/{len(todo)} {round(time.time() - t0)}s", flush=True)
