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

// Track when `call()` runs inside `withRetry()` so 503 retries never compound into 6x waves.
let inRetryDepth = 0;
// Ambient AbortSignal for callers that invoke `api.*` without extra positional args (keeps
// test spies asserting `toHaveBeenLastCalledWith(id)` untouched).
let ambientSignal;
export function withSignal(signal, fn) {
  const prev = ambientSignal;
  ambientSignal = signal;
  try { return fn(); } finally { ambientSignal = prev; }
}

// In-memory GET response cache + in-flight deduplicator, scoped per `fetch` function via
// WeakMap so test suites stubbing `fetch` start fresh on every test.
const CACHE_MAX = 100;
const CACHE_TTL_MS = 60_000;
const cacheByFetch = new WeakMap();
const getStore = () => {
  const fn = globalThis.fetch;
  if (typeof fn !== "function") return null;
  let store = cacheByFetch.get(fn);
  if (!store) {
    store = { entries: new Map(), inflight: new Map() };
    cacheByFetch.set(fn, store);
  }
  return store;
};

export function clearApiCache() {
  const store = getStore();
  if (store) { store.entries.clear(); store.inflight.clear(); }
}

const isAbort = (e) => e?.name === "AbortError";

export async function call(path, init, sleep = (ms) => new Promise((res) => setTimeout(res, ms))) {
  const sig = init?.signal ?? ambientSignal;
  const reqInit = sig && !init?.signal ? { ...init, signal: sig } : init;
  let r = await fetch(path, reqInit);
  if (r.status === 503 && isRead(path, reqInit) && inRetryDepth === 0 && !sig?.aborted) {
    await sleep(busyWait(r));
    if (sig?.aborted) throw Object.assign(new Error("Aborted"), { name: "AbortError" });
    r = await fetch(path, reqInit);
  }
  const body = await r.json().catch(() => null);
  if (!r.ok) {
    const err = new Error((body && body.detail) || `${r.status} ${r.statusText}`);
    err.status = r.status;   // 401: the web server wants the password (a flag, HIR-519)
    throw err;
  }
  return body;
}

function cachedGet(path, signal) {
  const sig = signal ?? ambientSignal;
  if (sig?.aborted) return Promise.reject(Object.assign(new Error("Aborted"), { name: "AbortError" }));
  const store = getStore();
  if (!store) return call(path, sig ? { signal: sig } : undefined);
  const now = Date.now();
  const hit = store.entries.get(path);
  if (hit && hit.expiresAt > now) {
    store.entries.delete(path);
    store.entries.set(path, hit);
    return Promise.resolve(hit.value);
  }
  if (hit) store.entries.delete(path);
  // Coalesce concurrent identical GETs when neither caller is aborted.
  let pending = store.inflight.get(path);
  if (!pending) {
    pending = call(path, sig ? { signal: sig } : undefined).then(
      (value) => {
        store.inflight.delete(path);
        store.entries.set(path, { value, expiresAt: Date.now() + CACHE_TTL_MS });
        while (store.entries.size > CACHE_MAX) {
          store.entries.delete(store.entries.keys().next().value);
        }
        return value;
      },
      (err) => {
        store.inflight.delete(path);
        throw err;
      },
    );
    store.inflight.set(path, pending);
  }
  return pending;
}

