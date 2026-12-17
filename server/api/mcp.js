// MCP server (Streamable HTTP, stateless JSON) so Claude can use Recall as a connector.
// Claude does the reasoning; these tools only retrieve and compute on turbopuffer. No Anthropic key needed.
// Access: the URL carries a secret token (/mcp/<MCP_TOKEN>), since this exposes personal data.
const crypto = require("crypto");
const { search } = require("./_lib");
const C = require("./_config");
const { moneyFacts, moneyByMonth, healthFacts, tq } = require("./_ask");
const CLAIMS = require("./_claims");

const day = (t) => new Date((t + (C.utc_offset_hours || 0) * 3600) * 1000).toISOString().slice(0, 10);
const SOURCES = ["whatsapp", "imessage", "gmail", "photos", "bank", "garmin", "balance", "holding", "networth", "whatsapp_file", "claims"];
const owners = Object.entries(C.owners || {}).map(([k, v]) => `${k} = ${v}`).join(", ");

const TOOLS = [
  {
    name: "search_my_life",
    description: `Search ${Object.values(C.owners || {})[0] || "the user"}'s personal archive: WhatsApp and iMessage chats (with transcribed voice notes), Gmail, Apple Photos (place, people, scene labels and an AI description of each photo), bank transactions, Garmin days and workouts, account balances and net worth, files received on WhatsApp (source whatsapp_file: text of PDFs, scans, images and Office files) and medical claims (source claims; for statuses and totals use the claims tool). Hybrid keyword + meaning search, or exact date order with order=newest/oldest (e.g. "last photo of Paris": query "Paris", source photos, order newest). English and French content. Returns excerpts with ids, dates and sources; cite them. Photo results have an id you can pass to get_photo.`,
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "What to look for, in words likely to appear in the messages or labels" },
        source: { type: "string", enum: SOURCES, description: "Limit to one source" },
        since: { type: "string", description: "YYYY-MM-DD, inclusive" },
        until: { type: "string", description: "YYYY-MM-DD, inclusive" },
        order: { type: "string", enum: ["relevance", "newest", "oldest"], description: "newest/oldest = items containing every word of query, sorted by date" },
        limit: { type: "integer", minimum: 1, maximum: 30, description: "Default 10" },
      },
      required: ["query"],
    },
  },
  {
    name: "spending",
    description: `Exact household bank totals computed by turbopuffer over every transaction (${C.bank_label || "bank"} accounts; owners: ${owners}). Excludes savings and transfers between own accounts. Use for any "how much did we spend/earn" question; never add up search results yourself. by_month=true gives one exact total per calendar month (good for charts and trends).`,
    inputSchema: {
      type: "object",
      properties: {
        since: { type: "string", description: "YYYY-MM-DD; default last 30 days (last 12 months with by_month)" },
        until: { type: "string", description: "YYYY-MM-DD; default today" },
        who: { type: "string", enum: Object.keys(C.owners || {}), description: "One person; omit for the whole household" },
        merchant: { type: "string", description: "One word to filter descriptions, e.g. woolworths, uber" },
        by_month: { type: "boolean" },
      },
    },
  },
  {
    name: "fitness_trends",
    description: "Exact Garmin trends per month: resting heart rate, steps, stress, and workouts per sport (count, time, distance, pace, climb, average heart rate). Default: last 6 months.",
    inputSchema: { type: "object", properties: { since: { type: "string", description: "YYYY-MM-DD" }, until: { type: "string", description: "YYYY-MM-DD" } } },
  },
  {
    name: "get_photo",
    description: "Return the thumbnail image of a photo (id from search_my_life, starts with ph-) so you can look at it, plus its labels and description.",
    inputSchema: { type: "object", properties: { id: { type: "string" } }, required: ["id"] },
  },
  CLAIMS.TOOL,
];

const text = (t) => ({ content: [{ type: "text", text: t }] });

