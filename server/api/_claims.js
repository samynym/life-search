// Medical claims and their status, read from the rows the Mac writes every night (recall/claims.py). Read only.
const C = require("./_config");
const STATUSES = ["ready", "flagged", "drafted", "sent", "confirmed", "paid", "paid to provider", "not paid"];
const OFF = (C.utc_offset_hours || 0) * 3600;
const day = (t) => new Date((t + OFF) * 1000).toISOString().slice(0, 10);
const fmt = (x) => "R" + Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const sum = (rows, k) => rows.reduce((t, r) => t + Math.round((r[k] || 0) * 100), 0) / 100;
const plain = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

const TOOL = {
  name: "claims",
  description: "The household's medical claims with Discovery: one line per invoice found in Gmail or WhatsApp, with provider, patient, service date, amount, status, refund and any flag, plus exact totals per status. Use it for any question about medical invoices, claims, refunds or claim deadlines; never add up search results yourself. Statuses: ready = passes the checks, not seen as claimed; flagged = something is missing or it is too late; drafted = a Gmail draft waits to be sent; sent = sent to Discovery by the household or the provider; confirmed = on a Discovery statement; paid = the bank refund matches; paid to provider; not paid = Discovery paid R0. Claims made on the Discovery website are not visible here, so 'ready' can already be claimed. Updated nightly.",
  inputSchema: {
    type: "object",
    properties: {
      status: { type: "string", enum: STATUSES },
      provider: { type: "string", description: "Part of the provider's name" },
      since: { type: "string", description: "Service date from, YYYY-MM-DD, inclusive" },
      until: { type: "string", description: "Service date to, YYYY-MM-DD, inclusive" },
      open_flags: { type: "boolean", description: "Only claims with an open flag (a problem or a near deadline)" },
    },
  },
};

function filters(a) {
  const f = [["source", "Eq", "claims"]];
  for (const k of ["since", "until"]) {
    if (!a[k]) continue;
    const t = Date.parse(a[k]);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(a[k]) || isNaN(t)) throw new Error(`${k} must be a date like 2026-12-31`);
    f.push(k === "since" ? ["time", "Gte", t / 1000 - OFF] : ["time", "Lt", t / 1000 + 86400 - OFF]);
  }
  return f.length === 1 ? f[0] : ["And", f];
}

function report(all, a = {}) {
  if (a.status && !STATUSES.includes(a.status)) throw new Error(`status must be one of: ${STATUSES.join(", ")}`);
  const who = all.filter((r) => !a.provider || plain(r.provider).includes(plain(a.provider)));
  const rows = who.filter((r) => r.kind === "claim" && (!a.status || r.status === a.status) && (!a.open_flags || r.flag)).sort((x, y) => x.time - y.time);
  const lines = a.status || a.open_flags ? [] : who.filter((r) => r.kind === "line").sort((x, y) => x.time - y.time);
  if (!rows.length && !lines.length) return "No matching claims.";
  const out = [`MEDICAL CLAIMS: ${rows.length} (exact, computed over every stored claim that matches)`];
  for (const s of [...new Set([...STATUSES, ...rows.map((r) => r.status)])]) {
    const g = rows.filter((r) => r.status === s), none = g.filter((r) => r.amount_claimed == null).length;
    if (g.length) out.push(`${s}: ${g.length}, claimed ${fmt(sum(g, "amount_claimed"))}${none ? ` (${none} without a readable amount, not in the total)` : ""}${g.some((r) => r.amount_paid != null) ? `, Discovery paid ${fmt(sum(g, "amount_paid"))}` : ""}`);
  }
  const twins = {};
  for (const r of rows) if (r.amount_claimed != null) (twins[`${day(r.time)}|${(r.people || [])[0] || ""}|${r.amount_claimed}`] ||= []).push(r);
  for (const g of Object.values(twins)) if (g.length > 1) out.push(`Possibly the same invoice twice (same patient, date and amount, so totals can count it twice): ${g.map((r) => r.id).join(", ")}`);
  for (const r of rows) out.push(`[${r.id}] ${day(r.time)} · ${r.provider || "unknown provider"} · ${(r.people || [])[0] || "patient not read"} · ${r.amount_claimed == null ? "amount not read" : fmt(r.amount_claimed)} · ${r.status}${r.amount_paid != null ? ` · Discovery paid ${fmt(r.amount_paid)} to ${r.paid_to}` : ""}${r.flag ? ` · FLAG: ${r.flag}` : ""}`);
  if (lines.length) {
    out.push(`DISCOVERY STATEMENT LINES: ${lines.length}, charged ${fmt(sum(lines, "amount_claimed"))}, paid ${fmt(sum(lines, "amount_paid"))}`);
    for (const r of lines) out.push(`[${r.id}] ${day(r.time)} · ${r.provider} · charged ${fmt(r.amount_claimed || 0)} · paid ${fmt(r.amount_paid || 0)} to ${r.paid_to}${r.status === "refunded" ? " · refund seen at the bank" : ""}`);
  }
  return out.join("\n");
}

async function claims(tq, a) {
  const LIMIT = 1000;
  const r = await tq({ rank_by: ["time", "desc"], limit: LIMIT, filters: filters(a), include_attributes: ["kind", "time", "provider", "people", "status", "flag", "paid_to", "amount_claimed", "amount_paid"] });
  const rows = r.rows || [];
  return (rows.length === LIMIT ? `WARNING: only the newest ${LIMIT} rows were read; narrow the dates for exact totals.\n` : "") + report(rows, a);
}
module.exports = { TOOL, claims, report, filters };
