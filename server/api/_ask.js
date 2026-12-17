// Ask in natural language: Claude turns the question into searches + a date range,
// we run them on turbopuffer, then Claude answers from the retrieved chats with citations.
const { Anthropic } = require("@anthropic-ai/sdk");
const { search } = require("./_lib");
const C = require("./_config");
const NS = process.env.TPUF_NAMESPACE || "recall";
const TPUF = `https://${process.env.TPUF_REGION || "gcp-us-central1"}.turbopuffer.com/v2/namespaces/${NS}/query`;
async function tq(body) {
  const r = await fetch(TPUF, { method: "POST", headers: { Authorization: `Bearer ${process.env.TURBOPUFFER_API_KEY}`, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`turbopuffer ${r.status}: ${(await r.text()).slice(0, 200)}`);
  return r.json();
}
const OWN = C.INTERNAL; // moves between your own accounts or between household members: not spending
const SAVE = C.SAVINGS; // savings and investment contributions: not spending
const OFF = (C.utc_offset_hours || 0) * 3600;
const names = C.ownerIds.map((o) => C.owners[o]);

// Exact money totals straight from turbopuffer (filter + Sum + group_by), not from search snippets.
async function moneyFacts(plan, today) {
  const t1 = Date.parse(plan.until || "") ; const t0 = Date.parse(plan.since || "");
  const lo = isNaN(t0) ? Math.floor(Date.now() / 1000) - 30 * 86400 : Math.floor(t0 / 1000) - OFF;
  const hi = isNaN(t1) ? Math.floor(Date.now() / 1000) + 86400 : Math.floor(t1 / 1000) + 86400 - OFF;
  const base = [["source", "Eq", "bank"], ["time", "Gte", lo], ["time", "Lt", hi]];
  const kw = (plan.money && plan.money.merchant) ? String(plan.money.merchant) : null;
  const who = plan.money && C.ownerIds.includes(plan.money.who) ? plan.money.who : null;
  if (who) base.push(["owner", "Eq", who]);
  const [outG, inG, range] = await Promise.all([
    tq({ filters: ["And", [...base, ["amount", "Lt", 0]]], aggregate_by: { n: ["Count"], total: ["Sum", "amount"] }, group_by: ["title", "owner"], top_k: 2000 }),
    tq({ filters: ["And", [...base, ["amount", "Gt", 0]]], aggregate_by: { n: ["Count"], total: ["Sum", "amount"] }, group_by: ["title", "owner"], top_k: 2000 }),
    tq({ filters: ["source", "Eq", "bank"], rank_by: ["time", "asc"], limit: 1, include_attributes: ["time"] }),
  ]);
  const sum = (gs) => gs.reduce((a, g) => a + g.total, 0), cnt = (gs) => gs.reduce((a, g) => a + g.n, 0);
  let out = outG.aggregation_groups || [], inc = inG.aggregation_groups || [];
  if (kw) { const re = new RegExp(kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i"); out = out.filter((g) => re.test(g.title)); inc = inc.filter((g) => re.test(g.title)); }
  const own = out.filter((g) => OWN.test(g.title)), save = out.filter((g) => !OWN.test(g.title) && SAVE.test(g.title)), spend = out.filter((g) => !OWN.test(g.title) && !SAVE.test(g.title));
  const fmt = (x) => C.currency_symbol + Math.abs(x).toLocaleString(C.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const per = C.ownerIds.map((o) => { const g = spend.filter((x) => x.owner === o); return g.length ? `${C.owners[o]}: ${fmt(sum(g))} over ${cnt(g)}` : null; }).filter(Boolean).join("; ");
  const top = spend.sort((a, b) => a.total - b.total).slice(0, 25).map((g) => `  ${g.title} (${g.owner}): ${fmt(g.total)} (${g.n}x)`).join("\n");
  return `EXACT BANK TOTALS (${C.bank_label} accounts of ${names.join(" and ")}, computed by turbopuffer over every transaction, not a sample)
Period: ${day(lo + OFF)} to ${day(hi - 86400 + OFF)}. Bank data available from ${range.rows?.[0] ? day(range.rows[0].time) : "?"}.${kw ? ` Filtered to merchant/description matching "${kw}".` : ""}${who ? ` Only ${C.owners[who]}'s accounts.` : names.length > 1 ? " All household accounts combined." : ""}
Spending (money out, excluding savings and internal transfers): ${fmt(sum(spend))} over ${cnt(spend)} transactions${per && !who ? ` (${per})` : ""}
Savings and investments (${C.savings_label}; not spending): ${fmt(sum(save))} over ${cnt(save)} transactions
Internal transfers between own accounts or household members (not spending): ${fmt(sum(own))} over ${cnt(own)} transactions
Money in: ${fmt(sum(inc))} over ${cnt(inc)} transactions
Biggest spending lines:
${top || "  (none)"}`;
}

// Exact fitness trends straight from turbopuffer: monthly aggregates over Garmin days and workouts.
async function healthFacts(plan) {
  const ym = (t) => new Date(t * 1000 + OFF * 1000).toISOString().slice(0, 7);
  const now = Math.floor(Date.now() / 1000);
  const t0 = Date.parse(plan.since || ""), t1 = Date.parse(plan.until || "");
  const from = isNaN(t0) ? ym(now - 182 * 86400) : String(plan.since).slice(0, 7);
  const to = isNaN(t1) ? ym(now) : String(plan.until).slice(0, 7);
  const base = [["source", "Eq", "garmin"], ["month", "Gte", from], ["month", "Lte", to]];
  const [days, vol, hr] = await Promise.all([
    tq({ filters: ["And", [...base, ["kind", "Eq", "day"], ["resting_hr", "NotEq", null]]], aggregate_by: { n: ["Count"], rhr: ["Sum", "resting_hr"], steps: ["Sum", "steps"], stress: ["Sum", "stress"] }, group_by: ["month"], top_k: 100 }),
    tq({ filters: ["And", [...base, ["kind", "Eq", "activity"]]], aggregate_by: { n: ["Count"], km: ["Sum", "distance_km"], min: ["Sum", "duration_min"], elev: ["Sum", "elev_m"] }, group_by: ["month", "sport"], top_k: 1000 }),
    tq({ filters: ["And", [...base, ["kind", "Eq", "activity"], ["avg_hr", "NotEq", null]]], aggregate_by: { n: ["Count"], hr: ["Sum", "avg_hr"] }, group_by: ["month", "sport"], top_k: 1000 }),
  ]);
  const r1 = (x) => Math.round(x * 10) / 10;
  const pace = (min, km) => { const s = Math.round((min * 60) / km); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}/km`; };
  const hrOf = (m, sp) => { const g = (hr.aggregation_groups || []).find((x) => x.month === m && x.sport === sp); return g && g.n ? Math.round(g.hr / g.n) : null; };
  const dayLines = (days.aggregation_groups || []).sort((a, b) => a.month.localeCompare(b.month))
    .map((g) => `  ${g.month}: avg resting HR ${r1(g.rhr / g.n)}, avg steps/day ${Math.round(g.steps / g.n)}, avg stress ${Math.round(g.stress / g.n)} (${g.n} days)`).join("\n");
  const byMonth = {};
  for (const g of vol.aggregation_groups || []) (byMonth[g.month] ||= []).push(g);
  const actLines = Object.keys(byMonth).sort().map((m) => `  ${m}: ` + byMonth[m].sort((a, b) => b.min - a.min).map((g) => {
    const h = hrOf(m, g.sport), bits = [`${g.n}x`, `${Math.round(g.min)} min`];
    if (g.km > 0) bits.push(`${r1(g.km)} km`);
    if (g.km > 0 && /running|walking|hiking/.test(g.sport)) bits.push(`avg pace ${pace(g.min, g.km)}`);
    if (g.elev > 0) bits.push(`${Math.round(g.elev)} m climb`);
    if (h) bits.push(`avg HR ${h}`);
    return `${g.sport} ${bits.join(", ")}`;
  }).join("; ")).join("\n");
  return `EXACT GARMIN TRENDS (computed by turbopuffer over every Garmin day and workout, months ${from} to ${to})
Daily averages by month:
${dayLines || "  (none)"}
Workouts by month and sport (count, total time, distance, average pace for foot sports, climb, average of per-workout avg HR):
${actLines || "  (none)"}
Note: no VO2 max or sleep data is recorded.`;
}

// Month-by-month spending: one exact aggregate per calendar month (local time), run in parallel.
async function moneyByMonth(plan) {
  const who = plan.money && C.ownerIds.includes(plan.money.who) ? plan.money.who : null;
  const kw = plan.money && plan.money.merchant ? new RegExp(String(plan.money.merchant).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i") : null;
  const first = await tq({ filters: ["source", "Eq", "bank"], rank_by: ["time", "asc"], limit: 1, include_attributes: ["time"] });
  const start = first.rows?.[0] ? day(first.rows[0].time + OFF).slice(0, 7) : null;
  const now = new Date(Date.now() + OFF * 1000).toISOString().slice(0, 7);
  let from = (plan.since || "").slice(0, 7) || null, to = (plan.until || "").slice(0, 7) || now;
  if (!from) { const d = new Date(to + "-01T00:00:00Z"); d.setUTCMonth(d.getUTCMonth() - 11); from = d.toISOString().slice(0, 7); }
  if (start && from < start) from = start;
  if (to > now) to = now;
  const months = [];
  for (let d = new Date(from + "-01T00:00:00Z"); d.toISOString().slice(0, 7) <= to && months.length < 36; d.setUTCMonth(d.getUTCMonth() + 1)) months.push(d.toISOString().slice(0, 7));
  const edge = (m) => Math.floor(Date.parse(m + "-01T00:00:00Z") / 1000) - OFF;
  const next = (m) => { const d = new Date(m + "-01T00:00:00Z"); d.setUTCMonth(d.getUTCMonth() + 1); return d.toISOString().slice(0, 7); };
  const res = await Promise.all(months.map((m) => {
    const f = [["source", "Eq", "bank"], ["amount", "Lt", 0], ["time", "Gte", edge(m)], ["time", "Lt", edge(next(m))]];
    if (who) f.push(["owner", "Eq", who]);
    return tq({ filters: ["And", f], aggregate_by: { n: ["Count"], total: ["Sum", "amount"] }, group_by: ["title", "owner"], top_k: 2000 });
  }));
  const series = months.map((m, i) => {
    let g = res[i].aggregation_groups || [];
    if (kw) g = g.filter((x) => kw.test(x.title));
    const spend = g.filter((x) => !OWN.test(x.title) && !SAVE.test(x.title)), save = g.filter((x) => !OWN.test(x.title) && SAVE.test(x.title));
    const by = {}; for (const o of who ? [who] : C.ownerIds) by[o] = Math.round(-spend.filter((x) => x.owner === o).reduce((a, x) => a + x.total, 0));
    return { month: m, spend: Math.round(-spend.reduce((a, x) => a + x.total, 0)), savings: Math.round(-save.reduce((a, x) => a + x.total, 0)), by, partial: m === now };
  });
  const fmt = (x) => C.currency_symbol + x.toLocaleString(C.locale);
  const text = `EXACT MONTHLY SPENDING (${C.bank_label} accounts, computed by turbopuffer per calendar month over every transaction; excludes savings and internal transfers${kw ? `; only descriptions matching "${plan.money.merchant}"` : ""}${who ? `; only ${C.owners[who]}` : ""}). Bank data starts ${start || "?"}. The app draws these as a bar chart under your answer.
${series.map((s) => `  ${s.month}${s.partial ? " (month to date)" : ""}: ${fmt(s.spend)}${!who && C.ownerIds.length > 1 ? " (" + C.ownerIds.map((o) => C.owners[o] + " " + fmt(s.by[o])).join(", ") + ")" : ""}; savings ${fmt(s.savings)}`).join("\n")}`;
  return { text, chart: { title: `Monthly spending${kw ? " · " + plan.money.merchant : ""}${who ? " · " + C.owners[who] : ""}`, currency: C.currency_symbol, locale: C.locale, owners: who ? { [who]: C.owners[who] } : C.owners, series } };
}

const MODEL = process.env.ANTHROPIC_MODEL || "claude-opus-5-5";
let _client; const client = () => (_client ||= new Anthropic()); // reads ANTHROPIC_API_KEY, created on first use

const PLAN_SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["queries", "since", "until", "source", "money", "health", "order", "must_word"],
  properties: {
    queries: { type: "array", items: { type: "string" }, description: "1-3 short search queries" },
    since: { type: ["string", "null"], description: "ISO date YYYY-MM-DD or null" },
    until: { type: ["string", "null"], description: "ISO date YYYY-MM-DD or null" },
    source: { type: ["string", "null"], description: "\"photos\" when the person asks for photos/pictures, otherwise null" },
    order: { type: "string", enum: ["relevance", "newest", "oldest"], description: "newest for last/latest/most recent questions, oldest for first/earliest, otherwise relevance" },
    must_word: { type: ["string", "null"], description: "one word that must appear in the item for newest/oldest questions (a place, person or thing, e.g. \"Paris\"), else null" },
    health: { type: "boolean", description: "true when the question is about fitness, training, workouts, runs, rides, heart rate, steps, stress or how health metrics changed over time" },
    money: {
      anyOf: [{ type: "null" }, { type: "object", additionalProperties: false, required: ["merchant", "who", "by_month"],
        properties: { merchant: { type: ["string", "null"], description: "one merchant/description word to filter on (e.g. \"woolworths\", \"uber\"), or null for all" },
          by_month: { type: "boolean", description: "true when the person wants spending month by month, per month, over time, a trend, or a chart/graph of spending" },
          who: { type: ["string", "null"], description: `one of ${JSON.stringify(Object.keys(require("./_config").owners))} when the question is about one person (${Object.entries(require("./_config").owners).map(([k, v]) => k + " = " + v).join(", ")}; the first is the person asking, \"I/my\"), null for we/our/household` } } }],
      description: "Set when the question asks for a total, sum, how much spent/earned, or a spending breakdown; otherwise null",
    },
  },
};

const PLAN_SYSTEM = `You turn a person's question about their own messages into searches over a personal archive (WhatsApp and iMessage chats, photo labels from Apple Photos (place, people, scenes, text in photo), bank transactions, runs; English and French). For photo questions, use plain scene/place words like "beach", "Paris", "dog", and people names.
Return 1-3 short queries that would match the wording of the actual messages: include likely keywords, names, and French variants when useful. Keep one query close to the question itself.
Set since/until only when the question names a time (e.g. "last summer", "in March", "this month"); otherwise null. For money totals, since/until should cover the asked period (e.g. November = first to last day). This may be a follow-up in a chat: use the earlier turns to resolve what \"it\", \"that\", \"and her?\", \"what about October?\" refer to, and write standalone queries/dates. Today is {today}.`;

const ANSWER_SYSTEM = `You answer the person's question about their own life using ONLY the numbered excerpts from their messages below.
- Cite the excerpts you rely on in square brackets, e.g. [2] or [1][4].
- Give dates and names exactly as they appear. Say when the excerpts only partly answer, or don't answer at all, and what they do show.
- Photo excerpts are Apple Photos labels (place, named people, scenes, text in the photo), not the image itself. The app shows the matching photos as thumbnails under your answer, so never say you can't show images; cite the photo excerpts you mean. Say so if the answer depends on details the labels don't cover.
- If an EXACT BANK TOTALS block is present, use its numbers for any total; never add up excerpts yourself. Totals combine all household accounts unless filtered; give the per-person split when useful. Mention that savings and internal transfers are excluded, with the savings amount, and the bank data start date if the period starts before it.
- If an EXACT MONTHLY SPENDING block is present, the app shows it as a bar chart under your answer: don't redraw it as a table. Summarise the trend in a few lines (highest and lowest month, average, direction), and flag the month-to-date month as partial.
- If an EXACT GARMIN TRENDS block is present, base any trend, average or total on it (month by month), and use excerpts only for colour. Lead with the trend.
- Be brief and direct: a few sentences or a short list, under 150 words. Answer in the language of the question. Earlier turns of the chat are context only; cite only the excerpts in the latest message.
Today is {today}.`;

async function call(params) {
  const r = await client().beta.messages.create({
    model: MODEL,
    betas: ["server-side-fallback-2026-07-01"],
    fallbacks: "default",
    ...params,
  });
  if (r.stop_reason === "refusal") throw new Error("Claude declined this question.");
  return r.content.filter((b) => b.type === "text").map((b) => b.text).join("");
}

function day(t) { return new Date(t * 1000).toISOString().slice(0, 10); }

module.exports = async (req, res) => {
  const body = req.method === "POST" ? (typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {}) : {};
  const q = String(body.q || req.query.q || "").slice(0, 500).trim();
  const reqSource = body.source || req.query.source || null;
  // previous turns of this chat, oldest first; citations stripped since they pointed at older excerpts
  const history = (Array.isArray(body.history) ? body.history : []).slice(-6)
    .map((h) => ({ q: String(h.q || "").slice(0, 500), a: String(h.a || "").replace(/\[\d+\]/g, "").slice(0, 1500) }))
    .filter((h) => h.q && h.a);
  const prior = history.flatMap((h) => [{ role: "user", content: h.q }, { role: "assistant", content: h.a }]);
  if (!q) return res.status(400).json({ error: "Type a question." });
  if (!process.env.ANTHROPIC_API_KEY) return res.status(503).json({ error: "ANTHROPIC_API_KEY is not set on this deployment yet." });
  const today = new Date().toISOString().slice(0, 10);
  const t0 = Date.now();
  try {
    // 1. plan
    let plan = { queries: [q], since: null, until: null, source: null };
    try {
      plan = JSON.parse(await call({
        max_tokens: 2000,
        output_config: { effort: "low", format: { type: "json_schema", schema: PLAN_SCHEMA } },
        system: PLAN_SYSTEM.replace("{today}", today),
        messages: [...prior, { role: "user", content: q }],
      }));
    } catch (e) { plan.error = String(e.message || e).slice(0, 300); }
    const queries = [...new Set([q, ...(plan.queries || [])].map((s) => String(s).trim()).filter(Boolean))].slice(0, 4);
    const t1 = Date.now();

    // 2. search (hybrid per query, merged by best rank)
    const f = [];
    const src = reqSource || (plan.source === "photos" ? "photos" : null);
    if (src) f.push(["source", "Eq", String(src).slice(0, 40)]);
    const since = Date.parse(plan.since || ""), until = Date.parse(plan.until || "");
    if (!isNaN(since)) f.push(["time", "Gte", Math.floor(since / 1000)]);
    if (!isNaN(until)) f.push(["time", "Lte", Math.floor(until / 1000) + 86400]);
    const filters = f.length ? (f.length === 1 ? f[0] : ["And", f]) : undefined;
    const results = await Promise.all(queries.map((x) => search(x, { limit: 10, filters })));
    const score = new Map(), byId = new Map();
    results.forEach((r) => r.rows.forEach((row, i) => {
      byId.set(row.id, row);
      score.set(row.id, (score.get(row.id) || 0) + 1 / (60 + i + 1));
    }));
    let rows = [...score.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([id]) => byId.get(id));
    let dated = "";
    if (plan.order === "newest" || plan.order === "oldest") {
      // exact "last/first X": rank every item containing the word by date, not by relevance
      const dir = plan.order === "newest" ? "desc" : "asc";
      const ff = [...f]; if (plan.must_word) ff.push(["text", "ContainsAllTokens", String(plan.must_word).slice(0, 60)]);
      try {
        const r = await tq({ rank_by: ["time", dir], limit: 8, include_attributes: ["text", "source", "time", "time_end", "title", "chat"], ...(ff.length ? { filters: ff.length === 1 ? ff[0] : ["And", ff] } : {}) });
        const top = (r.rows || []).map((x) => ({ id: x.id, source: x.source, time: x.time, time_end: x.time_end, title: x.title || x.chat, text: (x.text || "").slice(0, 3000) }));
        if (top.length) {
          rows = [...top, ...rows.filter((x) => !top.some((t) => t.id === x.id))].slice(0, 14);
          dated = `Excerpts [1] to [${top.length}] are ALL items${src ? " from " + src : ""}${plan.must_word ? ` containing "${plan.must_word}"` : ""}, sorted ${dir === "desc" ? "newest" : "oldest"} first by date (exact, not a sample). Answer from [1] first; later excerpts are search matches.`;
        }
      } catch (e) { plan.error = "order: " + String(e.message || e).slice(0, 200); }
    }
    let facts = "", chart = null;
    if (plan.health === true) {
      try { facts = await healthFacts(plan); } catch (e) { plan.error = "health: " + String(e.message || e).slice(0, 200); }
    }
    if (plan.money !== undefined && plan.money !== null) {
      let mm = null;
      if (plan.money.by_month) {
        try { mm = await moneyByMonth(plan); chart = mm.chart; } catch (e) { plan.error = "monthly: " + String(e.message || e).slice(0, 200); }
      }
      // overall totals over the same months the chart shows
      const mp = mm && mm.chart.series.length ? { ...plan, since: mm.chart.series[0].month + "-01", until: plan.until || today } : plan;
      try { facts = (facts ? facts + "\n\n" : "") + await moneyFacts(mp, today); } catch (e) { plan.error = "money: " + String(e.message || e).slice(0, 200); }
      if (mm) facts += "\n\n" + mm.text;
    }
    const t2 = Date.now();

    // 3. answer
    const ctx = rows.map((r, i) =>
      `[${i + 1}] ${r.title} · ${day(r.time)}${r.time_end && day(r.time_end) !== day(r.time) ? " to " + day(r.time_end) : ""}\n${r.text.replace(/^(WhatsApp|iMessage) chat: .*\n/, "").slice(0, 2500)}`
    ).join("\n\n");
    const answer = rows.length || facts
      ? await call({
          max_tokens: 4000,
          output_config: { effort: "medium" },
          system: ANSWER_SYSTEM.replace("{today}", today),
          messages: [...prior, { role: "user", content: `${facts ? facts + "\n\n" : ""}${dated ? dated + "\n\n" : ""}Excerpts:\n\n${ctx}\n\nQuestion: ${q}` }],
        })
      : "Nothing in your archive matched that question.";
    res.status(200).json({
      answer, rows, chart, plan: { queries, since: plan.since, until: plan.until, money: plan.money || null, error: plan.error }, facts,
      timings: { plan_ms: t1 - t0, search_ms: t2 - t1, answer_ms: Date.now() - t2, total_ms: Date.now() - t0 },
      model: MODEL,
    });
  } catch (e) {
    res.status(502).json({ error: String(e.message || e) });
  }
};

// reused by the MCP server (api/mcp.js), which lets Claude do the reasoning
Object.assign(module.exports, { moneyFacts, moneyByMonth, healthFacts, tq });
