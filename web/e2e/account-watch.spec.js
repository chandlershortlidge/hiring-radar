// The account robot (HIR-565): after every deploy, and every morning, it signs in to its own
// test account on the LIVE site, saves a job, edits the profile and signs out, and fails on
// any step that does not reach the account, a browser error, or a failed request. A failure
// rolls the release back like any other robot path (.github/workflows/site-watch.yml).
//
// Does: sign in through the server's robot door (app/robot_sign_in.py: one fixed account,
// only with the secret), then clear that account so every run starts from nothing, then do
// the rest the way a visitor does: open a job and press Save, set a role and a level in the
// profile, and press Sign out in the account menu. Each step is checked at the server, by
// reading the account back.
// Does NOT: sign in to anyone else's account, or write anywhere but its own account: every
// other non-GET request to our /api is refused before it leaves the browser and fails the
// run (e2e/watch-routes.js). It does not try the emailed link, Google or GitHub: those need
// an inbox or a third-party login no robot has.
//
// Skipped, not failed: without WATCH_URL (the CI run on a pull request's own build has
// no robot secret), and while accounts are switched off on the site. When /api/auth/state
// is enabled but WATCH_ROBOT_SECRET is unset, emits a GitHub Actions ::warning:: and writes
// to GITHUB_STEP_SUMMARY instead of quietly passing (HIR-1187).
//
// Env: WATCH_URL, WATCH_AUTH (read by the config), WATCH_ROBOT_SECRET (the ROBOT_SIGN_IN_SECRET
// repository secret; the server holds the same value as HIRING_RADAR_ROBOT_SECRET).
import { test as base, expect } from "@playwright/test";
import { robotSignIn, warnMissingRobotSecret } from "./robot-sign-in.js";
import { accountWrite, isAnalytics, isReport, ourApi } from "./watch-routes.js";

const SECRET = process.env.WATCH_ROBOT_SECRET || "";
const AUTH = process.env.WATCH_AUTH || "";
const ROBOT = "robot@hiringradar.app"; // app/robot_sign_in.py ROBOT_EMAIL

const test = base.extend({
  problems: async ({ page, baseURL }, use) => {
    const origin = new URL(baseURL).origin;
    const problems = [];
    const ours = (u) => { try { return new URL(u).origin === origin; } catch { return false; } };
    const own = accountWrite(origin);
    await page.route(isReport, (route) => route.fulfill({ status: 200, body: "{}" }));
    await page.context().route(isAnalytics, (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ status: 200, contentType: "application/javascript", body: "" })
        : route.fulfill({ status: 204, body: "" }),
    );
    await page.route(ourApi(origin), (route) => {
      const req = route.request();
      if (req.method() === "GET" || own(new URL(req.url()))) return route.continue();
      problems.push(`refused a ${req.method()} to ${new URL(req.url()).pathname}: the account robot writes only to its own account`);
      return route.abort();
    });
    page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error") problems.push(`console error: ${m.text()}`); });
    page.on("requestfailed", (r) => {
      const why = r.failure()?.errorText || "";
      if (ours(r.url()) && !/ERR_ABORTED|cancelled/i.test(why)) problems.push(`request failed: ${new URL(r.url()).pathname} (${why})`);
    });
    page.on("response", (r) => {
      if (ours(r.url()) && r.status() >= 400) problems.push(`HTTP ${r.status()} from ${new URL(r.url()).pathname}`);
    });
    await use(problems);
    expect(problems, problems.join("\n")).toEqual([]);
  },
});

test.skip(!process.env.WATCH_URL, "WATCH_URL not set");

// A request from the site's own page: the server refuses any write whose Origin is not the site.
const fromSite = (baseURL, extra = {}) => ({ headers: { Origin: new URL(baseURL).origin, ...extra } });

async function signIn(page, baseURL) {
  // Sent via Node's fetch rather than page.request.post so Playwright never echoes
  // X-Robot-Secret into thrown error messages, report.json, or traces (HIR-1187).
  const r = await robotSignIn({ baseURL, secret: SECRET, auth: AUTH, context: page.context() });
  expect(r.status, "the robot's sign-in (is HIRING_RADAR_ROBOT_SECRET on the server the same as the ROBOT_SIGN_IN_SECRET secret?)").toBe(200);
}

const read = async (page, path) => (await page.request.get(path)).json();

test("sign in, save a job, edit the profile, sign out", async ({ page, baseURL, problems }) => {
  const state = await read(page, "/api/auth/state");
  test.skip(!state.enabled, "accounts are switched off on this site");
  if (!SECRET) {
    warnMissingRobotSecret({ baseURL });
    test.skip(true, "WATCH_ROBOT_SECRET not set (accounts are enabled on this site)");
  }

  // A clean account every run: sign in, delete the account with everything in it, sign in
  // again. The delete is checked too: the deleted session no longer signs anyone in.
  await signIn(page, baseURL);
  const gone = await page.request.delete("/api/me", fromSite(baseURL));
  expect(gone.status(), "deleting the robot's account").toBe(200);
  expect((await page.request.get("/api/me")).status(), "signed out by the delete").toBe(401);
  await signIn(page, baseURL);

  // The site shows who is signed in.
  await page.goto("/");
  const avatar = page.getByRole("button", { name: `Your account, ${ROBOT}` });
  await expect(avatar).toBeVisible();

  // Save a job: open the busiest market's first job and press Save.
  await page.getByRole("button", { name: "Find jobs →" }).click();
  await expect(page.locator(".jobs .row").first()).toBeVisible();
  await page.locator(".jobs .row").first().click();
  await page.getByRole("button", { name: /^Save / }).first().click();
  await expect.poll(async () => (await read(page, "/api/me/saved")).job_ids.length, { message: "the saved job reaches the account" }).toBe(1);

  // Edit the profile: a role and a level, then Show my jobs.
  await page.getByRole("button", { name: "Your profile", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await drawer.locator("#role").selectOption("AI engineer");
  await drawer.getByRole("button", { name: "Mid", exact: true }).click();
  await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(drawer).toBeHidden();
  await expect.poll(async () => (await read(page, "/api/me/profile")).profile?.role ?? null, { message: "the profile reaches the account" }).toBe("AI engineer");
  expect((await read(page, "/api/me/profile")).profile.seniority).toEqual(["mid"]);

  // Sign out from the account menu.
  await avatar.click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  expect((await read(page, "/api/auth/state")).user, "signed out at the server").toBeNull();
});
