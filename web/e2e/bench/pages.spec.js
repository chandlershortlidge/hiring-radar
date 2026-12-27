// Every page and control of the site, checked against the bench's known jobs (HIR-1010).
//
// Does: open each page of the bench site and compare what a visitor reads with what the
// known postings say it must be (truth.js works that out from the bench's own files, never
// from the site's answers): the counts, which jobs a list holds and in which order, what
// each filter keeps, the chart's bars, compare mode's numbers, a job's links. Also phone
// width, a keyboard-only pass of the main journey, and what a visitor sees when the server
// is down, slow, or asked for a job that is not there.
// Does NOT: sign in, set up a profile or use the AI assistant connection (their own bench
// suites), or reach the live site.
//
// Every page and control, and the test that checks a value on it. A page or control added
// to the site gets a line here and a test, or the line says why it has none.
//
//   Page / control                                   Test
//   ----------------------------------------------   ---------------------------------------
//   Home: tagline, family picker, city picker counts  "home: the city picker counts …"
//   Home: View jobs                                    "home: the city picker counts …"
//   Every city page (/berlin …), all jobs              "every city page lists exactly its jobs"
//   Every city page, one track (/berlin/ml-engineer)   "every city page lists exactly its jobs"
//   All of Germany (/all-germany)                      "every city page lists exactly its jobs"
//   City page: family picker                           "the family picker on a city page …"
//   City page: sort (Newest, Oldest, Most reposted,    "each sort orders the list …"
//     Company A–Z)
//   City page: Load more                               "Load more fetches the rest of the list …"
//   Seniority menu                                     "the filter menus: …seniority"
//   Language (German) menu                             "the filter menus: …German"
//   More: Degree                                       "the filter menus: …degree"
//   More: Production experience                        "the filter menus: …production"
//   More: Time window                                  "the filter menus: …time window"
//   More: Words in the posting                         "the filter menus: …words in the posting"
//   Search company or title                            "the company or title search …"
//   Add skill (skill chip on the list)                 "a skill chip keeps the jobs …"
//   Salary on a list row (there is no salary filter)   "pay on the list rows …"
//   Skill demand tab: bars, Required only              "the Skill demand chart …"
//   Skill demand tab: click bars, show their jobs      "the Skill demand chart …"
//   Compare cities (/compare/a+b+c): columns, bars,    "compare mode: …"
//     list count with the city split
//   Open a job in a city page (/boston/jobs/10)        "a job opened in a city page …"
//   Job's own page (/jobs/10), Saved copy link,        "a job opened in a city page …"
//     Apply (the original posting)
//   Save and Saved view, Archive and Archived view     "Save and Archive …"
//   Connect page (/connect)                            "the connect page …"
//   About the data (/about-the-data)                   "the footer pages …"
//   Account (/account), signed out                     "the footer pages …" (signed in: accounts suite)
//   Impressum, privacy notice (/impressum, /datenschutz)  "the legal pages …"
//   Night mode switch                                  "the night mode switch …"
//   Admin pages (addresses from the bench only)        "the admin pages work behind the password"
//                                                      (refused without it: safety.spec.js)
//   An address the site does not have                  "an unknown address …"
//   A job number that is not there, a hidden job       "a job that is not there …"
//   Server down, slow server                           "the server is down …", "a slow server …"
//   An old link to a closed job (/jobs/38,             "an old link to a closed job …"
//     /chicago/jobs/38), its row, Saved view's Closed
//   Profile drawer, Sign in                            accounts and profile suite
//   Phone width                                        "at phone width: …"
//   Keyboard only                                      "keyboard only: …"
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { FAMILIES, FAMILY_LABELS, PLACES } from "../../src/format.js";
import { bench, expect, jobOf, test } from "./bench.js";
import { listOf, loadTruth, openOnly, SORT_ORDER, skillCounts, sure, unsureIn } from "./truth.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const CASES = join(ROOT, "testbench", "cases");
const jobs = loadTruth(bench.manifest, CASES);
const SKILL_NAMES = Object.fromEntries(JSON.parse(readFileSync(join(ROOT, "taxonomy", "skills.json"), "utf8")).skills.map((s) => [s.id, s.display]));
const byId = new Map(jobs.map((j) => [j.id, j]));
const ids = (list) => list.map((j) => j.id);
const asc = (xs) => [...xs].sort((a, b) => a - b);
const posting = (j) => j.cases.map((c) => readFileSync(join(CASES, c, "posting.txt"), "utf8")).join("\n");

// Jobs a known open bug keeps off the site or puts in the wrong list (truth.js).
const UNSURE_LISTED = unsureIn(jobs, "listed");
// A count can only be compared where no such job could be in it.
const countable = (list) => !list.some((j) => UNSURE_LISTED.has(j.id));
const placesWithJobs = PLACES.filter((p) => listOf(jobs, { cities: [p.name] }).length);
const slug = (name) => PLACES.find((p) => p.name === name).slug;

