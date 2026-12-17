import re, sys, unittest
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
import claim_prep as p, claim_track as t, claims

CFG = {"membership_number": "123456789", "people": ["Alex Moyo", "Sam Moyo"], "from": "a@example.com"}
TODAY = date(2026, 12, 15)
GOOD = """Dr Jane Botha Inc          Tax invoice
Practice No: 0123456     Medical aid: Discovery   Membership No: 123456789
Patient: Alex Moyo  (1990/01/02)
Date        Code   Description     ICD-10   Amount
2026/12/01  0190   Consultation    M25.55   1 200.00
2026/12/01  0201   Dressing        M25.55   50.00
Total  1 250.00
"""
class Checks(unittest.TestCase):
    def check(self, text, today=TODAY): return p.check(text, CFG, "", today)
    def test_good(self):
        c = self.check(GOOD); self.assertTrue(p.is_medical(GOOD)); self.assertEqual(c["problems"], [])
        self.assertEqual((c["amount"], c["practice"], c["service"], c["patient"], c["deadline"]), (1250.0, "0123456", "2026-12-01", "Alex Moyo", "2027-04-01"))
    def test_each_failure(self):
        for change, word in (((r"(?m)^2026.*\n", ""), "receipt only"), (("M25.55", "-"), "ICD-10"), (("Alex Moyo", "Jo Other"), "patient"), (("123456789", ""), "membership"),
                             (("0123456", ""), "practice number"), ((r"1 250", "1 300"), "add up"), (("2026/12/01", "2026/08/01"), "too late")):
            self.assertTrue(any(word in x for x in self.check(re.sub(change[0], change[1], GOOD))["problems"]), word)
    def test_deadline(self):
        self.assertEqual(p.add_months(date(2026, 10, 31), 4), date(2027, 2, 28))
        self.assertEqual(self.check(GOOD, date(2027, 4, 1))["problems"], []); self.assertTrue(self.check(GOOD, date(2027, 4, 2))["problems"])
    def test_amounts_without_cents_and_two_invoices(self):
        one = "PRACTICE NO: 0123456\nAlex Moyo  Medical aid no: 123456789\nDATE: 10.12.2026\nBalance  91923  M62.50  R250\nGait  91927  M62.50  R350\nSUBTOTAL  R600\nTOTAL OWING  R600\n"
        c = self.check("Moyo Physio Inc\n" + one * 2); self.assertEqual(c["amount"], 1200.0); self.assertEqual(c["problems"], ["no date of service, only an invoice date"])
        self.assertEqual([p.money(x) for x in ("R1 250", "R1\u00a0050,00".replace("\u00a0", " "), "-R868,74", "1,105.00")], [1250.0, 1050.0, -868.74, 1105.0])
        c = p.check("Moyo Physio Inc\n" + one + one.replace("10.12", "07.12"), {**CFG, "invoice_date_is_service": ["0123456"]}, "", TODAY)
        self.assertEqual((c["problems"], c["service"], c["last_service"]), ([], "2026-12-07", "2026-12-10"))
    def test_accents(self): self.assertEqual(p.check(GOOD.replace("Alex", "Aléx"), CFG, "", TODAY)["patient"], "Alex Moyo")
    def test_referring_doctor(self):
        self.assertIn("practice number missing", self.check(GOOD.replace("Practice No: 0123456", "Referring doctor Dr X Practice No: 0123456"))["problems"])
    def test_same_invoice_one_key(self): self.assertEqual(p.key(self.check(GOOD), "file1"), p.key(self.check(GOOD + "\npage 1"), "file2"))
    def test_draft(self):
        m = p.draft(self.check(GOOD), "CL-2026-0001", CFG, "a.pdf", b"%PDF-1")
        self.assertEqual(m["To"], "claims@discovery.co.za"); self.assertIn("CL-2026-0001", m["Subject"]); self.assertEqual(len(list(m.iter_attachments())), 1)
    def test_code_cannot_send(self):
        for f in ROOT.glob("*.py"): self.assertNotRegex(f.read_text(), r"(?i)import smtplib|sendmail\(|send_message\(|messages/send|drafts/send|import aiosmtplib", f.name)

