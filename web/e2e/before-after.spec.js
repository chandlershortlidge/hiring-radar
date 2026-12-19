// PR before/after screenshots (HIR-231), including the profile drawer, open (HIR-230;
// the add-a-job and proposed-skills drawers left the site with HIR-346).
//
// Does: for each view, render main's build ("before") and the branch's build ("after")
// in the same browser, seconds apart, against the same live data; save both screenshots
// only when they differ, and write changed.json listing those views. A drawer view opens
// a city, clicks the drawer's button and captures the drawer with the page behind it. One
// view is a city as a visitor with a profile sees it (HIR-411); the rest have no profile.
// One view is a city with two of the chart's filters switched on (HIR-415), set by
// clicking the chart's own controls on both builds.
// Fails when a drawer does not open on the branch's build: no drawer, a blank page, or the
// "couldn't load" box a part of the page shows when it crashed (Panel.jsx). Those views
// are saved whether or not they differ, the failure message names the drawer and what
// went wrong, and broken.json ([{view, panel, problem}], next to changed.json) lists them so the
// workflow's comment can name them at its top on a red run too (HIR-301). Both lists are
// written after every view and once more however the run ends, and an empty `finished`
// file only when every view was taken (HIR-979). HIR-227 (Add a job blanked the page) reached the live site because nothing
// before a merge ever opened that drawer.
// Does NOT: write anything to the live site — only GET /api requests and the two reads
// sent as a POST (READ_POSTS) are passed through, everything else is refused, and no
// drawer is ever submitted. Does not judge the plain
// page views or main's build: those are evidence for review. The one assertion is that the
// drawers open on the branch.
//
// How the two builds are served without a server: every request to http://radar.test is
// intercepted. /api GETs and READ_POSTS are fetched from SHOT_LIVE with the site login; any other path is
// answered from the build folder (a file if it exists, else index.html, as the real app's
// catch-all route does).
//
// The signed-in views (HIR-740) use a stand-in account: the questions about who is signed
// in and what their account holds (/api/auth/state, /api/me/...) are answered here, never
// by the live site, so no one signs in and nothing is written there. The jobs are live.
import { expect, test } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { extname, join, normalize, resolve } from "node:path";

const OUT = process.env.SHOT_OUT || "shots-out";
const LIVE = (process.env.SHOT_LIVE || "").replace(/\/$/, "");
const AUTH = process.env.SHOT_AUTH;
const SIDES = { before: process.env.SHOT_BEFORE, after: process.env.SHOT_AFTER };
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
  ".png": "image/png", ".webp": "image/webp", ".ico": "image/x-icon", ".json": "application/json", ".woff2": "font/woff2" };
const authHeader = () => ({ authorization: "Basic " + Buffer.from(AUTH).toString("base64") });
// Reads the app sends as a POST, because the job ids they take are too many for an address:
// the Saved and Archived views' jobs (HIR-869) and the list's archived-jobs check (HIR-788).
// Both store nothing on the server (app/api.py). Refusing them left the Archived view's
// picture empty (HIR-1211). The same list as web/src/api.js and app/busy.py.
const READ_POSTS = ["/api/jobs/matching", "/api/jobs/by-ids"];
const isRead = (method, path) => method === "GET" || (method === "POST" && READ_POSTS.includes(path));

// Requests to the live site that have not been answered yet. A drawer fetches its own data
// after it opens, long after the page's "network idle" moment has passed, so that moment
// can't be waited for a second time; this count can.
let waiting = 0;
// The stand-in account for the current view, or null: (path, method) => an answer or
// undefined. Set before the view loads, since the app asks who is signed in once.
let account = null;

async function serve(page, dist) {
  const root = resolve(dist);
  await page.unroute("**/*");
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    // Everything off-site is refused: the fonts ship with the page itself (HIR-641).
    if (url.host !== "radar.test") return route.abort();
    const stand = account?.(url.pathname, req.method());
    if (stand !== undefined) return route.fulfill({ json: stand });
    if (url.pathname.startsWith("/api/")) {
      if (!isRead(req.method(), url.pathname)) return route.abort(); // never write to the live site
      waiting += 1;
      try {
        const res = await route.fetch(req.method() === "GET"
          ? { url: LIVE + url.pathname + url.search, headers: authHeader() }
          : { url: LIVE + url.pathname + url.search, method: "POST", postData: req.postData(),
              headers: { ...authHeader(), "content-type": "application/json" } });
        return await route.fulfill({ response: res });
      } catch {
        // The page moved on to the next view before the live site answered: nobody is
        // waiting for this answer, and an error thrown here would fail the whole run.
        return route.abort().catch(() => {});
      } finally {
        waiting -= 1;
      }
    }
    let file = join(root, normalize(url.pathname));
    if (!file.startsWith(root) || !existsSync(file) || statSync(file).isDirectory()) file = join(root, "index.html");
    return route.fulfill({ body: readFileSync(file), contentType: TYPES[extname(file)] || "application/octet-stream" });
  });
}

