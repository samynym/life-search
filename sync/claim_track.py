"""Follows each claim: sent, confirmed by Discovery, refunded on Investec. Plain functions: no mail, no network.
A match is used only when there is exactly one answer; two possible answers become "ambiguous"."""
import re
from datetime import date, timedelta
from itertools import combinations

CONFIRM_DAYS, REFUND_DAYS = 5, 10

def day(s): return date.fromisoformat(s)

def confirm(claims, lines):
    """Statement lines with the same service dates and amount confirm a claim. Returns {claim key: [line numbers]}."""
    by_provider, hits = {}, {}
    for n, l in enumerate(lines): by_provider.setdefault((l["statement"], l["provider"]), []).append(n)
    for k, c in claims.items():
        if not (c.get("service") and c.get("amount")): continue
        for ns in by_provider.values():
            ns = [n for n in ns if c["service"] <= lines[n]["service"] <= c["last_service"]]
            if ns and round(sum(lines[n]["charged"] for n in ns), 2) == c["amount"]: hits.setdefault(k, []).append(ns)
    used = [tuple(v[0]) for v in hits.values() if len(v) == 1]
    return {k: v[0] for k, v in hits.items() if len(v) == 1 and used.count(tuple(v[0])) == 1}

def refunds(lines, bank):
    """Which DISC MEMB payment covers which statement lines. Returns ({line number: bank id}, [ambiguous bank ids])."""
    paid, unsure = {}, []
    for b in sorted(bank, key=lambda b: b["date"]):
        ref = re.search(r"-(\d{6,})", b["title"])
        open_ = [n for n, l in enumerate(lines) if n not in paid and l["paid_to"] == "member" and l["paid"] > 0]
        byref = [n for n in open_ if ref and lines[n].get("payment_ref") == ref.group(1)]
        if byref and round(sum(lines[n]["paid"] for n in byref), 2) == b["amount"]: paid.update({n: b["id"] for n in byref}); continue
        near = [n for n in open_ if 0 <= (day(b["date"]) - day(lines[n]["statement_date"])).days <= REFUND_DAYS][:14]
        found = [c for size in range(1, min(len(near), 5) + 1) for c in combinations(near, size) if round(sum(lines[n]["paid"] for n in c), 2) == b["amount"]]
        whole = [n for n in near]
        if len(near) > 5 and round(sum(lines[n]["paid"] for n in whole), 2) == b["amount"]: found.append(tuple(whole))
        if len(found) == 1: paid.update({n: b["id"] for n in found[0]})
        elif found: unsure.append(b["id"])
    return paid, unsure

def status(c, got, lines, paid, today):
    """(status, flag) for one claim. `got` is its statement line numbers, or None."""
    if got:
        ls = [lines[n] for n in got]; total = round(sum(l["paid"] for l in ls), 2)
        if total <= 0: return "not paid", "Discovery paid R0"
        mine = [n for n in got if lines[n]["paid_to"] == "member" and lines[n]["paid"] > 0]
        if not mine: return "paid to provider", ""
        if all(n in paid for n in mine): return "paid", ""
        since = max(day(lines[n]["statement_date"]) for n in mine)
        return "confirmed", f"no refund on Investec after {REFUND_DAYS} days" if today > since + timedelta(days=REFUND_DAYS) else ""
    if c.get("sent"):
        late = today > day(c["sent"]) + timedelta(days=CONFIRM_DAYS)
        return "sent", f"no confirmation {CONFIRM_DAYS} days after it was sent" if late else ""
    if c["state"] in ("drafted", "ready", "flagged"):
        soon = c.get("deadline") and day(c["deadline"]) - timedelta(days=31) <= today <= day(c["deadline"])
        flag = "; ".join(c.get("problems") or [])
        return c["state"], "; ".join(x for x in (flag, f"claim it before {day(c['deadline']):%d %b %Y}" if soon else "") if x)
    return c["state"], ""
