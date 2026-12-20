// Playwright config for the panel's page screenshots (HIR-1016): e2e/panel-shots.spec.js
// against the LIVE site, started only by .github/workflows/synthetic-panel.yml.
//
// Env: PANEL_URL (site origin, required), WATCH_AUTH ("user:password" for the site's
// login, the same SITE_LOGIN secret the robot visitor uses), PANEL_OUT (default
// panel-out/: the PNG tiles and shots.json), WATCH_CHROME (an installed Chrome, where
// Playwright's own download is blocked).
import { defineConfig } from "@playwright/test";

const [username, ...rest] = (process.env.WATCH_AUTH || "").split(":");

export default defineConfig({
  testDir: "e2e",
  testMatch: ["panel-shots.spec.js"],
  outputDir: "panel-out/results",
  workers: 1,
  retries: 1,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  use: {
    baseURL: process.env.PANEL_URL || "http://localhost:8000",
    httpCredentials: username ? { username, password: rest.join(":") } : undefined,
    viewport: { width: 1440, height: 900 },
    video: "off",
    trace: "off",
    launchOptions: process.env.WATCH_CHROME ? { executablePath: process.env.WATCH_CHROME } : {},
  },
});
