// The robot visitor (HIR-258): walks the paths a person uses on the LIVE site and fails on
// a blank page, a browser error, a failed request, a part of the page that couldn't load, or
// a missing element.
//
// Does: read the site exactly as a visitor would, at desktop and phone width (the two
// projects in playwright.watch.config.js). Each test is one visitor path, so a failure names
// the path that broke; the ticket filed by scripts/site_watch_ticket.py is titled after it.
// Does NOT: write anything. Every request to our /api that is not a GET is refused before it
// leaves the browser and fails the test — so no click here can change the site or start
// a model call. The profile it sets up lives in this
// test browser's own storage, which is thrown away after each test.
//
// Real data, so "a filter changes the results" is checked as "the filter reaches the server
// in the request and the page redraws without error": a filter can rightly leave a count
// unchanged (no junior roles in a city this week), and that is not a break.
//
// Env: WATCH_URL (the site's origin), WATCH_AUTH ("user:password", optional) — read by the
// config. Without WATCH_URL every test is skipped.
import { test as base, expect, request as pwRequest } from "@playwright/test";
import { isAnalytics, isReport, ourApi } from "./watch-routes.js";

const URL_SET = !!process.env.WATCH_URL;

// Collects every sign of a break while a test runs and fails the test on any of them.
const test = base.extend({
  problems: async ({ page, baseURL }, use) => {
    const origin = new URL(baseURL).origin;
    const problems = [];
    const ours = (u) => { try { return new URL(u).origin === origin; } catch { return false; } };

    // The browser's own speed and error reports (HIR-728) go to Sentry at an address that
    // also holds "/api/": answered here, never sent, never refused (HIR-730; watch-routes.js).
    await page.route(isReport, (route) => route.fulfill({ status: 200, body: "{}" }));
    // Cloudflare Web Analytics (HIR-1347): intercepted on the browser context so popup tabs
    // (such as /impressum) never load the beacon or post to /cdn-cgi/rum either.
    await page.context().route(isAnalytics, (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ status: 200, contentType: "application/javascript", body: "" })
        : route.fulfill({ status: 204, body: "" }),
    );
    await page.route(ourApi(origin), (route) => {
      const req = route.request();
      if (req.method() === "GET") return route.continue();
      problems.push(`refused a ${req.method()} to ${new URL(req.url()).pathname}: the robot visitor never writes`);
      return route.abort();
    });
    page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error") problems.push(`console error: ${m.text()}`); });
    page.on("requestfailed", (r) => {
      // Our own refusal above is already counted; a request cut off by navigating away isn't a break.
      const why = r.failure()?.errorText || "";
      if (ours(r.url()) && !/ERR_ABORTED|cancelled/i.test(why)) problems.push(`request failed: ${new URL(r.url()).pathname} (${why})`);
    });
    page.on("response", (r) => {
      if (ours(r.url()) && r.status() >= 400) problems.push(`HTTP ${r.status()} from ${new URL(r.url()).pathname}`);
    });

    await use(problems);

    // A part of the page that caught its own crash shows a "couldn't load" box (the Panel
    // safety net); the page looks alive but that part is gone.
    const broken = await page.locator('[role="alert"]', { hasText: "couldn't load" }).allTextContents();
    for (const b of broken) problems.push(`part of the page failed: ${b.split(".")[0]}`);
    // A blank page: the app mounted nothing.
    const text = (await page.locator("#root").innerText().catch(() => "")).trim();
    if (!text) problems.push("blank page: nothing rendered");
    expect(problems, problems.join("\n")).toEqual([]);
  },
});

test.skip(!URL_SET, "WATCH_URL not set");
test.describe.configure({ mode: "serial" });

// The market the home page starts on (Berlin for a first visit), by pressing View jobs:
// since 1 Dec the home page is the tagline and the search box only, with no market table
// to click. Berlin is the launch market and always has jobs.
async function openBusiestCity(page) {
  await page.goto("/");
  await expect(page.locator(".hero .picker .qb-btn").first()).toBeVisible();
  await page.getByRole("button", { name: "Find jobs →" }).click();
  await expect(page).not.toHaveURL(/\/$/);
  await expectJobs(page);
}