// --- reading a page --------------------------------------------------------------------

// The job list on the open page, whole: every "Load N more" pressed. Job numbers in order.
async function readList(page) {
  await expect(page.locator("#jobs-title")).not.toHaveText(/Loading/);
  await expect(page.locator(".jobs .row, .jobs .empty").first()).toBeVisible();
  for (;;) {
    const more = page.getByRole("button", { name: /^Load \d+ more$/ });
    if (!(await more.count())) break;
    const before = await page.locator(".jobs .row").count();
    await more.click();
    await expect.poll(() => page.locator(".jobs .row").count()).toBeGreaterThan(before);
  }
  return (await page.locator(".jobs .row[data-job]").evaluateAll((rs) => rs.map((r) => r.dataset.job))).map(Number);
}

// The number at the start of the list's heading ("7 open jobs", "1 job"), read in one go:
// between a filter and its answer the heading says "Loading jobs…".
async function listCount(page) {
  let n = null;
  await expect.poll(async () => {
    const m = /^(\d+) /.exec(await page.locator("#jobs-title").innerText());
    n = m ? Number(m[1]) : null;
    return n;
  }, { message: "a count above the list" }).not.toBeNull();
  return n;
}

// The list as it settles: a filter, a sort or a view redraws it after its answer arrives,
// so the jobs are read until they are `want` (job numbers, in order when `ordered`), or the
// wait runs out and the last reading is the failure. `unsure` jobs are left out of both.
async function expectRows(page, want, what, { ordered = false, unsure = UNSURE_LISTED } = {}) {
  const norm = (xs) => (ordered ? sure(xs, unsure) : asc(sure(xs, unsure)));
  let got = [];
  await expect.poll(async () => norm(got = await readList(page)), { message: what }).toEqual(norm(want));
  return got;
}

// One list checked whole: the jobs, in any order, and the heading's count.
async function expectList(page, want, what) {
  const got = await expectRows(page, ids(want), `${what}: the jobs listed`);
  if (countable(want)) expect(await listCount(page), `${what}: the count above the list`).toBe(want.length);
  return got;
}

// A filter menu in the query row: open it, pick the option whose words are exactly
// `option`, close it. Returns the number the option showed before it was picked.
async function pick(page, menu, option) {
  await page.getByRole("button", { name: new RegExp(`^${menu}:`) }).click();
  const opt = page.getByRole("group", { name: menu, exact: true }).locator(".qopt").filter({ has: page.locator(".t", { hasText: new RegExp(`^${option}$`) }) });
  await expect(opt.locator(".n")).toHaveText(/^\d+$/);
  const n = Number(await opt.locator(".n").innerText());
  await opt.click();
  await expect(opt).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("group", { name: menu, exact: true }).getByRole("button", { name: "Done" }).click();
  return n;
}

// The Skill demand chart's bars: { skill name: count }.
async function readBars(page) {
  await expect(page.locator(".chart .bar-row, .chart .empty").first()).toBeVisible();
  const labels = await page.locator(".chart .bar-row").evaluateAll((bs) => bs.map((b) => b.getAttribute("aria-label")));
  return Object.fromEntries(labels.map((l) => { const m = /^(.*), (\d+) jobs?, /.exec(l); return [m[1], Number(m[2])]; }));
}
const named = (counts) => Object.fromEntries(Object.entries(counts).map(([id, n]) => [SKILL_NAMES[id] || id, n]));

// --- home ------------------------------------------------------------------------------

test("home: the city picker counts each city's AI Engineer jobs, and View jobs opens that list", async ({ page, problems }) => {
  await page.goto("/");
  await expect(page.locator(".hero h1")).toHaveText("Find the right job based on your skills.");
  await expect(page.locator("#qb-family")).toHaveValue("ai-engineer");
  await page.locator(".hero .picker .qb-btn").first().click();
  const list = page.getByRole("listbox", { name: "Cities" });
  await expect(list.locator(".n", { hasText: "…" }), "the city counts arrive").toHaveCount(0);
  const shown = Object.fromEntries(await list.getByRole("option").evaluateAll((os) => os.map((o) => [
    o.querySelector(".nm").textContent.replace("✓", "").trim(), Number(o.querySelector(".n").textContent)])));
  for (const p of PLACES) {
    const want = listOf(jobs, { cities: [p.name], track: "ai-engineer" });
    if (countable(want)) expect(shown[p.name], `the picker's count for ${p.name}`).toBe(want.length);
  }
  await list.getByRole("option", { name: /^Austin\b/ }).click();
  await page.getByRole("button", { name: "Find jobs →" }).click();
  await expect(page).toHaveURL(/\/austin\/ai-engineer$/);
  await expectList(page, listOf(jobs, { cities: ["Austin"], track: "ai-engineer" }), "Austin's AI Engineer list");
});

