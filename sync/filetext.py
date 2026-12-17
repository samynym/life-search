"""Text out of files, on this Mac only: PDF text, Apple on-device OCR for scans and images, Office files.
No network and no AI service. Passwords stay in memory: errors here never carry a password or file content."""
import io, logging, re, signal, subprocess, zipfile, html as htmllib
from contextlib import contextmanager

logging.getLogger("pypdf").setLevel(logging.CRITICAL)   # its warnings fill sync.log
MAX_PAGES, MAX_CHARS, MAX_XML = 30, 60000, 30_000_000

class Locked(Exception): pass
class TooSlow(Exception): pass

@contextmanager
def limit(seconds):
    """One broken file must not hang the nightly job."""
    def stop(*_): raise TooSlow()
    old = signal.signal(signal.SIGALRM, stop); signal.alarm(seconds)
    try: yield
    finally: signal.alarm(0); signal.signal(signal.SIGALRM, old)

def _ocr_cgimage(img):
    import Vision
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setAutomaticallyDetectsLanguage_(True); req.setRecognitionLanguages_(["en-US", "fr-FR"])
    ok, _err = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None).performRequests_error_([req], None)
    if not ok: return ""
    words = []
    for o in req.results() or []:
        top = o.topCandidates_(1)
        if top: b = o.boundingBox(); words.append((b.origin.y + b.size.height / 2, b.origin.x, b.size.height, str(top[0].string())))
    # words on the same height are one printed row, so "Consultation   850.00" stays together
    lines, cur = [], []
    for w in sorted(words, key=lambda w: -w[0]):
        if cur and abs(cur[0][0] - w[0]) > 0.5 * max(cur[0][2], w[2]): lines.append(cur); cur = []
        cur.append(w)
    if cur: lines.append(cur)
    return "\n".join("  ".join(w[3] for w in sorted(l, key=lambda w: w[1])) for l in lines)

def image_text(data):
    import objc, Quartz
    with objc.autorelease_pool():
        src = Quartz.CGImageSourceCreateWithData(data, None)
        if src is None or not Quartz.CGImageSourceGetCount(src): return ""
        # the thumbnail call applies the photo's rotation and caps huge images
        img = Quartz.CGImageSourceCreateThumbnailAtIndex(src, 0, {Quartz.kCGImageSourceCreateThumbnailFromImageAlways: True,
            Quartz.kCGImageSourceCreateThumbnailWithTransform: True, Quartz.kCGImageSourceThumbnailMaxPixelSize: 4000})
        return _ocr_cgimage(img) if img is not None else ""

def _pdf_ocr(data):
    import objc, Quartz
    doc = Quartz.CGPDFDocumentCreateWithProvider(Quartz.CGDataProviderCreateWithCFData(data))
    if doc is None: return ""
    out = []
    for n in range(1, min(Quartz.CGPDFDocumentGetNumberOfPages(doc), MAX_PAGES) + 1):
        with objc.autorelease_pool():
            page = Quartz.CGPDFDocumentGetPage(doc, n); box = Quartz.CGPDFPageGetBoxRect(page, Quartz.kCGPDFCropBox)
            turned = Quartz.CGPDFPageGetRotationAngle(page) % 180 != 0
            w, h = (box.size.height, box.size.width) if turned else (box.size.width, box.size.height)
            if w <= 0 or h <= 0: continue
            k = min(3.0, 4000 / max(w, h)); size = (int(w * k), int(h * k))
            ctx = Quartz.CGBitmapContextCreate(None, *size, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaPremultipliedLast)
            Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1); Quartz.CGContextFillRect(ctx, ((0, 0), size))
            Quartz.CGContextScaleCTM(ctx, k, k)
            Quartz.CGContextConcatCTM(ctx, Quartz.CGPDFPageGetDrawingTransform(page, Quartz.kCGPDFCropBox, ((0, 0), (w, h)), 0, True))
            Quartz.CGContextDrawPDFPage(ctx, page)
            out.append(_ocr_cgimage(Quartz.CGBitmapContextCreateImage(ctx)))
    return "\n".join(out)

def unlock_pdf(data, passwords=()):
    """Bytes of the PDF without its password, in memory. Raises Locked when no password opens it."""
    from pypdf import PdfReader, PdfWriter
    r = PdfReader(io.BytesIO(data))
    if not r.is_encrypted: return data
    for pw in ("", *passwords):
        opened = False
        try: opened = bool(r.decrypt(pw))
        except Exception: pass
        if opened:
            w = PdfWriter(); w.append_pages_from_reader(r); b = io.BytesIO(); w.write(b); return b.getvalue()
    raise Locked() from None

