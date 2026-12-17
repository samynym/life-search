import os, sys, base64, json, gzip, io, glob
from PIL import Image
L = os.path.expanduser(sys.argv[1]); out = sys.argv[2]
seen = {}
for p in sorted(glob.glob(f"{L}/resources/derivatives/*/*_1_105_c.jpeg")) + sorted(glob.glob(f"{L}/resources/derivatives/masters/*/*_4_5005_c.jpeg")):
    seen.setdefault(os.path.basename(p).split("_")[0], p)
files = list(seen.values())
START = int(sys.argv[3]) if len(sys.argv) > 3 else 0
files = files[START * 5000:(START + 1) * 5000]
part, n, f = START, 0, None
for p in files:
    if f is None:
        f = gzip.open(f"{out}/thumbs-{part:02d}.jsonl.gz", "wt"); part += 1
    u = os.path.basename(p).split("_")[0]
    try:
        raw = open(p, "rb").read()
        if len(raw) > 60000:
            im = Image.open(io.BytesIO(raw)); im.thumbnail((480, 480)); bb = io.BytesIO(); im.convert("RGB").save(bb, "JPEG", quality=70); raw = bb.getvalue()
        b = io.BytesIO(raw)
        f.write(json.dumps({"id": f"ph-{u}", "thumb": base64.b64encode(b.getvalue()).decode()}) + "\n"); n += 1
    except Exception as e: print("skip", u, e)
    if n % 2000 == 0: print(n, flush=True)
f.close(); print("DONE", n, flush=True)
