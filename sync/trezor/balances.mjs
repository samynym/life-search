// Trezor smoke test: read-only, by public key. Uses Trezor's public Blockbook servers and CoinGecko prices.
const list = (v) => (v ?? "").split(",").map((s) => s.trim()).filter(Boolean);
const xpubs = list(process.env.BTC_XPUBS);
const eth = list(process.env.ETH_ADDRESSES);
if (!xpubs.length && !eth.length) {
  console.error("Add BTC_XPUBS and/or ETH_ADDRESSES to .env");
  process.exit(1);
}

const json = async (url) => {
  const res = await fetch(url, { headers: { "User-Agent": "Mozilla/5.0 (recall)" } });
  if (!res.ok) throw new Error(`${url.split("?")[0]} → HTTP ${res.status} ${(await res.text()).slice(0, 200)}`);
  return res.json();
};
const mask = (k) => `${k.slice(0, 4)}…${k.slice(-4)}`;

const prices = await json("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=eur");
const rows = [];
for (const x of xpubs) {
  const d = await json(`https://btc1.trezor.io/api/v2/xpub/${x}?details=basic`);
  const btc = (Number(d.balance) + Number(d.unconfirmedBalance ?? 0)) / 1e8;
  rows.push({ coin: "BTC", key: mask(x), amount: btc, eur: Math.round(btc * prices.bitcoin.eur * 100) / 100, txs: d.txs });
}
for (const a of eth) {
  const d = await json(`https://eth1.trezor.io/api/v2/address/${a}?details=basic`);
  const amount = Number(d.balance) / 1e18;
  rows.push({ coin: "ETH", key: mask(a), amount, eur: Math.round(amount * prices.ethereum.eur * 100) / 100, txs: d.txs });
}
console.log(`Prices: 1 BTC = ${prices.bitcoin.eur} EUR, 1 ETH = ${prices.ethereum.eur} EUR`);
console.table(rows);
console.log(`Total: ${rows.reduce((s, r) => s + r.eur, 0).toFixed(2)} EUR`);
if (process.env.RECALL_JSON) console.log("RECALL_JSON:" + JSON.stringify({ rows, prices }));
