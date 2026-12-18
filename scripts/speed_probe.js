// Synthetic speed probe for hiringradar.app (HIR-731).
//
// Does: visit city pages the way a first-time visitor does and time them. Each visit opens a
// fresh browser context (empty cache), loads /{city}, times how long until the first job row
// is on screen, reads the browser's own page and /api/jobs timings, then opens 3 jobs and
// times click -> details shown. Prints every measurement as one JSON array on stdout and a
// summary table (median, slowest 10%, max) on stderr.
//
// Does NOT: log in, change anything on the site, or judge the numbers. Compare a run with the
// baseline below, from the same machine: the machine's own network is part of every number.
// It exits 1 only when no visit succeeded, so a run that measured nothing is red (HIR-980).
// It stops starting visits after MAX_MINUTES, and at MAX_MINUTES plus GRACE_SECONDS (60) it stops the
// visit in progress too; either way it prints what it has. A cancelled run (SIGTERM, SIGINT)
// prints what it has as well; on GitHub the Measure step passes the cancel on to it (HIR-1105).
// Any other error ends it at once, exit 1, with the reason under the summary.
//
// Run:  VISITS=6 node scripts/speed_probe.js > run.json
// From GitHub (no access to the site needed, HIR-732): gh workflow run speed-probe.yml,
// with -f wait_for_deploy=true to measure during the next deploy.
// Env:  BASE (default https://hiringradar.app), CITIES (comma-separated slugs), VISITS,
//       MAX_MINUTES (default 20; a normal run of 100 visits takes about 5).
// Needs Playwright with Chromium (`npx playwright install chromium`).
// Its user agent ends in HiringRadarSpeedProbe/1, so its visits can be told apart in Sentry.
//
// Baseline, 9 Dec 2026, before HIR-731, 30 visits from a cloud machine (~0.7 s per request
// of its own network):
//   City page: first job on screen   median 10.1 s   slowest 10% 14.8 s   max 30.8 s   n 29
//   City page: HTML+JS ready         median  3.0 s   slowest 10%  3.7 s   max 25.9 s   n 29
//   Job list request (/api/jobs)     median  4.4 s   slowest 10%  7.7 s   max 13.5 s   n 29
//   Click a job -> details shown     median  0.7 s   slowest 10%  2.6 s   max  4.6 s   n 87
//   1 of 30 visits timed out.
// Target (HIR-731): first job on screen under 3 s at the median, from the same machine.
//
// That baseline was taken while a deploy, its rollback and two robot-visitor runs were all
// hitting the server (13:11-13:37 UTC, CI run 48309114326): even /api/taxonomy, which reads
// no database, took 1.7 s then. The same probe on a quiet site, 9 Dec 2026 ~14:45 UTC,
// 30 visits from a cloud machine (~0.5 s per request of its own network):
//   City page: first job on screen   median  2.4 s   slowest 10%  2.5 s   max  3.9 s   n 30
//   City page: HTML+JS ready         median  1.1 s   slowest 10%  1.2 s   max  2.0 s   n 30
//   Job list request (/api/jobs)     median  0.5 s   slowest 10%  0.7 s   max  1.0 s   n 30
//   Click a job -> details shown     median  0.3 s   slowest 10%  0.4 s   max  0.5 s   n 90
//   0 of 30 visits failed.
// So: check no deploy is running before you measure (GitHub Actions, "CI" on main), or the
// run measures the deploy, not the site.

const { chromium } = require('playwright');
const BASE = process.env.BASE || 'https://hiringradar.app';
const CITIES = (process.env.CITIES || 'berlin,new-york,london,san-francisco,munich').split(',');
const VISITS = +(process.env.VISITS || 6);
const OPENS = 3;
const MAX_MS = +(process.env.MAX_MINUTES || 20) * 60000;
const GRACE_MS = +(process.env.GRACE_SECONDS || 60) * 1000; // past MAX_MS, how long the visit in progress may still run

