const NS = process.env.TPUF_NAMESPACE || "recall";
const BASE = `https://${process.env.TPUF_REGION || "gcp-us-central1"}.turbopuffer.com`;
const ATTRS = ["text", "source", "area", "time", "time_end", "chat", "title", "people", "n_msgs"];

async function tpuf(body) {
  const r = await fetch(`${BASE}/v2/namespaces/${NS}/query`, {
    method: "POST",
    headers: { Authorization: `Bearer ${process.env.TURBOPUFFER_API_KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`turbopuffer ${r.status}: ${(await r.text()).slice(0, 200)}`);
  return r.json();
}

function rrf(lists, k = 60) {
  const s = new Map();
  for (const l of lists) l.forEach((id, i) => s.set(id, (s.get(id) || 0) + 1 / (k + i + 1)));
  return [...s.entries()].sort((a, b) => b[1] - a[1]).map(([id]) => id);
}

// mode: hybrid (BM25 + meaning, fused) | keyword | meaning
async function search(q, { limit = 20, filters, mode = "hybrid" } = {}) {
  const t0 = Date.now();
  const f = filters ? { filters } : {};
  const kw = { rank_by: ["text", "BM25", q], limit: 60, include_attributes: ATTRS, ...f };
  const vec = { rank_by: ["text", "ANN", ["Embed", q]], limit: 60, include_attributes: ATTRS, ...f };
  const queries = mode === "keyword" ? [kw] : mode === "meaning" ? [vec] : [kw, vec];
  const out = await tpuf({ queries });
  const byId = new Map();
  out.results.forEach((r) => r.rows.forEach((x) => byId.set(x.id, x)));
  const ids = rrf(out.results.map((r) => r.rows.map((x) => x.id))).slice(0, limit);
  const rows = ids.map((id) => {
    const r = byId.get(id);
    return { id, source: r.source, area: r.area, time: r.time, time_end: r.time_end, title: r.title || r.chat,
             people: r.people, n_msgs: r.n_msgs, text: (r.text || "").slice(0, 3000) };
  });
  return { rows, timings: { server_ms: out.performance?.server_total_ms, total_ms: Date.now() - t0 },
           namespace_size: out.performance?.approx_namespace_size };
}

function filtersFrom(p) {
  const f = [];
  if (p.source) f.push(["source", "Eq", String(p.source).slice(0, 40)]);
  if (p.area) f.push(["area", "Eq", String(p.area).slice(0, 20)]);
  if (p.since) { const t = Date.parse(p.since); if (!isNaN(t)) f.push(["time", "Gte", Math.floor(t / 1000)]); }
  if (!f.length) return undefined;
  return f.length === 1 ? f[0] : ["And", f];
}

module.exports = { search, filtersFrom };
