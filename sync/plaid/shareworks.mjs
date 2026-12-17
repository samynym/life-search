// Shareworks (employee stock) through Plaid production: accounts + holdings. Read-only. Prints one RECALL_JSON line.
import { client } from "./plaid.mjs";
const p = client("production");
const access_token = process.env.PLAID_PRODUCTION_ACCESS_TOKEN;
const { data } = await p.accountsGet({ access_token });
const { data: h } = await p.investmentsHoldingsGet({ access_token });
const sec = Object.fromEntries(h.securities.map((s) => [s.security_id, s]));
console.log("RECALL_JSON:" + JSON.stringify(data.accounts.map((a) => ({
  name: a.name, mask: a.mask, current: a.balances.current, currency: a.balances.iso_currency_code,
  holdings: h.holdings.filter((x) => x.account_id === a.account_id && x.quantity > 0)
    .map((x) => ({ name: sec[x.security_id]?.name, quantity: x.quantity, value: x.institution_value })),
}))));
