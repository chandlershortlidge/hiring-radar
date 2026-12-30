// Accounts, profile and CV upload, as a visitor does them in the browser (HIR-1008).
//
// Runs on the local test bench (playwright.bench.config.js): real app, real web server
// config, accounts on, fake email box, zero live model calls, zero third-party logins.
//
// Covers:
//   1. Profile without an account: fill, reload, fit numbers show and react to skill edits.
//   2. CV upload: PDF and Word (.docx) fill the profile; bad files get a clear message.
//   3. Sign in by email link: request, open from fake mailbox, signed in; used-twice and
//      expired links are refused politely.
//   4. Profile and saved/archived jobs created while signed out move into the account.
//   5. Save, archive and unsave survive reload and a second browser context on the same account.
//   6. Archived-jobs check works for a visitor with archived jobs, with no password prompt (HIR-911).
//   7. Sign out on a shared computer: next visitor sees none of it, and signing into a second
//      account does not carry it over (HIR-837).
//   8. Clear profile and Delete my account remove everything.
//   9. Google and GitHub sign-in buttons reach each provider's redirect URL (stopped there).
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { bench, emptyMailbox, expect, expireLinks, linkIn, mailTo, test } from "./bench.js";
import { BAD_CV_EMPTY, BAD_CV_IMAGE, BAD_CV_NON_CV, BAD_CV_OVERSIZED, CV_DOCX, CV_PDF } from "./cvFixtures.js";
import { listOf, loadTruth, SORT_ORDER } from "./truth.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const jobs = loadTruth(bench.manifest, join(ROOT, "testbench", "cases"));
const chicagoJobs = [...listOf(jobs, { cities: ["Chicago"] })].sort(SORT_ORDER.newest);

// --- small UI helpers ----------------------------------------------------------------------

const readApi = async (page, path) => (await page.request.get(path)).json();

async function waitForList(page) {
  await expect(page.locator("#jobs-title")).not.toHaveText(/Loading/);
  await expect(page.locator(".jobs .row, .jobs .empty").first()).toBeVisible();
}

