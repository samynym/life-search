// Investec smoke test: read-only transactions for the last N days (default 90).
const BASE = process.env.INVESTEC_BASE_URL || "https://openapi.investec.com";
const { INVESTEC_CLIENT_ID: id, INVESTEC_CLIENT_SECRET: secret, INVESTEC_API_KEY: apiKey } = process.env;
const days = Number(process.argv[2] ?? 90);

async function call(path, init) {
  const res = await fetch(BASE + path, init);
  const text = await res.text();
  if (!res.ok) throw new Error(`${init?.method ?? "GET"} ${path.split("?")[0]} → HTTP ${res.status} ${text.slice(0, 200)}`);
  return JSON.parse(text);
}

const token = await call("/identity/v2/oauth2/token", {
  method: "POST",
  headers: {
    Authorization: `Basic ${Buffer.from(`${id}:${secret}`).toString("base64")}`,
    "x-api-key": apiKey,
    "Content-Type": "application/x-www-form-urlencoded",
  },
  body: "grant_type=client_credentials&scope=accounts transactions",
});
const auth = { headers: { Authorization: `Bearer ${token.access_token}`, Accept: "application/json" } };
const from = new Date(Date.now() - days * 86400e3).toISOString().slice(0, 10);
const { data } = await call("/za/pb/v1/accounts", auth);
const out = [];
for (const a of data.accounts) {
  try {
    const { data: t } = await call(`/za/pb/v1/accounts/${a.accountId}/transactions?fromDate=${from}`, auth);
    for (const x of t.transactions) {
      out.push({
        account: a.productName,
        date: x.transactionDate || x.postingDate,
        type: x.type, // DEBIT / CREDIT
        kind: x.transactionType,
        description: x.description,
        amount: x.type === "DEBIT" ? -Math.abs(x.amount) : Math.abs(x.amount),
        status: x.status,
      });
    }
    console.error(`${a.productName}: ${t.transactions.length} transactions since ${from}`);
  } catch (e) {
    console.error(`${a.productName}: ${e.message}`);
  }
}
if (process.env.RECALL_JSON) console.log("RECALL_JSON:" + JSON.stringify(out));
