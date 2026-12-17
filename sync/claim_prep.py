"""Is this file a medical invoice that Discovery will accept? Fixed rules on this Mac, no AI service.
When a detail is missing or hard to read the invoice is flagged: the rules never guess."""
import calendar, hashlib, re, unicodedata
from datetime import date
from email.message import EmailMessage

TO = "claims@discovery.co.za"
MONEY = re.compile(r"(?<![\d.,/-])-?\(?(?:R\s?-?)?(?:\d{1,3}(?:[ ,]\d{3})+|\d+)[.,]\d{2}\)?(?![\d/%]|[.,]\d)|(?<![A-Za-z\d])-?R ?(?:\d{1,3}(?: \d{3})+|\d+)(?![\d.,])")
ICD = re.compile(r"(?<![A-Z0-9])[A-TV-Z]\d{2}\.\d{1,2}(?!\d)")
CODE = re.compile(r"(?<![\d.,/:#-])\d{4,5}(?![\d.,/:-]|\s?\d{3}\b)")
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
DATES = re.compile(r"(?<!\d)(?:(\d{4})[/-](\d{1,2})[/-](\d{1,2})|(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})|(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4}))(?!\d)")
PRACTICE = re.compile(r"(?i)\b(?:practice|prac|pr)\b\.?\s*(?:no|nr|number|#)?\.?\s*[:#]*\s*((?:\d{3} ?\d{3} ?)?\d{7})(?!\d)")
NOT_SERVICE = re.compile(r"(?i)payment|paid|receipt|credit card|issue date|due date|printed|statement date|birth|dob|next appointment|account date|invoice date")
END = re.compile(r"(?i)^\W*(credits|payments?\b|sub ?-?total|total|banking? details|notes:|outstanding|ageing|remittance)")

def money(s):
    n = int(re.sub(r"\D", "", s)); cents = re.search(r"[.,]\d{2}\)?$", s)   # "R250" has no cents
    return (-1 if "-" in s or "(" in s else 1) * (n / 100 if cents else float(n))

def dates(line):
    out = []
    for y, m, d, d2, m2, y2, d3, mon, y3 in DATES.findall(line):
        try: out.append(date(int(y or y2 or y3), int(m or m2 or MONTHS.get(mon.lower(), 0)), int(d or d2 or d3)))
        except ValueError: pass
    return out

def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12); y += d.year; m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))

def is_medical(text):
    """A bill from a health provider, not a scan report, a form or a bank statement."""
    text = re.sub(r"[^\S\n]", " ", text)
    if not re.search(r"\d[.,]\d{2}(?!\d)|(?im:^\s*total\b.*R ?\d)", text) or re.search(r"(?i)\b(dear dr|radiology report|findings:|conclusion:)", text) or re.search(r"(?i)intake form|bank statement|tax certificate|underwriting|quotation|cost estimate|pro.?forma", text[:3000]): return False
    marks = [PRACTICE.search(text), ICD.search(text), re.search(r"(?i)\bicd.?10|nappi|tariff code|procedure code", text), re.search(r"(?i)medical (aid|scheme)|med\. ?aid|membership no", text), re.search(r"(?i)\bpatient\b", text)]
    return bool(marks[0] or marks[1]) and sum(map(bool, marks)) >= 2

def practice_number(lines):
    for i, l in enumerate(lines):
        m = PRACTICE.search(l)
        # the doctor who referred the patient has a practice number too: that one is not the provider's
        if m and not re.search(r"(?i)\bref", " ".join(lines[max(0, i - 1):i]) + " " + l[:m.start()]): return re.sub(r"\D", "", m.group(1))[-7:]
    return ""

def provider_name(lines, sender):
    for l in lines[:25]:
        if re.search(r"(?i)\brefer", l): continue
        for cell in re.split(r"\s{2,}", l.strip()):
            if re.match(r"(?i)(drs?\.? [a-z]|.*\b(inc|physio\w*|radiolog\w*|patholog\w*|psycholog\w*|partners|clinic|pharmacy)\b)", cell) and not re.search(r"(?i)@|account|referr|bank|www|address", cell) and 1 < len(cell.split()) and len(cell) < 70: return cell.strip(" .:,")
    s = re.sub(r"<.*?>|\(via [^)]*\)|\"", "", sender or "").strip()
    return "" if "@" in s else s

def line_items(lines):
    """Rows that carry a code and an amount, each with the text up to the next row (the ICD-10 code is often below)."""
    starts = []
    for i, l in enumerate(lines):
        bare = DATES.sub(" ", l)
        if not END.match(l) and not NOT_SERVICE.search(l) and CODE.search(MONEY.sub(" ", bare)) and MONEY.search(bare): starts.append(i)
    out = []
    for k, i in enumerate(starts):
        stop = starts[k + 1] if k + 1 < len(starts) else min(len(lines), i + 8)
        block = [lines[i]]
        for l in lines[i + 1:stop]:
            if END.match(l): break
            block.append(l)
        bare = DATES.sub(" ", lines[i])
        out.append({"code": CODE.search(MONEY.sub(" ", bare)).group(), "icd": bool(ICD.search("\n".join(block))), "money": [money(x) for x in MONEY.findall(bare)]})
    return out