function summarise(rows) {
  const pick = (kind, key) => rows.filter((r) => r.kind === kind && r[key] != null).map((r) => r[key]).sort((a, b) => a - b);
  const at = (xs, p) => xs[Math.min(xs.length - 1, Math.floor(p * xs.length))];
  const s = (ms) => (ms / 1000).toFixed(1).padStart(5) + ' s';
  const line = (label, xs) =>
    xs.length ? `${label.padEnd(34)} median ${s(at(xs, 0.5))}   slowest 10% ${s(at(xs, 0.9))}   max ${s(xs[xs.length - 1])}   n ${xs.length}` : `${label.padEnd(34)} no data`;
  return [
    line('City page: first job on screen', pick('page', 'firstRow')),
    line('City page: HTML+JS ready', pick('page', 'dcl')),
    line('Job list request (/api/jobs)', pick('page', 'jobsApi')),
    line('Click a job -> details shown', pick('open', 'openMs')),
    `${rows.filter((r) => r.kind === 'error').length} visits failed.`,
  ].join('\n');
}

// A visit succeeded when its city page showed a job row; the 'page' row is written only then.
const succeeded = (rows) => rows.some((r) => r.kind === 'page');

const rows = [];
const notes = [];
let finished = false;
let hardStop = null;
function finish() {
  if (finished) return;
  finished = true;
  clearTimeout(hardStop);
  console.log(JSON.stringify(rows));
  console.error([summarise(rows), ...notes].join('\n'));
  if (!succeeded(rows)) console.error('No visit succeeded: nothing was measured.');
  process.exitCode = succeeded(rows) ? 0 : 1;
}
// Prints what it has and ends node now, whatever is still open (a hung page, the browser).
function stopNow(why, code) {
  notes.push(why);
  finish();
  if (code != null) process.exitCode = code;
  process.exit();
}
process.on('SIGTERM', () => stopNow('Stopped early (cancelled): the numbers above are what it had.'));
process.on('SIGINT', () => stopNow('Stopped early (cancelled): the numbers above are what it had.'));

// An error outside a visit's own try (opening or closing a page, the browser) ends the run at
// once with exit 1 (HIR-1105): finish() clears the hard stop, so without the exit an open
// browser would keep node alive until GitHub's 25-minute backstop.
(async () => {
  const started = Date.now();
  hardStop = setTimeout(() => stopNow(`Stopped after ${((MAX_MS + GRACE_MS) / 60000).toFixed(1)} minutes, mid-visit: the numbers above are what it had.`), MAX_MS + GRACE_MS);
  const b = await chromium.launch();
  const planned = VISITS * CITIES.length;
  let done = 0;
  visits: for (let v = 0; v < VISITS; v++) for (const city of CITIES) {
    if (Date.now() - started >= MAX_MS) {
      notes.push(`Stopped after ${MAX_MS / 60000} minutes: ${done} of ${planned} visits made.`);
      break visits;
    }
    done++;
    const ctx = await b.newContext({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64) Chrome/131 HiringRadarSpeedProbe/1' });
    const p = await ctx.newPage();
    try {
      const t0 = Date.now();
      await p.goto(`${BASE}/${city}`, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await p.waitForSelector('.rows .row', { timeout: 30000 });
      const firstRow = Date.now() - t0;
      await p.waitForLoadState('load');
      const nav = await p.evaluate(() => {
        const n = performance.getEntriesByType('navigation')[0];
        const r = performance.getEntriesByType('resource').filter((e) => /\/api\/jobs\?/.test(e.name));
        const fcp = performance.getEntriesByName('first-contentful-paint')[0];
        return { ttfb: n.responseStart, dcl: n.domContentLoadedEventEnd, load: n.loadEventEnd, fcp: fcp ? fcp.startTime : null, jobsApi: r.length ? r[0].duration : null };
      });
      rows.push({ city, kind: 'page', firstRow, ...nav });
      const n = await p.locator('.rows .row').count();
      for (let i = 1; i <= Math.min(OPENS, n - 1); i++) {
        const row = p.locator('.rows .row').nth(i);
        const id = await row.getAttribute('data-job');
        const respP = p.waitForResponse((r) => r.url().endsWith(`/api/jobs/${id}`), { timeout: 30000 });
        const c0 = Date.now();
        await row.click();
        const resp = await respP;
        const apiMs = Date.now() - c0;
        await p.waitForFunction(() => { const a = document.querySelector('aside.pane'); return a && !/Loading/.test(a.innerText) && a.innerText.length > 300; }, null, { timeout: 30000 });
        rows.push({ city, kind: 'open', id, openMs: Date.now() - c0, apiMs, status: resp.status() });
      }
    } catch (e) { rows.push({ city, kind: 'error', error: String(e).slice(0, 200) }); }
    await ctx.close();
  }
  await b.close();
  finish();
})().catch((e) => stopNow(`The probe itself failed: ${String(e).slice(0, 200)}`, 1));
