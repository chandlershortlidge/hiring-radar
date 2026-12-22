// Helpers for the account robot (web/e2e/account-watch.spec.js, HIR-1187).
//
// Why this exists: Playwright's `page.request.post` includes every request header in the
// thrown Error's call log when a request drops or times out, which lands `X-Robot-Secret`
// in `report.json`, `error-context.md`, uploaded artifacts, and Linear tickets. Sending
// the sign-in via Node's `fetch` keeps the secret out of Playwright altogether, and every
// thrown error and artifact text file is scrubbed as a second line of defence.
import { appendFileSync, existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const REDACTED = "[REDACTED]";
const BINARY_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".zip", ".webm", ".mp4", ".woff2"]);

export function scrubSecret(text, secret, extraSecrets = []) {
  let out = String(text ?? "");
  const secrets = [secret, ...extraSecrets].filter((s) => typeof s === "string" && s.length > 0);
  for (const s of secrets) {
    out = out.split(s).join(REDACTED);
  }
  out = out.replace(/(x-robot-secret\s*[:=]\s*)[^\r\n]+/gi, `$1${REDACTED}`);
  return out;
}

export function parseSetCookie(headerValue, baseURL) {
  const parts = String(headerValue || "")
    .split(";")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return null;
  const eq = parts[0].indexOf("=");
  if (eq <= 0) return null;
  const name = parts[0].slice(0, eq).trim();
  const value = parts[0].slice(eq + 1).trim();
  let path = "/";
  let httpOnly = false;
  let secure = false;
  let sameSite;
  let expires;

  for (const attr of parts.slice(1)) {
    const idx = attr.indexOf("=");
    const key = (idx === -1 ? attr : attr.slice(0, idx)).trim().toLowerCase();
    const val = idx === -1 ? "" : attr.slice(idx + 1).trim();
    if (key === "path" && val) path = val;
    else if (key === "httponly") httpOnly = true;
    else if (key === "secure") secure = true;
    else if (key === "samesite") {
      const lower = val.toLowerCase();
      if (lower === "lax") sameSite = "Lax";
      else if (lower === "strict") sameSite = "Strict";
      else if (lower === "none") sameSite = "None";
    } else if (key === "max-age") {
      const secs = Number(val);
      if (Number.isFinite(secs)) expires = Math.floor(Date.now() / 1000) + secs;
    } else if (key === "expires" && expires === undefined) {
      const ts = Date.parse(val);
      if (Number.isFinite(ts)) expires = Math.floor(ts / 1000);
    }
  }

  const cookie = {
    name,
    value,
    url: new URL(path, baseURL).toString(),
    httpOnly,
    secure,
  };
  if (sameSite) cookie.sameSite = sameSite;
  if (expires !== undefined) cookie.expires = expires;
  return cookie;
}

export async function robotSignIn({
  baseURL,
  secret,
  auth = "",
  context = null,
  fetchImpl = fetch,
  timeoutMs = 15_000,
}) {
  const origin = new URL(baseURL).origin;
  const url = new URL("/api/auth/robot", baseURL).toString();
  const headers = {
    Origin: origin,
    "X-Robot-Secret": secret,
  };
  const extraSecrets = [];
  if (auth) {
    const encoded = Buffer.from(auth).toString("base64");
    headers.Authorization = `Basic ${encoded}`;
    extraSecrets.push(auth, encoded);
  }

  let res;
  try {
    const opts = { method: "POST", headers };
    if (timeoutMs > 0) opts.signal = AbortSignal.timeout(timeoutMs);
    res = await fetchImpl(url, opts);
  } catch (err) {
    const detail = err?.cause?.code || err?.cause?.message || err?.message || String(err);
    const clean = scrubSecret(detail, secret, extraSecrets);
    throw new Error(`robot sign-in request failed: ${clean}`);
  }

  if (res.status === 200 && context) {
    const rawCookies =
      typeof res.headers?.getSetCookie === "function"
        ? res.headers.getSetCookie()
        : [res.headers?.get?.("set-cookie")].filter(Boolean);
    const cookies = rawCookies.map((c) => parseSetCookie(c, baseURL)).filter(Boolean);
    if (cookies.length > 0) {
      await context.addCookies(cookies);
    }
  }

  return { status: res.status };
}

export function warnMissingRobotSecret({
  baseURL,
  log = console.log,
  summaryPath = process.env.GITHUB_STEP_SUMMARY || "",
} = {}) {
  let origin = baseURL || "the site";
  try {
    if (baseURL) origin = new URL(baseURL).origin;
  } catch {
    // keep raw string
  }
  const annotation = `::warning::Account robot check skipped on ${origin}: /api/auth/state is enabled, but WATCH_ROBOT_SECRET (ROBOT_SIGN_IN_SECRET) is not set.`;
  log(annotation);
  if (summaryPath) {
    appendFileSync(
      summaryPath,
      `\n> [!WARNING]\n> **Account robot check skipped on \`${origin}\`:** \`/api/auth/state\` is enabled, but \`WATCH_ROBOT_SECRET\` (\`ROBOT_SIGN_IN_SECRET\`) is not set.\n`,
      "utf8",
    );
  }
  return annotation;
}

export function scrubWatchArtifacts(dir, secrets) {
  const active = (Array.isArray(secrets) ? secrets : [secrets]).filter(
    (s) => typeof s === "string" && s.length > 0,
  );
  if (!dir || !existsSync(dir)) return [];

  const scrubbed = [];
  const walk = (current) => {
    for (const entry of readdirSync(current)) {
      const full = join(current, entry);
      const st = statSync(full);
      if (st.isDirectory()) {
        walk(full);
        continue;
      }
      if (!st.isFile() || BINARY_EXTS.has(extname(full).toLowerCase())) continue;
      const before = readFileSync(full, "utf8");
      const after = scrubSecret(before, active[0] || "", active.slice(1));
      if (after !== before) {
        writeFileSync(full, after, "utf8");
        scrubbed.push(full);
      }
    }
  };
  walk(dir);
  return scrubbed;
}

if (process.argv[1] === fileURLToPath(import.meta.url) && process.argv[2] === "--scrub") {
  const dir = process.argv[3] || "watch-out";
  const auth = process.env.WATCH_AUTH || "";
  const secrets = [
    process.env.WATCH_ROBOT_SECRET || "",
    auth,
    auth ? Buffer.from(auth).toString("base64") : "",
  ];
  const scrubbed = scrubWatchArtifacts(dir, secrets);
  if (scrubbed.length > 0) {
    console.log(`scrubbed secrets from ${scrubbed.length} watch artifact file(s)`);
  }
}
