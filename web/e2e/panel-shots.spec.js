// Full-page desktop screenshots of the pages the 200-person panel rates (HIR-1016), from
// the LIVE site, signed in the way the robot visitor signs in (the site's login).
//
// Does: for each page in evals/synthetic_panel/concepts.json, open it at 1440 px wide,
// wait until its content is drawn, and save the full page as tiles of 1440 × 1800 px
// (a model reads a tall page better in pieces than squeezed into one picture). At most
// MAX_TILES tiles: anything below is cut, and shots.json says where, so the report can say
// what the panel did not see.
// Does NOT: write anything. As in the robot visitor, every request to our /api that is not
// a GET is refused before it leaves the browser, and the browser's error reports to Sentry
// are answered here and never sent.
import { test, expect } from "@playwright/test";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { isReport, ourApi } from "./watch-routes.js";

const OUT = process.env.PANEL_OUT || "panel-out";
const TILE = 1800;
const MAX_TILES = 3;
const concepts = JSON.parse(readFileSync(new URL("../../evals/synthetic_panel/concepts.json", import.meta.url)));

// What shows that each page has its content, not just its frame.
const READY = { home: ".hero h1", berlin: ".jobs .row" };

test.skip(!process.env.PANEL_URL, "PANEL_URL not set");

test("panel pages", async ({ page, baseURL }) => {
  const origin = new URL(baseURL).origin;
  await page.route(isReport, (route) => route.fulfill({ status: 200, body: "{}" }));
  await page.route(ourApi(origin), (route) =>
    route.request().method() === "GET" ? route.continue() : route.abort(),
  );
  mkdirSync(OUT, { recursive: true });
  const meta = {};
  for (const c of concepts) {
    await page.goto(c.path);
    await expect(page.locator(READY[c.key] || "#root").first()).toBeVisible();
    await page.waitForLoadState("networkidle", { timeout: 20_000 }).catch(() => {});
    await page.waitForTimeout(1500); // fonts and images settle
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    const files = [];
    for (let i = 0; i < MAX_TILES && i * TILE < height; i++) {
      const h = Math.min(TILE, height - i * TILE);
      const file = `${c.key}-${i + 1}.png`;
      await page.screenshot({ path: `${OUT}/${file}`, fullPage: true, clip: { x: 0, y: i * TILE, width: 1440, height: h } });
      files.push(file);
    }
    const shown = Math.min(height, MAX_TILES * TILE);
    meta[c.key] = { url: new URL(c.path, baseURL).href, height, shown, cut: height > shown, files };
  }
  writeFileSync(`${OUT}/shots.json`, JSON.stringify(meta, null, 1));
});
