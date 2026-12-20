// Playwright config for offline runtime UI verification (HIR-1260).
//
// Does: serve the built frontend (web/dist/) via route interception on http://radar.test
// against deterministic offline fixture API responses, walk the core flows from
// process/FEATURE_MAP.md, assert zero uncaught pageerror/console.error and zero tripped
// Panel error boundaries, and write verification screenshots to web/verify-out/.
// Does NOT: contact the live site, require production secrets, or boot a backend server.
//
// Env:
//   VERIFY_DIST   built dist folder (default: dist)
//   VERIFY_OUT    screenshot & report output folder (default: verify-out)
//   VERIFY_CHROME path to a Chrome/Chromium executable (auto-detects system Chrome if unset
//                 and Playwright's bundled browser is absent)
import { chromium, defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const OUT = process.env.VERIFY_OUT || "verify-out";

function resolveExecutablePath() {
  if (process.env.VERIFY_CHROME) return process.env.VERIFY_CHROME;
  try {
    const bundled = chromium.executablePath();
    if (bundled && existsSync(bundled)) return undefined;
  } catch {
    // Fall through to system Chrome candidates.
  }
  for (const candidate of [
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ]) {
    if (existsSync(candidate)) return candidate;
  }
  return undefined;
}

const executablePath = resolveExecutablePath();

export default defineConfig({
  testDir: "e2e",
  testMatch: "verify-ui.spec.js",
  outputDir: `${OUT}/_playwright`,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    baseURL: "http://radar.test",
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
    video: "off",
    trace: "off",
    launchOptions: executablePath ? { executablePath } : {},
  },
});
