// IBKR Flex Web Service smoke test: read-only. Fetches an Activity Flex statement, prints per account
// net asset value, cash by currency and the largest positions.
import { writeFileSync } from "node:fs";

const { FLEX_TOKEN: token, FLEX_QUERY_ID: queryId } = process.env;
if (!token || !queryId) {
  console.error("Missing FLEX_TOKEN or FLEX_QUERY_ID in .env");
  process.exit(1);
}
const BASE = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService";
const get = async (url) => (await fetch(url, { headers: { "User-Agent": "Java" } })).text();
const tag = (xml, name) => xml.match(new RegExp(`<${name}>([^<]*)</${name}>`))?.[1];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Attributes of every <name .../> element inside a block of XML.
function elements(xml, name) {
  return [...xml.matchAll(new RegExp(`<${name}\\s([^>]*?)/?>`, "g"))].map(([, attrs]) =>
    Object.fromEntries([...attrs.matchAll(/(\w+)="([^"]*)"/g)].map(([, k, v]) => [k, v])),
  );
}

const mask = (id) => (id ? `${id.slice(0, 1)}••••${id.slice(-3)}` : "—");
const num = (v) => Number(v ?? 0);

const sent = await get(`${BASE}/SendRequest?t=${token}&q=${queryId}&v=3`);
if (tag(sent, "Status") !== "Success") {
  console.error("SendRequest failed:", tag(sent, "ErrorCode"), tag(sent, "ErrorMessage"));
  process.exit(1);
}
const ref = tag(sent, "ReferenceCode");

let xml;
for (let i = 0; i < 10; i++) {
  await sleep(3000);
  xml = await get(`${BASE}/GetStatement?t=${token}&q=${ref}&v=3`);
  if (!xml.includes("<FlexStatementResponse")) break; // still generating
  console.error("Waiting:", tag(xml, "ErrorMessage"));
}
if (!xml.includes("<FlexStatement ")) {
  console.error("GetStatement failed:", tag(xml, "ErrorCode"), tag(xml, "ErrorMessage"));
  process.exit(1);
}
writeFileSync(new URL("last-statement.xml", import.meta.url), xml, { mode: 0o600 });

const out = [];
for (const block of xml.split("<FlexStatement ").slice(1)) {
  const acct = block.match(/accountId="([^"]*)"/)?.[1];
  const nav = elements(block, "EquitySummaryByReportDateInBase").at(-1);
  const base = elements(block, "AccountInformation")[0]?.currency;
  console.log(`\nAccount ${mask(acct)}${nav ? ` — net asset value ${nav.total} ${base ?? ""} on ${nav.reportDate}` : ""}`);

  const cash = elements(block, "CashReportCurrency").filter((c) => c.currency !== "BASE_SUMMARY" && num(c.endingCash) !== 0);
  if (cash.length) console.table(cash.map((c) => ({ currency: c.currency, cash: num(c.endingCash) })));

  const positions = elements(block, "OpenPosition")
    .filter((p) => !p.levelOfDetail || p.levelOfDetail === "SUMMARY")
    .map((p) => ({ symbol: p.symbol, quantity: num(p.position), value: num(p.positionValue), currency: p.currency }))
    .sort((a, b) => Math.abs(b.value * 1) - Math.abs(a.value * 1));
  if (positions.length) {
    console.log(`${positions.length} positions, largest 10:`);
    console.table(positions.slice(0, 10));
  }
  out.push({
    account: mask(acct),
    nav: num(nav?.total),
    navCash: num(nav?.cash),
    currency: base,
    date: nav?.reportDate,
    positions: elements(block, "OpenPosition")
      .filter((p) => !p.levelOfDetail || p.levelOfDetail === "SUMMARY")
      .map((p) => ({ symbol: p.symbol, name: p.description, quantity: num(p.position), price: num(p.markPrice), value: num(p.positionValue), currency: p.currency, fxRateToBase: num(p.fxRateToBase) || 1 })),
  });
}
if (process.env.RECALL_JSON) console.log("RECALL_JSON:" + JSON.stringify(out));