// --- city pages ------------------------------------------------------------------------

test("every city page lists exactly its jobs, all jobs and each track", async ({ page, problems }) => {
  expect(placesWithJobs.length, "cities with known jobs").toBeGreaterThanOrEqual(10);
  for (const p of placesWithJobs) {
    await page.goto(`/${p.slug}`);
    await expectList(page, listOf(jobs, { cities: [p.name] }), `${p.name}, all jobs`);
    for (const track of FAMILIES) {
      const want = listOf(jobs, { cities: [p.name], track });
      if (!want.length) continue;
      await page.goto(`/${p.slug}/${track}`);
      await expectList(page, want, `${p.name}, ${FAMILY_LABELS[track]}`);
    }
  }
  const germany = PLACES.filter((p) => p.group === "Germany").map((p) => p.name);
  await page.goto("/all-germany");
  await expectList(page, listOf(jobs, { cities: germany }), "All of Germany");
});

test("the family picker on a city page moves the list to that track", async ({ page, problems }) => {
  await page.goto("/san-francisco");
  await readList(page);
  await page.locator("#qb-family").selectOption("ml-engineer");
  await expect(page).toHaveURL(/\/san-francisco\/ml-engineer$/);
  await expectList(page, listOf(jobs, { cities: ["San Francisco"], track: "ml-engineer" }), "San Francisco after picking ML Engineer");
  await page.locator("#qb-family").selectOption("");
  await expect(page).toHaveURL(/\/san-francisco$/);
  await expectList(page, listOf(jobs, { cities: ["San Francisco"] }), "San Francisco after picking All jobs");
});

test("each sort orders the list as the known jobs say", async ({ page, problems }) => {
  for (const city of ["San Francisco", "Berlin"]) {
    await page.goto(`/${slug(city)}`);
    const want = listOf(jobs, { cities: [city] });
    for (const sort of ["oldest", "company", "reposts", "newest"]) {
      await page.locator("#sort").selectOption(sort);
      const what = `${city} sorted by ${sort}`;
      if (sort === "reposts") {
        // No bench job has been reposted, so every job ties; which comes first is not set.
        await expectRows(page, ids(want), what);
      } else if (sort === "company") {
        // Two jobs at one employer tie; the employers' order is what the sort promises.
        const employers = (xs) => sure(xs, UNSURE_LISTED).map((id) => byId.get(id).company);
        const order = employers(ids([...want].sort(SORT_ORDER.company)));
        await expect.poll(async () => employers(await readList(page)), { message: what }).toEqual(order);
      } else {
        await expectRows(page, ids([...want].sort(SORT_ORDER[sort])), what, { ordered: true });
      }
    }
  }
});

// No bench list is longer than one page (20 jobs), so the first answer is cut to 3 jobs on
// its way to the browser: the list then shows "Load 4 more", and the press asks the real
// server for the rest from where the first page ended.
test("Load more fetches the rest of the list, in order, under the same count", async ({ page, problems }) => {
  const want = [...listOf(jobs, { cities: ["San Francisco"] })].sort(SORT_ORDER.newest);
  expect(want.length, "San Francisco's known jobs").toBeGreaterThan(3);
  const asked = [];
  await page.route((u) => u.pathname === "/api/jobs", (route) => {
    const u = new URL(route.request().url());
    asked.push(`${u.searchParams.get("offset")}+${u.searchParams.get("limit")}`);
    if (u.searchParams.get("offset") === "0") u.searchParams.set("limit", "3");
    return route.continue({ url: u.toString() });
  });
  await page.goto("/san-francisco");
  await expect(page.locator(".jobs .row")).toHaveCount(3);
  expect(await listCount(page), "the count with one short page loaded").toBe(want.length);
  const more = page.getByRole("button", { name: `Load ${want.length - 3} more` });
  await expect(more).toBeVisible();
  await more.click();
  await expect(page.locator(".jobs .row")).toHaveCount(want.length);
  await expect(more).toHaveCount(0);
  await expectRows(page, ids(want), "San Francisco after Load more", { ordered: true });
  expect(await listCount(page), "the count after Load more").toBe(want.length);
  expect(asked, "the second page starts where the first ended").toContain(`3+${want.length - 3}`);
});

// --- filters ---------------------------------------------------------------------------

