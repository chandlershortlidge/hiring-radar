// What every bench spec shares (HIR-1007): where the bench site is, which known posting
// became which job, the fake email box, and a page fixture that fails a test on a crash.
//
// Does: read bench.json and the manifest that testbench/serve.py wrote; give `test` (with a
// `problems` fixture: a page error, a "couldn't load" box or a server error fails the test)
// and small helpers. Follow-up suites import from here and add only spec files.
// Does NOT: start anything (playwright.bench.config.js does) or talk to the live site: every
// address here is this machine's.
import { test as base, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import http from "node:http";
import { join } from "node:path";

const DIR = process.env.BENCH_DIR;
if (!DIR) throw new Error("BENCH_DIR is not set: run the bench with `npm run bench` (playwright.bench.config.js)");

export const bench = JSON.parse(readFileSync(join(DIR, "bench.json"), "utf8"));
// case id -> { job_ids, visitor_sees, expect, bug, expected_to_fail, wrong_today }
export const cases = JSON.parse(readFileSync(bench.manifest, "utf8")).cases;

if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(bench.site)) throw new Error(`the bench only ever runs on this machine, not ${bench.site}`);

export const test = base.extend({
  problems: async ({ page }, use) => {
    const problems = [];
    page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
    page.on("response", (r) => {
      if (r.url().startsWith(bench.site) && r.status() >= 500) problems.push(`HTTP ${r.status()} from ${new URL(r.url()).pathname}`);
    });
    await use(problems);
    const broken = await page.locator('[role="alert"]', { hasText: "couldn't load" }).allTextContents();
    for (const b of broken) problems.push(`part of the page failed: ${b.split(".")[0]}`);
    expect(problems, problems.join("\n")).toEqual([]);
  },
});
export { expect };

// The one job a case's posting became. Null when the posting was turned away.
export function jobOf(caseId) {
  const c = cases[caseId];
  if (!c) throw new Error(`no bench case named ${caseId}`);
  return c.job_ids.length ? c.job_ids[0] : null;
}

// --- the fake email box (testbench/serve.py) -----------------------------------------------

export async function mailTo(request, address) {
  const all = await (await request.get(bench.mail)).json();
  return all.filter((m) => m.to === address);
}

export async function emptyMailbox(request) {
  // Straight to the app: the web server, like the live one, asks for the password on writes.
  await request.delete(`${bench.app}/__bench/mail`);
}

export async function expireLinks(request) {
  // Straight to the app: expires every pending sign-in link in the bench database (HIR-1008).
  const res = await request.post(`${bench.app}/__bench/expire-links`);
  expect(res.ok(), "expiring pending sign-in links on the bench").toBe(true);
}

// The sign-in link in an email the site sent.
export function linkIn(mail) {
  const found = /https?:\/\/\S+/.exec(mail.text);
  if (!found) throw new Error(`no link in the email "${mail.subject}"`);
  return found[0];
}

// --- a request exactly as typed ------------------------------------------------------------

// A GET whose path is sent byte for byte. A browser, and Playwright's own request helper,
// tidy an address before sending it ("//etc/passwd" would become a request to a host named
// "etc"), and the file-download hole (HIR-931) was only reachable with an untidied one.
export function rawGet(origin, path, headers = {}) {
  const { hostname, port } = new URL(origin);
  return new Promise((resolve, reject) => {
    const req = http.request({ hostname, port, path, method: "GET", headers }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on("error", reject);
    req.end();
  });
}