def pdf_text(data, passwords=()):
    from pypdf import PdfReader
    data = unlock_pdf(data, passwords)
    out = []
    for p in PdfReader(io.BytesIO(data)).pages[:MAX_PAGES]:
        try: out.append(p.extract_text(extraction_mode="layout"))
        except TooSlow: raise
        except Exception: out.append(p.extract_text() or "")
    text = "\n".join(out)
    # under 40 letters per page means a scan: read it as an image
    return text if len(re.sub(r"\W", "", text)) >= 40 * max(1, len(out)) else (_pdf_ocr(data) or text)

def _office_text(data, kind):
    want = {"docx": r"word/(document|header\d*|footer\d*)\.xml$", "pptx": r"ppt/slides/slide\d+\.xml$",
            "xlsx": r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$"}[kind]
    out, left = [], MAX_XML
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for i in z.infolist():
            if not re.match(want, i.filename): continue
            with z.open(i) as f: x = f.read(left)
            left -= len(x); x = x.decode("utf-8", "ignore")
            if kind == "xlsx" and "worksheets" in i.filename: x = re.sub(r'(?s)<c [^>]*t="s"[^>]*>.*?</c>', " ", x)  # these hold an index, not a value
            x = re.sub(r"</(w:p|a:p|si|row)>", "\n", x); x = re.sub(r"</(c|w:tc)>|<w:tab/>", " ", x)
            out.append(htmllib.unescape(re.sub(r"<[^>]+>", "", x)))
            if left <= 0: break
    return "\n".join(out)

def kind_of(data, name=""):
    """By content first: file names and MIME types from a sender are often wrong."""
    if data[:1024].lstrip()[:5] == b"%PDF-": return "pdf"
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] in (b"II*\0", b"MM\0*", b"RIFF") and b"WAVE" not in data[:16] or data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1"): return "image"
    if data[:4] == b"PK\x03\x04":
        try: names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except Exception: return ""
        return next((k for k, d in (("docx", "word/"), ("xlsx", "xl/"), ("pptx", "ppt/")) if any(n.startswith(d) for n in names)), "")
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" and name.lower().endswith(".doc"): return "doc"
    if name.lower().endswith((".txt", ".csv")): return "txt"
    if re.match(rb"(?is)\s*(<!doctype html|<html)", data[:500]): return "html"
    return ""

def file_text(data, name="", passwords=()):
    """(text, status). status: ok, empty, locked, unsupported, slow, broken."""
    kind = kind_of(data, name)
    if not kind: return "", "unsupported"
    try:
        with limit(180):
            if kind == "pdf": t = pdf_text(data, passwords)
            elif kind == "image": t = image_text(data)
            elif kind == "doc": t = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdin", "-stdout"], input=data, capture_output=True, timeout=60).stdout.decode("utf-8", "ignore")
            elif kind == "txt": t = data.decode("utf-8", "ignore")
            elif kind == "html": t = htmllib.unescape(re.sub(r"(?s)<(style|script).*?</\1>|<[^>]+>", " ", data.decode("utf-8", "ignore")))
            else: t = _office_text(data, kind)
    except Locked: return "", "locked"
    except (TooSlow, subprocess.TimeoutExpired): return "", "slow"
    except Exception: return "", "broken"
    t = re.sub(r"\n\s*\n+", "\n", t.replace("\0", "")).strip()[:MAX_CHARS]
    return t, "ok" if t else "empty"

def _luhn(d): return sum(int(c) if i % 2 == 0 else sum(divmod(2 * int(c), 10)) for i, c in enumerate(reversed(d))) % 10 == 0

def mask(text):
    """Hides South African ID numbers and bank card numbers."""
    def sub(m):
        d = re.sub(r"\D", "", m.group())
        sa_id = len(d) == 13 and 1 <= int(d[2:4]) <= 12 and 1 <= int(d[4:6]) <= 31 and d[10] in "012"
        card = 14 <= len(d) <= 19 and d[0] in "3456" and _luhn(d)
        return "[ID number]" if sa_id else "[card number]" if card else m.group()
    return re.sub(r"(?<![\d.])\d(?:[ -]?\d){12,18}(?![\d])", sub, text)