test.describe("the filter menus keep exactly the jobs they name", () => {
  test("seniority", async ({ page, problems }) => {
    const unsure = unsureIn(jobs, "listed", "seniority");
    await page.goto("/new-york");
    await readList(page);
    const n = await pick(page, "Seniority", "Senior");
    const want = listOf(jobs, { cities: ["New York"], keep: (j) => j.seniority === "senior" });
    expect(n, "the number beside Senior").toBe(want.length);
    await expectRows(page, ids(want), "New York, Senior", { unsure });
    await page.goto("/boston");
    await readList(page);
    expect(await pick(page, "Seniority", "Junior"), "the number beside Junior in Boston").toBe(1);
    await expectList(page, listOf(jobs, { cities: ["Boston"], keep: (j) => j.seniority === "junior" }), "Boston, Junior");
  });

  test("German", async ({ page, problems }) => {
    // All of Germany: a job that requires German (hidden) and one that calls it a plus (kept).
    const germany = PLACES.filter((p) => p.group === "Germany").map((p) => p.name);
    await page.goto("/all-germany");
    await readList(page);
    await pick(page, "Language", "No German required");
    const all = listOf(jobs, { cities: germany });
    const want = listOf(jobs, { cities: germany, keep: (j) => j.german !== "required" });
    expect(all.some((j) => j.german === "required"), "a German job that requires German").toBe(true);
    expect(want.some((j) => j.german === "nice_to_have"), "a German job that calls German a plus").toBe(true);
    await expectList(page, want, "All of Germany without jobs that require German");
  });

  test("degree", async ({ page, problems }) => {
    await page.goto("/boston");
    await readList(page);
    const want = listOf(jobs, { cities: ["Boston"], keep: (j) => j.degree === "required" });
    expect(await pick(page, "More filters", "Degree required"), "the number beside Degree required").toBe(want.length);
    await expectList(page, want, "Boston, degree required");
  });

  test("production experience", async ({ page, problems }) => {
    await page.goto("/san-francisco");
    await readList(page);
    // No bench job requires production experience, so "Required" empties the list; the
    // other two options must then keep exactly the jobs the bench's files say they keep.
    const options = [
      ["Required", (j) => j.production === "required"],
      ["Not required", (j) => j.production !== "required"],
      ["Not mentioned at all", (j) => j.production == null],
    ];
    for (const [option, keep] of options) {
      const want = listOf(jobs, { cities: ["San Francisco"], keep });
      expect(await pick(page, "More filters", option), `the number beside ${option}`).toBe(want.length);
      await expectRows(page, ids(want), `San Francisco, production experience: ${option}`);
      if (!want.length) await expect(page.locator(".jobs .empty")).toBeVisible();
      else expect(await listCount(page), `San Francisco, production experience: ${option}: the count`).toBe(want.length);
    }
    expect(listOf(jobs, { cities: ["San Francisco"], keep: (j) => j.production == null }).length, "jobs that keep a list to check").toBeGreaterThan(0);
  });

  test("time window", async ({ page, problems }) => {
    // Every bench job came in three days ago (testbench/build.py), so each window keeps all
    // of them; San Francisco has no closed job.
    await page.goto("/san-francisco");
    await readList(page);
    const want = listOf(jobs, { cities: ["San Francisco"] });
    for (const option of ["Last 30 days", "Last 90 days", "All", "Currently open"]) {
      expect(await pick(page, "More filters", option), `the number beside ${option}`).toBe(want.length);
      await expectRows(page, ids(want), `San Francisco, ${option}`);
      expect(await listCount(page), `San Francisco, ${option}: the count`).toBe(want.length);
    }
  });

  test("words in the posting", async ({ page, problems }) => {
    await page.goto("/berlin");
    await readList(page);
    await page.getByRole("button", { name: /^More filters:/ }).click();
    await page.locator("#jd").fill("fruit");
    await page.keyboard.press("Escape");
    const want = listOf(jobs, { cities: ["Berlin"], keep: (j) => /\bfruit\b/i.test(posting(j)) });
    expect(want.length, "Berlin postings that say fruit").toBeGreaterThan(0);
    await expect.poll(() => listCount(page)).toBe(want.length);
    await expectList(page, want, "Berlin, postings with the word fruit");
  });
});

test("the company or title search keeps the jobs that match", async ({ page, problems }) => {
  await page.goto("/berlin");
  await readList(page);
  await page.getByPlaceholder("Search company or title").fill("riverbend");
  const want = listOf(jobs, { cities: ["Berlin"], keep: (j) => /riverbend/i.test(`${j.company} ${j.title}`) });
  expect(want.length, "Berlin jobs at Riverbend").toBe(2);
  await expectRows(page, ids(want), "Berlin, searched for riverbend");
});

test("a skill chip keeps the jobs that require that skill", async ({ page, problems }) => {
  await page.goto("/san-francisco/ml-engineer");
  await readList(page);
  await page.locator(".jobs-head.city .chip-add").click();
  await page.locator("#add-skill-q").fill("PyTorch");
  await expect(page.locator(".skill-pop .pop-row").first()).toBeVisible();
  await page.locator("#add-skill-q").press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.locator(".jobs-head.city .chip-filter")).toHaveCount(1);
  const want = listOf(jobs, { cities: ["San Francisco"], track: "ml-engineer", keep: (j) => j.required.includes("pytorch") });
  expect(want.length, "San Francisco ML Engineer jobs that require PyTorch").toBeGreaterThan(0);
  await expectList(page, want, "San Francisco ML Engineer, PyTorch");
});

