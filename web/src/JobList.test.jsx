// The job list's sort and what it leaves out.
//
// HIR-391's two pure functions (recentJobs, then rankJobs) are still tested here on their
// own, with "today" pinned to that ticket's 20 Nov. Since HIR-604 the list itself opens on
// Best match with a profile and Newest without (docs/city-page-ux-spec.md §8), orders by
// the spec's rule (profile.js orderByMatch) and no longer drops jobs older than 30 days:
// the feed is the window. Those are read off the list's first paint, rendered the way
// App.test.jsx does (no jsdom: effects do not run, so nothing is fetched and the list has
// no rows), and off bestMatchList.
//
// Does NOT cover: the Saved view's ranking, tested in saved.test.js; or the line under
// the list in a browser, which the PR screenshots show.
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import JobList, { Detail, Row, bestMatchList } from "./JobList.jsx";
import { sortJobs } from "./saved.js";
import { EMPTY, FIT_DAYS, fit, orderByMatch, rankJobs, recentJobs } from "./profile.js";

const NOW = Date.parse("2026-11-20T12:00:00+00:00");
const me = { ...EMPTY, seniority: "mid", skills: ["python", "rag"] };
const job = (id, first_seen, o = {}) => ({
  id, title: "AI Engineer", first_seen, required_skills: [], nice_skills: [], german: null, production: null,
  degree: null, degree_requirement: null, degree_or_equivalent: false, seniority: null,
  last_seen: "2026-11-20T06:00:00+00:00", ...o,   // still listed this morning, unless a test says not
});
const ids = (jobs) => jobs.map((j) => j.id);
// What the list does when Best fit is chosen: drop the old jobs, then rank the rest.
const bestFit = (profile, jobs) => rankJobs(profile, recentJobs(jobs, NOW));

describe("Best fit only ranks recent jobs", () => {
  it("the limit is 30 days", () => {
    expect(FIT_DAYS).toBe(30);
  });

  // The ticket's table, today = 20 Nov.
  it.each([
    ["19 Nov (yesterday)", "2026-11-19T07:03:12+00:00", true],
    ["22 Oct (29 days ago)", "2026-10-22T07:03:12+00:00", true],
    ["20 Oct (31 days ago)", "2026-10-20T07:03:12+00:00", false],
    ["1 Sep", "2026-09-01T07:03:12+00:00", false],
  ])("a job first seen %s: in Best fit = %s", (_label, firstSeen, kept) => {
    expect(ids(bestFit(me, [job(1, firstSeen)]))).toEqual(kept ? [1] : []);
  });

  it("gives an empty list, not an error, when none of the jobs are recent", () => {
    expect(bestFit(me, [job(1, "2026-09-01T07:03:12+00:00"), job(2, "2026-10-01T07:03:12+00:00")])).toEqual([]);
    expect(bestFit(me, [])).toEqual([]);
  });

  it("keeps a job first seen exactly 30 days ago and drops it a moment later", () => {
    const edge = job(1, "2026-10-21T12:00:00+00:00");
    expect(ids(recentJobs([edge], NOW))).toEqual([1]);
    expect(ids(recentJobs([edge], NOW + 1))).toEqual([]);
  });

  it("leaves out a job whose date is missing or unreadable", () => {
    expect(recentJobs([job(1, null), job(2, "not a date"), job(3, undefined)], NOW)).toEqual([]);
  });

  it("an old perfect match no longer tops the list; the recent jobs keep their ranking", () => {
    const oldPerfect = job(1, "2026-10-01T00:00:00+00:00", { required_skills: ["python", "rag", "sql", "docker"] });
    const recentWeak = job(2, "2026-11-18T00:00:00+00:00", { required_skills: ["rust", "go", "java", "scala"] });
    const recentGood = job(3, "2026-11-10T00:00:00+00:00", { required_skills: ["python", "rag", "rust", "go"] });
    const all = [recentWeak, recentGood, oldPerfect];
    const full = { ...me, skills: ["python", "rag", "sql", "docker"] };
    expect(ids(rankJobs(full, all))[0]).toBe(1);          // without the age rule it wins
    expect(ids(bestFit(full, all))).toEqual([3, 2]);      // with it, it is gone
    // Same order the ranking alone gives the two recent jobs: the ranking did not change.
    expect(ids(bestFit(full, all))).toEqual(ids(rankJobs(full, [recentWeak, recentGood])));
  });

  it("returns a new list and leaves the one it was given untouched", () => {
    const jobs = [job(1, "2026-11-19T00:00:00+00:00"), job(2, "2026-09-01T00:00:00+00:00")];
    const before = [...jobs];
    const out = recentJobs(jobs, NOW);
    expect(out).not.toBe(jobs);
    expect(jobs).toEqual(before);
  });

  it("counts back from the present when no day is given", () => {
    const yesterday = new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString();
    const longAgo = new Date(Date.now() - 45 * 24 * 60 * 60 * 1000).toISOString();
    expect(ids(recentJobs([job(1, yesterday), job(2, longAgo)]))).toEqual([1]);
  });

  it("takes another number of days when asked, so the rule is not baked into the function", () => {
    const jobs = [job(1, "2026-11-19T00:00:00+00:00"), job(2, "2026-10-22T00:00:00+00:00")];
    expect(ids(recentJobs(jobs, NOW, 14))).toEqual([1]);
  });
});

