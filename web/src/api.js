// Thin fetch layer over the FastAPI routes. Every function returns parsed JSON or throws
// an Error whose message is the server's `detail` when there is one.

// A read the server answered "busy, try again" (503 with Retry-After, HIR-801) is asked once
// more after that wait, at most BUSY_WAIT_MAX_MS, so a spike costs a visitor a second rather
// than an error. Writes are never refused as busy, so never repeated here. The archived-jobs
// check is a read sent as a POST, and the server counts it as one (HIR-972), so it is asked
// again too: otherwise a busy answer would leave archived jobs in the list's count.
export const BUSY_WAIT_MAX_MS = 2000;
const POST_READS = ["/api/jobs/matching", "/api/jobs/by-ids"];
const isRead = (path, init) =>
  !init || !init.method || init.method === "GET" || POST_READS.includes(path.split("?")[0]);
const busyWait = (r) => {
  const s = Number(r.headers?.get?.("retry-after"));
  return Math.min(BUSY_WAIT_MAX_MS, Number.isFinite(s) && s >= 0 ? s * 1000 : 1000) * (0.5 + Math.random() / 2);
};

export async function call(path, init, sleep = (ms) => new Promise((res) => setTimeout(res, ms))) {
  let r = await fetch(path, init);
  if (r.status === 503 && isRead(path, init)) {
    await sleep(busyWait(r));
    r = await fetch(path, init);
  }
  const body = await r.json().catch(() => null);
  if (!r.ok) {
    const err = new Error((body && body.detail) || `${r.status} ${r.statusText}`);
    err.status = r.status;   // 401: the web server wants the password (a flag, HIR-519)
    throw err;
  }
  return body;
}

// Run `fn` and retry it after `waits` milliseconds each time it throws, for the few seconds
// a deploy restarts the server. A 4xx is the request's own fault and is not retried.
export async function withRetry(fn, waits = [1000, 3000], sleep = (ms) => new Promise((r) => setTimeout(r, ms))) {
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= waits.length || (e.status >= 400 && e.status < 500)) throw e;
      await sleep(waits[i]);
    }
  }
}

function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => u.append(k, x));
    else u.set(k, v);
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

export const filterParams = (f) => ({
  // `cities` is sent as given: the chart's filters hold [] in compare mode (every city in
  // one request), while the job list and related panel pass the compared cities (HIR-196).
  city: f.cities,
  seniority: f.seniorities,
  family: f.families,
  requirement: f.requirement,
  window: f.window,
  german: f.german,
  production: f.production,
  degree: f.degree,
});

// The job list's own filters as a query string: what /api/jobs reads besides the page, and
// what the list's archived-jobs question reads (jobsMatching, HIR-788).
export const listQuery = (f) => qs({ ...filterParams(f), skill: f.skillIds, q: f.query, text: f.text });

// The exact addresses of the chart's and the related-skills panel's requests (HIR-873):
// App.jsx re-asks only when one of these changes, so a filter they never send (the job
// search, the posting words, and for the chart the selected skills) asks for nothing.
export const skillsUrl = (f) => `/api/skills${qs(filterParams(f))}`;
export const relatedUrl = (f) => `/api/skills/related${qs({ ...filterParams(f), skill: f.skillIds })}`;

export const api = {
  stats: () => call("/api/stats"),
  taxonomy: () => call("/api/taxonomy"),
  skills: (f) => call(skillsUrl(f)),
  // The tree reports both the required and the mentioned share of every skill and always
  // maps the whole market, so `requirement` and the skill selection are left off the
  // request rather than sent and ignored (app/skill_tree.py says the same).
  skillTree: (f) => call(`/api/skills/tree${qs({ ...filterParams(f), requirement: null })}`),
  relatedSkills: (f) => call(relatedUrl(f)),
  // The profile drawer's suggested skills (HIR-672): the pool and its pair counts, never the
  // profile; suggest.js ranks them in the browser.
  skillsTogether: (f) => call(`/api/skills/together${qs(filterParams(f))}`),
  // What's rising reads place and family only, so nothing else is sent (HIR-232).
  risingSkills: (f) => call(`/api/skills/rising${qs({ city: f.cities, family: f.families })}`),
  // The city page's filter menus (HIR-671): "N of M jobs" and the count beside each option.
  jobCounts: (f) => call(`/api/jobs/counts${qs({ ...filterParams(f), skill: f.skillIds, q: f.query, text: f.text })}`),
  // The city picker's numbers (HIR-833): the list's count in each place under these filters,
  // and `total` for the cities sent together, each job once ("All of Germany").
  placeCounts: (f) => call(`/api/jobs/places${listQuery(f)}`),
  jobs: (f, { sort, limit, offset, requirementsOnly }) =>
    call(`/api/jobs${qs({ ...filterParams(f), skill: f.skillIds, q: f.query, text: f.text, sort, limit, offset, requirements_only: requirementsOnly })}`),
  job: (id) => call(`/api/jobs/${id}`),
  // Which of these jobs (the visitor's archived ones, HIR-788) the list holds under these
  // filters, so its count can leave them out. Sent in the body: the list can be long.
  // These jobs in the list's short form, whatever the filters (HIR-869): the Saved and
  // Archived views load every kept job in one request. Gone or hidden ids are left out.
  jobsByIds: (ids) => call("/api/jobs/by-ids", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ job_ids: ids }) }),
  jobsMatching: (f, ids) => call(`/api/jobs/matching${listQuery(f)}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ job_ids: ids }) }),
  // "Doesn't belong here" (HIR-226). `view` is the whole screen state (flagView.js), stored
  // as sent; un-flagging closes the flag on the server, it does not delete it.
  flag: (id, view) => call(`/api/jobs/${id}/flag`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ view }) }),
  unflag: (id) => call(`/api/jobs/${id}/flag`, { method: "DELETE" }),
  flagNote: (flagId, note) => call(`/api/flags/${flagId}/note`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ note }) }),
};

// The chart's numbers for these filters, or the fact that they could not be fetched
// (HIR-318). Never rejects: the page has to tell "still waiting" from "failed" from "zero
// jobs", and an unhandled failure used to look like the first of those for good.
// The answer is tagged with the family it was asked for, so the market cards never show a
// new family's order over the previous family's numbers while a request is in flight.
export const fetchSkills = (filters, get = api.skills) => get(filters).then(
  (r) => ({ data: { ...r, family: filters.families[0] || null }, failed: false }),
  () => ({ data: null, failed: true }),
);

// The largest page /api/jobs serves (tests/test_api.py pins it).
export const JOBS_MAX = 200;

// Every job these filters match, a page at a time, newest first (that order ends on the
// job's id, so pages neither overlap nor skip). For the per-city match count (HIR-16),
// which has to see the whole set and cannot ask the server to count: the server is never
// told the profile. Stops on an empty page, so a total that shrinks mid-way cannot loop.
export async function allJobs(filters, get = api.jobs) {
  const jobs = [];
  let total = 0;
  do {
    const r = await get(filters, { sort: "newest", limit: JOBS_MAX, offset: jobs.length, requirementsOnly: true });
    total = r.total;
    if (!r.jobs.length) break;
    jobs.push(...r.jobs);
  } while (jobs.length < total);
  return { jobs, total };
}