test("pay on the list rows is each job's stated salary", async ({ page, problems }) => {
  // There is no salary filter on the site. US jobs show their pay on the list row; every
  // other known job's pay is checked on its own page by known-jobs.spec.js.
  const unsure = unsureIn(jobs, "listed", "salary");
  await page.goto("/new-york");
  const got = await readList(page);
  let checked = 0;
  for (const id of sure(got, unsure)) {
    const j = byId.get(id);
    if (!("salary" in j)) continue;
    checked += 1;
    const parts = (await page.locator(`.jobs .row[data-job="${id}"] .by-rest`).innerText()).split(" · ").map((s) => s.trim());
    const pay = parts.find((s) => /[$€£]/.test(s)) || null;
    expect(pay, `the pay on ${j.title} at ${j.company}'s row`).toBe(j.salary == null ? null : j.salary.replace(/ per year$/, ""));
  }
  expect(checked, "New York rows whose pay could be checked").toBeGreaterThanOrEqual(3);
});

// --- Skill demand and compare ----------------------------------------------------------

test("the Skill demand chart counts each skill's jobs, and its bars lead to those jobs", async ({ page, problems }) => {
  const unsure = unsureIn(jobs, "listed", "skills");
  let checked = 0;
  for (const p of placesWithJobs) {
    // The chart counts open jobs only: a closed job is in the list, not on the chart.
    const want = openOnly(listOf(jobs, { cities: [p.name] }));
    if (want.some((j) => unsure.has(j.id))) continue;
    await page.goto(`/${p.slug}/market`);
    await expect(page.locator(".chart")).toContainText(`Share of the ${want.length} currently open jobs in ${p.name}`);
    expect(await readBars(page), `${p.name}'s bars, required only`).toEqual(named(skillCounts(want)));
    checked += 1;
  }
  expect(checked, "cities whose chart could be checked").toBeGreaterThanOrEqual(8);

  // Every mention, not only required: the nice-to-have skills join the bars.
  await page.goto("/london/market");
  await page.getByRole("button", { name: "Required only" }).click();
  const london = openOnly(listOf(jobs, { cities: ["London"] }));
  const mentions = {};
  for (const j of london) for (const s of new Set(j.mentioned)) if (SKILL_NAMES[s]) mentions[SKILL_NAMES[s]] = (mentions[SKILL_NAMES[s]] || 0) + 1;
  await expect.poll(() => readBars(page), "London's bars, every mention").toEqual(mentions);

  // Two bars selected, then their jobs: the jobs that require both.
  await page.goto("/munich/market");
  await page.locator(".chart .bar-row", { hasText: "Python" }).click();
  await page.locator(".chart .bar-row", { hasText: "PyTorch" }).click();
  await page.locator(".sel-band .sel-go").click();
  await expect(page).not.toHaveURL(/\/market$/);
  await expectList(page, listOf(jobs, { cities: ["Munich"], keep: (j) => j.required.includes("python") && j.required.includes("pytorch") }), "Munich, Python and PyTorch");
});

test("compare mode: each city's column, the bars and the list count", async ({ page, problems }) => {
  const cities = ["Munich", "Amsterdam", "Boston"];
  await page.goto(`/compare/${cities.map(slug).join("+")}`);
  await expect(page.locator(".cmp-cities .token")).toHaveCount(3);
  const per = Object.fromEntries(cities.map((c) => [c, listOf(jobs, { cities: [c] })]));
  for (const c of cities) {
    await expect(page.getByRole("button", { name: `Sort the skills by ${c}` })).toHaveText(`${c} · ${per[c].length} ${per[c].length === 1 ? "job" : "jobs"}`);
  }
  // Every row, its number in each city.
  for (;;) {
    const more = page.locator(".bars-foot button", { hasText: /^Show \d+ more$/ });
    if (!(await more.count())) break;
    await more.click();
  }
  const rows = await page.locator(".cmp-row").evaluateAll((rs) => rs.map((r) => [
    r.querySelector(".name").childNodes[0].textContent.trim(),
    [...r.querySelectorAll(".cb")].map((b) => Number(b.querySelector("span:last-child").textContent)),
  ]));
  const counts = cities.map((c) => named(skillCounts(per[c])));
  for (const [name, ns] of rows) {
    expect(ns, `${name}: jobs requiring it in ${cities.join(", ")}`).toEqual(counts.map((k) => k[name] || 0));
  }
  for (const k of counts) for (const name of Object.keys(k)) expect(rows.map((r) => r[0]), `${name} has a row`).toContain(name);

  const all = listOf(jobs, { cities });
  const inSeveral = all.filter((j) => j.cities.filter((c) => cities.includes(c)).length > 1).length;
  expect(inSeveral, "a known job is in two of these cities").toBeGreaterThan(0);
  await expect(page.locator("#jobs-title")).toHaveText(new RegExp(`^${all.length} open jobs \\(${inSeveral} listed in more than one of these cities\\)`));
  await expect(page.locator("#jobs-title")).toContainText(cities.map((c) => `${c} ${per[c].length}`).join(" + "));
  await expectList(page, all, "the compared cities' list");
});