// A visitor's profile for the views that only show something once there is one (HIR-411:
// the gaps line in a city's chart card). The app keeps the profile in the browser under
// this key (src/profile.js); the skills are common ones, so some of a city's top 15 are in
// the profile and some are gaps. The current key and shape (HIR-668): the app converts a
// profile under the old key into this one and keeps both, so a view taken "without a
// profile" after one taken with the old key still found the converted copy (HIR-669).
const PROFILE_KEY = "hiring-radar.profile.v2";
const PROFILE = { role: "AI engineer", seniority: ["junior", "mid"], languages: ["English", "German"], degree: "bachelor",
  degree_field: "Journalism", production: true,
  skills: ["python", "sql", "llms", "rag", "machine-learning", "docker", "aws", "git", "pytorch", "ci-cd"] };

// A CV as a text file, for the drawer "after a CV is read" (HIR-669). The drawer reads it in
// the browser; nothing is sent anywhere.
const CV = "Machine learning engineer with five years of experience. Built data pipelines in Python and SQL, "
  + "served models with Docker on AWS, and shipped retrieval-augmented generation (RAG) features on large "
  + "language models. Comfortable with Git, CI/CD and PyTorch. Languages: English, German.";
async function uploadCv(page) {
  await page.getByRole("dialog").locator('input[type="file"]')
    .setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
}

// Returns the screenshot and, for a drawer view, why the drawer did not open (else null).
// `profile` is the profile the view is taken with; without one the view is taken with none,
// whatever an earlier view left in the browser.
// `setup`, when given, is run on the loaded page before the picture is taken: the clicks
// that put the page in the state the view is about. `inDrawer`, for a drawer view, is run
// once the drawer is open: the clicks inside it (HIR-669: a CV read).
async function shot(page, path, button, profile, setup, inDrawer) {
  await page.goto(path);
  const stored = profile ? JSON.stringify(profile) : null;
  const changed = await page.evaluate(([key, value]) => {
    if (localStorage.getItem(key) === value) return false;
    if (value) localStorage.setItem(key, value); else localStorage.removeItem(key);
    return true;
  }, [PROFILE_KEY, stored]);
  if (changed) await page.reload(); // the app reads the profile once, when it starts
  await page.waitForLoadState("networkidle", { timeout: 20_000 }).catch(() => {});
  // Text laid out before the web font arrives sits a pixel or two off; wait for the fonts.
  await page.evaluate(() => document.fonts.ready).catch(() => {});
  await page.waitForTimeout(800);
  if (setup) {
    await setup(page);
    // What the clicks made the page fetch has arrived.
    await page.waitForTimeout(300);
    for (let i = 0; waiting > 0 && i < 100; i++) await page.waitForTimeout(200);
    await page.waitForTimeout(800);
  }
  if (!button) return { png: await page.screenshot({ fullPage: true, animations: "disabled" }), problem: null };

  let problem = null;
  try {
    // Exactly that name: a loose match also finds any control whose name contains it, and
    // the gaps line names its chips "... not in your profile" (HIR-430).
    await page.getByRole("button", { name: button, exact: true }).click({ timeout: 10_000 });
    await page.getByRole("dialog").waitFor({ state: "visible", timeout: 10_000 });
    if (inDrawer) await inDrawer(page);
    // What the drawer fetches for itself (skill counts) has arrived.
    await page.waitForTimeout(300);
    for (let i = 0; waiting > 0 && i < 100; i++) await page.waitForTimeout(200);
    await page.evaluate(() => document.fonts.ready).catch(() => {});
    await page.waitForTimeout(800);
  } catch {
    problem = "the drawer did not open";
  }
  const crashed = await page.locator('[role="alert"]', { hasText: "couldn't load" }).allTextContents();
  if (crashed.length) problem = crashed[0].split(".")[0].trim();
  if (!(await page.locator("#root").innerText().catch(() => "")).trim()) problem = "blank page: nothing rendered";
  // The drawer is pinned to the window, so the window is the picture: drawer and page behind it.
  return { png: await page.screenshot({ animations: "disabled" }), problem };
}

// Switches on two of the chart's filters: the Junior level, from the seniority pill's
// menu, and German "not required", from the German pill's dropdown. A build without those
// pills (the profile's filters moved them into the query row, HIR-671) is left as it is:
// the view is then taken unfiltered rather than stopping the whole run (HIR-711).
async function pickFilters(page) {
  const filters = page.getByRole("group", { name: "Filters" });
  const seniority = filters.getByRole("button", { name: "Any seniority" });
  if (!(await seniority.waitFor({ timeout: 5_000 }).then(() => true, () => false))) return;
  await seniority.click({ timeout: 10_000 });
  await page.getByRole("group", { name: "Seniority" }).getByRole("button", { name: "Junior", exact: true }).click();
  await page.keyboard.press("Escape"); // closes the menu, so it is not in the picture
  await filters.getByRole("combobox").selectOption("not_required");
}