async function callTool(name, a) {
  if (name === "search_my_life") {
    const f = [];
    if (a.source) f.push(["source", "Eq", String(a.source)]);
    const off = (C.utc_offset_hours || 0) * 3600;
    if (a.since && !isNaN(Date.parse(a.since))) f.push(["time", "Gte", Date.parse(a.since) / 1000 - off]);
    if (a.until && !isNaN(Date.parse(a.until))) f.push(["time", "Lt", Date.parse(a.until) / 1000 + 86400 - off]);
    const limit = Math.min(Math.max(a.limit || 10, 1), 30);
    let rows;
    if (a.order === "newest" || a.order === "oldest") {
      const ff = [...f, ["text", "ContainsAllTokens", String(a.query).slice(0, 100)]];
      const r = await tq({ rank_by: ["time", a.order === "newest" ? "desc" : "asc"], limit, filters: ["And", ff], include_attributes: ["text", "source", "time", "title", "chat"] });
      rows = (r.rows || []).map((x) => ({ ...x, title: x.title || x.chat }));
    } else {
      rows = (await search(String(a.query), { limit, filters: f.length ? (f.length === 1 ? f[0] : ["And", f]) : undefined })).rows;
    }
    if (!rows.length) return text("No matches.");
    return text(rows.map((r) => `[${r.id}] ${r.source} · ${day(r.time)} · ${r.title || ""}\n${String(r.text || "").slice(0, 2000)}`).join("\n\n"));
  }
  if (name === "spending") {
    const plan = { since: a.since || null, until: a.until || null, money: { merchant: a.merchant || null, who: a.who || null, by_month: !!a.by_month } };
    if (a.by_month) {
      const mm = await moneyByMonth(plan);
      const s = mm.chart.series;
      const tot = s.length ? await moneyFacts({ ...plan, since: s[0].month + "-01", until: a.until || new Date().toISOString().slice(0, 10) }) : "";
      return text(mm.text.replace(" The app draws these as a bar chart under your answer.", "") + "\n\n" + tot);
    }
    return text(await moneyFacts(plan));
  }
  if (name === "fitness_trends") return text(await healthFacts({ since: a.since || null, until: a.until || null }));
  if (name === "claims") return text(await CLAIMS.claims(tq, a));
  if (name === "get_photo") {
    const id = String(a.id || "");
    if (!/^ph-[0-9A-F-]{36}$/i.test(id)) return { ...text("Not a photo id."), isError: true };
    const r = await tq({ filters: ["id", "Eq", id], rank_by: ["id", "asc"], limit: 1, include_attributes: ["thumb", "text", "time"] });
    const row = r.rows?.[0];
    if (!row) return { ...text("Photo not found."), isError: true };
    const content = [{ type: "text", text: `${id} · ${day(row.time)}\n${row.text || ""}` }];
    if (row.thumb) content.unshift({ type: "image", data: row.thumb, mimeType: "image/jpeg" });
    else content.push({ type: "text", text: "(no thumbnail stored for this photo)" });
    return { content };
  }
  return { ...text(`Unknown tool ${name}`), isError: true };
}

function okToken(t) {
  const want = process.env.MCP_TOKEN || "";
  if (!want || !t || t.length !== want.length) return false;
  return crypto.timingSafeEqual(Buffer.from(t), Buffer.from(want));
}

module.exports = async (req, res) => {
  if (!okToken(String(req.query.token || ""))) return res.status(404).json({ error: "not found" });
  if (req.method === "GET") return res.status(405).setHeader("Allow", "POST").end();
  if (req.method === "DELETE") return res.status(200).end();
  if (req.method !== "POST") return res.status(405).end();
  const body = typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {};
  const msgs = Array.isArray(body) ? body : [body];
  const out = [];
  for (const m of msgs) {
    if (m.id === undefined || m.id === null) continue; // notifications get no response
    const reply = (result) => out.push({ jsonrpc: "2.0", id: m.id, result });
    const fail = (code, message) => out.push({ jsonrpc: "2.0", id: m.id, error: { code, message } });
    try {
      if (m.method === "initialize") reply({ protocolVersion: m.params?.protocolVersion || "2025-06-18", capabilities: { tools: {} },
        serverInfo: { name: "recall", version: "1.0.0" },
        instructions: "Personal archive of one household. Use spending and fitness_trends for any totals or trends (exact), claims for medical invoices and refunds, search_my_life for facts and memories, get_photo to look at a photo. Cite item ids and dates." });
      else if (m.method === "ping") reply({});
      else if (m.method === "tools/list") reply({ tools: TOOLS });
      else if (m.method === "tools/call") {
        try { reply(await callTool(m.params?.name, m.params?.arguments || {})); }
        catch (e) { reply({ ...text("Error: " + String(e.message || e).slice(0, 300)), isError: true }); }
      } else fail(-32601, "Method not found");
    } catch (e) { fail(-32603, String(e.message || e).slice(0, 300)); }
  }
  if (!out.length) return res.status(202).end();
  res.setHeader("Content-Type", "application/json");
  res.status(200).end(JSON.stringify(Array.isArray(body) ? out : out[0]));
};
