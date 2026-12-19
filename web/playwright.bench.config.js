// Playwright config for the end-to-end test bench (HIR-1007): e2e/bench/*.spec.js against a
// LOCAL copy of the site, never the live one. `npm run bench` builds the site and runs this.
//
// Does: start the bench site (testbench/serve.py: a fresh database built from the bench's
// known postings through the real daily collection, the real app, the real web server
// config, accounts on, a fake email box), wait for it, run every spec in e2e/bench/, stop it.
// Does NOT: reach hiringradar.app, call a model, or need any key. Follow-up suites
// (accounts and profile, the AI assistant connection, every other page) add spec files to
// e2e/bench/ and nothing else: e2e/bench/bench.js gives them the site, the known jobs and
// the email box.
//
// Env: BENCH_PORT (default 8010; the app itself takes the next port up), BENCH_DIR (scratch
// folder for the database, logs and bench.json; default bench-out/), BENCH_CHROME (an
// installed Chrome, where Playwright's own download is blocked).
import { defineConfig } from "@playwright/test";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.BENCH_PORT || 8010);
const DIR = resolve(process.env.BENCH_DIR || join(HERE, "bench-out"));
// The specs run in worker processes, which read the same two values from the environment.
process.env.BENCH_DIR = DIR;
process.env.BENCH_PORT = String(PORT);
const SITE = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: "e2e/bench",
  outputDir: join(DIR, "results"),
  // One browser at a time: the bench is one small server with one database, and the cases
  // only read it, so there is nothing to gain from a race.
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["json", { outputFile: join(DIR, "report.json") }]],
  use: {
    baseURL: SITE,
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
    video: "off",
    trace: "off",
    launchOptions: process.env.BENCH_CHROME ? { executablePath: process.env.BENCH_CHROME } : {},
  },
  webServer: {
    command: `uv run python -m testbench.serve --dir "${DIR}" --port ${PORT} --app-port ${PORT + 1}`,
    cwd: join(HERE, ".."),
    // Through the web server, so both it and the app are up before the first test.
    url: `${SITE}/api/stats`,
    timeout: 180_000,
    // Never an old server: its database would be from an earlier build of the bench.
    reuseExistingServer: false,
    stdout: "pipe",
    stderr: "pipe",
  },
});