// Selects the first two bars of the chart, with Shift held on the second (on a build where
// a plain click replaces the selection, Shift adds; where every click adds, Shift is
// harmless). A page with fewer than two bars (no chart, no jobs, a build that reads the
// address as some other page) is left as it is: the view is then taken unselected rather
// than failing the whole run (HIR-614).
async function pickTwoBars(page) {
  const bars = page.locator(".chart .bar-row");
  if (!(await bars.nth(1).waitFor({ timeout: 5_000 }).then(() => true, () => false))) return;
  await bars.nth(0).click({ timeout: 10_000 });
  await bars.nth(1).click({ modifiers: ["Shift"], timeout: 10_000 });
}

// A signed-in visitor whose account holds `archived` (job ids) and no saved jobs (HIR-740).
// The account's mark in the browser says it was synced before, so the app reads the account
// instead of sending the browser's copy; every write the clicks make is answered {} here.
const SIGNED_IN_EMAIL = "demo@example.com";
function signedIn(archived) {
  return (path, method) => {
    if (path === "/api/auth/state") {
      return { enabled: true, providers: { email: true, google: true, github: false }, user: { email: SIGNED_IN_EMAIL, methods: ["email"] } };
    }
    if (path === "/api/jobs/matching") return { job_ids: archived };   // HIR-788: the list's count question
    if (!path.startsWith("/api/me")) return undefined;
    if (method !== "GET") return {};
    if (path === "/api/me/profile") return { profile: PROFILE, updated_at: null };
    if (path === "/api/me/saved") return { job_ids: [] };
    if (path === "/api/me/archived" || path === "/api/me/archived/matching") return { job_ids: archived };
    return {};
  };
}
async function markSynced(page) {
  await page.evaluate((email) => localStorage.setItem("hiring-radar.account.v1", email), SIGNED_IN_EMAIL);
}

// The Archived view, from its button in the tab row; a build without it is left as it is.
async function openArchived(page) {
  const b = page.getByRole("button", { name: /^Archived · / });
  if (await b.first().waitFor({ timeout: 5_000 }).then(() => true, () => false)) await b.first().click();
}

// Archives the first row from its corner button, so the Undo message shows.
async function archiveFirstRow(page) {
  const b = page.locator(".jobs .row .row-archive").first();
  if (await b.waitFor({ timeout: 5_000 }).then(() => true, () => false)) await b.click();
}

// Opens the first job in the list. On main's build the row expands in place; on the
// branch's it opens in the pane beside the list. Either way the page then shows one job.
async function openFirstJob(page) {
  await page.locator(".jobs .row").first().click({ timeout: 10_000 });
}