describe("the job list's starting sort", () => {
  const filters = { query: "", cities: [], skillIds: [], window: "open" };
  const paint = (profile) => renderToStaticMarkup(<JobList filters={filters} setFilters={() => {}} profile={profile} taxonomy={{}} />);
  const sortMenu = (html) => html.match(/<select id="sort"[^>]*>(.*?)<\/select>/s)[1];
  const selected = (menu) => menu.match(/<option[^>]*\bselected=""[^>]*>(.*?)<\/option>/s)[1];

  it("is Best match for someone with a profile (spec §8)", () => {
    expect(selected(sortMenu(paint(me)))).toBe("Best match");
  });

  it("names the sorts plainly, with no window in a label (spec §8a)", () => {
    const menu = sortMenu(paint(me));
    expect(menu).toContain('<option value="match" selected="">Best match</option>');
    expect(menu).toContain('<option value="newest">Newest</option>');
    expect(menu).not.toContain("last 30 days");
    expect(menu).not.toContain("Best fit");
  });

  it("no profile: Newest, and no Best match in the menu", () => {
    const menu = sortMenu(paint(null));
    expect(selected(menu)).toBe("Newest");
    expect(menu).not.toContain("Best match");
    expect(menu.match(/<option/g)).toHaveLength(4);
  });

  it("no profile: the list is handed back as it came, never ranked or trimmed", () => {
    const old = [job(1, "2026-09-01T00:00:00+00:00")];
    expect(rankJobs(null, old)).toBe(old);
    expect(orderByMatch(null, old)).toBe(old);
  });
});