// --- one job ---------------------------------------------------------------------------

test("a job opened in a city page, its own page, and the original posting", async ({ page, problems }) => {
  const caseId = "junior-role-with-degree";
  const j = jobs.find((x) => x.cases.includes(caseId));
  const meta = JSON.parse(readFileSync(join(CASES, caseId, "case.json"), "utf8"));
  const [, token] = meta.board.split(":");
  await page.goto("/boston");
  await readList(page);
  await page.locator(`.jobs .row[data-job="${j.id}"]`).click();
  await expect(page).toHaveURL(new RegExp(`/boston/jobs/${j.id}$`));
  await expect(page.locator("#job-title")).toHaveText(j.title);
  // The original posting, where the bench's board put it (testbench/fake_board.py).
  await expect(page.locator("a.btn.apply").first()).toHaveAttribute("href", `https://boards.greenhouse.io/${token}/jobs/${caseId}`);
  await expect(page.getByRole("link", { name: "Saved copy" }).first()).toHaveAttribute("href", `/jobs/${j.id}`);

  // An address with the job in it opens the same job.
  await page.goto(`/boston/jobs/${j.id}`);
  await expect(page.locator("#job-title")).toHaveText(j.title);
  await page.goto(`/jobs/${j.id}`);
  await expect(page.locator("#job-title")).toHaveText(j.title);
  await expect(page).toHaveTitle(`${j.company} · ${j.title} · Hiring Radar`);
  await expect(page.locator("a.btn.apply").first()).toHaveAttribute("href", `https://boards.greenhouse.io/${token}/jobs/${caseId}`);
  await expect(page.locator(".posting")).toContainText(posting(j).split("\n").find((l) => l.trim().length > 40).trim().slice(0, 40));
});

// The bench's one closed job (testbench/cases/job-that-closes): its board listed it at the
// first collection and not at the second, three days later, so the site's open rule counts
// it closed. What a visitor with an old link reads today: the job itself, as it was; the job
// still in its city's list, with no word that it closed (HIR-788, Chandler 13 Dec: "I'd
// rather let the user discover that the job is no longer open than hide it"); and "Closed"
// on its row once saved. Neither the job's own page nor its list row says it closed today.
test("an old link to a closed job still opens the job, and Saved says it closed", async ({ page, problems }) => {
  const caseId = "job-that-closes";
  const id = jobOf(caseId);
  expect(id, "the closing posting was stored").not.toBeNull();
  const j = byId.get(id);
  expect(j.closed, "the bench marks it closed").toBe(true);
  // Closed by the site's own rule, not only by the bench's say-so.
  const detail = await (await page.request.get(`/api/jobs/${id}`)).json();
  expect(detail.status, "the site's verdict on the job").toBe("closed");

  // The old link to the job's own page: the job, not "There is no job" or a blank page.
  await page.goto(`/jobs/${id}`);
  await expect(page.locator("#job-title")).toHaveText("AI Engineer");
  await expect(page).toHaveTitle("Lantern Works · AI Engineer · Hiring Radar");
  await expect(page.locator(".pane-lede")).toContainText("Lantern Works · Chicago");
  await expect(page.locator(".closed-notice")).toHaveText("This job is no longer listed by the employer.");
  await expect(page.locator(".sec.skills")).toContainText("Python");
  await expect(page.locator(".sec.skills")).toContainText("RAG");
  await expect(page.locator(".posting")).toContainText("Our shift assistant answers workers' questions");
  await expect(page.locator("a.btn.apply").first()).toHaveAttribute("href", `https://boards.greenhouse.io/lanternjobs/jobs/${caseId}`);
  await expect(page.locator("main")).not.toContainText(`There is no job #${id}`);

  // The old link inside a city page: the closed job still opens in the pane (HIR-853),
  // shows the closed-job notice above its title (HIR-1248), while the default
  // "Currently open" list beside it holds open jobs only (HIR-1316).
  await page.goto(`/chicago/jobs/${id}`);
  await expect(page.locator("#job-title")).toHaveText("AI Engineer");
  await expect(page.locator(".closed-notice")).toHaveText("This job is no longer listed by the employer.");
  const row = page.locator(`.jobs .row[data-job="${id}"]`);
  await expectList(page, listOf(jobs, { cities: ["Chicago"] }), "Chicago open list leaves out the closed job");
  await expect(row).toHaveCount(0);

  // Saved: the one view that names a closed job as closed.
  await page.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await page.getByRole("button", { name: /^Saved · 1/ }).click();
  await expectRows(page, [id], "the Saved view with the closed job");
  await expect(row.locator(".by-rest")).toContainText("Closed");
});

