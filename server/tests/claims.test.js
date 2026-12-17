const test = require("node:test"), assert = require("node:assert");
const { report, filters, claims } = require("../api/_claims");
const OFF = (require("../api/_config").utc_offset_hours || 0) * 3600;
const t = (d) => Date.parse(d) / 1000 - OFF; // local midnight, with or without the private settings file
const rows = [
  { id: "claim-a", kind: "claim", time: t("2026-09-01"), provider: "Dr Müller", people: ["A"], status: "ready", amount_claimed: 0.1, flag: "" },
  { id: "claim-b", kind: "claim", time: t("2026-09-02"), provider: "Physio", people: ["A"], status: "ready", amount_claimed: 0.2, flag: "claim it before 02 Jan 2027" },
  { id: "claim-c", kind: "claim", time: t("2026-09-03"), provider: "Lab", people: [], status: "flagged", flag: "provider name missing" },
  { id: "claim-d", kind: "claim", time: t("2026-09-04"), provider: "Lab", people: ["B"], status: "paid", amount_claimed: 500, amount_paid: 400, paid_to: "member", flag: "" },
  { id: "claimline-1", kind: "line", time: t("2026-09-04"), provider: "Lab", status: "refunded", amount_claimed: 500, amount_paid: 400, paid_to: "member" },
];
test("exact totals per status, lines kept apart", () => {
  const r = report(rows);
  assert.match(r, /MEDICAL CLAIMS: 4 /); assert.match(r, /ready: 2, claimed R0\.30\n/);
  assert.match(r, /flagged: 1, claimed R0\.00 \(1 without a readable amount/); assert.match(r, /paid: 1, claimed R500\.00, Discovery paid R400\.00/);
  assert.match(r, /STATEMENT LINES: 1, charged R500\.00, paid R400\.00/); assert.match(r, /refund seen at the bank/); assert.match(r, /2026-09-01 · Dr Müller/);
});
test("filters", () => {
  assert.match(report(rows, { provider: "muller" }), /CLAIMS: 1 /);
  assert.match(report(rows, { status: "paid" }), /CLAIMS: 1 /);
  assert.match(report(rows, { open_flags: true }), /CLAIMS: 2 /);
  assert.equal(report(rows, { provider: "nobody" }), "No matching claims.");
  assert.throws(() => report(rows, { status: "lost" }), /status must be/);
  assert.throws(() => filters({ since: "yesterday" }), /since must be a date/);
  assert.deepEqual(filters({ since: "2026-09-01", until: "2026-09-01" }), ["And", [["source", "Eq", "claims"], ["time", "Gte", t("2026-09-01")], ["time", "Lt", t("2026-09-02")]]]);
});
test("says when the same invoice can be counted twice", () => {
  assert.match(report([rows[0], { ...rows[0], id: "claim-z" }]), /same invoice twice.*claim-a, claim-z/);
});
test("warns when not everything was read", async () => {
  const r = await claims(async () => ({ rows: Array(1000).fill(rows[0]) }), {});
  assert.match(r, /^WARNING/);
});
test("every other tool is unchanged and the token is still needed", async () => {
  process.env.MCP_TOKEN = "secret";
  const h = require("../api/mcp"); let code, body;
  const res = { status(c) { code = c; return this; }, json(b) { body = b; return this; }, end(b) { body = b; return this; }, setHeader() { return this; } };
  await h({ method: "POST", query: { token: "wrong!" }, body: {} }, res); assert.equal(code, 404);
  await h({ method: "POST", query: { token: "secret" }, body: { id: 1, method: "tools/list" } }, res);
  assert.deepEqual(JSON.parse(body).result.tools.map((x) => x.name), ["search_my_life", "spending", "fitness_trends", "get_photo", "claims"]);
});