// HIR-604, spec §8a: Best match is match descending, ties newest first; a hard ask the
// profile fails does not move a row; jobs with no pill go last, newest first.
describe("Best match's order", () => {
  const at = (id, day, o) => job(id, `2026-11-${day}T08:00:00+00:00`, { read: true, ...o });
  it("is match descending, then newest", () => {
    const full = at(1, "10", { required_skills: ["python", "rag", "sql", "docker"] });      // 50%
    const half = at(2, "12", { required_skills: ["python", "rag", "sql", "docker"] });      // 50%, newer
    const best = at(3, "01", { required_skills: ["python", "rag", "sql", "docker", "go"] }); // 60%
    const top = at(4, "02", { required_skills: ["python", "rag", "go", "java"] });          // 50%
    const me2 = { ...me, skills: ["python", "rag", "sql"] };                                // 75% of job 1 and 2
    expect(ids(orderByMatch(me2, [best, full, top, half]))).toEqual([2, 1, 3, 4]);
  });

  it("does not pull a flagged row out of order: a German-required 93% sits above an unflagged 73%", () => {
    const german = at(1, "01", { required_skills: ["python", "rag", "sql", "docker"], german: "required" });
    const plain = at(2, "19", { required_skills: ["python", "rag", "go", "java"] });
    const me2 = { ...me, skills: ["python", "rag", "sql"] };
    expect(ids(orderByMatch(me2, [plain, german]))).toEqual([1, 2]);
    expect(ids(rankJobs(me2, [plain, german]))).toEqual([2, 1]);   // the old ranking demoted it
  });

  it("puts the jobs with no pill last, newest first: nothing covered, nothing required, not read yet", () => {
    const none = at(1, "18", { required_skills: ["go", "java", "rust", "scala"] });
    const unknown = at(2, "19", { required_skills: [] });
    const unread = at(3, "17", { required_skills: ["python", "rag", "sql", "docker"], read: false });
    const weak = at(4, "01", { required_skills: ["python", "go", "java", "rust"] });
    expect(ids(orderByMatch(me, [none, unread, weak, unknown]))).toEqual([4, 2, 1, 3]);
  });

  it("no longer leaves out a job first seen more than 30 days ago (the feed is the window)", () => {
    const old = job(1, "2026-09-01T00:00:00+00:00", { required_skills: ["python", "rag", "sql", "docker"], read: true });
    const out = bestMatchList(me, [old], null, NOW);
    expect(ids(out.ranked)).toEqual([1]);
  });
});

// HIR-486: a posting stored but not read by the model yet (`read: false` from the API).
// Its skills and hard asks are unknown, not absent: the row and the job page say "not read
// yet" instead of an empty skill list, and Best fit leaves it out rather than ranking it
// among the jobs nothing rules out.
describe("a posting the model has not read yet", () => {
  const unread = job(7, "2026-11-20T08:00:00+00:00", { company: "Acme", status: "open", repost_count: 0, read: false,
    last_seen: "2026-11-20T08:00:00+00:00", sources: [{ source: "greenhouse", url: "https://example.com/7", first_seen: "2026-11-20T08:00:00+00:00" }],
    skills: [], proposed: [] });
  const readGood = job(8, "2026-11-19T08:00:00+00:00", { required_skills: ["python", "rag", "sql", "docker"], read: true });
  const readWeak = job(9, "2026-11-18T08:00:00+00:00", { required_skills: ["rust", "go", "java", "scala"], read: true });
  const row = (j) => renderToStaticMarkup(<Row job={j} open={false} onToggle={() => {}} profile={me} taxonomy={{}}
    saved={false} onSave={() => {}} getView={() => ({})} />);

  it("is marked in the job list, with no match pill; a read job is not", () => {
    expect(row(unread)).toContain("not read yet</span>");
    expect(row(unread)).not.toContain('class="fit');
    expect(row({ ...unread, read: true })).not.toContain("not read yet");
    expect(row({ ...unread, read: undefined })).not.toContain("not read yet");   // older response: read
  });

  it("the job page and the opened row say it is not read, not that it asks for nothing", () => {
    const page = renderToStaticMarkup(<Detail job={unread} d={unread} profile={me} taxonomy={{}} cov={fit(me, unread)} />);
    expect(page).toContain("<b>Not read yet.</b>");
    expect(page).toContain("unknown, not missing");
    expect(page).not.toContain("none extracted");
    expect(page).not.toContain("Required · 0");
  });

  it("Best match puts it among the jobs with no pill, at the end, rather than leaving it out (spec §8a)", () => {
    // readWeak covers nothing, so it has no pill either; the two no-pill jobs go newest first.
    const out = bestMatchList(me, [unread, readGood, readWeak], null, NOW);
    expect(ids(out.ranked)).toEqual([8, 7, 9]);
  });

  // HIR-788 undoes HIR-569: the list hides no job as closed, under Best match either.
  it("Best match keeps a job not seen listed for over a week", () => {
    const stale = job(11, "2026-11-12T08:00:00+00:00", { required_skills: ["python", "rag"], read: true, last_seen: "2026-11-12T08:00:00+00:00" });
    const live = job(12, "2026-11-14T08:00:00+00:00", { required_skills: ["python", "rag"], read: true, last_seen: "2026-11-14T08:00:00+00:00" });
    const out = bestMatchList(me, [stale, live], null, NOW);
    expect(ids(out.ranked)).toEqual([12, 11]);                    // both listed, newest first on a tie
    expect(out.recent).toBe(2);
  });

  it("without the rule it would sit above a read job that asks for German", () => {
    const german = job(10, "2026-11-19T08:00:00+00:00", { required_skills: ["python"], german: "required", read: true });
    expect(ids(rankJobs(me, [german, unread]))).toEqual([7, 10]);   // the bug
    expect(ids(bestMatchList(me, [german, unread], null, NOW).ranked)).toEqual([10, 7]);
  });

  it("in the Saved view it stays, below every read job", () => {
    // ...that has a pill; readWeak covers nothing, so it has none and the two go newest first.
    expect(sortJobs([unread, readWeak, readGood], "fit", me).map((j) => j.id)).toEqual([8, 7, 9]);
    const readSome = job(13, "2026-11-18T08:00:00+00:00", { required_skills: ["python", "go", "java", "rust"], read: true });
    expect(sortJobs([unread, readSome, readGood], "fit", me).map((j) => j.id)).toEqual([8, 13, 7]);
  });
});