test("Save and Archive: the Saved and Archived views hold the job, the list loses it", async ({ page, problems }) => {
  const want = listOf(jobs, { cities: ["Chicago"] });
  const [first, second] = [...want].sort(SORT_ORDER.newest);
  await page.goto("/chicago");
  await readList(page);
  await page.locator(`.jobs .row[data-job="${first.id}"]`).click();
  await page.locator(".pane-head").getByRole("button", { name: /^Save/ }).click();
  await page.getByRole("button", { name: /^Saved · 1/ }).click();
  await expectRows(page, [first.id], "the Saved view");
  await page.getByRole("button", { name: /^Saved · 1/ }).click();

  await page.locator(`.jobs .row[data-job="${second.id}"] .row-archive`).click();
  await expect(page.locator(".undo-bar")).toBeVisible();
  await expect.poll(() => listCount(page)).toBe(want.length - 1);
  await expectRows(page, ids(want.filter((j) => j !== second)), "Chicago's list after archiving one");
  await page.getByRole("button", { name: /^Archived · 1/ }).click();
  await expectRows(page, [second.id], "the Archived view");
});

// --- the other pages -------------------------------------------------------------------

test("the connect page gives the site's assistant address", async ({ page, problems }) => {
  await page.goto("/");
  await page.locator("a.pill.connect").click();
  await expect(page).toHaveURL(/\/connect$/);
  // The address is the live site's on every copy: the page tells a visitor what to paste.
  await expect(page.locator(".connect-url code").first()).toHaveText("https://hiringradar.app/mcp");
  const claude = new URL(await page.locator('a[data-connect="claude"]').getAttribute("href"));
  expect(claude.origin + claude.pathname).toBe("https://claude.ai/customize/connectors");
  expect(claude.searchParams.get("connectorUrl")).toBe("https://hiringradar.app/mcp");
});