// A city page opens on its jobs; the chart is on the Skill demand tab (HIR-605). Above the
// list one row holds the count, the sort and the skills line (HIR-627; it replaced the plum
// strip). The robot has no profile, so the skills line is empty: no "Add a profile to see
// how you match" link there since HIR-710 (the opened job's match box is the one prompt).
async function expectJobs(page) {
  await expect(page.locator(".tabs a[aria-current=page]")).toHaveText("Jobs");
  await expect(page.locator(".jobs-head.city .l")).toBeVisible();
  await expect(page.locator(".jobs-head.city")).not.toContainText("Add a profile to see how you match");
  await expect(page.locator(".jobs .row").first()).toBeVisible();
}

async function openMarket(page) {
  // The tab was "Market" until HIR-627 renamed it; its address stays /market.
  await page.locator(".tabs").getByRole("link", { name: "Skill demand", exact: true }).click();
  await expect(page).toHaveURL(/\/market$/);
  await expect(page.locator(".chart .bars-head")).toBeVisible(); // drawn only when there are jobs
}

test("home loads; pick a city and a job type; chart and job list have data", async ({ page, problems }) => {
  await page.goto("/");
  // The tagline (HIR-474) over the labelled pickers (1 Dec), and the photo behind them.
  await expect(page.locator(".hero h1")).toHaveText("Find the right job based on your skills.");
  await expect(page.locator(".hero .qb-lbl").first()).toHaveText("Role");
  const photo = await page.request.get("/hero.webp");
  expect(photo.status(), "the hero photo").toBe(200);

  // The search box (HIR-474): a job family and a city other than the one it starts on are
  // choices, not moves; "View jobs" opens that city and family, on its job list. The city
  // is one with jobs (a count in its option) that is not the one the box already shows.
  const shown = (await page.locator(".hero .picker .qb-btn").first().innerText()).replace("▾", "").trim();
  const fam = await page.locator("#qb-family option").nth(1).getAttribute("value");
  await page.locator("#qb-family").selectOption(fam);
  await page.locator(".hero .picker").first().getByRole("button").first().click();
  const options = page.getByRole("listbox", { name: "Cities" }).getByRole("option");
  // Until the counts arrive every row shows "…" and none reads as 0 (HIR-876).
  await expect(page.getByRole("listbox", { name: "Cities" }).locator(".n", { hasText: "…" }), "the city counts arrive").toHaveCount(0, { timeout: 15_000 });
  const other = options.filter({ hasNotText: shown }).filter({ hasNot: page.locator(".n", { hasText: /^0$/ }) }).first();
  const name = (await other.locator(".nm").innerText()).replace("✓", "").trim();
  await other.click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.locator(".hero .picker .qb-btn").first()).toContainText(name);
  await page.getByRole("button", { name: "Find jobs →" }).click();
  await expect(page).toHaveURL(new RegExp(`/[^/]+/${fam}$`));
  const slug = new URL(page.url()).pathname.split("/")[1];
  await expect(page.locator(".card.jobs")).toBeInViewport();

  // On the city page the family picker is a move: back to every role, the address
  // follows, and the skills line, the job list and the Skill demand chart have data.
  const wait = page.waitForResponse((r) => r.url().includes("/api/skills") && !r.url().includes("family="));
  await page.locator("#qb-family").selectOption("");
  expect((await wait).status()).toBe(200);
  await expect(page).toHaveURL(new RegExp(`/${slug}$`));
  await expectJobs(page);
  await openMarket(page);
});

test("the Skill demand tab: select two bars, then show their jobs", async ({ page, problems }) => {
  await openBusiestCity(page);
  await openMarket(page);
  await page.locator(".chart .bar-row").nth(0).click();
  await page.locator(".chart .bar-row").nth(1).click();
  await expect(page.locator(".sel-band .chip-filter")).toHaveCount(2);
  await page.locator(".sel-band .sel-go").click();
  await expect(page).not.toHaveURL(/\/market$/);
  await expect(page.locator(".jobs-head.city .fit-line .chip-filter")).toHaveCount(2);
});