// HIR-542: a detail request the API did not answer (a 502 while it restarted) left the
// opened row on "Loading…" for good, since nothing caught the failure. The failed state
// is passed in, as Row keeps it, and what is checked is what the row then says.
describe("an opened row whose detail request failed", () => {
  const j = job(11, "2026-11-20T08:00:00+00:00", { company: "Acme" });
  it("says so and offers a retry instead of loading forever", () => {
    const html = renderToStaticMarkup(<Detail job={j} d={null} failed profile={me} taxonomy={{}} cov={null} />);
    expect(html).toContain("Couldn&#x27;t load this job.");
    expect(html).toContain(">Try again</button>");
    expect(html).not.toContain("Loading…");
  });
  it("still shows Loading… with a layout-matching skeleton while the request is in flight", () => {
    const html = renderToStaticMarkup(<Detail job={j} d={null} failed={false} profile={me} taxonomy={{}} cov={null} />);
    expect(html).toContain("Loading…");
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain('class="facts"');
    expect(html).toContain('class="skel"');
    expect(html).not.toContain("Try again");
  });
});

// HIR-675: on a phone the search box shared its row with the buttons, and its hint was cut
// to "Search company or ti" at 320px. It now takes a full-width row of its own there; the
// desktop row (search and Saved side by side) is untouched.
describe("the job search box on a phone", () => {
  const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
  const at = css.indexOf("@media (max-width: 720px)");
  const phone = css.slice(at);
  const desktop = css.slice(0, at);
  it("gets a row of its own, with Saved wrapping under it", () => {
    expect(phone).toMatch(/\.list-tools\s*\{\s*flex-wrap:\s*wrap;\s*\}/);
    expect(phone).toMatch(/\.list-tools \.search\s*\{\s*flex:\s*1 1 100%;\s*\}/);
  });
  it("leaves the desktop row as it was", () => {
    expect(desktop).toMatch(/\.list-tools\s*\{\s*display:\s*flex;\s*align-items:\s*center;\s*gap:\s*10px;\s*\}/);
    expect(desktop).not.toMatch(/\.list-tools[^{]*\{[^}]*flex-wrap/);
  });
  it("uses background tint without a left stripe on .row.open and a full border on .field.ask (HIR-1294)", () => {
    expect(desktop).toMatch(/\.row\.open\s*\{\s*background:\s*var\(--selected\);\s*\}/);
    expect(desktop).not.toMatch(/\.field\.ask\s*\{[^}]*border-left:/);
    expect(desktop).toMatch(/\.field\.ask\s*\{[^}]*border:\s*1px solid var\(--line-strong\)/);
  });
});