// Run `fn` and retry it after `waits` milliseconds each time it throws, for the few seconds
// a deploy restarts the server. A 4xx or an AbortError is not retried.
export async function withRetry(fn, waits = [1000, 3000], sleep = (ms) => new Promise((r) => setTimeout(r, ms))) {
  inRetryDepth += 1;
  try {
    for (let i = 0; ; i++) {
      try {
        return await fn();
      } catch (e) {
        if (isAbort(e) || i >= waits.length || (e.status >= 400 && e.status < 500)) throw e;
        await sleep(waits[i]);
      }
    }
  } finally {
    inRetryDepth -= 1;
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
  stats: (signal) => call("/api/stats", signal ? { signal } : undefined),
  taxonomy: (signal) => cachedGet("/api/taxonomy", signal),
  skills: (f, signal) => call(skillsUrl(f), signal ? { signal } : undefined),
  // The tree reports both the required and the mentioned share of every skill and always
  // maps the whole market, so `requirement` and the skill selection are left off the
  // request rather than sent and ignored (app/skill_tree.py says the same).
  skillTree: (f, signal) => cachedGet(`/api/skills/tree${qs({ ...filterParams(f), requirement: null })}`, signal),
  relatedSkills: (f, signal) => call(relatedUrl(f), signal ? { signal } : undefined),
  // The profile drawer's suggested skills (HIR-672): the pool and its pair counts, never the
  // profile; suggest.js ranks them in the browser.
  skillsTogether: (f, signal) => cachedGet(`/api/skills/together${qs(filterParams(f))}`, signal),
  // What's rising reads place and family only, so nothing else is sent (HIR-232).
  risingSkills: (f, signal) => cachedGet(`/api/skills/rising${qs({ city: f.cities, family: f.families })}`, signal),
  // The city page's filter menus (HIR-671): "N of M jobs" and the count beside each option.
  jobCounts: (f, signal) => call(`/api/jobs/counts${qs({ ...filterParams(f), skill: f.skillIds, q: f.query, text: f.text })}`, signal ? { signal } : undefined),
  // The city picker's numbers (HIR-833): the list's count in each place under these filters,
  // and `total` for the cities sent together, each job once ("All of Germany").
  placeCounts: (f, signal) => call(`/api/jobs/places${listQuery(f)}`, signal ? { signal } : undefined),
  jobs: (f, { sort, limit, offset }, signal) =>
    call(`/api/jobs${qs({ ...filterParams(f), skill: f.skillIds, q: f.query, text: f.text, sort, limit, offset })}`, signal ? { signal } : undefined),
  job: (id, signal) => cachedGet(`/api/jobs/${id}`, signal),
  // Which of these jobs (the visitor's archived ones, HIR-788) the list holds under these
  // filters, so its count can leave them out. Sent in the body: the list can be long.
  // These jobs in the list's short form, whatever the filters (HIR-869): the Saved and
  // Archived views load every kept job in one request. Gone or hidden ids are left out.
  jobsByIds: (ids, signal) => call("/api/jobs/by-ids", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ job_ids: ids }), ...(signal ? { signal } : {}) }),
  jobsMatching: (f, ids, signal) => call(`/api/jobs/matching${listQuery(f)}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ job_ids: ids }), ...(signal ? { signal } : {}) }),
  // "Doesn't belong here" (HIR-226). `view` is the whole screen state (flagView.js), stored
  // as sent; un-flagging closes the flag on the server, it does not delete it.
  flag: (id, view) => { clearApiCache(); return call(`/api/jobs/${id}/flag`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ view }) }); },
  unflag: (id) => { clearApiCache(); return call(`/api/jobs/${id}/flag`, { method: "DELETE" }); },
  flagNote: (flagId, note) => call(`/api/flags/${flagId}/note`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ note }) }),
};

// The chart's numbers for these filters, or the fact that they could not be fetched
// (HIR-318). Never rejects: the page has to tell "still waiting" from "failed" from "zero
// jobs", and an unhandled failure used to look like the first of those for good.
// The answer is tagged with the family it was asked for, so the market cards never show a
// new family's order over the previous family's numbers while a request is in flight.
export const fetchSkills = (filters, get = api.skills, signal) => get(filters, signal).then(
  (r) => ({ data: { ...r, family: filters.families[0] || null }, failed: false }),
  (e) => (isAbort(e) ? { data: null, failed: false, aborted: true } : { data: null, failed: true }),
);

// The largest page /api/jobs serves (tests/test_api.py pins it).
export const JOBS_MAX = 200;

// Every job these filters match, a page at a time, newest first (that order ends on the
// job's id, so pages neither overlap nor skip). For the per-city match count (HIR-16),
// which has to see the whole set and cannot ask the server to count: the server is never
// told the profile. Stops on an empty page, so a total that shrinks mid-way cannot loop.
export async function allJobs(filters, get = api.jobs, signal) {
  const jobs = [];
  let total = 0;
  do {
    if (signal?.aborted) return { jobs: [], total: 0 };
    const r = await get(filters, { sort: "newest", limit: JOBS_MAX, offset: jobs.length }, signal);
    if (signal?.aborted) return { jobs: [], total: 0 };
    total = r.total;
    if (!r.jobs.length) break;
    jobs.push(...r.jobs);
  } while (jobs.length < total);
  return { jobs, total };
}