test("each filter reaches the server and the page redraws", async ({ page, problems }) => {
  await openBusiestCity(page);
  await openMarket(page);
  const filters = [
    // "Required only" stays beside the chart; the other filters are the query row's three
    // chips (HIR-671), each a menu that applies a pick at once and closes on Escape. The
    // robot has no profile, so every menu starts at "everything".
    ["Requirement", () => page.getByRole("button", { name: "Required only" }).click(), "requirement=all"],
    ["Seniority", async () => {
      await page.locator(".qfilters .qchip").nth(0).click();
      await page.getByRole("group", { name: "Seniority", exact: true }).getByRole("button").nth(1).click();
      await page.keyboard.press("Escape");
    }, "seniority="],
    ["German", async () => {
      await page.locator(".qfilters .qchip").nth(1).click();
      await page.getByRole("group", { name: "Language", exact: true }).getByRole("button").nth(1).click();
      await page.keyboard.press("Escape");
    }, "german=not_required"],
    ["Production experience", async () => {
      await page.locator(".qfilters .qchip").nth(2).click();
      await page.getByRole("group", { name: "Production experience", exact: true }).getByRole("button").nth(1).click();
    }, "production="],
    ["Degree", () => page.getByRole("group", { name: "Degree", exact: true }).getByRole("button").nth(1).click(), "degree="],
    ["Time window", () => page.getByRole("group", { name: "Time window", exact: true }).getByRole("button").last().click(), "window=all"],
  ];
  for (const [name, act, param] of filters) {
    await test.step(name, async () => {
      const wait = page.waitForResponse((r) => r.url().includes("/api/skills?") && r.url().includes(param));
      await act();
      expect((await wait).status(), `${name}: /api/skills`).toBe(200);
      // Either bars or the chart's own "no jobs match" line: both are a drawn chart.
      await expect(page.locator(".chart .bars, .chart .empty").first()).toBeVisible();
    });
  }
});

// HIR-645 / HIR-1323: since the fonts ship with the site (HIR-641) they can still be arriving
// when the page has loaded, and the box drawn in the stand-in font is wider. Measure only once
// every font the box uses has arrived: asking for each one starts its download if the browser
// had not yet, so an unstarted download can't make this resolve early.
async function waitForBoxFonts(page) {
  await page.evaluate(async () => {
    const els = [
      ...document.querySelectorAll(".qbar.landing .qb, .qbar.landing .qb *"),
      ...document.querySelectorAll(".hero h1"),
    ];
    await Promise.all(els.map((e) => {
      const s = getComputedStyle(e);
      return document.fonts.load(`${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`);
    }));
    await document.fonts.ready;
  });
}

// At a medium desktop width the two pickers and View jobs share one row, bottoms aligned,
// and the whole search box is visible without scrolling.
test.describe("desktop width only", () => {
  test.skip(({ isMobile }) => isMobile, "a desktop width");
  test("the home search box is one row at 1024px", async ({ page, problems }) => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.goto("/");
    await expect(page.locator(".qb-go")).toBeInViewport();
    await waitForBoxFonts(page);
    const { pick, go } = await page.evaluate(() => {
      const p = document.querySelector(".hero .picker .qb-btn").getBoundingClientRect();
      const g = document.querySelector(".qb-go").getBoundingClientRect();
      return {
        pick: { y: p.y, height: p.height },
        go: { y: g.y, height: g.height },
      };
    });
    expect(Math.abs((pick.y + pick.height) - (go.y + go.height))).toBeLessThanOrEqual(2);
  });

  // HIR-478: "Forward Deployed Engineer" once pushed View jobs onto a second row. Every job
  // family leaves the box, and View jobs, exactly where they were.
  test("the home search box keeps one shape whatever family is picked", async ({ page, problems }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    const shape = async () => JSON.stringify([await page.locator(".qbar.landing .qb").boundingBox(), await page.locator(".qb-go").boundingBox()]);
    await waitForBoxFonts(page);
    const first = await shape();
    for (const f of await page.locator("#qb-family option").evaluateAll((os) => os.map((o) => o.value))) {
      await page.locator("#qb-family").selectOption(f);
      expect(await shape(), `family ${f || "all"}`).toBe(first);
    }
  });
});