def total_of(items, lines):
    """The column whose sum is also printed on the invoice. None when no column adds up."""
    if not items: return None
    printed = {abs(money(x)) for l in lines if re.search(r"(?i)total|paid|payment|received|due|outstanding|balance", l) for x in MONEY.findall(DATES.sub(" ", l))}
    ends = [abs(money(MONEY.findall(l)[-1])) for l in lines if re.match(r"(?i)\s*total\b", l) and MONEY.search(l)]
    printed.add(round(sum(ends), 2))   # one file can hold several invoices: their totals together
    width = min(len(i["money"]) for i in items)
    for c in [*range(-1, -width - 1, -1), *range(width)]:
        s = round(sum(i["money"][c] for i in items), 2)
        if s > 0 and s in printed: return s
    return None

def plain(s): return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))   # Zoé = zoe

def check(text, cfg, sender="", today=None):
    """{provider, practice, patient, service, last_service, amount, deadline, problems[]} for one invoice."""
    today = today or date.today()
    text = re.sub(r"[^\S\n]", " ", text)   # "1\u00a0200.00" is 1200, not 200: PDFs use special spaces in amounts
    lines = [l for l in text.splitlines() if l.strip()]; flat = re.sub(r"\s+", " ", text); low = plain(flat); problems = []
    member = re.sub(r"\D", "", cfg["membership_number"])
    if not re.search(r"(?<!\d)" + r" ?".join(member) + r"(?!\d)", flat): problems.append("membership number missing")
    people = [p for p in cfg["people"] if all(re.search(rf"\b{re.escape(plain(w))}\b", low) for w in p.split())]
    if not people: problems.append("patient is not on your plan, or the name is not readable")
    practice, provider = practice_number(lines), provider_name(lines, sender)
    if not provider: problems.append("provider name missing")
    if not practice: problems.append("practice number missing")
    items = line_items(lines)
    born = {d for l in lines if re.search(r"(?i)birth|dob|\(\d{4}/\d\d/\d\d\)|dep\.?\s?code", l) for d in dates(l)}
    led = [d for l in lines if not NOT_SERVICE.search(l) and (DATES.match(l.strip()) or re.search(r"(?i)date of service|appointment:", l) or (CODE.search(DATES.sub(" ", l)) and MONEY.search(l))) for d in dates(l)[:1]]
    service = sorted({d for d in led if d <= today and d.year >= today.year - 3})
    if not service and practice in cfg.get("invoice_date_is_service", []):   # your choice per provider: one invoice per session
        service = sorted({d for l in lines if re.search(r"(?i)\bdate\s*:", l) and not re.search(r"(?i)birth", l) for d in dates(l)[:1] if d <= today})
    if not service: problems.append("no date of service, only an invoice date" if any(re.search(r"(?i)\bdate\b", l) and dates(l) for l in lines) else "date of service missing")
    if not items: problems.append("receipt only: no procedure or NAPPI codes")
    elif not all(i["icd"] for i in items): problems.append("ICD-10 code missing on one or more lines")
    amount = total_of(items, lines)
    if items and amount is None: problems.append("the lines do not add up to a printed total")
    deadline = add_months(service[0], 4) if service else None
    if deadline and today > deadline: problems.append(f"too late: 4 months ended on {deadline:%d %b %Y}")
    patient = next((p for p in people if any("patient" in l.lower() and plain(p.split()[0]) in plain(l) for l in lines)), people[0] if people else "")
    return {"provider": provider, "practice": practice, "patient": patient, "service": service[0].isoformat() if service else "", "last_service": service[-1].isoformat() if service else "",
            "amount": amount, "codes": len(items), "deadline": deadline.isoformat() if deadline else "", "problems": problems,
            "provider_claimed": bool(re.search(r"(?i)\b[CTPR]xEdi\*?\s+[A-Z]\d\d|already (been )?submitted to (your )?medical", text))}

def key(c, data_hash):
    """Same invoice by email and by WhatsApp = same key. An unreadable one is known by its file."""
    if c["practice"] and c["service"] and c["amount"]: raw = f"{c['practice']}|{c['service']}|{c['last_service']}|{c['amount']:.2f}|{c['patient']}"
    else: raw = data_hash
    return hashlib.sha1(raw.encode()).hexdigest()[:16]

def draft(c, ref, cfg, filename, data):
    """The email you check and send. Nothing in this code can send it."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = cfg["from"], TO, f"Claim {ref} - membership {cfg['membership_number']} - {c['provider']} - {c['service']}"
    days = c["service"] if c["service"] == c["last_service"] else f"{c['service']} to {c['last_service']}"
    m.set_content(f"Hello,\n\nPlease find attached an invoice to claim.\n\nMembership number: {cfg['membership_number']}\nPatient: {c['patient']}\nProvider: {c['provider']}\n"
                  f"Practice number: {c['practice']}\nDate of service: {days}\nAmount: R{c['amount']:,.2f}\nMy reference: {ref}\n\nThank you,\n{cfg['people'][0]}\n")
    kind = ("application", "pdf") if data[:5] == b"%PDF-" else ("image", "png") if data[:4] == b"\x89PNG" else ("image", "jpeg")
    m.add_attachment(data, maintype=kind[0], subtype=kind[1], filename=re.sub(r"[^\w .()-]", "_", filename))
    return m
