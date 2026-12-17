// Enable Banking API client for the smoke test. No dependencies. Never logs secrets.
import { createSign, randomUUID } from "node:crypto";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const API = "https://api.enablebanking.com";
const here = (p) => fileURLToPath(new URL(p, import.meta.url));
export const ENV_PATH = here(".env");

const b64url = (v) => Buffer.from(typeof v === "string" ? v : JSON.stringify(v)).toString("base64url");

function jwt() {
  const appId = process.env.EB_APP_ID;
  if (!appId) throw new Error("Missing EB_APP_ID in .env");
  const keyPath = process.env.EB_KEY_PATH || here(`keys/${appId}.pem`);
  if (!existsSync(keyPath)) throw new Error(`Private key not found at ${keyPath}`);
  const iat = Math.floor(Date.now() / 1000);
  const head = b64url({ typ: "JWT", alg: "RS256", kid: appId });
  const body = b64url({ iss: "enablebanking.com", aud: "api.enablebanking.com", iat, exp: iat + 3600 });
  const sig = createSign("RSA-SHA256").update(`${head}.${body}`).sign(readFileSync(keyPath), "base64url");
  return `${head}.${body}.${sig}`;
}

export async function api(method, path, body) {
  const res = await fetch(API + path, {
    method,
    headers: { Authorization: `Bearer ${jwt()}`, "Content-Type": "application/json" },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    const err = new Error(`${method} ${path} → HTTP ${res.status}`);
    err.details = data;
    throw err;
  }
  return data;
}

export const listBanks = (country) => api("GET", `/aspsps?country=${encodeURIComponent(country)}&psu_type=personal`);

export async function startAuth(name, country) {
  // Ask for the longest consent the bank allows (capped at 180 days).
  const { aspsps } = await listBanks(country);
  const bank = aspsps.find((b) => b.name === name);
  if (!bank) throw new Error(`${name} not found in ${country}`);
  const seconds = Math.min(bank.maximum_consent_validity ?? 90 * 86400, 180 * 86400);
  const validUntil = new Date(Date.now() + (seconds - 3600) * 1000).toISOString();
  const state = randomUUID();
  const states = (process.env.EB_STATES ?? "").split(",").filter(Boolean).slice(-4);
  saveEnv("EB_STATES", [...states, state].join(","));
  return api("POST", "/auth", {
    access: { valid_until: validUntil },
    aspsp: { name, country },
    state,
    redirect_url: process.env.EB_REDIRECT_URL,
    psu_type: "personal",
  });
}

// Accepts either the full redirected URL or the bare code.
export function codeFrom(input) {
  try {
    const u = new URL(input);
    if (u.searchParams.get("error")) throw new Error(`Bank returned error: ${u.searchParams.get("error")}`);
    return u.searchParams.get("code");
  } catch (e) {
    if (e.message.startsWith("Bank returned")) throw e;
    return input;
  }
}

export async function createSession(code) {
  const s = await api("POST", "/sessions", { code });
  // Keep accounts from earlier sessions (one session per bank).
  const sessions = new Set((process.env.EB_SESSION_IDS ?? "").split(",").filter(Boolean)).add(s.session_id);
  const uids = new Set((process.env.EB_ACCOUNT_UIDS ?? "").split(",").filter(Boolean));
  for (const a of s.accounts) uids.add(a.uid);
  saveEnv("EB_SESSION_IDS", [...sessions].join(","));
  saveEnv("EB_ACCOUNT_UIDS", [...uids].join(","));
  process.env.EB_ACCOUNT_UIDS = [...uids].join(",");
  return s;
}

const maskIban = (iban) => (iban ? `${iban.slice(0, 4)}••••${iban.slice(-4)}` : "—");

export async function accountSummaries(accounts) {
  const rows = [];
  for (const a of accounts) {
    const { balances = [] } = await api("GET", `/accounts/${a.uid}/balances`);
    const b = balances[0];
    rows.push({
      name: a.name ?? a.product ?? "—",
      iban: maskIban(a.account_id?.iban),
      balance: b ? b.balance_amount.amount : null,
      currency: b ? b.balance_amount.currency : a.currency,
      type: b?.balance_type ?? "—",
    });
  }
  return rows;
}

export function saveEnv(key, value) {
  const text = existsSync(ENV_PATH) ? readFileSync(ENV_PATH, "utf8") : "";
  const lines = text.split("\n").filter((l) => !l.startsWith(`${key}=`));
  while (lines.length && lines.at(-1) === "") lines.pop();
  lines.push(`${key}=${value}`, "");
  writeFileSync(ENV_PATH, lines.join("\n"), { mode: 0o600 });
}

export function printError(err) {
  console.error(err.message, err.details ? JSON.stringify(err.details) : "");
  process.exitCode = 1;
}