// HIR-659: on a phone the home page's city list showed only counts (the names were white
// on white) and keyboard hints. Every row shows its name in a colour unlike its ground,
// no keyboard hint shows, and a tap on Hamburg (a real touch event) picks Hamburg.
test.describe("touch screen only", () => {
  test.skip(({ hasTouch }) => !hasTouch, "a touch screen");
  test("the city list on a touch screen: names show, no keyboard hints, a tap picks", async ({ page, problems }) => {
    await page.goto("/");
    await page.locator(".hero .picker .qb-btn").first().tap();
    const list = page.getByRole("listbox", { name: "Cities" });
    await expect(list.getByRole("option").first()).toBeVisible();
    // HIR-876: the counts are asked for when the page opens and show "…" until the answer
    // arrives (HIR-833, never a number from another selection). A tap that beats the answer
    // is not a fault; counts that never come are, so wait for them, then read every row.
    await expect(list.locator(".n", { hasText: "…" }), "the city counts arrive").toHaveCount(0, { timeout: 15_000 });
    const rows = await list.getByRole("option").evaluateAll((os) => os.map((o) => {
      const nm = o.querySelector(".nm");
      let el = o, bg = "rgba(0, 0, 0, 0)";
      while (el && bg === "rgba(0, 0, 0, 0)") { bg = getComputedStyle(el).backgroundColor; el = el.parentElement; }
      return { name: nm.textContent.trim(), color: getComputedStyle(nm).color, bg, count: o.querySelector(".n").textContent };
    }));
    for (const r of rows) {
      expect(r.name, "a city row has a name").not.toBe("");
      expect(r.color, `${r.name}: name colour unlike its row`).not.toBe(r.bg);
      expect(r.count, `${r.name}: a count`).toMatch(/^\d+$/);
    }
    await expect(page.getByText("↑↓ to move")).toBeHidden();
    await expect(page.locator(".pop-search .esc")).toHaveText("Close", { useInnerText: true });
    await list.getByRole("option", { name: /^Hamburg\b/ }).first().tap();
    await expect(page.locator(".hero .picker .qb-btn").first()).toContainText("Hamburg");
    await page.getByRole("button", { name: "Find jobs →" }).tap();
    await expect(page).toHaveURL(/\/hamburg(\/|$)/);
  });

  // HIR-1047: the 44px tap areas of HIR-800 reached over their neighbours. A row's Archive
  // lay over the match pill under a one-line title, so a tap on the pill archived the job;
  // a skill chip's ✕ reached into the chip on the line above, so a tap there removed the
  // wrong skill. At 390px with a profile (kept in this browser's storage only): no row's
  // Archive area meets its pill, a real tap on the pill's top edge opens the job, and with
  // the chips on two lines no ✕ area meets another chip. The ✕s and Archive stay 44px.
  test("the match pill opens its job, and a chip's ✕ reaches no other chip (390px)", async ({ page, problems }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.addInitScript(() => localStorage.setItem("hiring-radar.profile.v2", JSON.stringify({
      role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: true,
      skills: ["python", "sql", "docker", "aws", "pytorch", "kubernetes", "git"] })));
    await openBusiestCity(page);
    const city = page.url();
    const box = (loc) => loc.evaluate((el) => { const r = el.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right }; });
    const meet = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

    const rows = page.locator(".jobs .row.can-archive:has(.fit)");
    await expect(rows.first(), "a row with a match pill").toBeVisible();
    const n = Math.min(await rows.count(), 8);
    for (let i = 0; i < n; i++) {
      const arch = await box(rows.nth(i).locator(".row-archive"));
      expect(arch.bottom - arch.top, "Archive's tap area is 44px tall").toBeGreaterThanOrEqual(44);
      expect(meet(arch, await box(rows.nth(i).locator(".fit"))), `row ${i + 1}: Archive's tap area lies over the match pill`).toBe(false);
    }
    const row = rows.first();
    const id = await row.getAttribute("data-job");
    await row.scrollIntoViewIfNeeded();
    const pill = await row.locator(".fit").boundingBox();
    await page.touchscreen.tap(pill.x + pill.width / 2, pill.y + 1);
    await expect(page).toHaveURL(new RegExp(`/jobs/${id}$`));
    await expect(page.locator(".undo-bar"), "a tap on the pill archived the job").toHaveCount(0);

    // Skill chips until they wrap onto a second line, found by name in Add skill's search
    // and picked with Enter (the list stays open after a pick). Long names wrap sooner.
    await page.goto(city);
    await expectJobs(page);
    const chips = page.locator(".jobs-head.city .chip-filter");
    await page.locator(".jobs-head.city .chip-add").tap();
    const names = ["Python", "Azure Data Lake Storage", "Docker", "Kubernetes", "PyTorch", "TypeScript", "Retrieval-augmented generation", "SQL"];
    for (const name of names) {
      const tops = new Set(await chips.evaluateAll((cs) => cs.map((c) => Math.round(c.getBoundingClientRect().top))));
      if (tops.size >= 2) break;
      const had = await chips.count();
      await page.locator("#add-skill-q").fill(name);
      await expect(page.locator(".skill-pop .pop-row").first()).toBeVisible();
      await page.locator("#add-skill-q").press("Enter");
      await expect(chips).toHaveCount(had + 1);
    }
    await page.keyboard.press("Escape");
    await expect(page.locator(".skill-pop")).toHaveCount(0);
    const all = await chips.evaluateAll((cs) => cs.map((c) => {
      const r = c.getBoundingClientRect(), b = c.querySelector("button").getBoundingClientRect();
      return { name: c.textContent.trim(), chip: { top: r.top, bottom: r.bottom, left: r.left, right: r.right },
               x: { top: b.top, bottom: b.bottom, left: b.left, right: b.right } };
    }));
    expect(new Set(all.map((c) => Math.round(c.chip.top))).size, "the chips wrap onto two lines").toBeGreaterThanOrEqual(2);
    for (const a of all) {
      expect(a.x.bottom - a.x.top, `${a.name}: the ✕ is 44px tall`).toBeGreaterThanOrEqual(44);
      expect(a.x.right - a.x.left, `${a.name}: the ✕ is 44px wide`).toBeGreaterThanOrEqual(44);
      for (const b of all) if (b !== a) expect(meet(a.x, b.chip), `${a.name}'s ✕ reaches into ${b.name}`).toBe(false);
    }
  });
});

