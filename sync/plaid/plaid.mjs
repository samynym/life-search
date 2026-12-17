// Shared Plaid client + helpers for the smoke test. Never logs secrets.
import { Configuration, PlaidApi, PlaidEnvironments } from "plaid";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const ENV_PATH = fileURLToPath(new URL(".env", import.meta.url));

export function client(env) {
  const secret =
    env === "production" ? process.env.PLAID_PRODUCTION_SECRET : process.env.PLAID_SANDBOX_SECRET;
  if (!process.env.PLAID_CLIENT_ID || !secret) {
    throw new Error(`Missing PLAID_CLIENT_ID or the ${env} secret in .env`);
  }
  return new PlaidApi(
    new Configuration({
      basePath: PlaidEnvironments[env],
      baseOptions: {
        headers: { "PLAID-CLIENT-ID": process.env.PLAID_CLIENT_ID, "PLAID-SECRET": secret },
      },
    }),
  );
}

// Reduce an SDK error to Plaid's error code and message.
export function plaidError(err) {
  const d = err?.response?.data;
  if (d?.error_code) {
    return {
      error_type: d.error_type,
      error_code: d.error_code,
      error_message: d.error_message,
      request_id: d.request_id,
    };
  }
  return { error_message: err?.message ?? String(err) };
}

const mask = (m) => (m ? `••••${m}` : "—");

export function summarise(accounts) {
  return accounts.map((a) => ({
    name: a.name,
    type: `${a.type}/${a.subtype ?? "-"}`,
    mask: mask(a.mask),
    current: a.balances.current,
    available: a.balances.available,
    currency: a.balances.iso_currency_code ?? a.balances.unofficial_currency_code,
  }));
}

// Store an access token in the gitignored .env, replacing any earlier value for the key.
export function saveToken(key, value) {
  const text = existsSync(ENV_PATH) ? readFileSync(ENV_PATH, "utf8") : "";
  const lines = text.split("\n").filter((l) => !l.startsWith(`${key}=`));
  while (lines.length && lines.at(-1) === "") lines.pop();
  lines.push(`${key}=${value}`, "");
  writeFileSync(ENV_PATH, lines.join("\n"), { mode: 0o600 });
}
