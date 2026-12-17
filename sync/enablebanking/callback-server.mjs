// Optional: catches the bank redirect on https://localhost:8766/callback and creates the session.
// Uses a self-signed certificate in keys/ (the browser warns once; click through).
import { createServer } from "node:https";
import { existsSync, readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createSession, accountSummaries } from "./eb.mjs";

const PORT = 8766;
const key = fileURLToPath(new URL("keys/localhost-key.pem", import.meta.url));
const cert = fileURLToPath(new URL("keys/localhost-cert.pem", import.meta.url));
if (!existsSync(cert)) {
  execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
    "-subj", "/CN=localhost", "-keyout", key, "-out", cert], { stdio: "ignore" });
}

createServer({ key: readFileSync(key), cert: readFileSync(cert) }, async (req, res) => {
  const url = new URL(req.url, `https://localhost:${PORT}`);
  if (url.pathname !== "/callback") return res.writeHead(404).end();
  res.setHeader("content-type", "application/json");
  try {
    if (!(process.env.EB_STATES ?? "").split(",").includes(url.searchParams.get("state"))) throw new Error("State mismatch");
    const code = url.searchParams.get("code");
    if (!code) throw new Error(`No code: ${url.searchParams.get("error") ?? "unknown"}`);
    const s = await createSession(code);
    const rows = await accountSummaries(s.accounts);
    console.log(`Session OK — ${s.accounts.length} accounts`);
    console.table(rows);
    res.end(JSON.stringify({ accounts: rows }, null, 2));
  } catch (err) {
    console.error(err.message, err.details ? JSON.stringify(err.details) : "");
    res.writeHead(400).end(JSON.stringify({ error: err.message, details: err.details }));
  }
}).listen(PORT, "127.0.0.1", () => console.log(`Waiting for the bank redirect on https://localhost:${PORT}/callback`));