test("compare mode with a second city", async ({ page, problems }) => {
  await openBusiestCity(page);
  // HIR-671: a comparison starts from the Compare cities tab; its cities are picked at the
  // top of that tab, no longer in the query row.
  await page.locator(".tabs").getByRole("link", { name: "Compare cities", exact: true }).click();
  await expect(page).toHaveURL(/\/compare\/[^/]+\+[^/]+/);
  await expect(page.locator(".cmp-cities .token")).toHaveCount(2);
  await expect(page.locator(".chart .bars").first()).toBeVisible();
  await expect(page.locator(".jobs .row").first()).toBeVisible();
});

// HIR-694: a list row is the title, company · age and one line of summary; no tags, and no
// "Not specified" anywhere in the list. HIR-698: the robot has no profile, and the list
// holds no card asking for a CV. HIR-737: the opened job's match box is the match ring
// greyed out, "?" over "MATCH", the job's skill count under it, and a "See how you match"
// button in Chandler's exact words that opens the profile drawer. Classes, not role names, so these
// never collide with another control's name (tests/test_site_watch_names.py).
test("job list rows carry no tags; without a profile the opened job's match ring opens the profile", async ({ page, problems }) => {
  await openBusiestCity(page);
  const list = page.locator(".jobs .list .rows");
  await expect(list.locator(".row").first()).toBeVisible();
  // A row holds its title, company · age line and summary line, and its Archive button in
  // the corner (every visitor can archive since HIR-788), nothing else.
  await expect(list.locator(".row > :not(.ti):not(.by):not(.sum):not(.row-archive)")).toHaveCount(0);
  await expect(list).not.toContainText("Not specified");
  // No card over the rows: the list holds rows and nothing else. Under Newest the rows sit
  // in age sections (HIR-741): the list then holds sections, and a section its header and
  // rows, nothing else (HIR-753). Best match is one list with no sections (HIR-662).
  await expect(list.locator(":scope > :not(.row):not(.age-section)")).toHaveCount(0);
  await expect(list.locator(".age-section > :not(.row):not(.age-head)")).toHaveCount(0);
  await list.locator(".row").first().click();
  const box = page.locator(".pane-head .match-box.add");
  await expect(box.locator(".ring .n")).toHaveText("?");
  await expect(box.locator(".ring .l")).toHaveText("Match");
  await expect(box.locator(".match-side .b")).toHaveText(/^(This job asks for \d+ skills?|No required skills listed|Not read yet)$/);
  await expect(box.locator("button.match-go")).toHaveText("See how you match");
  await expect(box.getByText("Upload your CV")).toHaveCount(0);
  await box.locator("button.match-go").click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("a job card, its permanent page, and the original posting link", async ({ page, problems }) => {
  await openBusiestCity(page);
  const row = page.locator(".jobs .row").first();
  await row.click();
  const permanent = page.getByRole("link", { name: /Saved copy/ }).first();
  await expect(permanent).toBeVisible();
  const href = await permanent.getAttribute("href");
  expect(href).toMatch(/^\/jobs\/\d+$/);

  await page.goto(href);
  await expect(page.locator("#job-title")).toBeVisible();
  // The description is a <pre class="posting"> when plain and a <div class="posting marked">
  // when it has headings, bold or bullets (HIR-632), so the check names the class, not the
  // tag (HIR-715). Empty or missing still fails.
  await expect(page.locator(".posting")).not.toBeEmpty();
  // A posting the site has a link for must link somewhere real. Whether the employer has
  // since taken it down is their side, not a break of ours, so the link is checked for
  // shape, not fetched.
  const original = page.getByRole("link", { name: /Open original posting/ });
  if (await original.count()) {
    expect(await original.getAttribute("href")).toMatch(/^https?:\/\/[^/\s]+\.[^/\s]+/);
  }
});

// HIR-705: the profile drawer's skill counts are the whole market's, asked for the same way
// on every visit. Worked out afresh they took 7–20 s, the drawer's chips came without counts
// past the 15 s below, and a deploy was rolled back for it. The server now works them out
// at startup and keeps them: the first ask may still wait for that, the next must be quick.
test("the profile drawer's skill counts answer at once", async ({ page, problems }) => {
  await openBusiestCity(page);
  const counts = "/api/skills?requirement=all&window=all"; // web/src/ProfileDrawer.jsx
  expect((await page.request.get(counts, { timeout: 45_000 })).status(), "the drawer's skill counts").toBe(200);
  const started = Date.now();
  const again = await page.request.get(counts);
  const took = Date.now() - started;
  expect(again.status(), "the drawer's skill counts").toBe(200);
  expect(took, `the drawer's skill counts took ${took} ms on a second ask`).toBeLessThan(3_000);
});

// HIR-707: the Compare cities chart (and the home page) ask for every city's skill counts in
// one request. Worked out afresh that took about 14 s and the compare check above flaked on
// a phone. At the default filters the server now keeps it ready, like the drawer's counts.
test("the compare chart's every-city skill counts answer at once", async ({ page, problems }) => {
  await openBusiestCity(page);
  const counts = "/api/skills?requirement=required&window=open&german=any&production=any&degree=any"; // web/src/api.js
  expect((await page.request.get(counts, { timeout: 45_000 })).status(), "the compare chart's skill counts").toBe(200);
  const started = Date.now();
  const again = await page.request.get(counts);
  const took = Date.now() - started;
  expect(again.status(), "the compare chart's skill counts").toBe(200);
  expect(took, `the compare chart's skill counts took ${took} ms on a second ask`).toBeLessThan(3_000);
});

// `exact: true` on every name below, because a name without it matches any control whose
// own name merely contains it (HIR-430): once a profile exists, each chip on the gaps line
// is named "... not in your profile. Filter job list", so a loose "Your profile" resolved
// to four buttons and the visitor failed on a site that was working. tests/test_site_watch_names.py
// is what keeps that from coming back.
// HIR-669: the drawer opens on "Upload your CV"; "Show my jobs" is inactive until a role
// and a level are picked, then saves and lands on the list sorted by Best match. The
// drawer's width is measured empty, after a CV is read and with a saved profile: one fixed
// width in every state. The CV is read in this browser and sent nowhere, so the robot's
// no-writes rule holds.
const CV = "Machine learning engineer with five years of experience. Built data pipelines in Python and SQL, "
  + "served models with Docker on AWS, and shipped retrieval-augmented generation (RAG) features on large "
  + "language models. Comfortable with Git, CI/CD and PyTorch. Languages: English, German.";
test("the profile drawer opens, a skill can be added, fit numbers show", async ({ page, problems }) => {
  await openBusiestCity(page);
  await page.getByRole("button", { name: "Your profile", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  const width = async () => Math.round((await drawer.boundingBox()).width);
  const empty = await width();
  const show = drawer.getByRole("button", { name: "Show my jobs", exact: true });
  await expect(show).toBeDisabled();

  await drawer.locator('input[type="file"]').setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await expect(drawer.locator(".cv-box.done")).toContainText("CV read");
  expect(await width(), "the drawer's width after a CV is read").toBe(empty);
  const mine = drawer.locator(".skillbox .chip.have");
  const fromCv = await mine.count();

  await drawer.locator("#role").selectOption("AI engineer");
  await drawer.getByRole("button", { name: "Mid", exact: true }).click();
  await expect(show).toBeEnabled();
  // The most-asked-for skill not yet in the profile leads the search. The search draws
  // before the market's counts arrive, in the skill list's own order, and a chip shows its
  // count only once they have (HIR-616): clicking before that picks a rare skill.
  await drawer.getByRole("button", { name: "+ Choose more", exact: true }).click();
  const skill = drawer.locator(".skill-search .chip").first();
  await expect(skill.locator("small")).toBeVisible();
  await skill.click();
  await expect(mine).toHaveCount(fromCv + 1);
  await show.click();
  await expect(drawer).toBeHidden();
  await expect(page.locator("#sort")).toHaveValue("match");

  await page.getByRole("button", { name: "Your profile", exact: true }).click();
  await expect(drawer).toBeVisible();
  expect(await width(), "the drawer's width with a saved profile").toBe(empty);
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(page.getByRole("button", { name: "Your profile", exact: true })).toContainText(`${fromCv + 1} skills in your profile`);
  await expect(page.locator(".jobs .row .fit").first()).toBeVisible();
  // With a profile the list is rows only, no CV card (HIR-694, HIR-698), and the pill sits on
  // the company line. Best match is one list of rows with no age sections (HIR-662); under
  // Newest a section holds its header and rows only (HIR-741, HIR-753).
  await expect(page.locator(".jobs .list .rows > :not(.row):not(.age-section)")).toHaveCount(0);
  await expect(page.locator(".jobs .list .rows .age-section > :not(.row):not(.age-head)")).toHaveCount(0);
  await expect(page.locator(".jobs .row .by .fit").first()).toBeVisible();
});

// HIR-339: the header pill opens the connect page, from the home page and from a city page
// (the plum strip over the job list went with HIR-627; the pill is the one way left), and
// the address its Claude button hands to Claude answers a visitor's assistant with no
// password. The robot does not follow the claude.ai link itself: that page needs a Claude login.
test("Connect Claude: the pill opens the connect page, and its address answers", async ({ page, problems }) => {
  await page.goto("/");
  await page.locator("a.pill.connect").click();
  await expect(page).toHaveURL(/\/connect$/);
  await expect(page.locator("#connect-title")).toBeVisible();
  const install = new URL(await page.locator('a[data-connect="claude"]').getAttribute("href"));
  expect(install.origin + install.pathname).toBe("https://claude.ai/customize/connectors");
  expect(install.searchParams.get("modal")).toBe("add-custom-connector");
  const address = install.searchParams.get("connectorUrl");
  expect(new URL(address).pathname).toBe("/mcp");
  await expect(page.locator(".connect-url code").first()).toHaveText(address);

  // The address, as Claude's servers would call it: no site login, a normal MCP handshake.
  const http = await pwRequest.newContext();
  try {
    const res = await http.post(address, {
      headers: { accept: "application/json, text/event-stream", "content-type": "application/json", "mcp-protocol-version": "2025-06-18" },
      data: { jsonrpc: "2.0", id: 1, method: "initialize",
              params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "hiring-radar robot visitor", version: "1" } } },
    });
    expect(res.status(), `the connect address answered HTTP ${res.status()}`).toBe(200);
    expect((await res.json()).result?.serverInfo?.name).toBe("hiring-radar");
  } finally { await http.dispose(); }

  // Back to the market, then the pill on a city page leads to the same page.
  await page.goBack();
  await expect(page).not.toHaveURL(/\/connect$/);
  await openBusiestCity(page);
  await page.locator("a.pill.connect").click();
  await expect(page).toHaveURL(/\/connect$/);
  await expect(page.locator("#connect-title")).toBeVisible();
});

// Night mode (HIR-555): a first visit opens in the device's setting (the "dark" projects
// set the device to dark), the header's sun/moon switch flips the page, and a reload keeps
// the visitor's pick. The pick lives in this test browser's storage only; nothing is sent.
test("night mode: opens in the device's setting, the switch flips it, a reload keeps it", async ({ page, problems }, info) => {
  const device = info.project.use.colorScheme === "dark" ? "dark" : "light";
  const other = device === "dark" ? "light" : "dark";
  const theme = () => page.evaluate(() => document.documentElement.dataset.theme);
  // The page's own background, as drawn: dark means a dim ground, light a bright one.
  const ground = () => page.evaluate(() => {
    const [r, g, b] = getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number);
    return (r + g + b) / 3 < 128 ? "dark" : "light";
  });

  await page.goto("/");
  await expect(page.locator(".hero .picker .qb-btn").first()).toBeVisible();
  expect(await theme()).toBe(device);
  expect(await ground()).toBe(device);

  await page.locator("button.theme-btn").click();
  expect(await theme()).toBe(other);
  expect(await ground()).toBe(other);

  await page.reload();
  await expect(page.locator(".hero .picker .qb-btn").first()).toBeVisible();
  expect(await theme()).toBe(other);
  expect(await ground()).toBe(other);

  // The Impressum is the server's own page, not the app's; it keeps the pick too. It opens
  // in a second tab, so the checks at the end of the test still look at the app.
  const legal = await page.context().newPage();
  try {
    await legal.goto("/impressum");
    await expect(legal.locator("#deutsch")).toBeAttached();
    const legalGround = await legal.evaluate(() => {
      const [r, g, b] = getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number);
      return (r + g + b) / 3 < 128 ? "dark" : "light";
    });
    expect(legalGround, "the Impressum ignores the visitor's pick").toBe(other);
  } finally { await legal.close(); }
});
