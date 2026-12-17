// Usage:
//   npm run banks -- FR                 list banks in a country
//   npm run auth -- "Some Bank" DE       print the bank login link
//   npm run session -- "<redirected URL or code>"   create the session, print accounts
//   npm run balances                    re-read balances for the saved session
import { listBanks, startAuth, codeFrom, createSession, accountSummaries, api, printError } from "./eb.mjs";

const [cmd, ...args] = process.argv.slice(2);

try {
  if (cmd === "banks") {
    const { aspsps } = await listBanks(args[0] ?? "FR");
    for (const b of aspsps) console.log(`${b.name} (${b.country})${b.beta ? " [beta]" : ""}`);
    console.log(`${aspsps.length} banks`);
  } else if (cmd === "auth") {
    const [name, country] = args;
    if (!name || !country) throw new Error('Usage: npm run auth -- "<bank name>" <country>');
    const { url } = await startAuth(name, country);
    console.log("Open this link and log in to your bank:\n" + url);
  } else if (cmd === "session") {
    if (!args[0]) throw new Error('Usage: npm run session -- "<redirected URL or code>"');
    const s = await createSession(codeFrom(args[0]));
    console.log(`Session OK — ${s.aspsp?.name ?? ""} ${s.aspsp?.country ?? ""}, ${s.accounts.length} accounts`);
    console.table(await accountSummaries(s.accounts));
  } else if (cmd === "balances") {
    const uids = (process.env.EB_ACCOUNT_UIDS ?? "").split(",").filter(Boolean);
    if (!uids.length) throw new Error("No saved session. Run auth and session first.");
    const accounts = await Promise.all(uids.map((uid) => api("GET", `/accounts/${uid}/details`)));
    console.table(await accountSummaries(accounts.map((a, i) => ({ ...a, uid: uids[i] }))));
  } else if (cmd === "json") {
    // One row per account across all saved sessions, deduplicated by IBAN + currency.
    const rows = new Map();
    for (const id of (process.env.EB_SESSION_IDS ?? "").split(",").filter(Boolean)) {
      const s = await api("GET", `/sessions/${id}`);
      if (s.status !== "AUTHORIZED") continue;
      for (const uid of s.accounts) {
        const d = await api("GET", `/accounts/${uid}/details`);
        const { balances = [] } = await api("GET", `/accounts/${uid}/balances`);
        const b = balances.find((x) => x.balance_type === "ITAV") ?? balances.find((x) => x.balance_type === "CLBD") ?? balances[0];
        if (!b) continue;
        const iban = d.account_id?.iban;
        rows.set(`${s.aspsp.name}|${iban ?? uid}|${b.balance_amount.currency}`, {
          bank: s.aspsp.name,
          country: s.aspsp.country,
          name: d.name ?? d.product ?? "",
          holder: d.name ?? "",
          cashType: d.cash_account_type,
          iban: iban ? `${iban.slice(0, 4)}••••${iban.slice(-4)}` : null,
          amount: Number(b.balance_amount.amount),
          currency: b.balance_amount.currency,
        });
      }
    }
    console.log("RECALL_JSON:" + JSON.stringify([...rows.values()]));
  } else {
    console.log("Commands: banks, auth, session, balances, json");
  }
} catch (err) {
  printError(err);
}