test("before and after", async ({ page, request }, info) => {
  test.skip(!LIVE || !AUTH, "SHOT_LIVE / SHOT_AUTH not set");
  test.setTimeout(480_000); // every view differing means every view is taken twice

  // One real job for the job page: the newest one on the live site.
  const res = await request.get(`${LIVE}/api/jobs?limit=1`, { headers: authHeader() });
  const jobId = res.ok() ? (await res.json()).jobs?.[0]?.id : undefined;
  // Two real Berlin jobs for the stand-in account's archive (HIR-740): the 2nd and 3rd newest,
  // so the list visibly loses them and the Archived view lists them.
  const berlin = await request.get(`${LIVE}/api/jobs?city=Berlin&limit=3`, { headers: authHeader() });
  const archivedIds = berlin.ok() ? ((await berlin.json()).jobs || []).slice(1, 3).map((j) => j.id) : [];

  const views = [
    ["home", "/"],
    ["city", "/berlin"],
    ["city-family", "/berlin/ai-engineer"],
    ["compare", "/compare/berlin+san-francisco"],
    ...(jobId ? [["job", `/jobs/${jobId}`]] : []),
    // The drawer, opened from a city by its button's name: the name is on the button at
    // both widths, also where a phone hides its words (HIR-263).
    ["profile", "/berlin", "Your profile"],
    // The same drawer after a CV is read, and with a saved profile (HIR-669).
    ["profile-after-cv", "/berlin", "Your profile", undefined, undefined, uploadCv],
    ["profile-saved", "/berlin", "Your profile", PROFILE],
    // A city as a visitor with a profile sees it: the strip names their gaps.
    ["city-with-profile", "/berlin", undefined, PROFILE],
    // A city with two of the chart's filters on, Junior and "German: not required": the
    // jobs card names both (HIR-415). Set with the chart's own controls, as a visitor would.
    ["city-filtered", "/berlin/market", undefined, undefined, pickFilters],
    // The Market tab with two bars selected, with a profile (HIR-605). A build without the
    // tab reads this address as the city page; where no bars show, nothing is clicked.
    ["city-market", "/berlin/ai-engineer/market", undefined, PROFILE, pickTwoBars],
    ["city-market-no-profile", "/berlin/ai-engineer/market"],
    // The job list with one job open in its pane, as a visitor with a profile sees it, in
    // the EU view (Berlin: language, German tag) and the US view (San Francisco: salary)
    // (HIR-604). The first row is clicked, as a visitor would.
    ["city-job-open-eu", "/berlin", undefined, PROFILE, openFirstJob],
    ["city-job-open-us", "/san-francisco", undefined, PROFILE, openFirstJob],
    // The same two without a profile: the invitations to add one (HIR-606).
    ["city-job-open-eu-no-profile", "/berlin", undefined, undefined, openFirstJob],
    ["city-job-open-us-no-profile", "/san-francisco", undefined, undefined, openFirstJob],
    // Signed in, with two archived jobs (HIR-740): the rows and the opened job carry Archive,
    // "Archived · 2" sits beside Saved; then the Archived view; then the Undo message. Last,
    // so the account's copy written into the browser reaches no other view.
    ...(archivedIds.length ? [
      ["city-signed-in", "/berlin", undefined, PROFILE, openFirstJob, undefined, signedIn(archivedIds)],
      ["city-archived-view", "/berlin", undefined, PROFILE, openArchived, undefined, signedIn(archivedIds)],
      ["city-archive-undo", "/berlin", undefined, PROFILE, archiveFirstRow, undefined, signedIn(archivedIds)],
    ] : []),
  ];

  const dir = `${OUT}/${info.project.name}`;
  mkdirSync(dir, { recursive: true });
  const changed = [];
  const broken = [];
  // Both lists are written however the loop ends, so a run that stops on a later view (a
  // click that throws, a page that never loads) still names the broken drawers it already
  // found and keeps their pictures; `finished` is written only when every view was taken,
  // so the workflow's comment can name a width that stopped early (HIR-979).
  const record = () => {
    writeFileSync(`${dir}/changed.json`, JSON.stringify(changed));
    writeFileSync(`${dir}/broken.json`, JSON.stringify(broken));
  };
  // One view's result in the lists and its pictures on disk, replacing any earlier attempt's.
  const keep = (name, button, problem, png) => {
    const b = broken.findIndex((x) => x.view === name);
    if (b >= 0) broken.splice(b, 1);
    const c = changed.indexOf(name);
    if (c >= 0) changed.splice(c, 1);
    if (problem) broken.push({ view: name, panel: button, problem });
    if (problem || Buffer.compare(png.before, png.after) !== 0) {
      writeFileSync(`${dir}/${name}-before.png`, png.before);
      writeFileSync(`${dir}/${name}-after.png`, png.after);
      changed.push(name);
    } else {
      rmSync(`${dir}/${name}-before.png`, { force: true });
      rmSync(`${dir}/${name}-after.png`, { force: true });
    }
  };
  try {
    for (const [name, path, button, profile, setup, inDrawer, stand] of views) {
      account = stand || null;
      const png = {};
      let problem = null;
      // A pair that differs is taken once more before it counts. On the first run of this
      // against the live site, two identical builds "differed" on 3 of 16 views because one
      // weight of the web font had not arrived for one of the two loads. A real difference
      // is there the second time too; a late font is not.
      for (let attempt = 0; attempt < 2; attempt++) {
        for (const side of ["before", "after"]) {
          await serve(page, SIDES[side]);
          // The mark is set on a plain file of the site, before the app first runs.
          if (account) { await page.goto("/hero-sm.webp"); await markSynced(page); }
          const got = await shot(page, path, button, profile, setup, inDrawer);
          png[side] = got.png;
          // Only the branch's build is judged: a PR that repairs a drawer broken on main must pass.
          if (side === "after") problem = got.problem;
        }
        // Each finished attempt is kept at once, the second replacing the first: a run that
        // stops during the retake still names the drawer the first attempt found broken, with
        // that attempt's pictures (HIR-1104).
        keep(name, button, problem, png);
        record(); // so even a run killed from outside leaves what it found
        if (!problem && Buffer.compare(png.before, png.after) === 0) break;
      }
    }
    writeFileSync(`${dir}/finished`, "");
  } finally {
    record();
  }
  expect(broken, broken.map((b) => `${b.view}: ${b.problem}`).join("\n")).toEqual([]);
});