def line(**k): return {"provider": "DR J BOTHA", "service": "2026-12-01", "charged": 1250.0, "paid": 900.0, "paid_to": "member", "statement": "s1", "statement_date": "2026-12-04", "payment_ref": "", **k}
def bank(i, amount, d="2026-12-06", title="DISC MEMB 0001-123450001"): return {"id": i, "amount": amount, "date": d, "title": title}
CLAIM = {"service": "2026-12-01", "last_service": "2026-12-01", "amount": 1250.0, "state": "sent", "sent": "2026-12-02", "deadline": "2027-04-01"}
class Tracking(unittest.TestCase):
    def test_confirm(self):
        self.assertEqual(t.confirm({"a": CLAIM}, [line(charged=1200.0), line(charged=50.0)]), {"a": [0, 1]})
        self.assertEqual(t.confirm({"a": CLAIM}, [line(charged=1200.0)]), {}); self.assertEqual(t.confirm({"a": CLAIM, "b": CLAIM}, [line()]), {})
    def test_refunds(self):
        self.assertEqual(t.refunds([line(), line(paid=100.0)], [bank("b", 1000.0)]), ({0: "b", 1: "b"}, []))
        self.assertEqual(t.refunds([line(), line()], [bank("b", 900.0)]), ({}, ["b"]))
        self.assertEqual(t.refunds([line(payment_ref="123450001"), line()], [bank("b", 900.0)]), ({0: "b"}, []))
        self.assertEqual(t.refunds([line(paid_to="provider")], [bank("b", 900.0)]), ({}, [])); self.assertEqual(t.refunds([line()], [bank("b", 900.0, "2026-12-03")]), ({}, []))
    def test_status(self):
        s = lambda got, ls, paid, d: t.status(CLAIM, got, ls, paid, date(2026, 12, d))
        self.assertEqual(s(None, [], {}, 7), ("sent", "")); self.assertIn("no confirmation", s(None, [], {}, 8)[1])
        self.assertEqual(s([0], [line()], {0: "b"}, 20)[0], "paid"); self.assertEqual(s([0], [line()], {}, 14), ("confirmed", "")); self.assertIn("no refund", s([0], [line()], {}, 15)[1])
        self.assertIn("R0", s([0], [line(paid=0.0)], {}, 5)[1]); self.assertEqual(s([0], [line(paid_to="provider")], {}, 25), ("paid to provider", ""))

class Drafts(unittest.TestCase):
    def setUp(self):
        self.saved, self.found = [], []
        self.old = (claims.gmail_box.save_draft, claims.gmail_box.search, claims.original, claims.save)
        claims.gmail_box.save_draft = lambda m, msg: self.saved.append(msg); claims.gmail_box.search = lambda *a, **k: iter(self.found)
        claims.original = lambda *a: b"%PDF-1"; claims.save = lambda s: None
    def tearDown(self): claims.gmail_box.save_draft, claims.gmail_box.search, claims.original, claims.save = self.old
    def state(self, **k): return {"next": 1, "claims": {"a": {**p.check(GOOD, CFG, "", TODAY), "state": "ready", "arrived": "2026-12-10", "file": "a.pdf", "origin": "gmail 1", **k}}}
    def run_(self, s, mode="draft"): claims.make_drafts(None, s, {**CFG, "mode": mode, "start": "2026-12-05"}, ()); return s["claims"]["a"]["state"]
    def test_one_draft_only(self): s = self.state(); self.assertEqual(self.run_(s), "drafted"); self.run_(s); self.assertEqual(len(self.saved), 1)
    def test_list_mode_old_and_flagged(self):
        self.run_(self.state(), "list"); self.run_(self.state(arrived="2026-12-01")); self.run_(self.state(state="flagged")); self.assertEqual(self.saved, [])
    def test_stopped_half_way(self):
        self.found = [("1", 0, None)]; self.assertEqual(self.run_(self.state(state="drafting", ref="CL-2026-0001")), "drafted"); self.assertEqual(self.saved, [])

if __name__ == "__main__": unittest.main()
