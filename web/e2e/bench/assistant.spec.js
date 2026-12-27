// The AI assistant connection ("Connect MCP"), on the bench's known jobs (HIR-1009).
//
// The robot visitor (e2e/mcp-watch.spec.js) checks that every tool on the live site
// answers. This checks that the answers are right, on a copy of the site whose jobs have
// written-down answers (testbench/cases/), and that the connection behaves when misused:
//
//   1. Every tool gives the right answer: each known job as the assistant reads it, the jobs
//      a search returns, the skill counts, related skills, what is rising, profile matching.
//   2. The assistant and the job page say the same about a handful of jobs.
//   3. The address on the Connect page works with a standard assistant client.
//   4. Misuse gets a clear error, not a crash, and the request limit refuses past the count
//      it states, with one server process and with two (as the live site runs).
//   5. No tool can change anything.
//
// A failure names the tool, the question, what it answered and what it should have.
// The right answers come from the cases (assistantTruth.js); a job whose case is marked as
// a known open bug is left out of the counts that bug could change, as in known-jobs.spec.js.
// Does NOT: reach the live site, call a model, or need a key.
import { execFileSync, spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { PLACES } from "../../src/format.js";
import { bench, cases, expect, jobOf, test } from "./bench.js";
import { compare, rowPay, verdict } from "./compare.js";
import {
  jobsFromCases, mentionSets, profileFit, relatedSkills, searchSets, seenFromTool, skillDemand, unwrap,
} from "./assistantTruth.js";
import { isUS, readJobPage } from "./jobPage.js";

const ROOT = resolve(process.cwd(), "..");
const PROTOCOL = "2025-06-18";
const SHOW = 600; // characters of an answer quoted in a failure
const { _about, ...EXAMPLES } = JSON.parse(readFileSync(join(ROOT, "app", "mcp_examples.json"), "utf8"));
const TOOLS = Object.keys(EXAMPLES).sort();
const show = (x) => { const s = typeof x === "string" ? x : String(JSON.stringify(x)); return s.length > SHOW ? `${s.slice(0, SHOW)}…` : s; };
const asked = (tool, args) => `${tool}(${show(args)})`;

// --- a client, as an assistant connects ----------------------------------------------------

// One MCP connection: initialize, say so, then requests. It opens a fresh connection before
// the per-connection request limit would refuse it, as a well-behaved client does.
function connection(origin = bench.site, headers = {}) {
  let id = 0, session = null, used = Infinity;
  async function post(message) {
    const res = await fetch(`${origin}/mcp`, {
      method: "POST",
      headers: { accept: "application/json, text/event-stream", "content-type": "application/json",
                 "mcp-protocol-version": PROTOCOL, ...(session ? { "mcp-session-id": session } : {}), ...headers },
      body: typeof message === "string" ? message : JSON.stringify(message),
    });
    return { status: res.status, headers: res.headers, text: await res.text() };
  }
  async function open() {
    session = null;
    const r = await post({ jsonrpc: "2.0", id: ++id, method: "initialize",
                           params: { protocolVersion: PROTOCOL, capabilities: {}, clientInfo: { name: "bench assistant suite", version: "1" } } });
    if (r.status !== 200) throw new Error(`connecting: HTTP ${r.status}: ${show(r.text)}`);
    session = r.headers.get("mcp-session-id");
    await post({ jsonrpc: "2.0", method: "notifications/initialized", params: {} });
    used = 2;
  }
  async function rpc(method, params) {
    if (used >= 25) await open();
    used += 1;
    const r = await post({ jsonrpc: "2.0", id: ++id, method, params });
    let msg = null;
    try { msg = JSON.parse(r.text); } catch { /* reported below */ }
    return { status: r.status, msg, text: r.text };
  }
  // A tool's answer: { data } or { error }, never a throw, so a test can say what came back.
  async function call(name, args) {
    const r = await rpc("tools/call", { name, arguments: args });
    if (r.status !== 200 || !r.msg) return { error: `HTTP ${r.status}: ${show(r.text)}`, status: r.status };
    if (r.msg.error) return { error: `protocol error: ${show(r.msg.error)}`, status: r.status, protocol: r.msg.error };
    const text = (r.msg.result?.content || []).map((c) => c.text || "").join("\n");
    if (r.msg.result?.isError) return { error: text, status: r.status, refused: true };
    return { data: r.msg.result?.structuredContent, text, status: r.status };
  }
  return { post, rpc, call, open, session: () => session };
}

const mcp = connection();

// A tool's data, or a failure naming the tool, the question and what came back.
async function ask(tool, args, question) {
  const r = await mcp.call(tool, args);
  if (r.error) throw new Error(`${asked(tool, args)}: "${question}" was answered with an error: ${r.error}`);
  if (!r.data) throw new Error(`${asked(tool, args)}: "${question}" was answered with no data: ${show(r.text)}`);
  return r.data;
}

// --- the skill list and what the bench says each job is -----------------------------------

let skillList = null;
async function skills() {
  if (skillList) return skillList;
  const r = await mcp.rpc("resources/read", { uri: "hiring-radar://skills" });
  const list = JSON.parse(r.msg.result.contents[0].text).skills;
  const byName = new Map();
  for (const s of list) for (const n of [s.id, s.display, ...s.aliases]) byName.set(n.toLowerCase(), s.id);
  skillList = {
    displayOf: (id) => list.find((s) => s.id === id)?.display ?? id,
    idOf: (name) => byName.get(name.toLowerCase()) ?? `unknown skill "${name}"`,
    parentsOf: Object.fromEntries(list.map((s) => [s.id, s.parents])),
  };
  return skillList;
}

const placeIsUS = (p) => isUS(p);
const postingOf = (caseId) => readFileSync(join(ROOT, "testbench", "cases", caseId, "posting.txt"), "utf8");
const truth = async () => jobsFromCases(cases, (await skills()).idOf);
const jobs = (answer) => (answer.jobs || []).map((j) => j.id).sort((a, b) => a - b);
// The places whose jobs are all free of known open bugs: there, a count has one right answer.
const sureCities = (known) => PLACES.map((p) => p.name).filter((c) => skillDemand(known, { city: [c] }) && searchSets(known, { city: [c] }).sure.length);

// A search's jobs against the jobs it must return and those it may.
function setProblems(question, got, { sure, maybe }) {
  const missing = sure.filter((id) => !got.includes(id));
  const extra = got.filter((id) => !sure.includes(id) && !maybe.includes(id));
  const out = [];
  if (missing.length) out.push(`${question}: it left out job${missing.length > 1 ? "s" : ""} ${missing.join(", ")}, which should be there`);
  if (extra.length) out.push(`${question}: it returned job${extra.length > 1 ? "s" : ""} ${extra.join(", ")}, which should not be there`);
  return out;
}

// --- 1. every tool gives the right answer --------------------------------------------------

test.describe("1. every tool gives the right answer on the known jobs", () => {
  // The search a job's case puts it in, per place and track, asked once and kept.
  const listed = new Map();
  async function inList(city, track) {
    const key = `${city}|${track}`;
    if (!listed.has(key)) listed.set(key, await ask("search_jobs", { city: [city], family: [track], limit: 50 }, `the open ${track} jobs in ${city}`));
    return listed.get(key);
  }

  for (const [id, c] of Object.entries(cases)) {
    test(`get_job and search_jobs: ${id}`, async () => {
      const { displayOf } = await skills();
      const e = c.expect;
      const job = jobOf(id);
      let seen;
      if (job === null) seen = { state: "never stored" };
      else {
        const r = await mcp.call("get_job", { job_id: job });
        if (r.error && !/no job with id/.test(r.error)) throw new Error(`${asked("get_job", { job_id: job })}: "${c.visitor_sees}" was answered with an error: ${r.error}`);
        seen = seenFromTool(r.data ?? null, displayOf, placeIsUS);
      }
      // The job lists it belongs in, as the assistant's search gives them, with the pay a
      // list row would show. Closed jobs stay in the website's lists but leave the
      // assistant's open-job search (HIR-1240), so check that search_jobs omits them.
      if (e.listed && seen.state === "shown" && e.track) {
        if (c.closes) {
          for (const city of e.cities || seen.cities) {
            const row = (await inList(city, e.track)).jobs.find((j) => j.id === job);
            expect(row, `Asked search_jobs for open ${e.track} jobs in ${city}: closed job ${job} (${id}) should not be listed`).toBeUndefined();
          }
        } else {
          seen.lists = [];
          for (const city of e.cities || seen.cities) {
            const row = (await inList(city, e.track)).jobs.find((j) => j.id === job);
            const pay = row ? rowPay(seenFromTool(row, displayOf, placeIsUS).salary) : null;
            seen.lists.push({ city, track: e.track, listed: Boolean(row), pay, us: isUS(city) });
          }
        }
      }
      const other = e.same_job_as || e.separate_from;
      seen = { ...seen, jobIds: c.job_ids, otherJobIds: other ? cases[other].job_ids : [] };
      const result = verdict(id, c, compare(e, seen));
      if (c.expected_to_fail && result.ok) test.info().annotations.push({ type: "known open bug", description: result.message });
      expect(result.ok, `Asked the assistant for job ${job} (get_job) and searched its lists (search_jobs).\n${result.message.replace(/the site/g, "the assistant")}`).toBe(true);
    });
  }

  test("search_jobs: with no filter, every open known job and nothing else", async () => {
    const known = await truth();
    const args = { limit: 50 };
    const got = await ask("search_jobs", args, "every open job");
    const problems = setProblems(`${asked("search_jobs", args)} "every open job"`, jobs(got), searchSets(known, {}));
    const { sure, maybe } = searchSets(known, {});
    if (got.total < sure.length || got.total > sure.length + maybe.length) problems.push(`total is ${got.total}; it should be ${sure.length}${maybe.length ? ` to ${sure.length + maybe.length}` : ""}`);
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("search_postings: the open jobs whose posting mentions Python, in total and per city", async () => {
    const known = await truth();
    const word = "Python";
    const args = { text: word, limit: 50 };
    const got = await ask("search_postings", args, `the open jobs whose posting mentions ${word}`);
    const sets = mentionSets(known, (j) => j.cases.map(postingOf), word);
    const problems = setProblems(`${asked("search_postings", args)}`, jobs(got), sets);
    if (got.total < sets.sure.length || got.total > sets.sure.length + sets.maybe.length) problems.push(`total is ${got.total}; it should be ${sets.sure.length} to ${sets.sure.length + sets.maybe.length}`);
    for (const city of sureCities(known)) {
      const s = mentionSets(known, (j) => j.cases.map(postingOf), word, { city: [city] });
      if (s.maybe.length) continue;
      const n = got.by_city?.[city] ?? 0;
      if (n !== s.sure.length) problems.push(`by_city says ${n} job${n === 1 ? "" : "s"} in ${city} mention ${word}; it should be ${s.sure.length}`);
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("skill_demand: in each city, how many open jobs require each skill", async () => {
    const known = await truth();
    const cities = sureCities(known);
    expect(cities.length, "cities whose known jobs have no open bug, so skill counts have one right answer").toBeGreaterThanOrEqual(5);
    const problems = [];
    for (const city of cities) {
      const want = skillDemand(known, { city: [city] });
      const args = { city: [city] };
      const got = await ask("skill_demand", args, `which skills ${city} jobs ask for most`);
      const gotSkills = Object.fromEntries(got.skills.map((s) => [s.skill_id, { count: s.count, pct: s.pct }]));
      if (got.total !== want.total || JSON.stringify(sorted(gotSkills)) !== JSON.stringify(sorted(want.skills))) {
        problems.push(`${asked("skill_demand", args)} "which skills ${city} jobs ask for most" answered ${want.total === got.total ? "" : `total ${got.total} and `}${show(gotSkills)}; it should be total ${want.total} and ${show(want.skills)}`);
      }
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("related_skills: what else the open jobs that require Python ask for", async () => {
    const known = await truth();
    const filter = { city: sureCities(known) };
    const want = relatedSkills(known, ["python"], filter);
    const args = { skills: ["python"], city: filter.city };
    const question = "what else jobs that require Python ask for, in the cities with no open bug";
    const got = await ask("related_skills", args, question);
    const problems = [];
    if (got.total !== want.total) problems.push(`total is ${got.total}; it should be ${want.total}`);
    if (got.selected_count !== want.selected_count) problems.push(`selected_count (jobs requiring Python) is ${got.selected_count}; it should be ${want.selected_count}`);
    for (const s of got.skills) {
      const w = want.skills[s.skill_id];
      if (!w) { problems.push(`it lists ${s.skill_id}, which no such job asks for`); continue; }
      if (s.count !== w.count || s.pct !== w.pct || s.base_pct !== w.base_pct) {
        problems.push(`${s.skill_id}: count ${s.count}, pct ${s.pct}, base_pct ${s.base_pct}; it should be count ${w.count}, pct ${w.pct}, base_pct ${w.base_pct}`);
      }
    }
    // The tool's rules: at least 5 of the selected jobs, in at most 75% of all of them, the
    // top 10 by lift. With 10 or fewer such skills, every one of them is listed.
    const eligible = Object.entries(want.skills).filter(([, w]) => w.count >= 5 && w.base_pct <= 75).map(([s]) => s);
    if (eligible.length <= 10) {
      const missing = eligible.filter((s) => !got.skills.some((g) => g.skill_id === s));
      if (missing.length) problems.push(`it leaves out ${missing.join(", ")}, asked for by 5 or more of these jobs`);
    }
    expect(eligible.length, "skills common enough for related_skills to list them: the check needs at least one").toBeGreaterThan(0);
    expect(problems, `${asked("related_skills", args)} "${question}":\n${problems.join("\n")}`).toEqual([]);
  });

  test("rising_skills: nothing rises or falls yet, because every known job was first seen today", async () => {
    const known = await truth();
    const problems = [];
    for (const args of [{}, { city: ["Berlin"] }]) {
      const got = await ask("rising_skills", args, "which skills are rising");
      const where = `${asked("rising_skills", args)} "which skills are rising"`;
      if (got.status !== "not_enough_data") problems.push(`${where}: status is ${got.status}; it should be not_enough_data, as no job was open before today`);
      if ((got.risers || []).length || (got.fallers || []).length) problems.push(`${where}: it lists risers ${show(got.risers)} and fallers ${show(got.fallers)}; there should be none`);
      if (got.previous?.open_jobs) problems.push(`${where}: ${got.previous.open_jobs} jobs open in the previous period; it should be 0`);
      if (args.city) {
        const { sure, maybe } = searchSets(known, { city: args.city });
        const n = got.current?.open_jobs;
        if (n < sure.length || n > sure.length + maybe.length) problems.push(`${where}: ${n} jobs open now in Berlin; it should be ${sure.length}${maybe.length ? ` to ${sure.length + maybe.length}` : ""}`);
      }
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("match_profile: a Python and SQL profile gets each job's covered and total right, best fit first", async () => {
    const known = await truth();
    const { parentsOf } = await skills();
    const filter = { city: sureCities(known) };
    const profile = ["python", "sql"];
    const want = profileFit(known, profile, parentsOf, filter);
    const args = { skills: profile, city: filter.city, limit: 50 };
    const question = "which jobs fit someone who knows Python and SQL";
    const got = await ask("match_profile", args, question);
    const problems = [];
    if (got.ranked !== Object.keys(want).length) problems.push(`ranked is ${got.ranked}; it should be ${Object.keys(want).length}`);
    const ids = got.jobs.map((j) => j.id);
    const missing = Object.keys(want).map(Number).filter((id) => !ids.includes(id));
    if (missing.length) problems.push(`it leaves out jobs ${missing.join(", ")}`);
    for (const j of got.jobs) {
      const w = want[j.id];
      if (!w) { problems.push(`it ranks job ${j.id}, which is not in these cities`); continue; }
      if (j.covered !== w.covered || j.total !== w.total) problems.push(`job ${j.id} (${unwrap(j.title)}): covered ${j.covered} of ${j.total}; it should be ${w.covered} of ${w.total}`);
    }
    const shown = got.jobs.map((j) => (j.score == null ? -1 : Math.round(100 * j.score)));
    if (shown.some((s, i) => i && s > shown[i - 1])) problems.push(`the jobs are not best fit first: scores ${shown.join(", ")}`);
    expect(problems, `${asked("match_profile", args)} "${question}":\n${problems.join("\n")}`).toEqual([]);
  });
});

const sorted = (o) => Object.fromEntries(Object.entries(o).sort(([a], [b]) => a.localeCompare(b)));

// --- 2. the assistant and the job page say the same ----------------------------------------

test.describe("2. the assistant and the job page say the same", () => {
  // A handful with something to get wrong: pay in two cities, two German cities with German
  // a plus, skills on both sides, a senior US job with pay, hourly pay, a junior role.
  const HANDFUL = ["multi-city-job-keeps-its-salary", "job-in-two-german-cities", "skills-required-and-nice-to-have",
                   "salary-stated-range-us", "salary-real-hourly-contract", "junior-role-with-degree"];
  const FIELDS = ["title", "company", "cities", "salary", "seniority", "language", "required", "nice_to_have"];
  for (const id of HANDFUL) {
    test(`${id}: title, employer, cities, pay and skills agree`, async ({ page, problems }) => {
      expect(cases[id], `the bench has no case named ${id}`).toBeTruthy();
      const job = jobOf(id);
      const { displayOf } = await skills();
      const site = await readJobPage(page, job);
      const assistant = seenFromTool(await ask("get_job", { job_id: job }, `the details of job ${job}`), displayOf, placeIsUS);
      const differ = [];
      for (const f of FIELDS) {
        let a = assistant[f], s = site[f];
        // Only the US job page shows a salary box and only Europe shows a language box: what
        // the page has no box for is not compared.
        if (f === "language" && site.language == null) continue;
        if (Array.isArray(a)) { a = [...a].sort(); s = [...(s || [])].sort(); }
        if (JSON.stringify(a) !== JSON.stringify(s)) differ.push(`${f}: the assistant says ${show(a)}, the job page shows ${show(s)}`);
      }
      expect(differ, `Job ${job} (${id}), asked as get_job(${job}) and opened at /jobs/${job}:\n${differ.join("\n")}`).toEqual([]);
    });
  }
});

// --- 3. connecting --------------------------------------------------------------------------

test.describe("3. connecting", () => {
  test("the Connect page's address works with a standard assistant client: it lists the tools and answers a first request", async ({ page, problems }) => {
    await page.goto("/connect");
    const shown = [...new Set((await page.locator(".connect-url code").allTextContents()).map((s) => s.trim()))];
    expect(shown.length, `the Connect page shows one address to paste; it shows ${show(shown)}`).toBe(1);
    const address = new URL(shown[0]);
    const install = await page.locator('a[href*="connectorUrl="]').first().getAttribute("href");
    expect(new URL(install).searchParams.get("connectorUrl"), "the Claude install link carries the same address").toBe(shown[0]);

    // The same path on the bench: the page names the live address, which the bench stands in for.
    const target = `${bench.site}${address.pathname}`;
    const out = execFileSync("uv", ["run", "--quiet", "python", "-m", "testbench.assistant", "connect", target],
                             { cwd: ROOT, encoding: "utf8", timeout: 120_000 }).trim().split("\n").pop();
    const r = JSON.parse(out);
    expect(r.error, `the official MCP client could not use ${target}: ${r.error}`).toBeUndefined();
    expect(r.server, "the server says who it is").toBe("hiring-radar");
    expect(r.tools, `the tools listed to the client at ${target}`).toEqual(TOOLS);
    expect(r.first.is_error, `the first request, search_jobs({limit: 1}), was answered with an error: ${r.first.text}`).toBe(false);
    expect(r.first.data?.total, `the first request's answer: ${show(r.first.data)}`).toBeGreaterThan(0);
    expect(r.first.data?.jobs?.[0]?.id, `the first request's answer: ${show(r.first.data)}`).toBeTruthy();
  });
});

// --- 4. misuse -------------------------------------------------------------------------------

const LONG = "word ".repeat(2_000); // 10,000 characters (10x MAX_TEXT, under the 64 KB /mcp cap)
const OVERSIZED = "word ".repeat(20_000); // 100,000 characters (over the 64 KB /mcp cap)

test.describe("4. misuse gets a clear error, not a crash", () => {
  // Each: the tool, its arguments, what the person was trying, and what the error must say.
  const BAD = [
    ["search_jobs", { city: ["Atlantis"] }, "jobs in a city we do not cover", /Atlantis[\s\S]*Berlin|Berlin[\s\S]*Atlantis/],
    ["skill_demand", { city: [""] }, "skills in a city with no name", /Input should be 'Berlin'/],
    ["search_jobs", { limit: 100_000 }, "a hundred thousand jobs at once", /limit must be between 1 and 50/],
    ["search_postings", { text: "Python", limit: 100_000 }, "a hundred thousand postings at once", /limit must be between 0 and 50/],
    ["match_profile", { skills: ["python"], limit: 100_000 }, "a hundred thousand matches", /limit must be between 1 and 50/],
    ["search_jobs", { offset: 1e30 }, "the jobs after the first 10^30", /offset/],
    ["get_job", { job_id: 1e21 }, "a job with an enormous id", /job_id/],
    ["get_job", { job_id: 999_999 }, "a job that does not exist", /no job with id 999999/],
    ["get_job", { job_id: "abc" }, "a job id that is not a number", /valid integer/],
    ["get_job", {}, "a job without saying which", /Field required/],
    ["search_postings", { text: "" }, "postings that mention nothing", /text must name at least one word/],
    ["search_jobs", { text: "&" }, "postings that mention only a symbol", /text must name at least one word/],
    ["related_skills", { skills: [] }, "what goes with no skill", /skills must name at least one skill/],
    ["match_profile", { skills: [] }, "jobs for a profile with no skills", /skills must name at least one skill/],
    ["match_profile", { skills: ["notaskill"] }, "jobs for a skill we do not track", /unknown skill 'notaskill'/],
    ["match_profile", { skills: ["python"], since: "yesterday" }, "jobs since a date that is not a date", /since must be an ISO date/],
    ["search_jobs", { text: LONG }, "postings that mention a 10,000-character text", /text must be at most \d+ characters/],
    ["search_postings", { text: LONG }, "count postings that mention a 10,000-character text", /text must be at most \d+ characters/],
    ["no_such_tool", {}, "a tool that does not exist", /Unknown tool/],
  ];
  for (const [tool, args, question, says] of BAD) {
    test(`${tool}: ${question}`, async () => {
      const started = Date.now();
      const r = await mcp.call(tool, args);
      const where = `${asked(tool, args)} "${question}"`;
      expect(r.status, `${where} got HTTP ${r.status}: ${show(r.error || r.text)}`).toBeLessThan(500);
      expect(r.data, `${where} should be refused with a clear error; it answered ${show(r.data)}`).toBeUndefined();
      expect(r.error, `${where}: the error should match ${says}; it said: ${r.error}`).toMatch(says);
      expect(r.error, `${where}: the error leaks the server's insides: ${r.error}`).not.toMatch(/Traceback|File "\/|sqlite3\./);
      expect(Date.now() - started, `${where} took ${Date.now() - started} ms to refuse`).toBeLessThan(5_000);
    });
  }

  test("a long company or title search gets an answer, not a crash", async () => {
    const args = { company_or_title: LONG, limit: 1 };
    const r = await mcp.call("search_jobs", args);
    expect(r.status, `${asked("search_jobs", args)}: HTTP ${r.status}`).toBeLessThan(500);
    expect(r.data ?? r.error, `${asked("search_jobs", args)} answered nothing`).toBeTruthy();
  });

  test("a request body over 64 KB is refused with HTTP 413, not 502", async () => {
    const r = await mcp.call("search_jobs", { text: OVERSIZED });
    expect(r.status, `100 KB /mcp POST got HTTP ${r.status}: ${show(r.error || r.text)}`).toBe(413);
  });

  test("broken requests get a clear protocol error, not a crash", async () => {
    const raw = connection();
    const notJson = await raw.post("{not json");
    expect(notJson.status, `a request that is not JSON: HTTP ${notJson.status} ${show(notJson.text)}`).toBe(400);
    expect(notJson.text, "a request that is not JSON").toMatch(/Parse error/);
    const unknown = await raw.rpc("no/such/method", {});
    expect(unknown.msg?.error?.message, `a method that does not exist: ${show(unknown.text)}`).toMatch(/Method not found/);
    const listen = await fetch(`${bench.site}/mcp`);
    expect(listen.status, "asking to listen (GET), which the server does not offer").toBe(405);
    // Still answering after all of the above.
    const after = await ask("search_jobs", { limit: 1 }, "one open job, after the broken requests");
    expect(after.total, "jobs after the broken requests").toBeGreaterThan(0);
  });

  // The request limit. Asked of the app directly, as the web server forwards a visitor, each
  // test from its own made-up visitor address: the suite's other requests do not count
  // against it, and the address limit (300 at once) is far above what is sent here.
  const LIMIT_PROBE = 45; // more than the per-connection allowance the server states
  async function overTheLimit(origins, address) {
    const headers = { "x-forwarded-for": address };
    const first = connection(origins[0], headers);
    await first.open(); // two requests: initialize and the "initialized" notice
    const session = first.session();
    const start = Date.now();
    const sends = Array.from({ length: LIMIT_PROBE }, (_, i) => fetch(`${origins[i % origins.length]}/mcp`, {
      method: "POST",
      headers: { accept: "application/json, text/event-stream", "content-type": "application/json", "mcp-protocol-version": PROTOCOL,
                 "mcp-session-id": session || "", ...headers },
      body: JSON.stringify({ jsonrpc: "2.0", id: i + 1, method: "tools/list", params: {} }),
    }).then(async (r) => ({ status: r.status, retry: r.headers.get("retry-after"), text: await r.text() })));
    const answers = await Promise.all(sends);
    const seconds = (Date.now() - start) / 1000;
    const refused = answers.filter((a) => a.status === 429);
    // The two requests before the burst count too.
    const allowed = 2 + answers.filter((a) => a.status === 200).length;
    return { session, answers, refused, allowed, seconds };
  }
  function checkLimit({ session, answers, refused, allowed, seconds }, how) {
    expect(session, `${how}: the server gave the connection no id`).toBeTruthy();
    const other = answers.filter((a) => a.status !== 200 && a.status !== 429);
    expect(other.map((a) => `HTTP ${a.status}: ${show(a.text)}`), `${how}: requests that were neither answered nor refused`).toEqual([]);
    expect(refused.length, `${how}: ${2 + LIMIT_PROBE} requests on one connection, none refused`).toBeGreaterThan(0);
    const said = JSON.parse(refused[0].text);
    const stated = Number(/up to (\d+) requests/.exec(said.error?.message || "")?.[1]);
    expect(said.error?.message, "the refusal names the limit").toMatch(/request limit for this connection is used up/);
    expect(Number(refused[0].retry), "the refusal says when to try again").toBeGreaterThan(0);
    // The allowance refills at about one a second, so a burst that took t seconds may get t more.
    const most = stated + Math.ceil(seconds);
    expect(allowed >= stated && allowed <= most,
      `${how}: the server states a limit of ${stated} requests at once, but answered ${allowed} of ${2 + LIMIT_PROBE} ` +
      `sent within ${seconds.toFixed(1)} s; it should answer ${stated}${most > stated ? ` to ${most}` : ""}`).toBe(true);
  }

  test("the request limit refuses a connection's requests past the count it states", async () => {
    checkLimit(await overTheLimit([bench.app], "203.0.113.11"), "one server process");
  });

  test("with two server processes, as on the live site, the request limit is counted once", async () => {
    // A second process of the real app on the same database, as the live server runs two
    // (deploy/hiring-radar.service). Requests alternate between the two. Before HIR-933 each
    // process kept its own count and a visitor got about twice the allowance.
    const port = Number(new URL(bench.app).port) + 1;
    const blank = Object.fromEntries(["LANGSMITH_API_KEY", "SENTRY_DSN", "SENTRY_HOOK_SECRET", "RESEND_API_KEY",
      "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "JSEARCH_API_KEY",
      "BRAVE_API_KEY", "OPENAI_API_KEY"].map((k) => [k, ""])); // as testbench/serve.py blanks them
    const second = spawn("uv", ["run", "--quiet", "python", "-m", "app", "serve", "--host", "127.0.0.1", "--port", String(port)], {
      cwd: ROOT, detached: true, stdio: "ignore",
      env: { ...process.env, ...blank, HIRING_RADAR_DB: bench.database, ANTHROPIC_API_KEY: "bench-not-a-real-key", HIRING_RADAR_HASH_SECRET: "bench-only-hash-secret" },
    });
    try {
      const origin = `http://127.0.0.1:${port}`;
      await expect.poll(async () => { try { return (await fetch(`${origin}/api/stats`)).status; } catch { return 0; } },
                        { timeout: 90_000, message: "the second server process did not start" }).toBe(200);
      checkLimit(await overTheLimit([bench.app, origin], "203.0.113.22"),
                 "two server processes (if each counted on its own, a connection would get about twice the allowance)");
    } finally {
      try { process.kill(-second.pid, "SIGTERM"); } catch { /* already gone */ }
    }
  });
});

// --- 5. read-only ---------------------------------------------------------------------------

test.describe("5. read-only", () => {
  test("every tool says it is read-only, and calling every one of them changes nothing stored", async () => {
    const listedTools = (await mcp.rpc("tools/list", {})).msg.result.tools;
    const notReadOnly = listedTools.filter((t) => t.annotations?.readOnlyHint !== true || t.annotations?.destructiveHint !== false);
    expect(notReadOnly.map((t) => `${t.name}: ${show(t.annotations)}`), "tools that do not say they are read-only").toEqual([]);

    const fingerprint = () => JSON.parse(execFileSync("uv", ["run", "--quiet", "python", "-m", "testbench.assistant", "fingerprint", bench.database],
                                                      { cwd: ROOT, encoding: "utf8", timeout: 120_000 }).trim().split("\n").pop());
    const before = fingerprint();
    expect(before.error, `reading the bench database: ${before.error}`).toBeUndefined();
    // Every tool, with its example and with quotes and comment marks a careless or hostile
    // caller might send. The fingerprint is what proves nothing changed.
    const hostile = "x' OR '1'='1\"); --";
    const calls = [
      ...Object.entries(EXAMPLES).filter(([, ex]) => !Object.values(ex.arguments).some((v) => v && typeof v === "object" && "from" in v)).map(([name, ex]) => [name, ex.arguments]),
      ["get_job", { job_id: jobOf("multi-city-job-keeps-its-salary") }],
      ["search_jobs", { text: hostile, company_or_title: hostile }],
      ["search_postings", { text: hostile }],
      ["skill_demand", {}],
      ["related_skills", { skills: [hostile] }],
      ["rising_skills", {}],
      ["match_profile", { skills: ["python"], since: hostile }],
    ];
    const called = new Set(calls.map(([n]) => n));
    expect(TOOLS.filter((t) => !called.has(t)), "tools this check does not call").toEqual([]);
    for (const [name, args] of calls) {
      const r = await mcp.call(name, args);
      expect(r.status, `${asked(name, args)}: HTTP ${r.status}`).toBeLessThan(500);
    }
    // Writes from the usage log happen after the answer, off the tools' own connection: they
    // are left out of the fingerprint, so anything else that changed came from a tool.
    const after = fingerprint();
    const changed = Object.keys({ ...before, ...after }).filter((t) => before[t] !== after[t]);
    expect(changed, `after calling every tool, these stored tables changed: ${changed.join(", ")}`).toEqual([]);
  });
});