async function openProfileDrawer(page) {
  await page.getByRole("button", { name: "Your profile", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  return drawer;
}

async function addSkillInDrawer(drawer, searchText, displayName) {
  const search = drawer.locator("#sq");
  if (!(await search.isVisible())) {
    await drawer.getByRole("button", { name: "+ Choose more" }).click();
    await expect(search).toBeVisible();
  }
  await search.fill(searchText);
  await drawer.locator(".skill-search .results button", { hasText: displayName }).first().click();
}

async function signInByEmailUI(page, email) {
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await drawer.locator("#signin-email").fill(email);
  await drawer.getByRole("button", { name: "Email me a sign-in link" }).click();
  await expect(drawer.locator(".signin-sent")).toContainText(email);
  let mails = [];
  await expect.poll(async () => (mails = await mailTo(page.request, email)).length, {
    message: `sign-in email sent to ${email}`,
  }).toBeGreaterThan(0);
  const link = linkIn(mails[mails.length - 1]);
  await page.goto(link);
  await expect(page.getByRole("button", { name: `Your account, ${email}` })).toBeVisible();
  return link;
}

// --- 1. Profile without an account ---------------------------------------------------------

test("profile without an account survives reload and updates job fit numbers when skills change", async ({ page, problems }) => {
  // Pick a Berlin job with at least 3 required skills so adding/removing one visibly changes its % match.
  const target = listOf(jobs, { cities: ["Berlin"] }).find((j) => j.required.length >= 3);
  expect(target, "a Berlin bench job with at least 3 required skills").toBeTruthy();

  await page.goto("/berlin");
  await waitForList(page);

  const drawer = await openProfileDrawer(page);
  await drawer.locator("#role").selectOption("AI engineer");
  await drawer.getByRole("button", { name: "Mid", exact: true }).click();

  // Add the first required skill of `target` so the job starts with a partial match.
  const [firstSkill, secondSkill] = target.required;
  await addSkillInDrawer(drawer, firstSkill, new RegExp(firstSkill.replace(/_/g, "[ -]?"), "i"));

  // Add languages.
  await drawer.getByRole("button", { name: "+ Add a language" }).click();
  await drawer.locator("#lang").fill("German, English");
  await drawer.locator("#lang").press("Enter");
  await expect(drawer.locator(".chips.langs")).toContainText("German");
  await expect(drawer.locator(".chips.langs")).toContainText("English");

  // Fill degree and production experience.
  await drawer.locator("#deg").selectOption("master");
  await drawer.locator("#dfield").fill("Computer Science");
  await drawer.locator("#prod").selectOption("yes");

  await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(drawer).toBeHidden();
  await waitForList(page);

  const fitPill = page.locator(`.jobs .row[data-job="${target.id}"] .fit`);
  await expect(fitPill).toBeVisible();
  const initialFit = (await fitPill.innerText()).trim();
  expect(initialFit).toMatch(/(\d+% match|Low match)/);

  // Reload: profile and fit numbers are still there.
  await page.reload();
  await waitForList(page);
  await expect(fitPill).toHaveText(initialFit);

  const afterReload = await openProfileDrawer(page);
  await expect(afterReload.locator("#role")).toHaveValue("AI engineer");
  await expect(afterReload.getByRole("button", { name: "Mid", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(afterReload.locator(".chips.langs")).toContainText("German");
  await expect(afterReload.locator(".chips.langs")).toContainText("English");
  await expect(afterReload.locator("#deg")).toHaveValue("master");
  await expect(afterReload.locator("#dfield")).toHaveValue("Computer Science");
  await expect(afterReload.locator("#prod")).toHaveValue("yes");

  // Adding a second required skill increases the fit percentage.
  await addSkillInDrawer(afterReload, secondSkill, new RegExp(secondSkill.replace(/_/g, "[ -]?"), "i"));
  await afterReload.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(afterReload).toBeHidden();
  await waitForList(page);

  const afterAddFit = (await fitPill.innerText()).trim();
  expect(afterAddFit, "adding a required skill changes the job's fit").not.toBe(initialFit);

  // Removing that skill returns the fit to its earlier value.
  const editAgain = await openProfileDrawer(page);
  const addedChip = editAgain.locator(".chips.mine button.chip.have").nth(1);
  await addedChip.click();
  await editAgain.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(editAgain).toBeHidden();
  await waitForList(page);
  await expect(fitPill).toHaveText(initialFit);
});

// --- 2. CV upload --------------------------------------------------------------------------

test.describe("CV upload in the browser", () => {
  test("uploading a PDF CV fills role, skills, languages and degree with no server upload", async ({ page, problems }) => {
    await page.goto("/berlin");
    await waitForList(page);
    const drawer = await openProfileDrawer(page);

    await drawer.locator('input[type="file"]').setInputFiles(CV_PDF);
    await expect(drawer.locator(".cv-line")).toContainText("CV read");
    await expect(drawer.locator(".cv-line")).toContainText("Master's");
    await expect(drawer.locator("#role")).toHaveValue("AI engineer");
    await expect(drawer.locator("#deg")).toHaveValue("master");
    await expect(drawer.locator(".chips.langs")).toContainText("German");
    await expect(drawer.locator(".chips.langs")).toContainText("English");
    await expect(drawer.locator(".chips.mine")).toContainText("Python");
    await expect(drawer.locator(".chips.mine")).toContainText("PyTorch");
    await expect(drawer.locator(".chips.mine")).toContainText("Docker");
    await expect(drawer.locator(".field-note", { hasText: /from CV/ })).toBeVisible();
  });

  test("uploading a Word (.docx) CV fills role, skills, languages and degree", async ({ page, problems }) => {
    await page.goto("/berlin");
    await waitForList(page);
    const drawer = await openProfileDrawer(page);

    await drawer.locator('input[type="file"]').setInputFiles(CV_DOCX);
    await expect(drawer.locator(".cv-line")).toContainText("CV read");
    await expect(drawer.locator(".cv-line")).toContainText("Bachelor's");
    await expect(drawer.locator("#role")).toHaveValue("Data scientist");
    await expect(drawer.locator("#deg")).toHaveValue("bachelor");
    await expect(drawer.locator(".chips.langs")).toContainText("Italian");
    await expect(drawer.locator(".chips.langs")).toContainText("English");
    await expect(drawer.locator(".chips.langs")).toContainText("French");
    await expect(drawer.locator(".chips.mine")).toContainText("Python");
    await expect(drawer.locator(".chips.mine")).toContainText("SQL");
    await expect(drawer.locator(".chips.mine")).toContainText("Airflow");
  });

  test("bad CV files (empty, image, oversized, non-CV) show a clear message and never crash", async ({ page, problems }) => {
    await page.goto("/berlin");
    await waitForList(page);
    const drawer = await openProfileDrawer(page);
    const input = drawer.locator('input[type="file"]');

    await input.setInputFiles(BAD_CV_EMPTY);
    await expect(drawer.locator(".cv-err")).toContainText(/almost no text/i);

    await input.setInputFiles(BAD_CV_IMAGE);
    await expect(drawer.locator(".cv-err")).toContainText(/can't read a \.png file/i);

    await input.setInputFiles(BAD_CV_OVERSIZED);
    await expect(drawer.locator(".cv-err")).toContainText(/over 10 MB/i);

    await input.setInputFiles(BAD_CV_NON_CV);
    await expect(drawer.locator(".cv-line")).toContainText(/nothing in it we could match/i);
    await expect(drawer.locator(".cv-line")).toContainText(/fill in your profile below/i);
  });
});

// --- 3. Sign in by email link --------------------------------------------------------------

test.describe("sign in by email link", () => {
  test.beforeEach(async ({ request }) => { await emptyMailbox(request); });

  test("requesting a sign-in link signs in once, and opening it a second time is refused politely", async ({ page, problems }) => {
    await page.goto("/berlin");
    await waitForList(page);
    const link = await signInByEmailUI(page, "alice-link@bench.test");
    expect((await readApi(page, "/api/auth/state")).user?.email).toBe("alice-link@bench.test");

    // Reusing the same link returns a polite 400 page.
    const second = await page.goto(link);
    expect(second.status()).toBe(400);
    await expect(page.locator("body")).toContainText(/expired or was already used/i);
    await expect(page.getByRole("link", { name: /back to hiring radar/i })).toBeVisible();
  });

  test("an expired email sign-in link is refused politely and signs nobody in", async ({ page, request, problems }) => {
    const email = "bob-expired@bench.test";
    await page.goto("/berlin");
    await waitForList(page);

    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    const drawer = page.getByRole("dialog");
    await drawer.locator("#signin-email").fill(email);
    await drawer.getByRole("button", { name: "Email me a sign-in link" }).click();
    await expect(drawer.locator(".signin-sent")).toContainText(email);

    let mails = [];
    await expect.poll(async () => (mails = await mailTo(request, email)).length).toBe(1);
    const link = linkIn(mails[0]);

    await expireLinks(request);
    const res = await page.goto(link);
    expect(res.status()).toBe(400);
    await expect(page.locator("body")).toContainText(/expired or was already used/i);
    expect((await readApi(page, "/api/auth/state")).user).toBeNull();
  });
});

// --- 4. Profile and saved jobs move into the account ---------------------------------------

test("profile and saved jobs created before signing in move into the account", async ({ page, request, problems }) => {
  await emptyMailbox(request);
  const [first, second] = chicagoJobs;
  await page.goto("/chicago");
  await waitForList(page);

  // Fill profile while signed out.
  const drawer = await openProfileDrawer(page);
  await drawer.locator("#role").selectOption("AI engineer");
  await drawer.getByRole("button", { name: "Mid", exact: true }).click();
  await addSkillInDrawer(drawer, "python", /^(\+)?Python/i);
  await drawer.locator("#deg").selectOption("master");
  await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(drawer).toBeHidden();

  // Save one job and archive another while signed out.
  await page.locator(`.jobs .row[data-job="${first.id}"]`).click();
  await page.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await expect(page.getByRole("button", { name: /^Saved · 1/ })).toBeVisible();
  await page.locator(`.jobs .row[data-job="${second.id}"] .row-archive`).click();
  await expect(page.getByRole("button", { name: /^Archived · 1/ })).toBeVisible();

  // Sign in: browser copy imports into the account.
  await signInByEmailUI(page, "carol-import@bench.test");
  await expect(page.locator(".acct-note")).toContainText(/now in your account/i);

  await expect.poll(async () => (await readApi(page, "/api/me/profile")).profile?.role).toBe("AI engineer");
  expect((await readApi(page, "/api/me/profile")).profile.skills).toContain("python");
  expect((await readApi(page, "/api/me/saved")).job_ids).toEqual([first.id]);
  expect((await readApi(page, "/api/me/archived")).job_ids).toEqual([second.id]);

  // Survives reload.
  await page.reload();
  await waitForList(page);
  await expect(page.getByRole("button", { name: /^Saved · 1/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Archived · 1/ })).toBeVisible();
});

// --- 5. Save, archive and unsave across reload and second browser --------------------------

test("saved, archived and unsaved jobs survive reload and appear in a second browser on the same account", async ({ browser, request }) => {
  await emptyMailbox(request);
  const [first, second, third] = [...listOf(jobs, { cities: ["New York"] })].sort(SORT_ORDER.newest);
  const email = "dave-sync@bench.test";

  const ctx1 = await browser.newContext();
  const page1 = await ctx1.newPage();
  await page1.goto("/new-york");
  await waitForList(page1);
  await signInByEmailUI(page1, email);

  // Save first and second, archive third, then unsave second.
  await page1.locator(`.jobs .row[data-job="${first.id}"]`).click();
  await page1.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await expect.poll(async () => (await readApi(page1, "/api/me/saved")).job_ids).toEqual([first.id]);

  await page1.locator(`.jobs .row[data-job="${second.id}"]`).click();
  await page1.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await expect.poll(async () => (await readApi(page1, "/api/me/saved")).job_ids).toEqual([first.id, second.id]);

  await page1.locator(`.jobs .row[data-job="${third.id}"] .row-archive`).click();
  await expect.poll(async () => (await readApi(page1, "/api/me/archived")).job_ids).toEqual([third.id]);

  // Unsave second.
  await page1.locator(`.jobs .row[data-job="${second.id}"]`).click();
  await page1.locator(".pane-head").getByRole("button", { name: /^Remove .* from saved$/ }).click();
  await expect.poll(async () => (await readApi(page1, "/api/me/saved")).job_ids).toEqual([first.id]);

  // Reload in the same browser.
  await page1.reload();
  await waitForList(page1);
  await expect(page1.getByRole("button", { name: /^Saved · 1/ })).toBeVisible();
  await expect(page1.getByRole("button", { name: /^Archived · 1/ })).toBeVisible();
  await expect(page1.locator(`.jobs .row[data-job="${third.id}"]`)).toHaveCount(0);

  // Second browser context signed into the same account sees the exact same saved & archived jobs.
  const ctx2 = await browser.newContext();
  const page2 = await ctx2.newPage();
  await page2.goto("/new-york");
  await waitForList(page2);
  await signInByEmailUI(page2, email);
  await waitForList(page2);

  await expect(page2.getByRole("button", { name: /^Saved · 1/ })).toBeVisible();
  await expect(page2.getByRole("button", { name: /^Archived · 1/ })).toBeVisible();
  await expect(page2.locator(`.jobs .row[data-job="${third.id}"]`)).toHaveCount(0);

  await page2.getByRole("button", { name: /^Saved · 1/ }).click();
  await expect(page2.locator(`.jobs .row[data-job="${first.id}"]`)).toBeVisible();
  await expect(page2.locator(`.jobs .row[data-job="${second.id}"]`)).toHaveCount(0);

  await page2.getByRole("button", { name: /^Archived · 1/ }).click();
  await expect(page2.locator(`.jobs .row[data-job="${third.id}"]`)).toBeVisible();

  await ctx1.close();
  await ctx2.close();
});

// --- 6. Archived-jobs check with no password prompt (HIR-911) ------------------------------

test("archived-jobs check works for a signed-out visitor with no password prompt (HIR-911)", async ({ page, problems }) => {
  const [first] = chicagoJobs;
  await page.goto("/chicago");
  await waitForList(page);

  await page.locator(`.jobs .row[data-job="${first.id}"] .row-archive`).click();
  await expect(page.getByRole("button", { name: /^Archived · 1/ })).toBeVisible();

  const authPrompts = [];
  const matchingStatuses = [];
  const byIdsStatuses = [];
  page.on("response", (r) => {
    const path = new URL(r.url()).pathname;
    if (r.status() === 401 || r.headers()["www-authenticate"]) {
      authPrompts.push(`${r.request().method()} ${path} -> ${r.status()}`);
    }
    if (path === "/api/jobs/matching" && r.request().method() === "POST") matchingStatuses.push(r.status());
    if (path === "/api/jobs/by-ids" && r.request().method() === "POST") byIdsStatuses.push(r.status());
  });

  await page.reload();
  await waitForList(page);
  await expect(page.locator(`.jobs .row[data-job="${first.id}"]`)).toHaveCount(0);
  await expect.poll(() => matchingStatuses.length, { message: "POST /api/jobs/matching ran on reload" }).toBeGreaterThan(0);
  expect(matchingStatuses.every((s) => s === 200)).toBe(true);

  await page.getByRole("button", { name: /^Archived · 1/ }).click();
  await expect(page.locator(`.jobs .row[data-job="${first.id}"]`)).toBeVisible();
  await expect.poll(() => byIdsStatuses.length, { message: "POST /api/jobs/by-ids ran for Archived view" }).toBeGreaterThan(0);
  expect(byIdsStatuses.every((s) => s === 200)).toBe(true);
  expect(authPrompts, "no password prompt or 401 for archived-jobs checks").toEqual([]);
});

// --- 7. Sign out on a shared computer (HIR-837) --------------------------------------------

test("signing out on a shared computer clears the browser and does not carry data to a second account (HIR-837)", async ({ page, request, problems }) => {
  await emptyMailbox(request);
  const [first, second] = chicagoJobs;
  await page.goto("/chicago");
  await waitForList(page);

  // Person A signs in and creates a profile, a saved job, and an archived job.
  await signInByEmailUI(page, "eve-shared-a@bench.test");
  const drawer = await openProfileDrawer(page);
  await drawer.locator("#role").selectOption("ML engineer");
  await drawer.getByRole("button", { name: "Senior", exact: true }).click();
  await addSkillInDrawer(drawer, "python", /^(\+)?Python/i);
  await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
  await expect(drawer).toBeHidden();
  await expect.poll(async () => (await readApi(page, "/api/me/profile")).profile?.role).toBe("ML engineer");

  await page.locator(`.jobs .row[data-job="${first.id}"]`).click();
  await page.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await expect.poll(async () => (await readApi(page, "/api/me/saved")).job_ids).toEqual([first.id]);

  await page.locator(`.jobs .row[data-job="${second.id}"] .row-archive`).click();
  await expect.poll(async () => (await readApi(page, "/api/me/archived")).job_ids).toEqual([second.id]);

  // Person A signs out from the account menu.
  await page.getByRole("button", { name: "Your account, eve-shared-a@bench.test" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();

  // Next visitor on the same browser sees none of Person A's data.
  await page.reload();
  await waitForList(page);
  await expect(page.getByRole("button", { name: "Saved · 0" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Archived · 0" })).toBeVisible();
  await expect(page.locator(`.jobs .row[data-job="${second.id}"]`)).toBeVisible();
  const emptyDrawer = await openProfileDrawer(page);
  await expect(emptyDrawer.locator("#role")).toHaveValue("");
  await expect(emptyDrawer.locator(".chips.mine button.chip.have")).toHaveCount(0);
  await emptyDrawer.getByRole("button", { name: "Close" }).click();

  // Person B signs in on the same browser: nothing from Person A carries over.
  await signInByEmailUI(page, "eve-shared-b@bench.test");
  await waitForList(page);
  expect((await readApi(page, "/api/me/profile")).profile).toBeNull();
  expect((await readApi(page, "/api/me/saved")).job_ids).toEqual([]);
  expect((await readApi(page, "/api/me/archived")).job_ids).toEqual([]);
  await expect(page.getByRole("button", { name: "Saved · 0" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Archived · 0" })).toBeVisible();
});

// --- 8. Clear profile and Delete my account ------------------------------------------------

test.describe("clear data and delete account", () => {
  test("clearing a profile removes it and removes job fit pills after reload", async ({ page, problems }) => {
    await page.goto("/berlin");
    await waitForList(page);

    const drawer = await openProfileDrawer(page);
    await drawer.locator("#role").selectOption("AI engineer");
    await drawer.getByRole("button", { name: "Mid", exact: true }).click();
    await addSkillInDrawer(drawer, "python", /^(\+)?Python/i);
    await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
    await expect(drawer).toBeHidden();
    await expect(page.locator(".jobs .row .fit").first()).toBeVisible();

    const again = await openProfileDrawer(page);
    await again.getByRole("button", { name: "Clear profile", exact: true }).click();
    await expect(again).toBeHidden();

    await page.reload();
    await waitForList(page);
    await expect(page.locator(".jobs .row .fit")).toHaveCount(0);
    const check = await openProfileDrawer(page);
    await expect(check.locator("#role")).toHaveValue("");
  });

  test("deleting an account removes the account, profile, saved and archived jobs everywhere", async ({ page, request, problems }) => {
    await emptyMailbox(request);
    const [first, second] = chicagoJobs;
    const email = "frank-delete@bench.test";
    await page.goto("/chicago");
    await waitForList(page);

    await signInByEmailUI(page, email);
    const drawer = await openProfileDrawer(page);
    await drawer.locator("#role").selectOption("AI engineer");
    await drawer.getByRole("button", { name: "Mid", exact: true }).click();
    await addSkillInDrawer(drawer, "python", /^(\+)?Python/i);
    await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
    await expect(drawer).toBeHidden();
    await expect.poll(async () => (await readApi(page, "/api/me/profile")).profile?.role).toBe("AI engineer");

    await page.locator(`.jobs .row[data-job="${first.id}"]`).click();
    await page.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
    await expect.poll(async () => (await readApi(page, "/api/me/saved")).job_ids).toEqual([first.id]);

    await page.locator(`.jobs .row[data-job="${second.id}"] .row-archive`).click();
    await expect.poll(async () => (await readApi(page, "/api/me/archived")).job_ids).toEqual([second.id]);

    // Open Account page via avatar menu and delete account.
    await page.getByRole("button", { name: `Your account, ${email}` }).click();
    await page.getByRole("menuitem", { name: "Account" }).click();
    await expect(page).toHaveURL(/\/account$/);

    const deleteBtn = page.getByRole("button", { name: "Delete my account", exact: true });
    await expect(deleteBtn).toBeDisabled();
    await page.locator("#acct-confirm").fill("DELETE");
    await expect(deleteBtn).toBeEnabled();
    await deleteBtn.click();

    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
    expect((await readApi(page, "/api/auth/state")).user).toBeNull();
    expect((await page.request.get("/api/me")).status()).toBe(401);

    // Local browser copy is gone after reload.
    await page.goto("/chicago");
    await waitForList(page);
    await expect(page.getByRole("button", { name: "Saved · 0" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Archived · 0" })).toBeVisible();

    // Signing in again with the same email starts completely fresh.
    await signInByEmailUI(page, email);
    expect((await readApi(page, "/api/me/profile")).profile).toBeNull();
    expect((await readApi(page, "/api/me/saved")).job_ids).toEqual([]);
    expect((await readApi(page, "/api/me/archived")).job_ids).toEqual([]);
  });
});

// --- 9. Google and GitHub sign-in buttons --------------------------------------------------

test("Google and GitHub sign-in buttons redirect to each provider's authorization URL", async ({ page, problems }) => {
  const seen = { google: null, github: null };
  await page.route(`${bench.site}/api/auth/google*`, async (route) => {
    const res = await route.fetch({ maxRedirects: 0 });
    seen.google = { status: res.status(), location: res.headers()["location"] || null };
    await route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><p>stopped before google</p>" });
  });
  await page.route(`${bench.site}/api/auth/github*`, async (route) => {
    const res = await route.fetch({ maxRedirects: 0 });
    seen.github = { status: res.status(), location: res.headers()["location"] || null };
    await route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><p>stopped before github</p>" });
  });

  await page.goto("/berlin");
  await waitForList(page);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("link", { name: "Continue with Google" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Continue with GitHub" })).toBeVisible();

  await page.getByRole("link", { name: "Continue with Google" }).click();
  await expect.poll(() => seen.google, { message: "reached Google authorization redirect" }).not.toBeNull();
  expect(seen.google.status).toBe(303);
  const googleUrl = new URL(seen.google.location);
  expect(googleUrl.origin + googleUrl.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
  expect(googleUrl.searchParams.get("client_id")).toBe("bench-google-client-id");
  expect(googleUrl.searchParams.get("redirect_uri")).toBe(`${bench.site}/api/auth/google/callback`);
  expect(googleUrl.searchParams.get("response_type")).toBe("code");
  expect(googleUrl.searchParams.get("scope")).toBe("openid email");
  expect(googleUrl.searchParams.get("code_challenge_method")).toBe("S256");
  expect(googleUrl.searchParams.get("state")).toBeTruthy();

  await page.goto("/berlin");
  await waitForList(page);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("link", { name: "Continue with GitHub" }).click();
  await expect.poll(() => seen.github, { message: "reached GitHub authorization redirect" }).not.toBeNull();
  expect(seen.github.status).toBe(303);
  const githubUrl = new URL(seen.github.location);
  expect(githubUrl.origin + githubUrl.pathname).toBe("https://github.com/login/oauth/authorize");
  expect(githubUrl.searchParams.get("client_id")).toBe("bench-github-client-id");
  expect(githubUrl.searchParams.get("redirect_uri")).toBe(`${bench.site}/api/auth/github/callback`);
  expect(githubUrl.searchParams.get("scope")).toBe("read:user user:email");
  expect(githubUrl.searchParams.get("code_challenge_method")).toBe("S256");
  expect(githubUrl.searchParams.get("state")).toBeTruthy();
});

// --- 10. Newly added live track roles (HIR-1360) -------------------------------------------

test("saving the three new track roles persists to the account without 422 (HIR-1360)", async ({ page, request, problems }) => {
  await emptyMailbox(request);
  const statuses = [];
  page.on("response", (r) => {
    if (new URL(r.url()).pathname === "/api/me/profile" && r.request().method() === "PUT") {
      statuses.push(r.status());
    }
  });

  await page.goto("/berlin");
  await waitForList(page);
  await signInByEmailUI(page, "grace-roles@bench.test");

  const newRoles = ["Data engineer", "Forward deployed engineer", "ML platform"];
  for (let i = 0; i < newRoles.length; i++) {
    const role = newRoles[i];
    const drawer = await openProfileDrawer(page);
    await expect(drawer.locator(".drawer-head p")).toHaveText("Saved in this browser and in your account.");
    await drawer.locator("#role").selectOption(role);
    if (i === 0) await drawer.getByRole("button", { name: "Mid", exact: true }).click();
    await drawer.getByRole("button", { name: "Show my jobs", exact: true }).click();
    await expect(drawer).toBeHidden();
    await expect.poll(async () => (await readApi(page, "/api/me/profile")).profile?.role).toBe(role);
  }
  expect(statuses).toEqual([200, 200, 200]);
  const drawer = await openProfileDrawer(page);
  await expect(drawer.locator(".drawer-head p")).toHaveText("Saved in this browser and in your account.");
});
