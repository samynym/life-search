# thumbnails for photos whose derivative was too big for the nightly sync (it dropped them instead of resizing)
import os, sys, base64, json, gzip, io, glob
from PIL import Image
L = os.path.expanduser(sys.argv[1]); out = sys.argv[2]
seen = {}
for p in sorted(glob.glob(f"{L}/resources/derivatives/*/*_1_105_c.jpeg")) + sorted(glob.glob(f"{L}/resources/derivatives/masters/*/*_4_5005_c.jpeg")):
    seen.setdefault(os.path.basename(p).split("_")[0], p)
files = [p for p in seen.values() if os.path.getsize(p) > 60000]
part = int(sys.argv[3]); files = files[part * 2000:(part + 1) * 2000]; n = 0
f = gzip.open(f"{out}/t-{part:02d}.jsonl.gz", "wt")
for p in files:
    u = os.path.basename(p).split("_")[0]
    try:
        im = Image.open(p); im.thumbnail((480, 480)); bb = io.BytesIO(); im.convert("RGB").save(bb, "JPEG", quality=70)
        f.write(json.dumps({"id": f"ph-{u}", "thumb": base64.b64encode(bb.getvalue()).decode()}) + "\n"); n += 1
    except Exception as e: print("skip", u, e, flush=True)
f.close(); print("DONE", n, flush=True)