test("the footer pages: About the data and a signed-out Account page", async ({ page, problems }) => {
  await page.goto("/about-the-data");
  await expect(page.locator("#about-title")).toHaveText("About the data");
  await expect(page.locator("main")).toContainText("Below 30% the job shows \"Low match\" instead of a number.");
  await page.goto("/account");
  await expect(page.locator("main")).toContainText("You are not signed in.");
  await expect(page.locator("main").getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("the legal pages: the Impressum and the privacy notice", async ({ page }) => {
  for (const [path, heading] of [["/impressum", /Impressum/], ["/datenschutz", /Datenschutz|Privacy/]]) {
    const answer = await page.goto(path);
    expect(answer.status(), path).toBe(200);
    await expect(page.locator("h1").first(), path).toHaveText(heading);
  }
});

test("the night mode switch flips the page and a reload keeps it", async ({ page, problems }) => {
  await page.goto("/boston");
  const before = await page.evaluate(() => document.documentElement.dataset.theme);
  await page.locator("button.theme-btn").click();
  const after = before === "dark" ? "light" : "dark";
  await expect(page.locator("html")).toHaveAttribute("data-theme", after);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", after);
});

test("the admin pages work behind the password: each track's open jobs", async ({ browser }) => {
  const { username, password } = bench.admin;
  const owner = await browser.newContext({ httpCredentials: { username, password } });
  const page = await owner.newPage();
  // The addresses come from the bench (testbench/serve.py), so no file of the site names them.
  await page.goto(`${bench.site}${bench.admin.pages[0]}`);
  const tracks = await page.locator("table").filter({ has: page.locator("th", { hasText: "Career track" }) }).locator("tbody tr").evaluateAll((rs) =>
    rs.map((r) => [...r.querySelectorAll("td")].map((td) => td.textContent.trim())));
  const head = await page.locator("table").filter({ has: page.locator("th", { hasText: "Career track" }) }).locator("th").allInnerTexts();
  const openAt = head.findIndex((h) => h.trim() === "Open now");
  let checked = 0;
  for (const track of FAMILIES) {
    const want = openOnly(listOf(jobs, { track }));
    if (!countable(want)) continue;
    const row = tracks.find((r) => r[0] === track);
    expect(Number(row?.[openAt]), `admin: ${track} open now`).toBe(want.length);
    checked += 1;
  }
  expect(checked, "tracks whose admin count could be checked").toBeGreaterThanOrEqual(4);
  await page.goto(`${bench.site}${bench.admin.pages[1]}`);
  await expect(page.locator("h1").first()).toHaveText("MCP calls");
  await owner.close();
});

// --- errors ----------------------------------------------------------------------------

test("an unknown address opens the home page; an unknown API address says not found", async ({ page, problems }) => {
  await page.goto("/no/such/page/here");
  await expect(page.locator(".hero h1")).toHaveText("Find the right job based on your skills.");
  const api = await page.request.get("/api/no-such-thing");
  expect(api.status()).toBe(404);
});

test("a job that is not there says so, also one stored but hidden", async ({ page }) => {
  await page.goto("/jobs/999999");
  await expect(page.locator(".empty")).toHaveText("There is no job #999999.");
  // A posting the site turned away (not an AI job) is stored but never shown.
  const hidden = jobOf("plain-software-engineer-stays-off-the-board");
  expect(hidden, "the turned-away posting was stored").not.toBeNull();
  await page.goto(`/jobs/${hidden}`);
  await expect(page.locator(".empty")).toHaveText(`There is no job #${hidden}.`);
});

test("the server is down: the list says it couldn't load, and Try again loads it", async ({ page }) => {
  await page.route((u) => u.pathname === "/api/jobs", (route) => route.abort("connectionrefused"));
  await page.goto("/boston");
  await expect(page.locator(".jobs")).toContainText("Couldn't load the jobs.", { timeout: 30_000 });
  await expect(page.locator("#jobs-title")).toHaveText("Jobs");
  await page.unrouteAll();
  await page.getByRole("button", { name: "Try again" }).click();
  await expectList(page, listOf(jobs, { cities: ["Boston"] }), "Boston after Try again");

  // A job's own page with the server down shows the error, not a blank page.
  await page.route((u) => u.pathname.startsWith("/api/jobs/"), (route) => route.fulfill({ status: 502, body: "Bad Gateway" }));
  await page.goto("/jobs/1");
  await expect(page.locator("main .card .empty")).not.toBeEmpty();
  await expect(page.locator("main .card .empty")).not.toHaveText("Loading…");
});

test("a slow server: the list says it is loading, then shows the jobs", async ({ page, problems }) => {
  await page.route((u) => u.pathname === "/api/jobs", async (route) => { await new Promise((r) => setTimeout(r, 3_000)); await route.continue(); });
  await page.goto("/boston");
  await expect(page.locator("#jobs-title")).toHaveText("Loading jobs…");
  await expectList(page, listOf(jobs, { cities: ["Boston"] }), "Boston after a slow answer");
});

// --- phone and keyboard ----------------------------------------------------------------

test("at phone width: a city's list, a job, and compare mode show the same jobs", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${bench.site}/boston`);
  const want = listOf(jobs, { cities: ["Boston"] });
  await expectList(page, want, "Boston on a phone");
  const j = want.find((x) => x.title);
  await page.locator(`.jobs .row[data-job="${j.id}"] .ti`).tap();
  await expect(page).toHaveURL(new RegExp(`/jobs/${j.id}$`));
  await expect(page.locator("#job-title")).toHaveText(j.title);
  // Nothing wider than the screen.
  expect(await page.evaluate(() => document.documentElement.scrollWidth), "page width on a phone").toBeLessThanOrEqual(390);
  await page.goto(`${bench.site}/compare/munich+amsterdam`);
  await expectList(page, listOf(jobs, { cities: ["Munich", "Amsterdam"] }), "Munich and Amsterdam on a phone");
  expect(errors, errors.join("\n")).toEqual([]);
  await context.close();
});

// Tab until `loc` has the focus, as a keyboard user would; fails if it never gets it.
async function tabTo(page, loc, what) {
  for (let i = 0; i < 60; i++) {
    if (await loc.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`${what} never got the focus by pressing Tab`);
}

test("keyboard only: pick a family and a city, open the list, open a job", async ({ page, problems }) => {
  await page.goto("/");
  await tabTo(page, page.locator("#qb-family"), "the family picker");
  await page.keyboard.press("ArrowDown"); // ML Engineer, the option after AI Engineer
  await expect(page.locator("#qb-family")).toHaveValue("ml-engineer");
  // The city picker: Enter opens it, typing narrows it, Enter picks.
  await tabTo(page, page.locator(".hero .picker .qb-btn").first(), "the city picker");
  await page.keyboard.press("Enter");
  await page.keyboard.type("Boston");
  await page.keyboard.press("Enter");
  await expect(page.locator(".hero .picker .qb-btn").first()).toContainText("Boston");
  await tabTo(page, page.getByRole("button", { name: "Find jobs →" }), "View jobs");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/boston\/ml-engineer$/);
  const want = listOf(jobs, { cities: ["Boston"], track: "ml-engineer" });
  await expectList(page, want, "Boston's ML Engineer list");
  const j = want.find((x) => x.title);
  await tabTo(page, page.locator(`.jobs .row[data-job="${j.id}"]`), "the job's row");
  await page.keyboard.press("Enter");
  await expect(page.locator("#job-title")).toHaveText(j.title);
});
