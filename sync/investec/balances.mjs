// Investec SA Private Bank smoke test: read-only. Gets a token, lists accounts, prints balances.
const BASE = process.env.INVESTEC_BASE_URL || "https://openapi.investec.com";
const { INVESTEC_CLIENT_ID: id, INVESTEC_CLIENT_SECRET: secret, INVESTEC_API_KEY: apiKey } = process.env;
if (!id || !secret || !apiKey) {
  console.error("Missing INVESTEC_CLIENT_ID, INVESTEC_CLIENT_SECRET or INVESTEC_API_KEY in .env");
  process.exit(1);
}

async function call(path, init) {
  const res = await fetch(BASE + path, init);
  const text = await res.text();
  if (!res.ok) throw new Error(`${init?.method ?? "GET"} ${path} → HTTP ${res.status} ${text.slice(0, 300)}`);
  return JSON.parse(text);
}

const mask = (n) => (n ? `••••${n.slice(-4)}` : "—");

try {
  const token = await call("/identity/v2/oauth2/token", {
    method: "POST",
    headers: {
      Authorization: `Basic ${Buffer.from(`${id}:${secret}`).toString("base64")}`,
      "x-api-key": apiKey,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: "grant_type=client_credentials&scope=accounts",
  });
  const auth = { headers: { Authorization: `Bearer ${token.access_token}`, Accept: "application/json" } };
  const { data } = await call("/za/pb/v1/accounts", auth);
  const rows = [];
  for (const a of data.accounts) {
    const { data: b } = await call(`/za/pb/v1/accounts/${a.accountId}/balance`, auth);
    rows.push({
      name: a.accountName,
      product: a.productName,
      number: mask(a.accountNumber),
      current: b.currentBalance,
      available: b.availableBalance,
      currency: b.currency,
    });
  }
  console.log(`Investec OK — ${rows.length} accounts`);
  console.table(rows);
  if (process.env.RECALL_JSON) console.log("RECALL_JSON:" + JSON.stringify(rows));
} catch (err) {
  console.error(err.message);
  process.exit(1);
}
