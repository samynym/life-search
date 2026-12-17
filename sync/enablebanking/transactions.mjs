// Transactions for every account in the AUTHORIZED Enable Banking sessions saved in .env.
// Usage: node --env-file=.env transactions.mjs <days>. Prints one RECALL_JSON line. Read-only.
import { api } from "./eb.mjs";

const days = Number(process.argv[2] || 90);
const from = new Date(Date.now() - days * 86400e3).toISOString().slice(0, 10);
const out = [];
const seen = new Set();
for (const id of (process.env.EB_SESSION_IDS ?? "").split(",").filter(Boolean)) {
  let s;
  try { s = await api("GET", `/sessions/${id}`); } catch { continue; }
  if (s.status !== "AUTHORIZED") continue;
  for (const uid of s.accounts) {
    if (seen.has(uid)) continue;
    seen.add(uid);
    const d = await api("GET", `/accounts/${uid}/details`);
    let key = null;
    // banks often refuse history older than ~90 days after the first link (HTTP 422): retry with a shorter window
    let since = from;
    for (;;) {
      const q = `date_from=${since}` + (key ? `&continuation_key=${encodeURIComponent(key)}` : "");
      let r;
      try { r = await api("GET", `/accounts/${uid}/transactions?${q}`); }
      catch (e) {
        const short = new Date(Date.now() - 89 * 86400e3).toISOString().slice(0, 10);
        if (!key && since < short && /HTTP 422/.test(e.message)) { since = short; continue; }
        throw e;
      }
      for (const t of r.transactions ?? []) {
        const amt = Number(t.transaction_amount?.amount ?? 0);
        const desc = (t.remittance_information ?? []).join(" ").trim()
          || t.creditor?.name || t.debtor?.name || t.bank_transaction_code?.description || "";
        out.push({
          bank: s.aspsp.name,
          holder: d.name ?? "",
          account: d.product ?? d.cash_account_type ?? "",
          currency: t.transaction_amount?.currency,
          date: t.booking_date || t.value_date || t.transaction_date,
          description: desc,
          counterparty: (t.credit_debit_indicator === "DBIT" ? t.creditor?.name : t.debtor?.name) ?? "",
          amount: t.credit_debit_indicator === "DBIT" ? -Math.abs(amt) : Math.abs(amt),
          ref: t.entry_reference || t.transaction_id || null,
          status: t.status,
        });
      }
      key = r.continuation_key;
      if (!key) break;
    }
  }
}
console.log("RECALL_JSON:" + JSON.stringify(out));
