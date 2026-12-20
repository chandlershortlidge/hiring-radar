// Known postings in, the exact job a visitor sees out (HIR-1007).
//
// Does: for every case in testbench/cases/, open the job's own page and the job lists it
// belongs in, read what a visitor reads (title, employer, cities, the fact boxes, the skill
// chips, the pay on the list row) and compare it with the answer written down for that
// posting. A failure says in plain words what the visitor should see and what the site
// showed instead. A case for a bug that is still open is marked in its case.json
// ("expected_to_fail": the ticket, "wrong_today": the fields that bug gets wrong): it passes
// while the bug is there in exactly that form, and fails the day the fix lands, with a
// message saying to take the mark off.
// Does NOT: write anything, sign in, or check pages that are not about one job (follow-ups).
//
// Salary: US jobs show it in the Salary box and on the list row. Jobs elsewhere show a
// Language box instead, so for them the salary is read from the same answer the page was
// sent (it is what the salary sort, the filters and a connected AI assistant use), worded
// by the site's own function.
import { FAMILY_LABELS, PLACES } from "../../src/format.js";
import { salaryBox } from "../../src/jobFacts.js";
import { bench, cases, expect, test } from "./bench.js";
import { compare, verdict } from "./compare.js";

const slugOf = (city) => PLACES.find((p) => p.name === city)?.slug;
const isUS = (city) => PLACES.find((p) => p.name === city)?.group === "United States";
const boxWords = (box) => (box.value === "Not specified" ? null : [box.value, box.sub].filter(Boolean).join(" "));

// What the job's own page shows.
async function readJobPage(page, id) {
  const answer = page.waitForResponse((r) => new URL(r.url()).pathname === `/api/jobs/${id}`);
  await page.goto(`/jobs/${id}`);
  const sent = await answer;
  if (sent.status() === 404) {
    await expect(page.locator(".empty")).toContainText(`There is no job #${id}`);
    return { state: "gone" };
  }
  const data = await sent.json();
  await expect(page.locator("#job-title")).toBeVisible();
  const seen = await page.evaluate(() => {
    const text = (el) => (el ? el.textContent.trim() : null);
    const lede = document.querySelector(".pane-lede");
    // The employer is the lede's first text, after the "New" tag when there is one.
    const company = [...lede.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent).join("").split(" · ")[0].trim();
    const facts = {};
    for (const f of document.querySelectorAll(".facts .fact")) {
      facts[text(f.querySelector(".k"))] = { value: text(f.querySelector(".v")), sub: text(f.querySelector(".s")) };
    }
    const chips = {};
    for (const h of document.querySelectorAll(".sec.skills h4")) {
      const next = h.nextElementSibling;
      chips[text(h)] = next ? [...next.querySelectorAll(".chip")].map((c) => text(c)) : [];
    }
    return {
      title: text(document.querySelector("#job-title")),
      company,
      cities: (lede.querySelector("span[title]:not(.new-tag)")?.getAttribute("title") || "").split(", ").filter(Boolean),
      facts,
      chips,
      unread: Boolean(document.querySelector(".cover.unread")),
    };
  });
  const box = seen.facts.Salary || salaryBox(data);
  return {
    state: seen.unread ? "unread" : "shown",
    title: seen.title,
    company: seen.company,
    cities: seen.cities,
    salary: boxWords(box),
    seniority: seen.facts.Seniority?.value ?? null,
    language: seen.facts.Language?.value ?? null,
    required: seen.chips.Required || [],
    nice_to_have: (seen.chips["Nice to have"] || []).filter((c) => c !== "German a plus"),
  };
}

// Whether the job's row is in one city's list for its track, and the pay on that row.
async function readListRow(page, id, city, track) {
  await page.goto(`/${slugOf(city)}/${track}`);
  await expect(page.locator(".jobs-head.city .l")).toBeVisible();
  // The whole list, not only its first page.
  await expect(page.locator(".jobs .row, .jobs .empty").first()).toBeVisible();
  for (;;) {
    const more = page.getByRole("button", { name: /^Load \d+ more$/ });
    if (!(await more.count())) break;
    const before = await page.locator(".jobs .row").count();
    await more.click();
    await expect.poll(() => page.locator(".jobs .row").count()).toBeGreaterThan(before);
  }
  const row = page.locator(`.jobs .row[data-job="${id}"]`);
  if (!(await row.count())) return { city, track, listed: false, pay: null, us: isUS(city) };
  const parts = (await row.locator(".by-rest").innerText()).split(" · ").map((s) => s.trim());
  return { city, track, listed: true, pay: parts.find((p) => /[$€£]|CHF/.test(p)) || null, us: isUS(city) };
}

test.describe("each known posting shows exactly its written-down answer", () => {
  for (const [id, c] of Object.entries(cases)) {
    test(id, async ({ page, problems }) => {
      const e = c.expect;
      const job = c.job_ids[0] ?? null;
      let seen = job === null ? { state: "never stored" } : await readJobPage(page, job);
      if (e.listed && seen.state === "shown" && e.track) {
        seen.lists = [];
        for (const city of e.cities || seen.cities) seen.lists.push(await readListRow(page, job, city, e.track));
      }
      const other = e.same_job_as || e.separate_from;
      seen = { ...seen, jobIds: c.job_ids, otherJobIds: other ? cases[other].job_ids : [] };

      const result = verdict(id, c, compare(e, seen, FAMILY_LABELS));
      if (c.expected_to_fail && result.ok) test.info().annotations.push({ type: "known open bug", description: result.message });
      expect(result.ok, result.message).toBe(true);
    });
  }
});

test("the bench is the bench: every case came through the collection, on this machine", async ({ request }) => {
  expect(bench.site).toMatch(/^http:\/\/127\.0\.0\.1:/);
  expect(Object.keys(cases).length, "the number of known postings").toBeGreaterThanOrEqual(40);
  const stats = await (await request.get("/api/stats")).json();
  expect(stats.jobs, "jobs the site shows").toBeGreaterThan(0);
});
